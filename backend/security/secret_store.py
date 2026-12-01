"""本地密钥加密存储（AES-256-GCM）。

用途：用户在设置页填入 API Key 后，以 AES-256-GCM 加密落库（app_secrets 表），
主密钥为 32 字节随机数，保存在数据目录 keys/master.key（POSIX 下 0600）。

安全边界：
- 密文与主密钥分离存储（DB vs 文件），泄漏其一无法解出明文；
- 每次加密使用独立 12 字节随机 nonce；
- API 层永不回传明文（只回传"已配置"状态）；
- 读取优先级：环境变量 → keyring → .env → 本加密存储（见 keyring_loader）。
"""

from __future__ import annotations

import base64
import os
import secrets as pysecrets
from datetime import datetime, timedelta, timezone
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from backend.db import Database

MAGIC_PREFIX = "aes256gcm:"


def _now() -> str:
    return datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M:%S")


def _load_or_create_master_key(path: Path) -> bytes:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_file():
        data = path.read_bytes()
        if len(data) == 32:
            return data
        # 主密钥损坏（不应发生）：宁可重建也不崩溃——旧密文将不可解
        path.unlink(missing_ok=True)
    key = pysecrets.token_bytes(32)
    path.write_bytes(key)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    return key


class SecretStore:
    """AES-256-GCM 本地密钥库（SQLite 表 app_secrets）。"""

    def __init__(self, db: Database, key_path: str | Path):
        self.db = db
        self._key_path = Path(key_path)
        self._master_key = _load_or_create_master_key(self._key_path)

    # ---------- 加解密 ----------

    def _encrypt(self, plaintext: str) -> str:
        aes = AESGCM(self._master_key)
        nonce = pysecrets.token_bytes(12)
        ct = aes.encrypt(nonce, plaintext.encode("utf-8"), None)
        return MAGIC_PREFIX + base64.b64encode(nonce + ct).decode("ascii")

    def _decrypt(self, blob: str) -> str:
        if not blob.startswith(MAGIC_PREFIX):
            return ""
        try:
            raw = base64.b64decode(blob[len(MAGIC_PREFIX):], validate=True)
            if len(raw) < 13:
                return ""
            nonce, ct = raw[:12], raw[12:]
            return AESGCM(self._master_key).decrypt(nonce, ct, None).decode("utf-8")
        except (InvalidTag, ValueError, UnicodeDecodeError):
            return ""

    # ---------- 存储 ----------

    def set_secret(self, name: str, plaintext: str) -> None:
        name = str(name or "").strip()
        if not name:
            raise ValueError("密钥名不能为空")
        value = str(plaintext or "").strip()
        if not value:
            raise ValueError(f"{name} 的值不能为空")
        self.db.execute(
            "INSERT OR REPLACE INTO app_secrets(name, value_enc, updated_at)"
            " VALUES(?,?,?)",
            (name, self._encrypt(value), _now()))

    def get_secret(self, name: str) -> str:
        row = self.db.query_one(
            "SELECT value_enc FROM app_secrets WHERE name=?", (str(name or "").strip(),))
        if row is None:
            return ""
        return self._decrypt(row.get("value_enc") or "")

    def delete_secret(self, name: str) -> bool:
        row = self.db.query_one("SELECT 1 AS ok FROM app_secrets WHERE name=?",
                                (str(name or "").strip(),))
        if row is None:
            return False
        self.db.execute("DELETE FROM app_secrets WHERE name=?", (str(name or "").strip(),))
        return True

    def configured(self, names: list[str]) -> dict[str, bool]:
        """返回每个密钥的"是否已在加密库中配置"（不返回明文）。"""
        return {name: bool(self.get_secret(name)) for name in names}
