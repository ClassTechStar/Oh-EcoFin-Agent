"""健康度检查表（深度优化方案 §7.2）：声明式 CHECKS、边界判定、端点与冒烟脚本。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

import backend.app as app_module
from backend.app import create_app
from backend.governance.ledger import Ledger
from backend.ops.health import (
    CHECK_META,
    CHECKS,
    CatalogView,
    CostView,
    HealthState,
    SecretView,
    run_checks,
    summarize,
)
from scripts.verify_capability_matrix import hermetic_settings

CST = timezone(timedelta(hours=8))


def _stamp(days_ago: float = 0.0) -> str:
    return (datetime.now(CST) - timedelta(days=days_ago)).strftime("%Y-%m-%d %H:%M:%S")


def _state(tmp_db, *, keys=("glm_key",), snapshot_days=0.0, spent_cents=0,
           cap_cny=20.0, platform="desktop", ledger_ok=True) -> HealthState:
    for table in ("catalog_snapshots", "llm_calls", "ledger"):
        tmp_db.execute(f"DELETE FROM {table}")
    if snapshot_days is not None:
        tmp_db.execute(
            "INSERT INTO catalog_snapshots(id, source, source_version, sha256, rows,"
            " path, imported_at) VALUES(?,?,?,?,?,?,?)",
            ("snap1", "seed", "v1", "sha", 10, "p", _stamp(snapshot_days)))
    if spent_cents:
        tmp_db.execute(
            "INSERT INTO llm_calls(session_id, model, tier, role, tokens_in,"
            " tokens_out, cached_tokens, cost_cents, latency_ms, created_at)"
            " VALUES(?,?,?,?,?,?,?,?,?,?)",
            ("s", "m", "primary", "chat", 1, 1, 0, spent_cents, 1, _stamp(0)))
    if ledger_ok:
        Ledger(tmp_db).append("test", "ref", {"ok": True})
    return HealthState(
        secrets=SecretView(lambda name: name in keys),
        catalog=CatalogView(tmp_db),
        ledger=Ledger(tmp_db),
        cost=CostView(tmp_db, cap_cny),
        platform=platform,
    )


def _by_id(rows: list[dict]) -> dict[str, dict]:
    return {row["id"]: row for row in rows}


def test_check_table_matches_the_plan():
    assert [check_id for check_id, _ in CHECKS] == [
        "key.primary", "snapshot.fresh", "evidence.ledger",
        "cost.headroom", "mcp.available",
    ]
    assert set(CHECK_META) == {check_id for check_id, _ in CHECKS}
    assert all(label and fix for label, fix in CHECK_META.values())


def test_all_green_state_passes_every_check(tmp_db):
    rows = run_checks(_state(tmp_db))
    assert all(row["ok"] for row in rows), rows
    assert summarize(rows)["all_green"] is True
    assert all(row["fix"] == "" for row in rows)


def test_missing_primary_key_is_red_with_a_fix_sentence(tmp_db):
    row = _by_id(run_checks(_state(tmp_db, keys=())))["key.primary"]
    assert row["ok"] is False
    assert "未配置" in row["detail"]
    assert "GLM" in row["fix"]


def test_snapshot_freshness_boundary_is_seven_days(tmp_db):
    fresh = _by_id(run_checks(_state(tmp_db, snapshot_days=6.9)))["snapshot.fresh"]
    stale = _by_id(run_checks(_state(tmp_db, snapshot_days=7.5)))["snapshot.fresh"]
    missing = _by_id(run_checks(_state(tmp_db, snapshot_days=None)))["snapshot.fresh"]
    assert fresh["ok"] is True and "天前" in fresh["detail"]
    assert stale["ok"] is False and stale["fix"]
    assert missing["ok"] is False and "尚无目录快照" in missing["detail"]


def test_cost_headroom_compares_today_spend_with_cap(tmp_db):
    under = _by_id(run_checks(_state(tmp_db, spent_cents=1999)))["cost.headroom"]
    over = _by_id(run_checks(_state(tmp_db, spent_cents=2000)))["cost.headroom"]
    assert under["ok"] is True and "¥19.99" in under["detail"]
    assert over["ok"] is False and "¥20.00" in over["detail"]


def test_broken_ledger_is_reported_with_the_break_point(tmp_db):
    state = _state(tmp_db)
    tmp_db.execute("UPDATE ledger SET payload_hash='tampered' WHERE seq=1")
    row = _by_id(run_checks(state))["evidence.ledger"]
    assert row["ok"] is False
    assert "seq=1" in row["detail"]


def test_mcp_check_is_platform_aware(tmp_db):
    desktop = _by_id(run_checks(_state(tmp_db)))["mcp.available"]
    android = _by_id(run_checks(_state(tmp_db, platform="android")))["mcp.available"]
    assert desktop["ok"] is True
    assert android["ok"] is False and "android" in android["detail"]


def test_a_probe_that_raises_is_recorded_as_red_not_raised(tmp_db):
    state = _state(tmp_db)

    def boom(_state):
        raise RuntimeError("探针炸了")

    import backend.ops.health as health_module

    original = health_module.CHECKS
    health_module.CHECKS = (("key.primary", boom),)
    try:
        rows = run_checks(state)
    finally:
        health_module.CHECKS = original
    assert rows[0]["ok"] is False and "探针炸了" in rows[0]["detail"]


def test_health_checks_endpoint_returns_rows_and_no_secrets(tmp_path, monkeypatch):
    monkeypatch.setattr(app_module, "load_key",
                        lambda name, store=None: "sk-secret" if name == "glm_key" else "")
    with TestClient(create_app(hermetic_settings(str(tmp_path)))) as client:
        body = client.get("/api/health/checks").json()
    ids = [row["id"] for row in body["checks"]]
    assert ids == ["key.primary", "snapshot.fresh", "evidence.ledger",
                   "cost.headroom", "mcp.available"]
    assert body["total"] == 5 and body["passed"] + body["failed"] == 5
    assert "sk-secret" not in str(body)
    assert body["disclaimer"]


def test_smoke_script_is_green_when_only_the_keyless_check_is_expected(tmp_path, capsys):
    from scripts import health as health_script

    code = health_script.main(["--hermetic", "--expect-red", "key.primary"])
    out = capsys.readouterr().out
    assert code == 0, out
    assert "key.primary" in out and "结论: 通过" in out


def test_smoke_script_fails_on_unexpected_red(tmp_path, capsys):
    from scripts import health as health_script

    code = health_script.main(["--hermetic"])
    out = capsys.readouterr().out
    assert code == 1, out
    assert "存在非预期失败" in out
