"""Password hashing with argon2 (the library's default, memory-hard parameters).

Hashing is CPU- and memory-heavy (~90 ms, 64 MiB each), so it runs in a worker thread
(argon2-cffi releases the GIL) and at most MAX_CONCURRENT_HASHES at a time: a flood of
logins queues up instead of freezing every game on the server.
"""

import asyncio

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

MAX_CONCURRENT_HASHES = 2


class Argon2Hasher:
    def __init__(self, max_concurrent: int = MAX_CONCURRENT_HASHES) -> None:
        self._hasher = PasswordHasher()
        self._slots = asyncio.Semaphore(max_concurrent)

    async def hash(self, password: str) -> str:
        async with self._slots:
            return await asyncio.to_thread(self._hasher.hash, password)

    async def verify(self, stored: str, password: str) -> bool:
        async with self._slots:
            return await asyncio.to_thread(self._verify, stored, password)

    def _verify(self, stored: str, password: str) -> bool:
        try:
            return self._hasher.verify(stored, password)
        except (VerifyMismatchError, VerificationError, InvalidHashError):
            return False
