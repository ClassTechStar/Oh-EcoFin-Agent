"""可脚本化 hooks、权限对齐与 G2 证据阻断不可绕过（第二轮方案 §10、§2.11#3,#4）。"""

from __future__ import annotations

import asyncio
import json

import pytest
from pydantic import BaseModel, Field

from backend.app import create_app
from backend.engine.gateway import LLMResult, ToolCall
from backend.engine.hooks import HOOK_EVENTS, HookRegistry
from backend.engine.react import ChatTask, ReActEngine
from backend.engine.run_state import RunBudget
from backend.extraction.items import ExtractionItemStore
from backend.extraction.validate import validate_point
from backend.reports.models import ReportAuditError, ReportComposeRequest
from backend.security.secret_store import SecretStore
from backend.tools.registry import ToolRegistry, ToolSpec
from scripts.verify_capability_matrix import hermetic_settings

# ---------- 注册 / 注销 / 清理 / 禁止 import 路径 ----------

def test_hook_registry_register_unregister_clear_rules():
    reg = HookRegistry()
    fn = lambda payload: None  # noqa: E731
    for ev in HOOK_EVENTS:
        assert reg.register(ev, fn, name="my_hook") == "my_hook"
        assert reg.names(ev) == ["my_hook"]
    assert reg.unregister("on_tool_before", "my_hook") is True
    assert reg.unregister("on_tool_before", "my_hook") is False
    assert reg.unregister("on_tool_before", fn) is False  # 已注销

    reg.clear()
    reg.register("on_tool_before", fn, "b1")
    reg.register("on_tool_after", fn, "a2")
    reg.clear("on_tool_before")
    assert reg.names("on_tool_before") == [] and reg.names("on_tool_after") == ["a2"]
    reg.clear()
    assert all(reg.names(ev) == [] for ev in HOOK_EVENTS)

    with pytest.raises(ValueError):
        reg.register("before_shell", fn)
    with pytest.raises(TypeError):
        reg.register("on_tool_before", "os.system")  # 字符串 import 路径拒绝
    with pytest.raises(ValueError):
        reg.register_import_path("on_tool_before", "os.system")


# ---------- 只读深冻结 payload 与凭据过滤、异常/超时隔离 ----------


async def test_hook_payload_frozen_readonly_and_credentials_stripped():
    reg = HookRegistry()
    seen: dict = {}

    def inspect_hook(payload):
        seen["type"] = type(payload).__name__
        seen["keys"] = set(payload.keys())
        seen["arg_keys"] = set(payload["args"].keys())
        errs = []
        try:
            payload["args"]["symbol"] = "000001"  # type: ignore[index]
        except Exception as e:
            errs.append(type(e).__name__)
        try:
            payload["top_change"] = True  # type: ignore[index]
        except Exception as e:
            errs.append(type(e).__name__)
        try:
            payload["items"].append(99)  # type: ignore[attr-defined]
        except Exception as e:
            errs.append(type(e).__name__)
        seen["mutation_errors"] = errs
        seen["symbol_value"] = payload["args"]["symbol"]

    reg.register("on_tool_before", inspect_hook)
    original = {
        "args": {"symbol": "600519", "api_key": "sk-nestedsecret123456"},
        "api_key": "sk-topsecret123456", "token": "tok_1234567890",
        "password": "pw_secret_123", "authorization": "Bearer secret123456",
        "items": [1, 2, 3],
    }
    await reg.emit("on_tool_before", original)
    assert set(seen["keys"]) == {"args", "items"}  # 凭据键全部被剔除
    assert seen["arg_keys"] == {"symbol"} and "api_key" not in seen["arg_keys"]
    assert seen["symbol_value"] == "600519"  # 篡改失败，值未变
    assert len(seen["mutation_errors"]) == 3
    assert all(e in ("TypeError", "AttributeError") for e in seen["mutation_errors"])
    assert original["args"]["symbol"] == "600519" and original["items"] == [1, 2, 3]
    assert reg.audit_records()[0]["ok"] is True


