"""Whitelisted Desk/API endpoints."""

from __future__ import annotations

import frappe

from tremol_fiscalization.config import fields, settings as settings_module
from tremol_fiscalization.services import (
	device_manager,
	fiscalization,
	reconciliation,
	retry,
	transaction as transaction_service,
)
from tremol_fiscalization.services.tremol_client import DeviceConfig, TremolClient
from tremol_fiscalization.utils.constants import FISCAL_STATUSES
from tremol_fiscalization.utils.exceptions import TremolValidationError
from tremol_fiscalization.utils.security import (
	ADMIN_ROLES,
	FISCALIZE_ROLES,
	RECONCILE_ROLES,
	ensure_invoice_permission,
	ensure_invoice_submit_permission,
	require_roles,
)


def _coerce_force(value) -> bool:
	if value in (True, 1, "1", "true", "True"):
		return True
	if value in (False, 0, "0", "false", "False", None, ""):
		return False
	raise TremolValidationError("Invalid value for 'force'.")


def _coerce_limit(value, *, lo: int = 1, hi: int = 500, default: int = 50) -> int:
	if value in (None, ""):
		return default
	try:
		n = int(value)
	except (TypeError, ValueError) as exc:
		raise TremolValidationError("Invalid limit value.") from exc
	if not lo <= n <= hi:
		raise TremolValidationError(f"Limit must be between {lo} and {hi}.")
	return n


@frappe.whitelist()
def status() -> dict:
	require_roles(FISCALIZE_ROLES, "view fiscalization status")
	ctx = settings_module.get_settings()
	missing = fields.validate_required_fields()
	return {
		"enabled": ctx.enabled,
		"automatic_fiscalization": ctx.automatic_fiscalization,
		"default_device": ctx.default_device,
		"devices": frappe.db.count("Tremol TIM Device", {"enabled": 1}),
		"missing_fields": missing,
		"field_registry_ok": not missing,
	}


@frappe.whitelist()
def preview(invoice: str) -> dict:
	require_roles(FISCALIZE_ROLES, "preview fiscalization")
	doc = frappe.get_doc("Sales Invoice", invoice)
	ensure_invoice_submit_permission(doc)
	return fiscalization.preview_invoice(invoice)


@frappe.whitelist(methods=["POST"])
def fiscalize(invoice: str, force: int = 0) -> dict:
	require_roles(FISCALIZE_ROLES, "fiscalize invoices")
	doc = frappe.get_doc("Sales Invoice", invoice)
	ensure_invoice_submit_permission(doc)
	frappe.has_permission("Sales Invoice", "submit", doc=doc, throw=True)
	return fiscalization.fiscalize_invoice(invoice, force=_coerce_force(force))


@frappe.whitelist(methods=["POST"])
def retry_transaction(transaction: str, force: int = 0) -> dict:
	require_roles(FISCALIZE_ROLES, "retry fiscalization")
	txn = transaction_service.get_transaction_by_name(transaction)
	if not txn:
		raise TremolValidationError(f"TIMS Transaction {transaction} not found.")
	ensure_invoice_submit_permission(frappe.get_doc("Sales Invoice", txn.sales_invoice))
	return retry.retry_transaction(transaction, force=_coerce_force(force))


@frappe.whitelist()
def transaction_for(invoice: str) -> dict | None:
	require_roles(FISCALIZE_ROLES, "view fiscalization status")
	invoice_doc = frappe.get_doc("Sales Invoice", invoice)
	ensure_invoice_permission(invoice_doc, "read")
	doc = transaction_service.get_transaction(invoice, "Invoice") or transaction_service.get_transaction(
		invoice, "Credit Note"
	)
	if not doc:
		return None
	return {
		"name": doc.name,
		"status": doc.status,
		"stage": doc.stage,
		"reconciliation_status": doc.reconciliation_status,
		"cu_invoice_number": doc.cu_invoice_number,
		"cu_serial_number": doc.cu_serial_number,
		"rin": doc.rin,
		"fiscal_datetime": doc.fiscal_datetime,
		"qr_code": doc.qr_code,
		"attempt_count": doc.attempt_count,
		"last_error": doc.last_error,
	}


