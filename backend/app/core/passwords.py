"""Password hashing with scrypt (memory-hard, in the standard library). Stored as
`scrypt$N$r$p$salt$hash`, so the cost parameters can be raised later without invalidating old hashes."""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets

_N, _R, _P, _KEY_LEN = 2**15, 8, 1, 32
_MAXMEM = 128 * 1024 * 1024
MIN_LENGTH = 10


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=_N, r=_R, p=_P, dklen=_KEY_LEN, maxmem=_MAXMEM)
    return f"scrypt${_N}${_R}${_P}${_b64(salt)}${_b64(digest)}"


def verify_password(password: str, stored: str | None) -> bool:
    """Constant-time check. A missing or malformed hash still costs one derivation, so response time does
    not reveal whether an account exists."""
    try:
        scheme, n, r, p, salt, expected = (stored or "").split("$")
        if scheme != "scrypt":
            raise ValueError
        params = (int(n), int(r), int(p), base64.b64decode(salt), base64.b64decode(expected))
    except (ValueError, TypeError):
        hashlib.scrypt(password.encode(), salt=b"0" * 16, n=_N, r=_R, p=_P, dklen=_KEY_LEN, maxmem=_MAXMEM)
        return False
    n_, r_, p_, salt_, expected_ = params
    digest = hashlib.scrypt(password.encode(), salt=salt_, n=n_, r=r_, p=p_, dklen=len(expected_), maxmem=_MAXMEM)
    return hmac.compare_digest(digest, expected_)
