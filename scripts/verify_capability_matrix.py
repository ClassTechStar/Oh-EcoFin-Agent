"""三端能力矩阵门禁（深度优化 §9）。

用法：
    .venv/Scripts/python.exe scripts/verify_capability_matrix.py            # 校验
    .venv/Scripts/python.exe scripts/verify_capability_matrix.py --write    # 重新生成 README 能力表

校验三件事，任一不一致即失败：
1. 声明矩阵（backend/capabilities.py）与运行时解析：产品形态下三端逐格一致；
2. README「三端能力矩阵」表与声明矩阵逐格一致（表格夹在注释标记之间，`--write` 生成）；
3. 装配对拍：每项「可用」的能力在当前代码里确有实现，且所需路由已挂载到应用。
   （`create_app` 拆分出装配注册表后，这里改为读取注册表的阶段标注。）
"""

from __future__ import annotations

import argparse
import gc
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend import capabilities as caps  # noqa: E402

OK, FAIL = "PASS", "FAIL"
README = Path(__file__).resolve().parent.parent / "README.md"
BEGIN = "<!-- capability-matrix:start -->"
END = "<!-- capability-matrix:end -->"
HEADER = "| 能力 | 浏览器 | Windows 桌面 | Android |"
SEPARATOR = "|---|---|---|---|"

#: 各端「产品形态」的运行时事实（方案表描述的是对外发布形态：桌面端为安装包）
REFERENCE_RUNTIMES = {
    caps.BROWSER: caps.RuntimeFacts(platform=caps.DESKTOP, packaged=True, os_name="nt",
                                    update_supported=True),
    caps.DESKTOP: caps.RuntimeFacts(platform=caps.DESKTOP, packaged=True, os_name="nt",
                                    update_supported=True),
    caps.ANDROID: caps.RuntimeFacts(platform=caps.ANDROID, packaged=True, os_name="posix",
                                    update_supported=False),
}

#: 能力 → 实现证据：(说明, 探针)。探针只做可导入/可调用判定，不发网络请求。
IMPLEMENTATION_EVIDENCE: dict[str, tuple[str, object]] = {
    caps.DEMO_CASSETTE: ("配置含冻结卡带目录", lambda: _probe(
        "backend.config", lambda m: bool(getattr(m.Settings(), "cassette_dir", "")))),
    caps.LLM_AGENT: ("ReAct 引擎可导入", lambda: _probe(
        "backend.engine.react", lambda m: callable(getattr(m, "ReActEngine", None)))),
    caps.HITHINK_FALLBACK: ("同花顺 Provider 可导入", lambda: _probe(
        "backend.integrations.hithink", lambda m: callable(getattr(m, "HithinkProvider", None)))),
    caps.MCP_STDIO: ("只读工具白名单非空且 stdio 入口存在", lambda: _probe(
        "backend.mcp.adapter", lambda m: len(getattr(m, "READONLY_TOOLS", ())) > 0)
        and (Path(__file__).resolve().parent / "mcp_server.py").is_file()),
    caps.APP_UPDATE: ("更新服务可导入", lambda: _probe(
        "backend.ops.updater", lambda m: callable(getattr(m, "UpdateService", None)))),
    caps.WIN_CREDMAN: ("凭据管理器读取入口可导入", lambda: _probe(
        "backend.security.keyring_loader", lambda m: callable(getattr(m, "load_key", None)))),
}

#: 能力 → 必须挂载的路由 (method, path)
REQUIRED_ROUTES: dict[str, set[tuple[str, str]]] = {
    caps.APP_UPDATE: {
        ("GET", "/api/update/check"), ("POST", "/api/update/apply"),
        ("GET", "/api/update/status"), ("POST", "/api/update/open"),
    },
}


def _probe(module_name: str, predicate) -> bool:
    import importlib

    module = importlib.import_module(module_name)
    return bool(predicate(module))


# ---------- 1. 矩阵 vs 解析 ----------

def compare_resolution() -> list[str]:
    """产品形态下 `resolve` 必须与声明逐格一致；返回失败说明（空列表 = 通过）。"""
    failures = []
    for end in caps.ENDS:
        resolved = caps.resolve(end, REFERENCE_RUNTIMES[end])
        for cap in caps.CAPABILITIES:
            if resolved[cap.id] != cap.cell(end):
                failures.append(f"[{caps.END_LABELS[end]}] {cap.label}：声明 {cap.cell(end).text}，"
                                f"解析 {resolved[cap.id].text}")
    return failures


# ---------- 2. README ----------

def render_table() -> str:
    lines = [HEADER, SEPARATOR]
    lines += [f"| {cap.label} | " + " | ".join(cap.cell(end).text for end in caps.ENDS) + " |"
              for cap in caps.CAPABILITIES]
    return "\n".join(lines)


def readme_block(text: str) -> str | None:
    """取出 README 中标记之间的表格；缺标记返回 None。"""
    if BEGIN not in text or END not in text:
        return None
    return text.split(BEGIN, 1)[1].split(END, 1)[0].strip()


