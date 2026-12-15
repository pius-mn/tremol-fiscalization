"""Device selection and configuration resolution."""

from __future__ import annotations

import frappe

from tremol_fiscalization.config import settings as settings_module
from tremol_fiscalization.utils.exceptions import TremolConfigurationError
from tremol_fiscalization.utils.validation import validate_device_config


def get_device(name: str | None):
	if not name:
		return None
	if not frappe.db.exists("Tremol TIM Device", name):
		return None
	return frappe.get_doc("Tremol TIM Device", name)


def select_device(invoice, ctx=None):
	"""Resolve the device for an invoice using the documented priority order."""
	ctx = ctx or settings_module.get_settings()

	candidates = []
	candidates.append(invoice.get("custom_tims_device"))
	if invoice.get("is_return") and invoice.get("return_against"):
		candidates.append(
			frappe.db.get_value("Sales Invoice", invoice.get("return_against"), "custom_tims_device")
		)
	if invoice.get("is_pos") and invoice.get("pos_profile"):
		try:
			if frappe.get_meta("POS Profile").has_field("custom_tims_device"):
				candidates.append(
					frappe.db.get_value("POS Profile", invoice.get("pos_profile"), "custom_tims_device")
				)
		except Exception:
			pass

	company_default = frappe.get_all(
		"Tremol TIM Device",
		filters={"company": invoice.get("company"), "default_device": 1, "enabled": 1},
		pluck="name",
		limit=1,
	)
	candidates.extend(company_default)
	candidates.append(ctx.default_device)

	for name in candidates:
		device = get_device(name)
		if device and device.enabled:
			validate_device_config(device)
			return device

	raise TremolConfigurationError(
		f"No active Tremol TIM device is configured for company '{invoice.get('company')}'. "
		"Please select a TIMS Device on the invoice or set a default enabled device in Tremol Settings."
	)


def lock_key_for_device(device) -> str:
	"""Lock key is per Lab Server because the device connection is server-level."""
	from tremol_fiscalization.utils.constants import LOCK_PREFIX

	url = _get(device, "lab_server_url") or settings_module.DEFAULT_LAB_SERVER_URL
	return f"{LOCK_PREFIX}{str(url).strip().rstrip('/')}"


def _get(obj, key, default=None):
	if obj is None:
		return default
	if isinstance(obj, dict):
		return obj.get(key, default)
	getter = getattr(obj, "get", None)
	if callable(getter):
		return getter(key, default)
	return getattr(obj, key, default)