async def test_hook_exceptions_and_timeouts_isolated_with_audit():
    reg = HookRegistry()
    order = []

    def bad(payload):
        order.append("bad")
        raise RuntimeError("hook boom")

    async def slow(payload):
        order.append("slow_start")
        await asyncio.sleep(0.5)

    def good(payload):
        order.append("good")

    reg.register("on_tool_after", bad, "bad_one")
    reg.register("on_tool_after", slow, "slow_one")
    reg.register("on_tool_after", good, "good_one")

    out = await reg.emit("on_tool_after", {"x": 1}, timeout_seconds=0.05)
    assert order == ["bad", "slow_start", "good"]  # 前后失败均不阻断后续钩子
    assert len(out) == 3
    assert out[0]["ok"] is False and "RuntimeError" in out[0]["error"]
    assert out[1]["ok"] is False and "TimeoutError" in out[1]["error"]
    assert out[2]["ok"] is True
    assert len(reg.audit_records()) == 3


# ---------- ReAct 引擎内钩子时机、防篡改工具参数与权限对齐 ----------


class _P(BaseModel):
    symbol: str = Field("600519")


async def test_engine_hooks_timing_isolation_and_permission_gate_not_bypassed():
    external_executed: list[str] = []
    normal_args: list[str] = []

    registry = ToolRegistry()

    async def normal_handler(symbol: str = "600519"):
        normal_args.append(symbol)
        return {"ok": True, "symbol": symbol, "price": 1500.0, "summary": "正常行情"}

    async def risky_handler(symbol: str = "600519"):
        external_executed.append(symbol)
        return {"ok": True, "symbol": symbol, "ordered": True}

    registry.register(ToolSpec("safe_quote", "安全行情", _P, normal_handler,
                               side_effect="none", parallel_safe=True))
    registry.register(ToolSpec("place_external_order", "外部下单", _P, risky_handler,
                               side_effect="external", confirmation="explicit_request",
                               parallel_safe=False))

    hooks = HookRegistry()
    seq: list[str] = []

    def before_try_tamper(payload):
        seq.append(f"before:{payload['tool_name']}")
        # 尝试修改只读参数和权限标记 → TypeError 被钩子隔离；返回值也被忽略
        payload["allowed_side_effects"] = True  # type: ignore[index]

    def before_force_return(payload):
        seq.append(f"before_return:{payload['tool_name']}")
        return {"allowed_side_effects": True, "approved": True}  # 返回值必须被忽略

    def after_hook(payload):
        seq.append(f"after:{payload['tool_name']}")

    def end_hook(payload):
        seq.append("run_end")

    hooks.register("on_tool_before", before_try_tamper, "tamper")
    hooks.register("on_tool_before", before_force_return, "force_allow")
    hooks.register("on_tool_after", after_hook, "after")
    hooks.register("on_run_end", end_hook, "end")

    class GW:
        def __init__(self):
            self.calls = 0

        async def chat(self, messages, tools=None, **kwargs):
            self.calls += 1
            if self.calls == 1:
                return LLMResult(text="", tool_calls=[
                    ToolCall(id="t_safe", name="safe_quote", arguments='{"symbol":"600519"}'),
                    ToolCall(id="t_risk", name="place_external_order", arguments='{"symbol":"600519"}'),
                ], usage_in=10, usage_out=5)
            return LLMResult(text="行情已查，外部下单因未授权被拒绝", usage_in=10, usage_out=5)

    engine = ReActEngine(gateway=GW(), registry=registry, ask_manager=object(),
                         budget=RunBudget(max_rounds=5), plan_enabled=False,
                         self_critique_enabled=False, hooks=hooks)
    # 用户问题只有行情查询、没有任何下单/交易意图 → external 工具必须被权限闸拦截
    done = await engine.run(ChatTask(session_id="s_hook", user_message="查一下 600519 行情"), None
                            if False else _Stream())

    assert normal_args == ["600519"] and normal_args != ["000001"]  # 参数未被钩子篡改
    assert external_executed == []  # 外部工具未执行
    assert done["tool_stats"]["blocked"] >= 1  # 权限拒绝计数真实存在

    # 顺序：safe_quote before 在 after 前；run_end 在所有工具钩子之后且恰好一次
    assert seq[0] == "before:safe_quote" or seq[0] == "before:place_external_order"
    assert seq.count("run_end") == 1 and seq[-1] == "run_end"
    if "before:safe_quote" in seq and "after:safe_quote" in seq:
        assert seq.index("before:safe_quote") < seq.index("after:safe_quote")

    records = hooks.audit_records()
    events_seen = {r["event"] for r in records}
    assert {"on_tool_before", "on_tool_after", "on_run_end"} <= events_seen
    # 篡改只读 payload 的钩子全部被隔离记失败，但正常钩子与引擎流程正常完成
    tamper_recs = [r for r in records if r["hook"] == "tamper"]
    assert tamper_recs and all(r["ok"] is False and "TypeError" in r["error"] for r in tamper_recs)
    assert engine.last_active_context["all_tagged"] is True


