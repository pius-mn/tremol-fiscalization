"""Permission and secret-handling helpers."""

from __future__ import annotations

import frappe

from tremol_fiscalization.utils.exceptions import TremolValidationError

SENSITIVE_KEYS = {"password", "device_password", "operator_password", "pass", "secret", "token"}

FISCALIZE_ROLES = {"Accounts Manager", "System Manager"}
RECONCILE_ROLES = {"Accounts Manager", "System Manager"}
ADMIN_ROLES = {"System Manager"}


def get_current_user() -> str:
	return frappe.session.user


def has_any_role(roles: set[str], user: str | None = None) -> bool:
	user = user or frappe.session.user
	if user == "Administrator":
		return True
	user_roles = set(frappe.get_roles(user))
	return bool(user_roles & roles)


def require_roles(roles: set[str], action: str = "perform this action") -> None:
	if not has_any_role(roles):
		raise frappe.PermissionError(f"You are not permitted to {action}.")


def ensure_invoice_submit_permission(invoice) -> None:
	"""Validate the current user may act on the invoice/company."""
	ensure_invoice_permission(invoice, "submit")


def ensure_invoice_permission(invoice, permission: str) -> None:
	if not frappe.has_permission("Sales Invoice", permission, doc=invoice):
		raise frappe.PermissionError(f"You do not have {permission} permission for this Sales Invoice.")


def sanitize_payload(payload: dict) -> dict:
	"""Recursively remove credential-like keys before logging."""
	if not isinstance(payload, dict):
		return payload
	clean: dict = {}
	for key, value in payload.items():
		if str(key).lower() in SENSITIVE_KEYS:
			clean[key] = "***"
		elif isinstance(value, dict):
			clean[key] = sanitize_payload(value)
		elif isinstance(value, list):
			clean[key] = [sanitize_payload(v) if isinstance(v, dict) else v for v in value]
		else:
			clean[key] = value
	return clean


def validate_safe_url(url: str) -> str:
	"""Reject obviously unsafe Lab Server URLs (no credentials embedded)."""
	url = (url or "").strip()
	if not url.startswith(("http://", "https://")):
		raise TremolValidationError("Lab Server URL must start with http:// or https://.")
	if "@" in url.split("://", 1)[1].split("/", 1)[0]:
		raise TremolValidationError("Lab Server URL must not embed credentials.")
	return url
