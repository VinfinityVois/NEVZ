"""Password hashing helpers for NEVZ authentication.

Uses only the Python standard library so password verification does not depend
on optional application packages.
"""
from __future__ import annotations

import hashlib
import hmac
import secrets

ALGORITHM = "pbkdf2_sha256"
ITERATIONS = 600_000
SALT_BYTES = 16
MAX_PASSWORD_LENGTH = 1024
_MIN_ACCEPTED_ITERATIONS = 100_000
_MAX_ACCEPTED_ITERATIONS = 1_000_000


def is_password_hash(value: str | None) -> bool:
    return isinstance(value, str) and value.startswith(f"${ALGORITHM}$")


def hash_password(password: str) -> str:
    if not isinstance(password, str) or not password:
        raise ValueError("Пароль должен быть непустой строкой")
    if len(password) > MAX_PASSWORD_LENGTH:
        raise ValueError("Пароль слишком длинный")
    salt = secrets.token_bytes(SALT_BYTES)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, ITERATIONS
    )
    return f"${ALGORITHM}${ITERATIONS}${salt.hex()}${digest.hex()}"


def verify_password(password: str, encoded: str | None) -> bool:
    if not isinstance(password, str) or len(password) > MAX_PASSWORD_LENGTH:
        return False
    if not is_password_hash(encoded):
        return False
    try:
        algorithm, raw_iterations, salt_hex, digest_hex = encoded.split("$", 3)
        iterations = int(raw_iterations)
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(digest_hex)
    except (TypeError, ValueError):
        return False

    if (
        algorithm != ALGORITHM
        or not (_MIN_ACCEPTED_ITERATIONS <= iterations <= _MAX_ACCEPTED_ITERATIONS)
        or len(salt) != SALT_BYTES
        or len(expected) != hashlib.sha256().digest_size
    ):
        return False

    actual = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, iterations
    )
    return hmac.compare_digest(actual, expected)


def needs_rehash(encoded: str | None) -> bool:
    if not is_password_hash(encoded):
        return True
    try:
        algorithm, raw_iterations, salt_hex, digest_hex = encoded.split("$", 3)
        return (
            algorithm != ALGORITHM
            or int(raw_iterations) != ITERATIONS
            or len(bytes.fromhex(salt_hex)) != SALT_BYTES
            or len(bytes.fromhex(digest_hex)) != hashlib.sha256().digest_size
        )
    except (TypeError, ValueError):
        return True
