"""Tremol Fiscalization settings management."""

from __future__ import annotations

from dataclasses import dataclass

import frappe

SETTINGS_DOCTYPE = "Tremol Settings"
DEFAULT_LAB_SERVER_URL = "http://127.0.0.1:4444"
DEFAULT_CONNECTION_TIMEOUT = 5
DEFAULT_RESPONSE_TIMEOUT = 30


@dataclass
class TremolSettings:
	enabled: bool = False
	automatic_fiscalization: bool = False
	default_device: str | None = None
	require_hs_code: bool = False
	device_connection_policy: str = "Exclusive Lab Server"
	fiscalization_queue: str = "default"
	max_retry_attempts: int = 3
	enable_debug_logging: bool = False
	fallback_vat_class: str | None = None

	@classmethod
	def get_settings(cls) -> "TremolSettings":
		"""Read settings from the Tremol Settings single DocType."""
		doc = _get_settings_doc()
		if doc is None:
			return cls()
		return cls(
			enabled=bool(doc.get("enabled")),
			automatic_fiscalization=bool(doc.get("automatic_fiscalization")),
			default_device=doc.get("default_device") or None,
			require_hs_code=bool(doc.get("require_hs_code")),
			device_connection_policy=doc.get("device_connection_policy") or "Exclusive Lab Server",
			fiscalization_queue=doc.get("fiscalization_queue") or "default",
			max_retry_attempts=int(doc.get("max_retry_attempts") or 3),
			enable_debug_logging=bool(doc.get("enable_debug_logging")),
			fallback_vat_class=doc.get("fallback_vat_class") or None,
		)


def get_settings() -> TremolSettings:
	return TremolSettings.get_settings()


def get_vat_mapping() -> list[dict]:
	"""Return the configured VAT class mappings as plain dictionaries."""
	doc = _get_settings_doc()
	if doc is None:
		return []
	mappings: list[dict] = []
	for row in doc.get("vat_class_mapping") or []:
		mappings.append(
			{
				"tax_rate": row.get("tax_rate"),
				"tax_account": row.get("tax_account"),
				"tax_description": row.get("tax_description"),
				"device_vat_class": row.get("device_vat_class"),
				"classification": row.get("classification"),
			}
		)
	return mappings


def get_fallback_vat_class() -> str | None:
	doc = _get_settings_doc()
	if doc is None:
		return None
	return doc.get("fallback_vat_class") or None


def _get_settings_doc():
	if not frappe.db.exists(SETTINGS_DOCTYPE, SETTINGS_DOCTYPE):
		return None
	return frappe.get_doc(SETTINGS_DOCTYPE, SETTINGS_DOCTYPE)
