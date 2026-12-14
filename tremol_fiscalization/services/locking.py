"""Redis-backed distributed locks.

The ZFPLabServer device connection is server-level state, so the whole Lab Server
is locked during a fiscal operation. An additional per-transaction lock protects
against concurrent workers on the same invoice.
"""

from __future__ import annotations

from contextlib import contextmanager

import frappe

from tremol_fiscalization.services.device_manager import lock_key_for_device
from tremol_fiscalization.utils.constants import (
	DEFAULT_LOCK_TIMEOUT,
	DEFAULT_LOCK_WAIT,
	TRANSACTION_LOCK_PREFIX,
)
from tremol_fiscalization.utils.exceptions import TremolLockError


@contextmanager
def _redis_lock(key: str, timeout: int, blocking_timeout: int, description: str):
	lock = frappe.cache().lock(key, timeout=timeout, blocking_timeout=blocking_timeout)
	acquired = lock.acquire()
	if not acquired:
		raise TremolLockError(
			f"Another fiscalization is currently using this {description}. "
			"Please wait a moment and try again."
		)
	try:
		yield
	finally:
		try:
			lock.release()
		except Exception:
			# Releasing an expired/already-released lock must not mask the outcome.
			pass


def lab_server_lock(device, timeout: int = DEFAULT_LOCK_TIMEOUT, blocking_timeout: int = DEFAULT_LOCK_WAIT):
	return _redis_lock(lock_key_for_device(device), timeout, blocking_timeout, "Lab Server")


def transaction_lock(unique_key: str, timeout: int = DEFAULT_LOCK_TIMEOUT, blocking_timeout: int = DEFAULT_LOCK_WAIT):
	return _redis_lock(f"{TRANSACTION_LOCK_PREFIX}{unique_key}", timeout, blocking_timeout, "transaction")
