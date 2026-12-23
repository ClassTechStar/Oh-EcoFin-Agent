"""R2-S14-T03 公开 API 三方钉子：routes.json ↔ docs/api.md ↔ README 摘要表逐格一致。"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from backend.api.routing import inventory_diff, route_inventory
from backend.app import create_app
from scripts.sync_api_docs import START, parse_api_table
from scripts.verify_capability_matrix import hermetic_settings

ROOT = Path(__file__).resolve().parent.parent
GOLDEN = json.loads((ROOT / "tests/golden/routes.json").read_text(encoding="utf-8"))


def test_public_api_table_pinned_cell_by_cell_across_three_sources(tmp_path):
    app = create_app(hermetic_settings(str(tmp_path)))
    live = route_inventory(app)
    assert live == GOLDEN["routes"]
    assert len(live) == GOLDEN["count"] == 106

    api_doc = (ROOT / "docs/api.md").read_text(encoding="utf-8")
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert START in readme
    doc_rows = parse_api_table(api_doc)
    readme_rows = parse_api_table(readme)
    expected = [("/".join(sorted(r["methods"])), r["path"], r["name"], "") for r in live]
    normalized_doc = [(m, p, h) for m, p, h, _ in doc_rows]
    normalized_readme = [(m, p, h) for m, p, h, _ in readme_rows]
    assert normalized_doc == normalized_readme == [(m, p, h) for m, p, h, _ in expected]
    assert len(doc_rows) == len(readme_rows) == len(live)


def test_temporary_added_route_is_detected_by_nail(tmp_path):
    """钉子自检：给临时应用新增一条未登记路由，diff 必须检出，且不触碰仓库文件。"""
    app = create_app(hermetic_settings(str(tmp_path / "base")))

    def undocumented_probe():
        return {"ok": True}

    temp = create_app(hermetic_settings(str(tmp_path / "temp")))
    temp.get("/api/zz_undocumented_probe", name="undocumented_probe")(undocumented_probe)
    added, removed = inventory_diff(route_inventory(temp), GOLDEN["routes"])
    assert {"path": "/api/zz_undocumented_probe", "methods": ["GET"], "name": "undocumented_probe"} in added
    assert removed == []
    assert inventory_diff(route_inventory(app), GOLDEN["routes"]) == ([], [])


def test_sync_api_docs_check_and_no_secret_leak():
    p = subprocess.run([sys.executable, "scripts/sync_api_docs.py", "--check"],
                       cwd=ROOT, capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stdout + p.stderr
    text = (ROOT / "docs/api.md").read_text(encoding="utf-8")
    assert "/api/settings/keys" in text and "受回环与访问控制保护" in text
    import re

    assert not re.search(r"sk-[A-Za-z0-9]{20,}", text)
