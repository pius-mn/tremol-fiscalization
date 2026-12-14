"""Canonical TIMS Transaction lifecycle (one row per invoice + transaction type)."""

from __future__ import annotations

import frappe
from frappe.utils import now_datetime

from tremol_fiscalization.services.invoice_mapper import build_trader_reference
from tremol_fiscalization.utils.constants import (
	RECON_NOT_REQUIRED,
	STATUS_PENDING,
	STAGE_PENDING,
)


def unique_key(invoice_name: str, transaction_type: str) -> str:
	return f"{invoice_name}::{transaction_type}"


def get_transaction(invoice_name: str, transaction_type: str):
	key = unique_key(invoice_name, transaction_type)
	name = frappe.db.get_value("TIMS Transaction", {"unique_key": key}, "name")
	return frappe.get_doc("TIMS Transaction", name) if name else None


def get_transaction_by_name(name: str):
	if not name or not frappe.db.exists("TIMS Transaction", name):
		return None
	return frappe.get_doc("TIMS Transaction", name)


def get_or_create(invoice, transaction_type: str):
	existing = get_transaction(invoice.name, transaction_type)
	if existing:
		return existing

	doc = frappe.get_doc(
		{
			"doctype": "TIMS Transaction",
			"unique_key": unique_key(invoice.name, transaction_type),
			"transaction_type": transaction_type,
			"status": STATUS_PENDING,
			"stage": STAGE_PENDING,
			"sales_invoice": invoice.name,
			"company": invoice.company,
			"customer": invoice.customer,
			"device": invoice.get("custom_tims_device"),
			"trader_reference": getattr(invoice, "custom_tims_trader_reference", None)
			or build_trader_reference(invoice),
			"reconciliation_status": RECON_NOT_REQUIRED,
		}
	)
	doc.flags.ignore_permissions = True
	try:
		doc.insert(ignore_permissions=True)
	except frappe.DuplicateEntryError:
		return get_transaction(invoice.name, transaction_type)
	return doc


def update(name: str, **fields):
	"""Update a transaction without triggering the manual-edit guard."""
	if not fields:
		return
	frappe.db.set_value("TIMS Transaction", name, fields, update_modified=True)


def touch_attempt(name: str, *, error: str | None = None):
	current = frappe.db.get_value("TIMS Transaction", name, ["attempt_count"], as_dict=True) or {}
	update(
		name,
		attempt_count=int(current.get("attempt_count") or 0) + 1,
		last_attempt_at=now_datetime(),
		last_error=error,
	)
