"""代码结构度量（深度优化 §10.2，方案 §1-P8）：复杂度 / 嵌套深度 / 跨度，纯标准库 ast 实现。

用法（仓库根目录）：
    python scripts/code_metrics.py                       # 度量默认范围并输出文本排行
    python scripts/code_metrics.py backend scripts       # 指定范围
    python scripts/code_metrics.py --json out.json       # 输出 JSON
    python scripts/code_metrics.py --min-complexity 15 --top 20
    python scripts/code_metrics.py --compare main..HEAD  # 对比两个引用之间每个函数的度量变化

口径：
- 复杂度 = 1 + 决策节点数（If / For / AsyncFor / While / ExceptHandler / IfExp / Assert / Match）；
- 嵌套深度 = 函数体内控制流语句（If / For / While / Try / With / Match）的最大嵌套层数；
- 跨度 = end_lineno - lineno + 1（函数定义首行到末行）。
"""

from __future__ import annotations

import argparse
import ast
import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PATHS = ("backend", "desktop", "eval", "scripts")

DECISION_TYPES: tuple[type[ast.AST], ...] = (
    ast.If, ast.For, ast.AsyncFor, ast.While, ast.ExceptHandler, ast.IfExp, ast.Assert,
)
_BLOCK_TYPES: tuple[type[ast.AST], ...] = (
    ast.If, ast.For, ast.AsyncFor, ast.While, ast.Try, ast.With, ast.AsyncWith,
)
if hasattr(ast, "Match"):  # Python 3.10+
    DECISION_TYPES += (ast.Match,)
    _BLOCK_TYPES += (ast.Match,)
if hasattr(ast, "TryStar"):
    _BLOCK_TYPES += (ast.TryStar,)


def _decision_count(node: ast.AST) -> int:
    return sum(1 for child in ast.walk(node) if isinstance(child, DECISION_TYPES))


def _max_nesting(node: ast.AST, depth: int = 0) -> int:
    """函数体内控制流的最大嵌套层数（进入一个控制流块 +1）。"""
    best = depth
    for child in ast.iter_child_nodes(node):
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)) and child is not node:
            continue  # 嵌套函数单独计量
        if isinstance(child, _BLOCK_TYPES):
            best = max(best, _max_nesting(child, depth + 1))
        else:
            best = max(best, _max_nesting(child, depth))
    return best


def _iter_functions(tree: ast.AST):
    """按源码顺序产出 (FunctionDef, qualname)。嵌套函数/方法也计入，qualname 用点连接。"""
    out: list[tuple[ast.FunctionDef | ast.AsyncFunctionDef, str]] = []

    def visit(node: ast.AST, prefix: str) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                qualname = f"{prefix}{child.name}" if prefix else child.name
                out.append((child, qualname))
                visit(child, qualname + ".")
            elif isinstance(child, ast.ClassDef):
                qualname = f"{prefix}{child.name}" if prefix else child.name
                visit(child, qualname + ".")
            else:
                visit(child, prefix)

    visit(tree, "")
    out.sort(key=lambda item: (item[0].lineno, item[1]))
    return out


def function_metrics(node: ast.FunctionDef | ast.AsyncFunctionDef, qualname: str,
                     filename: str) -> dict:
    return {
        "file": filename,
        "qualname": qualname,
        "line": node.lineno,
        "end_line": getattr(node, "end_lineno", node.lineno) or node.lineno,
        "span": (getattr(node, "end_lineno", node.lineno) or node.lineno) - node.lineno + 1,
        "complexity": 1 + _decision_count(node),
        "nesting": _max_nesting(node),
    }


def measure_source(source: str, filename: str) -> list[dict]:
    """度量一份源码里的全部函数；语法错误抛 SyntaxError（由调用方决定如何报告）。"""
    tree = ast.parse(source, filename=filename)
    return [function_metrics(node, qualname, filename) for node, qualname in _iter_functions(tree)]


def _iter_py_files(paths: list[str] | tuple[str, ...]) -> list[Path]:
    files: list[Path] = []
    for raw in paths:
        p = Path(raw)
        if not p.is_absolute():
            p = ROOT / p
        if p.is_file() and p.suffix == ".py":
            files.append(p)
        elif p.is_dir():
            for child in sorted(p.rglob("*.py")):
                if "__pycache__" in child.parts or ".venv" in child.parts:
                    continue
                files.append(child)
    return files


def _rel(path: Path) -> str:
    try:
        return path.resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return path.as_posix()


def measure_paths(paths: list[str] | tuple[str, ...] = DEFAULT_PATHS) -> list[dict]:
    """度量工作区里的全部 Python 文件。"""
    results: list[dict] = []
    for path in _iter_py_files(paths):
        try:
            results.extend(measure_source(path.read_text(encoding="utf-8"), _rel(path)))
        except (SyntaxError, UnicodeDecodeError, OSError):
            continue
    results.sort(key=lambda m: (-m["complexity"], -m["span"], m["file"], m["line"]))
    return results


