"""三层记忆与 session/memory/tool 来源标签（第二轮方案 §10、§2.11#1）。"""

from __future__ import annotations

import pytest

from backend.engine.compactor import pack, pack_with_source
from backend.engine.context import (
    SOURCE_TAGS,
    estimate_messages_tokens,
    fit_tagged_context,
    strip_internal_tags,
    tag_message_source,
)
from backend.engine.memory_layers import MEMORY_LAYERS, LayeredMemory
from backend.engine.react import ChatTask


def _long_history(rounds: int = 16) -> list[dict]:
    out = []
    for i in range(rounds):
        out.append({"role": "user", "content": f"第 {i} 轮问题：分析 600519 库存与批价走势（长文本{'数' * 40}）"})
        out.append({"role": "assistant", "content": f"第 {i} 轮分析回复：{'详' * 80}"})
        out.append({"role": "tool", "tool_call_id": f"t{i}", "content": f"工具结果第{i}条 " + "数据" * 80})
    return out


def test_three_layer_enums_and_source_tag_constants():
    assert MEMORY_LAYERS == ("session", "active", "memory")
    assert set(SOURCE_TAGS) == {"session", "memory", "tool"}


def test_immutable_session_hash_unchanged_after_compaction():
    history = _long_history(16)
    mem = LayeredMemory(session_id="s_imm", token_budget=700, keep_recent_messages=4)
    mem.extend_session(history)
    mem.set_memory([{"id": "m1", "text": "历史已验证风险档位为 R3"}])

    before_records = mem.session_records()
    before_hash = mem.session_digest()
    assert len(before_records) == len(history) + 0

    res = mem.build_active_context("继续分析 600519", context_tokens=700, include_memory=True)
    assert res["session_hash_before"] == before_hash
    assert res["session_hash_after"] == before_hash
    assert res["session_immutable"] is True
    assert mem.session_digest() == before_hash
    assert mem.session_records() == before_records  # 压缩绝不改写/删除 session 原记录

    # 外部篡改返回对象也无法影响内部不可变 session
    recs = mem.session_records()
    recs[0]["content"] = "外部恶意篡改"
    res["messages"][0]["content"] = "外部恶意篡改上下文"
    assert mem.session_digest() == before_hash
    assert mem.session_records() == before_records


def test_active_context_trimming_budget_and_pairing():
    mem = LayeredMemory.from_history(_long_history(16), session_id="s_act",
                                     token_budget=600, keep_recent_messages=4)
    res = mem.build_active_context("新问题", context_tokens=600)
    assert res["over_budget"] is False
    assert res["context_tokens"] <= 600
    assert estimate_messages_tokens(res["messages"]) == res["context_tokens"]
    assert res["compressed"] is True or res["used_before"] <= 600
    assert res["clean_messages"] == strip_internal_tags(res["messages"])
    assert all("source" not in m for m in res["clean_messages"])


def test_all_context_blocks_carry_session_memory_tool_tags():
    mem = LayeredMemory.from_history(_long_history(2), token_budget=8000)
    mem.set_memory([{"id": "cross_1", "text": "上次 600519 决策记录"}])
    res = mem.build_active_context("再问一次", context_tokens=8000)
    assert res["all_tagged"] is True and res["memory_unchanged"] is True
    tags = {m["source"] for m in res["messages"]}
    assert tags == {"session", "memory", "tool"}  # 三类来源标签全部真实出现
    for m in res["messages"]:
        assert m["source_tag"] == m["source"]
        if m["source"] == "memory":
            assert m["read_only"] is True and m["layer"] == "memory"
        elif m["source"] == "tool":
            assert m["role"] == "tool"
        else:
            assert m["role"] in ("user", "assistant")


def test_cross_session_memory_readonly_and_cannot_be_written_back():
    mem = LayeredMemory(session_id="s_mem")
    mem.set_memory([{"id": "k1", "text": "历史结论：仓位上限 R3"}, {"id": "k2", "text": "第二条记忆"}])
    before_digest = mem.memory_digest()

    ro = mem.readonly_memory()
    with pytest.raises(TypeError):
        ro[0]["text"] = "试图写回"  # MappingProxyType 只读拒绝
    with pytest.raises(AttributeError):
        ro.append({})  # tuple 不可变

    snap = mem.memory_snapshot()
    snap[0]["text"] = "外部篡改副本"
    assert mem.memory_snapshot()[0]["text"] == "历史结论：仓位上限 R3"

    _ = mem.build_active_context("问题", include_memory=True)
    assert mem.memory_digest() == before_digest


def test_context_helpers_tag_and_strip_without_mutating_input():
    raw = {"role": "tool", "content": "x", "tool_call_id": "t1"}
    tagged = tag_message_source(raw)
    assert tagged["source"] == "tool" and raw.get("source") is None
    fit = fit_tagged_context([tagged, {"role": "user", "content": "hi"}],
                             context_tokens=500, tool_result_tokens=100,
                             keep_recent_messages=4)
    assert all(m["source"] in SOURCE_TAGS for m in fit.messages)
    stripped = strip_internal_tags(fit.messages)
    assert all("source" not in m and "layer" not in m for m in stripped)


def test_compactor_pack_with_source_preserves_legacy_pack():
    raw = {"ok": True, "symbol": "600519", "price": 1500.0}
    out = pack_with_source("unregistered_tool_xyz", raw)
    assert out["source"] == "tool" and out["source_tag"] == "tool"
    assert "source" not in raw  # 不污染原始返回
    legacy = pack("unregistered_tool_xyz", raw)
    assert out == {**legacy, "source": "tool", "source_tag": "tool", "origin_layer": "session"}


def test_react_build_layered_memory_helper():
    from backend.engine.react import ReActEngine
    from backend.tools.registry import ToolRegistry

    engine = ReActEngine(gateway=object(), registry=ToolRegistry(), ask_manager=object(),
                         plan_enabled=False, self_critique_enabled=False)
    task = ChatTask(session_id="s_eng", user_message="q",
                    history=[{"role": "user", "content": "上轮问"}, {"role": "assistant", "content": "上轮答"}],
                    history_block="【历史决策记忆】600519 上次观察")
    mem = engine.build_layered_memory(task)
    assert len(mem.session_records()) == 2 and len(mem.memory_snapshot()) == 1
    active = mem.build_active_context("q", context_tokens=5000)
    assert active["all_tagged"] is True and active["session_immutable"] is True


@pytest.mark.parametrize("role,expected", [
    ("user", "session"), ("assistant", "session"), ("tool", "tool"), ("system", "session")])
def test_role_to_source_mapping(role, expected):
    m = tag_message_source({"role": role, "content": "x"})
    assert m["source"] == expected
