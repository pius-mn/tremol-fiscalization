"""Central field registry.

The integration must never guess a field name from a label. Every ERPNext field
the app reads or writes is declared here and validated against DocType metadata
at runtime.
"""

from __future__ import annotations

import frappe

# Logical key -> (doctype, fieldname) ------------------------------------------------
FIELD_MAP: dict[str, tuple[str, str]] = {
	# Device selection source on the Sales Invoice
	"invoice_device": ("Sales Invoice", "custom_tims_device"),
	"pos_profile_device": ("POS Profile", "custom_tims_device"),
	# Fiscal identifiers stored on the Sales Invoice
	"cu_serial_number": ("Sales Invoice", "custom_cu_serial_number"),
	"rin": ("Sales Invoice", "custom_related_invoice_num"),
	"cu_invoice_number": ("Sales Invoice", "custom_tims_fiscal_invoice_num"),
	"fiscal_datetime": ("Sales Invoice", "custom_fiscal_datetime"),
	"qr_code": ("Sales Invoice", "custom_qr_code"),
	"fiscal_status": ("Sales Invoice", "custom_fiscal_status"),
	"trader_reference": ("Sales Invoice", "custom_tims_trader_reference"),
	"fiscal_attempts": ("Sales Invoice", "custom_fiscal_attempts"),
	"fiscal_last_attempt": ("Sales Invoice", "custom_fiscal_last_attempt"),
	"fiscal_error": ("Sales Invoice", "custom_fiscal_error"),
	"tims_transaction": ("Sales Invoice", "custom_tims_transaction"),
	# HS codes
	"customer_hs_code": ("Customer", "custom_hs_code"),
	"item_hs_code": ("Item", "custom_hs_code"),
	# Customer tax identifier (KRA PIN) is a standard ERPNext field
	"customer_pin": ("Customer", "tax_id"),
}

# Mapping of logical key -> whether the value is stored (writable) on the target.
READ_ONLY_KEYS = {
	"cu_serial_number",
	"rin",
	"cu_invoice_number",
	"fiscal_datetime",
	"qr_code",
	"trader_reference",
	"fiscal_attempts",
	"fiscal_last_attempt",
	"fiscal_error",
	"tims_transaction",
}


def fieldname(key: str) -> str:
	return FIELD_MAP[key][1]


def doctype(key: str) -> str:
	return FIELD_MAP[key][0]


def has_field(doctype_name: str, field: str) -> bool:
	return frappe.get_meta(doctype_name).has_field(field)


def get_value(key: str, doc) -> object:
	"""Read a mapped value from a document/dict using the real fieldname."""
	_, name = FIELD_MAP[key]
	if isinstance(doc, dict):
		return doc.get(name)
	return getattr(doc, name, None)


def set_value(doc, key: str, value) -> None:
	"""Set a mapped value on a document using the real fieldname."""
	_, name = FIELD_MAP[key]
	doc.set(name, value)


def validate_required_fields() -> list[str]:
	"""Return a list of missing mapped fields (docstring-style diagnostics)."""
	missing: list[str] = []
	for key, (dt, name) in FIELD_MAP.items():
		if not has_field(dt, name):
			missing.append(f"{dt}.{name} (for {key})")
	return missing
