"""API key generation and hashing.

Only a SHA-256 hash and a short prefix are stored. The full key is returned once,
at creation, and cannot be recovered afterwards.
"""

from __future__ import annotations

import hashlib
import secrets

KEY_PREFIX = "af_"


def hash_key(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def generate_key() -> tuple[str, str, str]:
    key = f"{KEY_PREFIX}{secrets.token_urlsafe(32)}"
    return key, key[:10], hash_key(key)
