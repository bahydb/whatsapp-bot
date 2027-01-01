"""Passwords are saved as a fingerprint ("hash"): nobody can read them back from the database."""

import hashlib
import hmac
import os
from typing import Optional, Tuple

ROUNDS = 100_000


def hash_password(password: str, salt: Optional[str] = None) -> Tuple[str, str]:
    """Returns ("salt:fingerprint", salt)."""
    salt = salt or os.urandom(16).hex()
    fingerprint = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), ROUNDS).hex()
    return f"{salt}:{fingerprint}", salt


def verify_password(password: str, stored_hash: Optional[str]) -> bool:
    salt, separator, _ = (stored_hash or "").partition(":")
    return bool(separator) and hmac.compare_digest(hash_password(password, salt)[0], str(stored_hash))
