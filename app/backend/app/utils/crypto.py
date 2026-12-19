"""凭据加解密（数据中心连接器用）。

- 密文由 `SECRET_KEY` 派生密钥做 Fernet 对称加密，密钥不落库；
- 只解密「使用凭据」的那一刻（发起同步前），接口层永远返回掩码；
- SECRET_KEY 轮换后旧密文解不开，解密失败一律视为「未授权」，不得当成已配置。
"""
from __future__ import annotations

import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import get_settings


def _fernet() -> Fernet:
    secret = (get_settings().SECRET_KEY or "dev-secret").encode("utf-8")
    digest = hashlib.sha256(secret + b"::datahub-credential").digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt_secret(plain: str) -> str:
    return _fernet().encrypt(plain.encode("utf-8")).decode("ascii")


def decrypt_secret(cipher: str | None) -> str | None:
    if not cipher:
        return None
    try:
        return _fernet().decrypt(cipher.encode("ascii")).decode("utf-8")
    except (InvalidToken, ValueError):
        return None


def mask_secret(plain: str | None) -> str:
    """只回显末尾 4 位，其余打码。"""
    if not plain:
        return ""
    tail = plain[-4:] if len(plain) >= 4 else plain
    return "*" * max(len(plain) - len(tail), 4) + tail
