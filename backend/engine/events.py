"""SSE v2 事件协议：会话级单调递增 id + 环形缓冲重放。

事件类型：
  message_delta / thinking_delta / tool_call / chart / sources /
  ask_user / run_state / budget / done / error / ping

M6 约定：`done` 是唯一终态（一次 run 恰一个）；`error`/`budget` 是过程事件。
第二轮 §9.3：每条回答在 `done` 前发且只发一次 `sources`（本轮证据 id、可展示标签与引用编号）。
"""

from __future__ import annotations

import asyncio
from collections import deque
from dataclasses import dataclass, field
from typing import Any


@dataclass
class SSEEvent:
    id: int
    event: str
    payload: dict[str, Any]

    def sse_format(self) -> str:
        """text/event-stream 单条帧。"""
        import json

        data = json.dumps(self.payload, ensure_ascii=False, default=str)
        return f"id: {self.id}\nevent: {self.event}\ndata: {data}\n\n"


@dataclass
class SessionStream:
    """单会话事件流：单调 id + 内存环形缓冲 + SQLite 兜底重放。"""

    session_id: str
    buffer_size: int = 500
    _next_id: int = 1
    _buffer: deque[SSEEvent] = field(default_factory=deque)
    _subscribers: list[asyncio.Queue] = field(default_factory=list)
    persist_fn: Any = None  # callable(event, payload) → 异步落库（断线重连兜底）
    _step_future: Any = None  # 逐步确认（方案 §6.1）：等待「继续 / 停止并出阶段小结」决定

    def open_step(self) -> asyncio.Future:
        """打开一次逐步确认挂起，返回等待决定的 Future。"""
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:  # 同步上下文（测试直接构造挂起）兜底
            loop = asyncio.new_event_loop()
        self._step_future = loop.create_future()
        return self._step_future

    def decide_step(self, action: str) -> bool:
        """注入决定（continue / stop）；没有挂起时返回 False。"""
        future = self._step_future
        if future is None or future.done():
            return False
        future.set_result(str(action or "continue"))
        return True

    def has_step(self) -> bool:
        return self._step_future is not None and not self._step_future.done()

    def next_id(self) -> int:
        nid = self._next_id
        self._next_id += 1
        return nid

    def publish(self, event: str, payload: dict[str, Any]) -> SSEEvent:
        ev = SSEEvent(id=self.next_id(), event=event, payload=payload)
        self._buffer.append(ev)
        while len(self._buffer) > self.buffer_size:
            self._buffer.popleft()
        for q in list(self._subscribers):
            q.put_nowait(ev)
        if self.persist_fn is not None:
            try:
                import asyncio

                asyncio.get_running_loop().create_task(
                    asyncio.to_thread(self.persist_fn, ev.id, event, payload))
            except RuntimeError:
                pass
        return ev

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=1000)
        self._subscribers.append(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        if q in self._subscribers:
            self._subscribers.remove(q)

    def replay_from(self, last_event_id: int, db_rows: list[dict]) -> list[SSEEvent]:
        """断线重连重放：先取 SQLite 兜底（环形缓冲可能已溢出），再合并内存缓冲。

        db_rows: [{id, event, payload}] —— last_event_id 之后落库的全部事件。
        """
        merged: dict[int, SSEEvent] = {}
        for r in db_rows:
            merged[r["id"]] = SSEEvent(id=r["id"], event=r["event"], payload=r["payload"])
        for ev in self._buffer:
            if ev.id > last_event_id:
                merged[ev.id] = ev
        return [merged[k] for k in sorted(merged)]


class StreamHub:
    """全部会话流的注册中心。"""

    def __init__(self, buffer_size: int = 500):
        self.buffer_size = buffer_size
        self._streams: dict[str, SessionStream] = {}

    def get(self, session_id: str) -> SessionStream:
        if session_id not in self._streams:
            self._streams[session_id] = SessionStream(session_id, self.buffer_size)
        return self._streams[session_id]


# ---------- sources 事件（第二轮 §9.3） ----------

SOURCES_TITLE = "来源（本次用到的证据清单）"
_EVIDENCE_ID_KEYS = ("evidence_id", "result_hash", "dataset_sha256", "sha256", "sql_hash")
_MAX_SOURCES = 200


def _dedup_strings(values, limit: int = _MAX_SOURCES) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for value in values or []:
        s = str(value or "").strip()[:160]
        if s and s not in seen:
            seen.add(s)
            out.append(s)
            if len(out) >= limit:
                break
    return out


def extract_evidence_ids(value, *, _depth: int = 0) -> list[str]:
    """从服务端工具结果对象中提取已登记证据 id（参数化顺序去重，纯函数）。"""
    if _depth > 8:
        return []
    found: list[str] = []
    if isinstance(value, dict):
        for key, item in value.items():
            if key in _EVIDENCE_ID_KEYS and isinstance(item, (str, int)) and not isinstance(item, bool):
                s = str(item).strip()
                if s:
                    found.append(s)
            else:
                found.extend(extract_evidence_ids(item, _depth=_depth + 1))
    elif isinstance(value, (list, tuple)):
        for item in value:
            found.extend(extract_evidence_ids(item, _depth=_depth + 1))
    return _dedup_strings(found)


def _default_label(eid: str) -> str:
    if eid.startswith("digest:"):
        return f"本轮工具观察摘要（{eid[7:23]}）"
    if len(eid) >= 32:
        return f"工具证据哈希 {eid[:12]}…"
    return f"证据 {eid[:32]}"


def _clean_label(text, fallback: str) -> str:
    label = " ".join(str(text or "").split())[:120]
    return label or fallback


def build_sources_payload(evidence_ids, *, evidence_items: list[dict] | None = None,
                          citations: list[dict] | None = None, run_id: str = "") -> dict:
    """构造 sources 事件载荷。

    安全边界：evidence_ids 只能由服务端运行期证据账本/工具结果传入，绝不接受客户端伪造；
    所有字符串经 json.dumps 序列化（换行被转义，不会破坏 SSE data 帧结构）。
    """
    ids = _dedup_strings(evidence_ids)
    by_id = {str(it.get("id")): it for it in (evidence_items or []) if isinstance(it, dict)}
    items = []
    for index, eid in enumerate(ids, start=1):
        meta = by_id.get(eid) or {}
        items.append({
            "id": eid, "n": index,
            "label": _clean_label(meta.get("label"), _default_label(eid)),
            "tool": str(meta.get("tool") or "")[:64],
        })
    citation_numbers = [int(c["n"]) for c in (citations or [])
                        if isinstance(c, dict) and isinstance(c.get("n"), int)
                        and not isinstance(c.get("n"), bool)]
    return {
        "type": "sources",
        "title": SOURCES_TITLE,
        "run_id": str(run_id or ""),
        "evidence_ids": ids,
        "labels": [it["label"] for it in items],
        "citation_numbers": citation_numbers,
        "sources": items,
        "items": items,
        "count": len(ids),
        "empty": len(ids) == 0,
        "empty_note": "" if ids else "本次回答未产生可核验工具证据（纯文本作答、未调用工具或异常提前结束）。",
    }


class SourcesTracker:
    """单轮 ReAct 证据来源收集器：register_ids 决定集合，note_label 只补充标签。"""

    def __init__(self, run_id: str = ""):
        self.run_id = run_id
        self._ids: list[str] = []
        self._seen: set[str] = set()
        self._labels: dict[str, str] = {}
        self._tools: dict[str, str] = {}

    def register_ids(self, ids) -> None:
        for eid in _dedup_strings(ids):
            if eid not in self._seen:
                self._seen.add(eid)
                self._ids.append(eid)

    def note_label(self, evidence_id: str, label: str, tool: str = "") -> None:
        key = str(evidence_id or "").strip()
        if key:
            self._labels.setdefault(key, _clean_label(label, ""))
            if tool:
                self._tools.setdefault(key, str(tool)[:64])

    def annotate_tool_result(self, tool_name: str, result: dict) -> None:
        """只为工具结果中的哈希登记展示标签（不扩大证据 id 集合）。"""
        summary = _clean_label(
            (result or {}).get("summary") or (result or {}).get("title")
            or (result or {}).get("symbol"), "确定性工具返回")
        for eid in extract_evidence_ids(result):
            self.note_label(eid, f"{tool_name} · {summary[:60]}", tool_name)

    def ids(self) -> list[str]:
        return list(self._ids)

    def items(self) -> list[dict]:
        return [{"id": eid, "label": self._labels.get(eid) or _default_label(eid),
                 "tool": self._tools.get(eid, "")} for eid in self._ids]

    def payload(self, *, citations: list[dict] | None = None) -> dict:
        return build_sources_payload(self.ids(), evidence_items=self.items(),
                                     citations=citations, run_id=self.run_id)


class TurnSourcesGuard:
    """HTTP SSE 流转发守卫：保证每条回答 done 前 sources 恰一次。

    - 若引擎已发 sources：原样转发首个、丢弃同轮重复 sources；
    - 若 done 到达时本守卫尚未转发 sources（辩论、异常守卫等路径）：先用本轮 done
      已登记 evidence_ids（或明确空列表）发布并转发 sources，再转发 done。
    """

    def __init__(self, stream: SessionStream):
        self.stream = stream
        self.sources_sent = False

    def before_event(self, ev: SSEEvent) -> list[SSEEvent]:
        if ev.event == "sources":
            if self.sources_sent:
                return []
            self.sources_sent = True
            return [ev]
        if ev.event == "done" and not self.sources_sent:
            self.sources_sent = True
            ids = ev.payload.get("evidence_ids")
            id_list = ids if isinstance(ids, list) else []
            report = ev.payload.get("final_report")
            citations = report.get("citations") if isinstance(report, dict) else None
            if citations is None:
                citations = ev.payload.get("citations")
            payload = build_sources_payload(
                id_list, citations=citations if isinstance(citations, list) else [],
                run_id=str(ev.payload.get("run_id") or ""))
            src_ev = self.stream.publish("sources", payload)
            return [src_ev, ev]
        return [ev]


def make_event(event: str, **payload) -> tuple[str, dict]:
    return event, payload


def ping_event() -> SSEEvent:
    return SSEEvent(id=0, event="ping", payload={})
