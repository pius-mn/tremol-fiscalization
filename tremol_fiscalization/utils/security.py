"""Permission and secret-handling helpers."""

from __future__ import annotations

import ipaddress
import re
from urllib.parse import urlparse

import frappe

from tremol_fiscalization.utils.exceptions import TremolValidationError

SENSITIVE_KEYS = {"password", "device_password", "pass", "secret", "token"}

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


def _is_sensitive_key(key) -> bool:
	k = str(key).lower()
	return any(s in k for s in SENSITIVE_KEYS) or k in ("passwd", "pwd")


def sanitize_payload(payload: dict) -> dict:
	"""Recursively remove credential-like keys before logging."""
	if not isinstance(payload, dict):
		return payload
	clean: dict = {}
	for key, value in payload.items():
		if _is_sensitive_key(key):
			clean[key] = "***"
		elif isinstance(value, dict):
			clean[key] = sanitize_payload(value)
		elif isinstance(value, list):
			clean[key] = [sanitize_payload(v) if isinstance(v, dict) else v for v in value]
		else:
			clean[key] = value
	return clean


def _host_allowed(host: str) -> bool:
	"""Lab Server is a local/LAN service. Block cloud-metadata and public-routable hosts.

	Allowed: loopback, private RFC1918, link-local (except metadata 169.254.169.254),
	``localhost``/``*.local``/single-label hostnames, and explicit hostnames that
	resolve check is intentionally NOT done (no DNS at validation time to avoid
	rebinding TOCTOU); admins configure trusted hosts in Tremol Settings.
	Public-routable IP literals are rejected to prevent SSRF to the internet.
	"""
	if not host:
		return False
	h = host.strip().lower()
	if h in ("localhost",) or h.endswith(".local") or h.endswith(".localhost"):
		return True
	if "." not in h:
		return True
	try:
		ip = ipaddress.ip_address(h)
	except ValueError:
		# Hostname literal: allow only plausible DNS names.
		return bool(re.fullmatch(r"[a-z0-9\-\.]+", h))
	if str(ip) == "169.254.169.254":
		return False
	return ip.is_loopback or ip.is_private or ip.is_link_local


def validate_safe_url(url: str) -> str:
	"""Reject unsafe Lab Server URLs (credentials embedded, non-http, SSRF hosts)."""
	url = (url or "").strip()
	if not url.startswith(("http://", "https://")):
		raise TremolValidationError("Lab Server URL must start with http:// or https://.")
	parsed = urlparse(url)
	if parsed.username or parsed.password:
		raise TremolValidationError("Lab Server URL must not embed credentials.")
	host = parsed.hostname or ""
	if not _host_allowed(host):
		raise TremolValidationError(
			"Lab Server URL host is not allowed. Use a loopback, private-network, "
			"or trusted local hostname instead of a public IP."
		)
	return url
