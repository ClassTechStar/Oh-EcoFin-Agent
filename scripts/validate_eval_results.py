"""消融结果防混淆校验（缺口4）。

规则：
- meta.json 必须声明 mode=mock|real，且与 JSONL 每行一致；
- mock 的 Markdown 文件名必须含 ``_mock``，标题/表头必须有 mock 警示；
- 任意一行 mock 出现在 mode=real 的结果集中即失败；
- real 结果不得带 mock 警示/模型名（mock-*）；
- ``--require-real`` 可用于论文产物门禁：mock 直接失败。

历史目录兼容：无 meta.json 的旧产物必须显式 ``--legacy-mode`` 才校验，
默认按缺失 mode 失败，避免把来源不明的数据当真实结论。

退出码：0 通过；1 校验失败；2 输入/IO 错误。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

MOCK_WARNING = "mock"
RESULTS_NAME = "ablation_results.jsonl"


class ValidationError(ValueError):
    """可定位到文件/行的校验失败。"""


def _is_int_not_bool(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _validate_execution_fields(meta: dict) -> None:
    """§7 执行标签字段存在时的严格校验（旧 fixture 未声明时不强制，防误伤历史目录）。"""
    if "executed" in meta:
        if not isinstance(meta["executed"], bool):
            raise ValidationError("meta.json.executed 必须为 bool")
        if not str(meta.get("reason") or "").strip():
            raise ValidationError("meta.json.executed 存在时 reason 不能为空")
        if not _is_int_not_bool(meta.get("n_trials")) or int(meta["n_trials"]) < 1:
            raise ValidationError("meta.json.n_trials 必须为 ≥1 的整数（真实试验次数）")
        if not _is_int_not_bool(meta.get("embargo_bars")) or int(meta["embargo_bars"]) < 0:
            raise ValidationError("meta.json.embargo_bars 必须为 ≥0 的整数")
    items = meta.get("items")
    if items is not None:
        if not isinstance(items, list) or not items:
            raise ValidationError("meta.json.items 必须是非空数组")
        for index, item in enumerate(items):
            if not isinstance(item, dict) or item.get("executed") is not True \
                    or not str(item.get("reason") or "").strip():
                raise ValidationError(f"meta.json.items[{index}] 必须 executed=true 且带 reason")
    not_exec = meta.get("not_executed_items")
    if not_exec is not None:
        if not isinstance(not_exec, list):
            raise ValidationError("meta.json.not_executed_items 必须是数组")
        for index, item in enumerate(not_exec):
            if not isinstance(item, dict) or item.get("executed") is not False \
                    or not str(item.get("reason") or "").strip():
                raise ValidationError(f"meta.json.not_executed_items[{index}] 必须 executed=false 且带原因")


def _validate_meta(meta: dict) -> str:
    """校验 meta.json：mode 必填合法，protocol_version 必填（版本化门禁）。"""
    mode = str(meta.get("mode") or "").strip().lower()
    if mode not in ("mock", "real"):
        raise ValidationError("meta.json.mode 必须为 mock 或 real")
    if not str(meta.get("protocol_version") or "").strip():
        raise ValidationError("meta.json 缺少 protocol_version（评测协议版本化门禁）")
    _validate_execution_fields(meta)
    return mode


def _read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ValidationError(f"缺少 {path.name}") from exc
    except json.JSONDecodeError as exc:
        raise ValidationError(f"{path.name} JSON 损坏: {exc}") from exc
    if not isinstance(data, dict):
        raise ValidationError(f"{path.name} 必须是 JSON 对象")
    return data


def _markdown_files(results_dir: Path) -> list[Path]:
    return sorted(results_dir.glob("ablation_*.md"))


def validate_results_dir(results_dir: Path, *, require_real: bool = False,
                         legacy_mode: str = "", require_markdown: bool = True) -> dict:
    """校验结果目录，返回摘要；失败抛 ValidationError。

    ``require_markdown=False`` 用于"报告生成前"的校验：此时目录里可能还没有
    ablation_*.md（它正是待生成/待归档的产物），只校验 meta 与 JSONL。
    产物门禁（CI / 论文引用）必须保持默认 True。
    """
    if not results_dir.is_dir():
        raise ValidationError(f"结果目录不存在: {results_dir}")

    meta_path = results_dir / "meta.json"
    if meta_path.exists():
        mode = _validate_meta(_read_json(meta_path))
    elif legacy_mode in ("mock", "real"):
        mode = legacy_mode
    else:
        raise ValidationError(
            "缺少 meta.json.mode；如确需校验历史目录，请显式传 --legacy-mode mock|real")

    if require_real and mode != "real":
        raise ValidationError("论文/正式结论要求 mode=real，当前为 mock")

    jsonl_path = results_dir / RESULTS_NAME
    if not jsonl_path.exists():
        raise ValidationError(f"缺少 {RESULTS_NAME}")

    total = 0
    configs: set[str] = set()
    with jsonl_path.open(encoding="utf-8") as handle:
        for lineno, line in enumerate(handle, 1):
            line = line.strip()
            if not line:
                continue
            total += 1
            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValidationError(f"{RESULTS_NAME}:{lineno} JSON 损坏") from exc
            row_mode = str(row.get("mode") or "").strip().lower()
            if row_mode != mode:
                raise ValidationError(
                    f"{RESULTS_NAME}:{lineno} mode={row_mode!r} 与 meta={mode!r} 不一致；"
                    "禁止 mock/real 混表")
            model = str(row.get("model") or row.get("api_model") or "")
            if mode == "real" and model.startswith("mock-"):
                raise ValidationError(f"{RESULTS_NAME}:{lineno} real 行含 mock 模型标识")
            if row.get("config"):
                configs.add(str(row["config"]))

    if total == 0:
        raise ValidationError(f"{RESULTS_NAME} 没有任何结果行")

    markdowns = _markdown_files(results_dir)
    if not markdowns:
        if require_markdown:
            raise ValidationError("缺少 ablation_*.md 结果表")
    for md in markdowns:
        text = md.read_text(encoding="utf-8")
        lowered = text.lower()
        if mode == "mock":
            if "_mock" not in md.name:
                raise ValidationError(f"mock 报告文件名必须含 _mock: {md.name}")
            if MOCK_WARNING not in lowered or "不代表" not in text:
                raise ValidationError(f"{md.name} 缺少 mock 警示或“不代表真实表现”说明")
        elif "mock 模式输出" in text or "确定性模拟网关生成" in text:
            raise ValidationError(f"real 报告 {md.name} 含 mock 警示，疑似混入 mock 结果")

    return {"ok": True, "mode": mode, "rows": total,
            "configs": sorted(configs), "markdown": [p.name for p in markdowns]}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="消融结果 mock/real 防混淆校验")
    parser.add_argument("dir", nargs="?", default="eval/results", help="结果目录")
    parser.add_argument("--require-real", action="store_true",
                        help="要求必须为 real（论文/正式结论门禁）")
    parser.add_argument("--legacy-mode", default="", choices=["", "mock", "real"],
                        help="无 meta.json 的历史目录显式模式（不用于新产物）")
    args = parser.parse_args(argv)
    try:
        summary = validate_results_dir(Path(args.dir), require_real=args.require_real,
                                       legacy_mode=args.legacy_mode)
    except ValidationError as exc:
        print(f"❌ 防混淆校验失败: {exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"❌ 读取失败: {exc}", file=sys.stderr)
        return 2
    print(f"✅ 校验通过: mode={summary['mode']}, rows={summary['rows']}, "
          f"configs={','.join(summary['configs'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