def compare_readme(text: str) -> list[str]:
    block = readme_block(text)
    if block is None:
        return [f"README 缺少能力表标记 {BEGIN} / {END}（先执行 --write）"]
    expected = render_table()
    if block.replace("\r\n", "\n") != expected:
        diffs = []
        for got, want in zip(block.splitlines(), expected.splitlines(), strict=False):
            if got.strip() != want.strip():
                diffs.append(f"README：{got.strip()} ≠ 代码：{want.strip()}")
        extra = len(block.splitlines()) - len(expected.splitlines())
        if extra:
            diffs.append(f"README 能力表行数与代码不一致（相差 {extra} 行）")
        return diffs or ["README 能力表与代码矩阵不一致"]
    return []


def write_readme_block(text: str) -> str:
    block = f"{BEGIN}\n{render_table()}\n{END}"
    if BEGIN in text and END in text:
        head, rest = text.split(BEGIN, 1)
        return head + block + rest.split(END, 1)[1]
    return text.rstrip("\n") + f"\n\n{block}\n"


# ---------- 3. 装配对拍 ----------

def hermetic_settings(tmp_dir: str):
    """临时 DB + 临时数据目录：门禁不读写真实数据（与桌面安装态的数据目录重定向同口径）。"""
    from backend.config import Settings

    s = Settings(db_path=str(Path(tmp_dir) / "capability-gate.db"))
    s.app.demo_mode = True
    s.catalog.dir = str(Path(tmp_dir) / "catalog")
    s.datasets.dir = str(Path(tmp_dir) / "datasets")
    s.datasets.workspace_dir = str(Path(tmp_dir) / "workspaces")
    s.reports.dir = str(Path(tmp_dir) / "reports")
    s.sandbox.dir = str(Path(tmp_dir) / "sandbox")
    s.cassette_dir = str(Path(tmp_dir) / "cassettes")
    return s


def app_routes(settings) -> set[tuple[str, str]]:
    from fastapi.routing import APIRoute

    from backend.app import create_app

    app = create_app(settings)
    return {(method, route.path) for route in app.routes if isinstance(route, APIRoute)
            for method in route.methods}


def compare_assembly(routes: set[tuple[str, str]]) -> list[str]:
    failures = []
    for label, probe in IMPLEMENTATION_EVIDENCE.values():
        try:
            ok = bool(probe())
            detail = "" if ok else "探针返回 False"
        except Exception as e:  # noqa: BLE001 - 门禁需要展示任意导入失败
            ok, detail = False, f"{type(e).__name__}: {e}"
        if not ok:
            failures.append(f"{label}：实现证据缺失（{detail}）")
    for cap_id, required in REQUIRED_ROUTES.items():
        missing = sorted(required - routes)
        if missing:
            failures.append(f"{caps.BY_ID[cap_id].label}：未挂载路由 {missing}")
    return failures


def run(*, readme_text: str | None = None, routes: set[tuple[str, str]] | None = None
        ) -> tuple[list[tuple[str, str, str]], bool]:
    """执行全部检查，返回 (结果行, 是否全部通过)。参数留空时从真实 README / 应用读取。"""
    results: list[tuple[str, str, str]] = []

    resolution_failures = compare_resolution()
    results.append(("矩阵 vs 运行时解析", OK if not resolution_failures else FAIL,
                    "三端逐格一致" if not resolution_failures else "；".join(resolution_failures)))

    readme_error = ""
    try:
        text = README.read_text(encoding="utf-8") if readme_text is None else readme_text
    except OSError as e:  # 门禁要把「读不到 README」报成失败，而不是抛栈
        text, readme_error = "", str(e)
    readme_failures = ([f"README 无法读取：{readme_error}"] if readme_error
                       else compare_readme(text))
    results.append(("README 能力表", OK if not readme_failures else FAIL,
                    "与代码矩阵逐格一致" if not readme_failures else "；".join(readme_failures)))

    if routes is None:
        tmp = tempfile.mkdtemp(prefix="finagent-capgate-")
        try:
            routes = app_routes(hermetic_settings(tmp))
            gc.collect()  # 释放应用对象持有的 SQLite 连接（Windows 下文件被占用时临时目录删不掉）
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    assembly_failures = compare_assembly(routes)
    results.append(("实现与装配", OK if not assembly_failures else FAIL,
                    f"{len(IMPLEMENTATION_EVIDENCE)} 项能力有实现证据，"
                    f"{sum(len(v) for v in REQUIRED_ROUTES.values())} 条路由已挂载"
                    if not assembly_failures else "；".join(assembly_failures)))
    return results, all(status == OK for _, status, _ in results)


def main() -> int:
    parser = argparse.ArgumentParser(description="三端能力矩阵门禁")
    parser.add_argument("--write", action="store_true", help="重新生成 README 能力表")
    args = parser.parse_args()
    if args.write:
        # 保留 README 原有换行风格（Windows 工作区为 CRLF）
        raw = README.read_bytes()
        text = write_readme_block(raw.decode("utf-8").replace("\r\n", "\n"))
        README.write_bytes(text.replace("\n", "\r\n").encode("utf-8") if b"\r\n" in raw
                           else text.encode("utf-8"))
        print("README 能力表已重新生成")
    results, passed = run()
    for name, status, detail in results:
        print(f"[{status}] {name}: {detail}")
    print("结论: " + ("通过" if passed else "存在未通过项"))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
