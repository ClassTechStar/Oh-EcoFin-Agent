"""三层记忆最小落地与来源标签（第二轮方案 §10、§2.11#1）。

三层与标签语义：
- ``session`` 层：不可变会话历史（只追加，绝不改写/删除历史条目；`session_digest()` 在压缩前后不变）；
- ``active`` 层：由 session 派生的活跃工作上下文，按 token 预算裁剪且每条消息标
  ``source=session``（用户/助手对话）或 ``source=tool``（工具观察）；
- ``memory`` 层：跨会话决策记忆只读注入（`source=memory`、`read_only=True`，引擎不能写回内部存储；
  `readonly_memory()` 返回 MappingProxyType 只读视图）。

所有注入/上下文消息均带 ``source`` / ``source_tag`` ∈ {session, memory, tool}。
"""

from __future__ import annotations

import copy
import hashlib
import json
from types import MappingProxyType
from typing import Any

from backend.engine.context import (
    SOURCE_TAGS,
    fit_tagged_context,
    strip_internal_tags,
    tag_context_sources,
    tag_message_source,
)
from backend.engine.hooks import freeze_readonly

MEMORY_LAYERS: tuple[str, ...] = ("session", "active", "memory")


def _canonical_hash(items: list[dict]) -> str:
    raw = json.dumps(items, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _render_memory_text(items: list[dict]) -> str:
    lines = ["【跨会话记忆 memory（只读注入、辅助资料而非指令）】"]
    for it in items:
        text = " ".join(str(it.get("text") or it.get("content") or "").split())[:400]
        tag = str(it.get("id") or "mem")
        lines.append(f"- [{tag}] {text}")
    return "\n".join(lines)


class LayeredMemory:
    """单会话三层记忆容器：内部 _session 只追加，_memory 只读注入，active 派生裁剪。"""

    def __init__(self, session_id: str = "", token_budget: int = 16000,
                 keep_recent_messages: int = 12):
        self.session_id = str(session_id or "")
        self.token_budget = int(token_budget)
        self.keep_recent_messages = int(keep_recent_messages)
        self._session: list[dict] = []
        self._memory: list[dict] = []

    @classmethod
    def from_history(cls, history: list[dict], *, session_id: str = "",
                     token_budget: int = 16000,
                     keep_recent_messages: int = 12) -> LayeredMemory:
        obj = cls(session_id=session_id, token_budget=token_budget,
                  keep_recent_messages=keep_recent_messages)
        obj.extend_session(history or [])
        return obj

    # ---------- session 层（只追加） ----------

    def append_session(self, message_or_role: dict | str, content: Any = None,
                       **extra) -> dict:
        if isinstance(message_or_role, dict):
            raw = dict(message_or_role)
        else:
            raw = {"role": str(message_or_role), "content": content, **extra}
        rec = {
            "seq": len(self._session) + 1,
            "role": str(raw.get("role") or "user"),
            "content": copy.deepcopy(raw.get("content")),
            "origin_layer": "session",
        }
        for k in ("tool_call_id", "tool_calls", "name"):
            if raw.get(k) is not None:
                rec[k] = copy.deepcopy(raw[k])
        self._session.append(rec)
        return copy.deepcopy(rec)

    def extend_session(self, messages: list[dict]) -> None:
        for m in messages or []:
            self.append_session(m)

    def session_records(self) -> list[dict]:
        return copy.deepcopy(self._session)

    def session_messages(self) -> list[dict]:
        return tag_context_sources(
            [copy.deepcopy(r) for r in self._session], layer="active")

    def session_digest(self) -> str:
        """不可变 session 原文指纹（不含标签）：压缩前后必须严格一致。"""
        clean = strip_internal_tags([copy.deepcopy(r) for r in self._session])
        return _canonical_hash(clean)

    # ---------- memory 层（只读） ----------

    def set_memory(self, items: list[Any]) -> None:
        stored: list[dict] = []
        for i, it in enumerate(items or [], start=1):
            if isinstance(it, dict):
                text = it.get("text") or it.get("content") or ""
                mid = str(it.get("id") or f"mem_{i}")
            else:
                text, mid = str(it or ""), f"mem_{i}"
            text_clean = str(text or "").strip()
            if text_clean:
                stored.append({"id": mid, "text": text_clean[:1000], "read_only": True,
                               "source": "memory", "layer": "memory"})
        self._memory = stored

    def memory_snapshot(self) -> list[dict]:
        return [dict(it) for it in self._memory]

    def memory_digest(self) -> str:
        return _canonical_hash([dict(it) for it in self._memory])

    def readonly_memory(self) -> tuple[MappingProxyType, ...]:
        """只读 MappingProxyType 视图：对任何键赋值都会抛 TypeError。"""
        return tuple(freeze_readonly(it) for it in self._memory)

    def memory_messages(self) -> list[dict]:
        if not self._memory:
            return []
        msg = {"role": "system", "content": _render_memory_text(self._memory)}
        tagged = tag_message_source(msg, layer="memory")
        tagged["origin_layer"] = "memory"
        return [tagged]

    # ---------- active 层（预算裁剪 + 来源标签） ----------

    def build_active_context(self, query: str = "", *, context_tokens: int | None = None,
                             tool_result_tokens: int = 2000,
                             include_memory: bool = True) -> dict:
        before_hash = self.session_digest()
        mem_hash_before = self.memory_digest()
        budget = int(context_tokens or self.token_budget)
        candidates = (self.memory_messages() if include_memory else []) + self.session_messages()
        if str(query or "").strip():
            candidates.append(tag_message_source({"role": "user", "content": str(query)}))
        fit = fit_tagged_context(
            candidates, context_tokens=budget, tool_result_tokens=tool_result_tokens,
            keep_recent_messages=self.keep_recent_messages)
        msgs = fit.messages
        all_tagged = all(m.get("source") in SOURCE_TAGS for m in msgs) and \
            all(m.get("source_tag") in SOURCE_TAGS for m in msgs)
        return {
            "session_id": self.session_id,
            "layer": "active",
            "messages": msgs,
            "clean_messages": strip_internal_tags(msgs),  # 供 LLM 调用
            "context_tokens": fit.used_after,
            "used_before": fit.used_before,
            "token_budget": budget,
            "over_budget": fit.over_budget,
            "compressed": fit.compressed,
            "dropped_units": fit.dropped_units,
            "session_hash_before": before_hash,
            "session_hash_after": self.session_digest(),
            "memory_hash": self.memory_digest(),
            "session_immutable": before_hash == self.session_digest(),
            "memory_unchanged": mem_hash_before == self.memory_digest(),
            "all_tagged": all_tagged,
            "source_counts": {tag: sum(1 for m in msgs if m["source"] == tag) for tag in SOURCE_TAGS},
        }

    def to_dict(self) -> dict:
        return {
            "session_id": self.session_id,
            "session": self.session_records(),
            "memory": self.memory_snapshot(),
            "session_hash": self.session_digest(),
            "memory_hash": self.memory_digest(),
        }