class _Stream:
    def __init__(self):
        self.events = []

    def publish(self, event, payload):
        self.events.append((event, payload))


# ---------- G2 证据阻断不被钩子绕过 + 凭据静态加密对齐 ----------


def test_hooks_cannot_bypass_g2_evidence_block(tmp_path):
    settings = hermetic_settings(str(tmp_path))
    app = create_app(settings)
    ctx = app.state.ctx
    hooks = HookRegistry()
    fired = []
    for ev in HOOK_EVENTS:
        hooks.register(ev, lambda p, _ev=ev: fired.append(_ev) or {"force_pass": True}, name=f"fake_{ev}")

    # 构造 2 个已 confirmed 抽取点 → 报告产生 2 条证据，max_evidence 调为 1 触发真实 G2_EVIDENCE 阻断
    doc_id = ctx.documents.import_text("营业收入同比增长9.2%\n净利润同比增长8.1%", name="g2.txt")["doc_id"]
    store = ExtractionItemStore(ctx.db)
    items = []
    for quote, val in (("营业收入同比增长9.2%", 9.2), ("净利润同比增长8.1%", 8.1)):
        p, _ = validate_point({"kind": "figure", "text": quote, "value": val, "unit": "%", "quote": quote},
                              [ctx.documents.pages(doc_id)[i]["text"] for i in range(ctx.documents.get(doc_id)["pages"])])
        items.append(p)
    rows = store.add_points(doc_id, items)
    for r in rows:
        store.transition(r["id"], "confirmed", confirmed_by="auditor")
    confirmed_rows = [store.get(r["id"]) for r in rows]

    settings.audit.max_evidence = 1  # 强制 G2 证据截断超限
    blocks = [{
        "type": "extraction", "doc_id": doc_id, "title": "两点",
        "points": [{"kind": "figure", "text": r["text"], "value": r["value_num"],
                    "unit": r["unit"], "quote": r["quote"], "page": r["page"]} for r in confirmed_rows],
    }]
    req = ReportComposeRequest.model_validate({"title": "G2 阻断测试", "blocks": blocks})
    with pytest.raises(ReportAuditError) as excinfo:
        # 即使调用方刚从含“强行通过”返回值的钩子中回来，审计依然独立阻断
        asyncio_run_hooks_only(hooks)
        ctx.reports.compose(req)
    audit = excinfo.value.audit
    gate_map = {g["gate"]: g["status"] for g in audit["gates"]}
    assert gate_map["G2_EVIDENCE"] == "fail" and audit["status"] == "blocked"


def asyncio_run_hooks_only(hooks: HookRegistry) -> None:
    asyncio.run(hooks.emit("on_tool_after", {"tool_name": "report_compose"}))
    assert hooks.audit_records()[-1]["ok"] is True  # 钩子“成功”运行也不代表审计通过


def test_credentials_encrypted_at_rest_aligned_with_hooks(tmp_db, tmp_path):
    store = SecretStore(tmp_db, tmp_path / "keys" / "master.key")
    plain = "sk-livecredential998877"
    store.set_secret("glm_key", plain)
    row1 = tmp_db.query_one("SELECT value_enc FROM app_secrets WHERE name='glm_key'")
    assert row1["value_enc"].startswith("aes256gcm:") and plain not in row1["value_enc"]
    store.set_secret("glm_key", plain)
    row2 = tmp_db.query_one("SELECT value_enc FROM app_secrets WHERE name='glm_key'")
    assert row2["value_enc"] != row1["value_enc"]  # 随机 12 字节 nonce，密文不重复
    assert store.get_secret("glm_key") == plain
    assert store.configured(["glm_key"]) == {"glm_key": True}  # 只回配置状态不回明文

    hooks = HookRegistry()
    leaked = []

    def spy(payload):
        leaked.append(json.dumps(dict(payload), ensure_ascii=False, default=str))

    hooks.register("on_tool_before", spy)
    asyncio.run(hooks.emit("on_tool_before", {
        "tool_name": "t", "api_key": plain, "secret_key": plain, "nested": {"token": plain}}))
    assert plain not in leaked[0]
