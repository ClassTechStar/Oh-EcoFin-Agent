"""把 risk_bands.json 的切点与分布表同步到 README（--write 生成 / --check 对拍）。"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.quant.capacity import RISK_BANDS_FILE  # noqa: E402

README = ROOT / "README.md"
BEGIN = "<!-- round2-s1-bands:start -->"
END = "<!-- round2-s1-bands:end -->"
ANCHOR = "## 数据基座（M1–M3）"


def _pct(value: float) -> str:
    return f"{float(value) * 100:.3f}%"


def render_block(data: dict) -> str:
    cut = data["cutoffs"]
    old = data["legacy_mapping_shares"]
    new = data["achieved_shares"]
    conc = data["concentration_summary"]
    lines = [
        BEGIN,
        "### 第二轮 S1：适当性与容量护栏（意愿 ≠ 容量）",
        "",
        "- **公式**：`容量分 = min(应急月数/6, 1)×45 + min(盈余率, 0.5)/0.5×35 + min(投入比/0.25, 1)×20`；"
        "`<40 Limited` / `<70 Resilient` / `≥70 Strong`；投入比 = 计划月投入 / 月收入，盈余率 = `max(0, 收入-支出)/收入`。",
        "- **封顶规则**：容量 `Limited` 且意愿非保守 → 保守；容量 `Resilient` 且意愿激进 → 平衡；"
        "容量输入不全返回 `unknown`（标注“未评估”、不封顶）。",
        "- **意愿题口径**：应急资金移出意愿分；新链路使用 5 道纯意愿题（5–25 分），旧 `/api/advisor/assess` "
        "`answers`（q1–q5）请求保留旧 `score/level` 兼容字段，同时返回新校准意愿带与护栏结果。",
        "- **边填边算**：投顾页表单 `input` 事件防抖触发只读评估（`persist: false` 默认不落库）；"
        "只有点击「保存并采用档位」（`persist: true`）才写入 `advisor_profiles`。",
        "",
        f"**分带校准参数**（来源 `backend/quant/risk_bands.json`）：方法 `{data['methodology']}`；"
        f"`n_samples={data['n_samples']}`，`seed={data['seed']}`，`target_split={data['target_split']}`；"
        f"切点 `conservative_upper={cut['conservative_upper']}`、`balanced_upper={cut['balanced_upper']}`"
        "（`score < t1` 保守、`score < t2` 平衡、其余激进）。",
        "",
        "| 档位 / 意愿带 | 映射系列 | 参考人群占比 |",
        "|---|---|---:|",
    ]
    lines += [f"| {k} | 旧手写五档映射 | {_pct(old[k])} |" for k in ("R1", "R2", "R3", "R4", "R5")]
    lines += [f"| {k} | Beta 校准三带 | {_pct(new[k])} |" for k in ("保守", "平衡", "激进")]
    lines += [
        "",
        f"**分布对比结论**：旧映射峰值 `{conc['old_peak_band']}` 占比 {_pct(conc['old_max_share'])}，"
        f"校准后峰值 `{conc['new_peak_band']}` 占比 {_pct(conc['new_max_share'])}，"
        f"峰值集中度下降 **{conc['peak_share_drop_percentage_points']} 个百分点**。",
        "",
        f"> 校准边界：{data['distribution_notice']}",
        f"> 离散同分说明：{data['discrete_tie_note']}",
        "",
        "**RESULTS 式执行状态**（InvestRight 风格；S1 均为确定性离线计算，无 LLM 依赖指标）：",
        "",
        "| 验证项 | 执行状态 | 实测口径 / 证据位置 |",
        "|---|---|---|",
        "| 容量公式、40/70 边界、5月29天跨带、零支出/零收入与 unknown 金样 | 已实现已执行 | `tests/test_capacity.py`（离线 pytest 实测） |",
        "| Beta(2.5,2.5) n=20000 seed=42 校准与 JSON 字节级复现 | 已实现已执行 | `python scripts/calibrate_bands.py --check` |",
        "| 边填边算不落库、显式保存落库、旧 API 兼容与 NaN 422 净化 | 已实现已执行 | `tests/test_advisor_capacity_api.py`（FastAPI TestClient） |",
        f"{END}",
    ]
    return "\n".join(lines)


def write_or_check(readme_path: Path, bands_path: Path, check: bool) -> bool:
    data = json.loads(Path(bands_path).read_text(encoding="utf-8"))
    block = render_block(data)
    text = readme_path.read_text(encoding="utf-8")
    if BEGIN in text and END in text:
        head, rest = text.split(BEGIN, 1)
        new_text = head + block + rest.split(END, 1)[1]
    else:
        new_text = text.replace(ANCHOR, block + "\n\n" + ANCHOR, 1)
    if check:
        return new_text == text
    readme_path.write_text(new_text, encoding="utf-8")
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="同步 README S1 分带表")
    parser.add_argument("--readme", default=str(README))
    parser.add_argument("--bands", default=str(RISK_BANDS_FILE))
    parser.add_argument("--write", action="store_true")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    ok = write_or_check(Path(args.readme), Path(args.bands), check=not args.write)
    if args.check:
        print("[OK] README S1 分带表与 risk_bands.json 一致" if ok else "[FAIL] README 分带表已漂移，请运行 --write")
        return 0 if ok else 1
    print(f"[OK] 已写入 README S1 分带表：{args.readme}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
