"""Passwords, one-time codes, tokens and encryption. All from established libraries."""
import base64
import hashlib
import hmac
import os
import re
import secrets
import time

import pyotp
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .config import get_settings

USERNAME = re.compile(r"^[a-z0-9][a-z0-9._-]{2,31}$")
_hasher = PasswordHasher()
_dummy = _hasher.hash(secrets.token_hex(16))


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def check_password(stored: str | None, password: str) -> bool:
    """Takes as long for an unknown user as for a known one, so names can't be found by timing."""
    try:
        return _hasher.verify(stored or _dummy, password) and stored is not None
    except (VerificationError, InvalidHashError):
        return False


def new_token() -> str:
    return secrets.token_urlsafe(32)


def digest(value: str) -> str:
    """For random tokens only. Passwords use Argon2."""
    return hashlib.sha256(value.encode()).hexdigest()


def new_code(groups: int = 4) -> str:
    """A code people can type: 20 bits for each group, without letters that look alike."""
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    return "-".join("".join(secrets.choice(alphabet) for _ in range(4)) for _ in range(groups))


def normalize_code(code: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", code.upper())


def _aes() -> AESGCM:
    return AESGCM(base64.b64decode(get_settings().master_key, validate=True))


def encrypt(plain: str, context: str) -> bytes:
    """The context ties the result to one record, so it can't be moved to another."""
    nonce = os.urandom(12)
    return nonce + _aes().encrypt(nonce, plain.encode(), context.encode())


def decrypt(blob: bytes, context: str) -> str:
    return _aes().decrypt(blob[:12], blob[12:], context.encode()).decode()


def totp_step(secret: str, code: str, last_step: int, now: float | None = None) -> int | None:
    """The time step this code belongs to, or None. A step that was used before is refused."""
    if not re.fullmatch(r"\d{6}", code):
        return None
    totp = pyotp.TOTP(secret)
    current = int((now if now is not None else time.time()) // 30)
    for step in (current, current - 1, current + 1):
        if step > last_step and hmac.compare_digest(totp.generate_otp(step), code):
            return step
    return None
