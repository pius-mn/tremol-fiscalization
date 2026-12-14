"""Tremol Fiscalization settings management."""

from __future__ import annotations

from dataclasses import dataclass

import frappe


@dataclass
class TremolSettings:
	enabled: bool = False
	automatic_fiscalization: bool = False
	default_device: str | None = None
	default_lab_server_url: str = "http://127.0.0.1:4444"
	device_password: str | None = None
	operator_number: str | None = None
	operator_password: str | None = None
	require_hs_code: bool = False
	device_connection_policy: str = "exclusive"
	fiscalization_queue: str = "default"
	max_retry_attempts: int = 3
	enable_debug_logging: bool = False

	@classmethod
	def get_settings(cls) -> "TremolSettings":
		"""Read settings from the Tremol Settings single DocType."""
		if not frappe.db.exists("Tremol Settings", "Tremol Settings"):
			return cls()
		doc = frappe.get_doc("Tremol Settings", "Tremol Settings")
		try:
			device_password = doc.get_password("device_password") or None
		except Exception:
			device_password = None
		try:
			operator_password = doc.get_password("operator_password") or None
		except Exception:
			operator_password = None
		return cls(
			enabled=bool(doc.enabled),
			automatic_fiscalization=bool(doc.automatic_fiscalization),
			default_device=doc.default_device or None,
			default_lab_server_url=doc.default_lab_server_url or "http://127.0.0.1:4444",
			device_password=device_password,
			operator_number=doc.operator_number or None,
			operator_password=operator_password,
			require_hs_code=bool(doc.require_hs_code),
			device_connection_policy=doc.device_connection_policy or "exclusive",
			fiscalization_queue=doc.fiscalization_queue or "default",
			max_retry_attempts=int(doc.max_retry_attempts or 3),
			enable_debug_logging=bool(doc.enable_debug_logging),
		)


def get_settings() -> TremolSettings:
	return TremolSettings.get_settings()