def _git(*args: str) -> str:
    proc = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True,
                          encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip() or f"git {' '.join(args)} 失败")
    return proc.stdout


def measure_ref(ref: str, paths: list[str] | tuple[str, ...] = DEFAULT_PATHS) -> list[dict]:
    """度量某个 git 引用下的函数（不改工作区）。"""
    results: list[dict] = []
    for raw in paths:
        prefix = Path(raw).as_posix().rstrip("/")
        listing = _git("ls-tree", "-r", "--name-only", ref, "--", prefix)
        for name in listing.splitlines():
            name = name.strip()
            if not name.endswith(".py") or "__pycache__" in name:
                continue
            try:
                source = _git("show", f"{ref}:{name}")
                results.extend(measure_source(source, name))
            except (RuntimeError, SyntaxError):
                continue
    results.sort(key=lambda m: (-m["complexity"], -m["span"], m["file"], m["line"]))
    return results


def key_of(metric: dict) -> str:
    return f"{metric['file']}::{metric['qualname']}"


def diff_metrics(old: list[dict], new: list[dict]) -> dict:
    """对比两份度量：added / removed / worsened / improved / unchanged。"""
    old_map = {key_of(m): m for m in old}
    new_map = {key_of(m): m for m in new}
    added = [new_map[k] for k in sorted(new_map.keys() - old_map.keys())]
    removed = [old_map[k] for k in sorted(old_map.keys() - new_map.keys())]
    worsened, improved, unchanged = [], [], []
    for key in sorted(new_map.keys() & old_map.keys()):
        before, after = old_map[key], new_map[key]
        delta = {field: after[field] - before[field]
                 for field in ("complexity", "nesting", "span")}
        if any(v > 0 for v in delta.values()):
            worsened.append({"key": key, "before": before, "after": after, "delta": delta})
        elif any(v < 0 for v in delta.values()):
            improved.append({"key": key, "before": before, "after": after, "delta": delta})
        else:
            unchanged.append(key)
    return {"added": added, "removed": removed, "worsened": worsened,
            "improved": improved, "unchanged": unchanged}


def resolve_range(spec: str) -> tuple[str, str]:
    if ".." in spec:
        left, right = spec.split("..", 1)
        return left or "HEAD", right or "HEAD"
    return "HEAD~1", spec


def format_table(metrics: list[dict], top: int = 20) -> str:
    lines = [f"{'复杂度':>6} {'嵌套':>4} {'跨度':>5}  文件::函数"]
    for m in metrics[:top]:
        lines.append(f"{m['complexity']:>6} {m['nesting']:>4} {m['span']:>5}  {key_of(m)}:{m['line']}")
    return "\n".join(lines)


def format_diff(diff: dict, top: int = 20) -> str:
    lines = [f"新增 {len(diff['added'])} / 删除 {len(diff['removed'])} / "
             f"恶化 {len(diff['worsened'])} / 改善 {len(diff['improved'])} / 不变 {len(diff['unchanged'])}"]
    for item in diff["worsened"][:top]:
        d = item["delta"]
        lines.append(f"  恶化 {item['key']}: 复杂度{d['complexity']:+d} 嵌套{d['nesting']:+d} 跨度{d['span']:+d}")
    for item in diff["improved"][:top]:
        d = item["delta"]
        lines.append(f"  改善 {item['key']}: 复杂度{d['complexity']:+d} 嵌套{d['nesting']:+d} 跨度{d['span']:+d}")
    for item in diff["added"][:top]:
        lines.append(f"  新增 {key_of(item)}: 复杂度{item['complexity']} 跨度{item['span']}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="代码结构度量（复杂度 / 嵌套 / 跨度）")
    parser.add_argument("paths", nargs="*", default=list(DEFAULT_PATHS))
    parser.add_argument("--json", dest="json_out", default="", help="把结果写入 JSON 文件")
    parser.add_argument("--compare", default="", help="对比两个提交，如 main..HEAD")
    parser.add_argument("--min-complexity", type=int, default=0)
    parser.add_argument("--top", type=int, default=20)
    args = parser.parse_args(argv)

    if args.compare:
        old_ref, new_ref = resolve_range(args.compare)
        paths = args.paths or list(DEFAULT_PATHS)
        diff = diff_metrics(measure_ref(old_ref, paths), measure_ref(new_ref, paths))
        if args.json_out:
            Path(args.json_out).write_text(json.dumps(diff, ensure_ascii=False, indent=2),
                                           encoding="utf-8")
        print(format_diff(diff, args.top))
        return 0

    metrics = [m for m in measure_paths(args.paths) if m["complexity"] >= args.min_complexity]
    if args.json_out:
        Path(args.json_out).write_text(json.dumps(metrics, ensure_ascii=False, indent=2),
                                       encoding="utf-8")
    print(format_table(metrics, args.top))
    print(f"共 {len(metrics)} 个函数（复杂度 >= {args.min_complexity}）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
