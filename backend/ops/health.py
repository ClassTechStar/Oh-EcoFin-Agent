"""健康度检查表（深度优化方案 §7.2）：声明式 CHECKS，设置页与 CI 冒烟共用同一张表。

每项给出确定的通过/失败与一句话「怎么修」，不靠猜：
- ``key.primary``    主模型密钥是否已配置
- ``snapshot.fresh`` 标的目录快照是否 7 天内
- ``evidence.ledger`` 治理账本哈希链是否完好
- ``cost.headroom``  今日 LLM 成本是否仍低于熔断上限
- ``mcp.available``  MCP 只读数据面是否可用（仅桌面端）
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from backend.db import Database
from backend.governance.ledger import Ledger
from backend.platform import is_android

SNAPSHOT_MAX_AGE_DAYS = 7
_CST = timezone(timedelta(hours=8))


def _now() -> datetime:
    return datetime.now(_CST)


class SecretView:
    """``s.secrets.has(name)``：只回答「有没有」，不回传明文。"""

    def __init__(self, has: Callable[[str], bool]):
        self._has = has

    def has(self, name: str) -> bool:
        return bool(self._has(name))


class CatalogView:
    """``s.catalog.latest_age_days()``：最新目录快照距今天数（无快照返回 None）。"""

    def __init__(self, db: Database):
        self.db = db

    def latest_imported_at(self) -> str:
        row = self.db.query_one(
            "SELECT imported_at FROM catalog_snapshots"
            " ORDER BY imported_at DESC, id DESC LIMIT 1")
        return str((row or {}).get("imported_at") or "")

    def latest_age_days(self) -> float | None:
        stamp = self.latest_imported_at()
        if not stamp:
            return None
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d"):
            try:
                moment = datetime.strptime(stamp[:19], fmt).replace(tzinfo=_CST)
            except ValueError:
                continue
            return max(0.0, (_now() - moment).total_seconds() / 86400)
        return None


class CostView:
    """``s.cost.today_cents()`` / ``s.cost.cap``：与 /api/cost/summary 同源。"""

    def __init__(self, db: Database, cap_cny: float):
        self.db = db
        self.cap = int(float(cap_cny) * 100)

    def today_cents(self) -> int:
        return int(self.db.cost_today_cents())


@dataclass
class HealthState:
    """检查表的输入：``s.secrets / s.catalog / s.ledger / s.cost / s.platform``。"""

    secrets: SecretView
    catalog: CatalogView
    ledger: Ledger
    cost: CostView
    platform: str

    @classmethod
    def from_context(cls, ctx: Any, key_loader: Callable[[str, Any], str] | None = None) -> HealthState:
        """从运行中的应用上下文构造（HTTP 端点用）。

        ``key_loader`` 由调用方注入（应用用 deps.load_key，测试可替换），默认走四级读取。
        """
        if key_loader is None:
            from backend.security.keyring_loader import load_key as key_loader

        store = getattr(ctx, "secret_store", None)
        return cls(
            secrets=SecretView(lambda name: bool(key_loader(name, store))),
            catalog=CatalogView(ctx.db),
            ledger=Ledger(ctx.db),
            cost=CostView(ctx.db, ctx.settings.llm.daily_cost_cap_cny),
            platform="android" if is_android() else "desktop",
        )

    @classmethod
    def from_settings(cls, settings: Any) -> HealthState:
        """从配置构造（scripts/health.py 冒烟用，不启动服务、不联网）。"""
        from pathlib import Path

        from backend.security.keyring_loader import load_key
        from backend.security.secret_store import SecretStore

        db = Database(settings.db_path)
        store = SecretStore(db, Path(settings.db_path).parent / "keys" / "master.key")
        return cls(
            secrets=SecretView(lambda name: bool(load_key(name, store))),
            catalog=CatalogView(db),
            ledger=Ledger(db),
            cost=CostView(db, settings.llm.daily_cost_cap_cny),
            platform="android" if is_android() else "desktop",
        )


def _key_primary(s: HealthState) -> bool:
    return s.secrets.has("glm_key")


def _snapshot_fresh(s: HealthState) -> bool:
    age = s.catalog.latest_age_days()
    return age is not None and age <= SNAPSHOT_MAX_AGE_DAYS


def _evidence_ledger(s: HealthState) -> bool:
    return bool(s.ledger.verify()["ok"])


def _cost_headroom(s: HealthState) -> bool:
    return s.cost.today_cents() < s.cost.cap


def _mcp_available(s: HealthState) -> bool:
    return s.platform == "desktop"


#: 声明式检查表（方案 §7.2）：(id, 探针)。
CHECKS: tuple[tuple[str, Callable[[HealthState], bool]], ...] = (
    ("key.primary", _key_primary),
    ("snapshot.fresh", _snapshot_fresh),
    ("evidence.ledger", _evidence_ledger),
    ("cost.headroom", _cost_headroom),
    ("mcp.available", _mcp_available),
)

#: id → (名称, 怎么修)。
CHECK_META: dict[str, tuple[str, str]] = {
    "key.primary": ("主模型密钥", "在设置页「API 密钥」保存 GLM（智谱）Key，或设置 FINAGENT_GLM_KEY"),
    "snapshot.fresh": ("数据快照新鲜度",
                       f"在「数据」页重新导入标的目录快照（超过 {SNAPSHOT_MAX_AGE_DAYS} 天即判过期）"),
    "evidence.ledger": ("证据账本哈希链", "运行 scripts/backup.py 备份后核对 ledger；断链需按审计页定位的 seq 排查"),
    "cost.headroom": ("今日成本余量", "等待次日自动清零，或在 config.yaml 调高 llm.daily_cost_cap_cny"),
    "mcp.available": ("MCP 只读数据面", "MCP stdio 仅 Windows 桌面版可用；Web/安卓端属预期不可用"),
}


def _detail(check_id: str, s: HealthState) -> str:
    """通过/失败都给出可读的一句话现状（不含任何密钥）。"""
    if check_id == "key.primary":
        return "已配置" if s.secrets.has("glm_key") else "未配置"
    if check_id == "snapshot.fresh":
        age = s.catalog.latest_age_days()
        return "尚无目录快照" if age is None else f"最新快照 {age:.1f} 天前"
    if check_id == "evidence.ledger":
        result = s.ledger.verify()
        if result["ok"]:
            return f"哈希链完好（{result['count']} 条）"
        return f"断链于 seq={result['broken_at']}：{result['reason']}"
    if check_id == "cost.headroom":
        spent, cap = s.cost.today_cents(), s.cost.cap
        return f"今日 ¥{spent / 100:.2f} / 上限 ¥{cap / 100:.2f}"
    if check_id == "mcp.available":
        return "桌面端可用" if s.platform == "desktop" else f"当前平台 {s.platform}（预期不可用）"
    return ""


def run_checks(state: HealthState) -> list[dict]:
    """跑完整张检查表；探针异常一律记为失败并带原因，不让单项异常拖垮整表。"""
    rows: list[dict] = []
    for check_id, probe in CHECKS:
        label, fix = CHECK_META.get(check_id, (check_id, ""))
        try:
            ok = bool(probe(state))
            detail = _detail(check_id, state)
        except Exception as e:  # noqa: BLE001 - 单项异常必须落到表里而不是抛栈
            ok, detail = False, f"检查异常：{type(e).__name__}: {e}"
        rows.append({"id": check_id, "label": label, "ok": ok,
                     "detail": detail, "fix": "" if ok else fix})
    return rows


def summarize(rows: list[dict]) -> dict:
    passed = sum(1 for row in rows if row["ok"])
    return {"checks": rows, "passed": passed, "failed": len(rows) - passed,
            "total": len(rows), "all_green": passed == len(rows)}
