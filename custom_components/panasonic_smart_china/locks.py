"""Per-device write serialisation for Panasonic Smart China entities.

The cloud control endpoint is a read-modify-write operation: the caller reads
the current status, changes one field and echoes every other field back. When
two entities (e.g. climate + wind-direction selects) issue commands at the
same time they can both read the *same* stale status and the later write
restores the earlier one's field to its old value (a lost update).

Every write for a given device therefore holds a shared asyncio.Lock across
read -> build -> write, and re-reads the cloud status inside the lock.
"""

from __future__ import annotations

import asyncio

_write_locks: dict[str, asyncio.Lock] = {}


def get_device_write_lock(device_id: str) -> asyncio.Lock:
    """Return the shared write lock for one device, creating it on demand."""
    lock = _write_locks.get(device_id)
    if lock is None:
        lock = asyncio.Lock()
        _write_locks[device_id] = lock
    return lock