@frappe.whitelist(methods=["POST"])
def capabilities(device: str) -> dict:
	require_roles(ADMIN_ROLES, "probe the Lab Server")
	doc = device_manager.get_device(device)
	if not doc:
		raise TremolValidationError(f"Device {device} not found.")
	config = DeviceConfig.from_device(doc.name)
	with TremolClient(config) as client:
		commands, verified = client.capabilities(refresh=True)
	return {"device": doc.name, "verified": verified, "commands": sorted(commands)}


@frappe.whitelist(methods=["POST"])
def test_device(device: str) -> dict:
	require_roles(FISCALIZE_ROLES, "test a device")
	doc = device_manager.get_device(device)
	if not doc:
		raise TremolValidationError(f"Device {device} not found.")
	frappe.has_permission("Tremol TIM Device", "read", doc=doc, throw=True)
	return doc.test_connection()


@frappe.whitelist(methods=["POST"])
def test_device_connection(
	device_ip: str,
	device_port: int | None = None,
	lab_server_url: str | None = None,
	device_password: str | None = None,
	connection_timeout: int | None = None,
	response_timeout: int | None = None,
) -> dict:
	"""Test an unsaved device's connection and return its CU serial."""
	require_roles(ADMIN_ROLES, "test a device connection")
	frappe.has_permission("Tremol TIM Device", "create", throw=True)

	device_ip = (device_ip or "").strip()
	if not device_ip:
		raise TremolValidationError("Device IP is required.")

	config = DeviceConfig.from_values(
		device_ip=device_ip,
		device_port=int(device_port) if device_port else None,
		lab_server_url=lab_server_url or None,
		device_password=device_password or None,
		connection_timeout=int(connection_timeout) if connection_timeout else None,
		response_timeout=int(response_timeout) if response_timeout else None,
	)
	with TremolClient(config) as client:
		result = client.test_connection()

	device_serial = (result.get("serial") or {}).get("SerialNumber")
	return {
		**result,
		"device_cu_serial_number": device_serial,
		"cu_serial_number": device_serial,
		"cu_serial_mismatch": False,
	}


@frappe.whitelist()
def reconciliation_report(company: str | None = None, status: str | None = None,
	from_date: str | None = None, to_date: str | None = None, limit: int = 500) -> list[dict]:
	require_roles(RECONCILE_ROLES, "view reconciliation")
	limit = _coerce_limit(limit, default=500)
	return reconciliation.reconciliation_report(company, status, from_date, to_date, limit)


@frappe.whitelist(methods=["POST"])
def resolve_uncertain(
	transaction: str,
	cu_invoice_number: str,
	cu_serial_number: str,
	fiscal_datetime: str,
	qr_code: str,
	rin: str | None = None,
	notes: str | None = None,
) -> dict:
	require_roles(RECONCILE_ROLES, "reconcile transactions")
	txn = transaction_service.get_transaction_by_name(transaction)
	if not txn:
		raise TremolValidationError(f"TIMS Transaction {transaction} not found.")
	ensure_invoice_permission(frappe.get_doc("Sales Invoice", txn.sales_invoice), "read")
	return reconciliation.resolve_uncertain(
		transaction, cu_invoice_number, cu_serial_number, fiscal_datetime, qr_code, rin, notes
	)


@frappe.whitelist(methods=["POST"])
def mark_confirmed_failure(transaction: str, notes: str | None = None) -> dict:
	require_roles(RECONCILE_ROLES, "reconcile transactions")
	txn = transaction_service.get_transaction_by_name(transaction)
	if not txn:
		raise TremolValidationError(f"TIMS Transaction {transaction} not found.")
	ensure_invoice_permission(frappe.get_doc("Sales Invoice", txn.sales_invoice), "read")
	return reconciliation.mark_confirmed_failure(transaction, notes)


@frappe.whitelist(methods=["POST"])
def retry_failed_transactions(limit: int = 50) -> dict:
	require_roles(ADMIN_ROLES, "retry failed transactions in bulk")
	return retry.retry_failed_transactions(_coerce_limit(limit, default=50))


@frappe.whitelist()
def fiscal_statuses() -> list[str]:
	require_roles(FISCALIZE_ROLES, "view fiscalization status")
	return FISCAL_STATUSES
