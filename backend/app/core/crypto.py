"""Symmetric encryption helper for storing client API tokens at rest."""
from __future__ import annotations

from cryptography.fernet import Fernet, InvalidToken

from backend.app.core.config import settings

_PREFIX = "enc:"


def _fernet() -> Fernet | None:
    key = (settings.TOKEN_ENCRYPTION_KEY or "").strip()
    if not key:
        return None
    return Fernet(key.encode())


def encrypt_token(plain: str) -> str:
    raw = (plain or "").strip()
    if not raw:
        return ""
    f = _fernet()
    if f is None:
        return raw
    return _PREFIX + f.encrypt(raw.encode()).decode()


def decrypt_token(stored: str) -> str:
    val = (stored or "").strip()
    if not val:
        return ""
    if not val.startswith(_PREFIX):
        return val
    f = _fernet()
    if f is None:
        return ""
    try:
        return f.decrypt(val[len(_PREFIX):].encode()).decode()
    except InvalidToken:
        return ""
