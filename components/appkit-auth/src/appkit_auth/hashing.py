"""One-way hashes of passwords and tokens."""

import asyncio
import functools
import hashlib
import secrets

from appkit_commons.security import check_password_hash, generate_password_hash

__all__ = ["hash_password", "hash_token", "matches_any_password", "verify_password"]


def hash_token(token: str) -> str:
    """The SHA-256 hex digest under which a random token is stored.

    Only the digest is persisted, so a leaked database row can't be used as a
    token. Tokens are long and random, so no slow hash is needed.
    """
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


async def hash_password(password: str) -> str:
    """Hash a password on a worker thread: scrypt takes about 100 ms of CPU."""
    return await asyncio.to_thread(generate_password_hash, password)


async def verify_password(password_hash: str | None, password: str) -> bool:
    """Check a password on a worker thread.

    Without a stored hash (unknown user, or one who only uses OAuth), the same
    work is spent on a dummy hash. Otherwise the response time would tell which
    accounts exist.
    """
    return await asyncio.to_thread(_verify, password_hash, password)


async def matches_any_password(password_hashes: list[str], password: str) -> bool:
    """Whether ``password`` belongs to one of the hashes."""

    def check() -> bool:
        return any(check_password_hash(stored, password) for stored in password_hashes)

    return await asyncio.to_thread(check)


def _verify(password_hash: str | None, password: str) -> bool:
    if not password_hash:
        check_password_hash(_dummy_hash(), password)
        return False
    return check_password_hash(password_hash, password)


@functools.cache
def _dummy_hash() -> str:
    """Hash of a random password, made with the same method as stored hashes."""
    return generate_password_hash(secrets.token_urlsafe(32))
