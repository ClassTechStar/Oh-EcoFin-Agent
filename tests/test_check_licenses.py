"""许可证扫描范围契约：默认对齐 requirements.lock.txt，可选全环境审计。"""

from __future__ import annotations

from scripts import check_licenses as guard


class _Meta(dict):
    def get_all(self, key):
        return self.get(key, [])


class _Dist:
    def __init__(self, name: str, version: str = "1.0.0", license_text: str = "MIT",
                 classifiers: list[str] | None = None):
        self.version = version
        self.metadata = _Meta({
            "Name": name, "License": license_text,
            "Classifier": classifiers or [],
        })


def _fake_dists():
    return [
        _Dist("Demo-Core", license_text="MIT"),
        _Dist("qrcode", license_text="BSD LICENSE", classifiers=["License :: OSI Approved :: BSD License"]),
        _Dist("extra-copyleft", license_text="AGPL-3.0-only"),
    ]


def test_default_scope_follows_lock_file_not_extraneous_env(monkeypatch, tmp_path):
    lock = tmp_path / "requirements.lock.txt"
    lock.write_text("demo_core==1.0.0\n# comment\nqrcode==8.2\n", encoding="utf-8")
    # qrcode is declared in this test lock, extra-copyleft is not.
    monkeypatch.setattr(guard, "distributions", _fake_dists)
    result = guard.scan(lock_path=lock)
    names = {row["name"] for row in result["packages"]}
    assert names == {"demo-core", "qrcode"}
    assert "extra-copyleft" not in names
    assert result["counts"].get("conflict", 0) == 0


def test_extraneous_conflict_excluded_by_default_but_found_in_all_installed(monkeypatch, tmp_path):
    lock = tmp_path / "requirements.lock.txt"
    lock.write_text("demo_core==1.0.0\n", encoding="utf-8")
    monkeypatch.setattr(guard, "distributions", _fake_dists)
    monkeypatch.setattr(guard, "LOCK_FILE", lock)
    scoped = guard.scan(lock_path=lock)
    assert scoped["counts"].get("conflict", 0) == 0
    monkeypatch.setattr("sys.argv", ["check_licenses.py"])
    assert guard.main() == 0
    full = guard.scan(all_installed=True, lock_path=lock)
    assert full["counts"]["conflict"] == 1
    monkeypatch.setattr("sys.argv", ["check_licenses.py", "--all-installed"])
    assert guard.main() == 1


def test_declared_conflict_fails_and_lock_normalization(monkeypatch, tmp_path):
    lock = tmp_path / "requirements.lock.txt"
    lock.write_text(
        "Demo_Core == 1.0.0 ; python_version >= '3.12'\nextra-copyleft==1.0\n",
        encoding="utf-8")
    monkeypatch.setattr(guard, "distributions", _fake_dists)
    monkeypatch.setattr(guard, "LOCK_FILE", lock)
    assert guard.declared_names(lock) == {"demo-core", "extra-copyleft"}
    result = guard.scan(lock_path=lock)
    assert result["counts"]["conflict"] == 1
    monkeypatch.setattr("sys.argv", ["check_licenses.py"])
    assert guard.main() == 1
    monkeypatch.setattr("sys.argv", ["check_licenses.py", "--strict"])
    assert guard.main() == 1
