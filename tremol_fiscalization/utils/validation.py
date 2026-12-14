"""Input validation for fiscalization."""

from __future__ import annotations

from decimal import Decimal

import frappe

from tremol_fiscalization.config import fields
from tremol_fiscalization.utils.calculations import money
from tremol_fiscalization.utils.exceptions import TremolValidationError

# KRA Control Unit invoice numbers are 19 characters (per KRA TIMS docs).
CU_INVOICE_NUMBER_LENGTH = 19


def validate_invoice(invoice) -> None:
	"""Raise if the Sales Invoice is not eligible for fiscalization."""
	if invoice.docstatus != 1:
		raise TremolValidationError("Only submitted Sales Invoices can be fiscalized.")
	if not invoice.company:
		raise TremolValidationError("Please select a Company on the Sales Invoice before fiscalizing.")
	if not invoice.customer:
		raise TremolValidationError("Please select a Customer on the Sales Invoice before fiscalizing.")
	if not invoice.get("items"):
		raise TremolValidationError("Cannot fiscalize a Sales Invoice with no items.")
	if money(invoice.grand_total) == 0 and not invoice.is_return:
		raise TremolValidationError("Cannot fiscalize a Sales Invoice with a zero grand total.")


def _validate_original_fiscal_identifiers(original, subject: str = "The original Sales Invoice") -> None:
	if fields.get_value("fiscal_status", original) != "Success":
		raise TremolValidationError(f"{subject} has not been fiscalized with TIMS yet.")
	cu_number = (fields.get_value("cu_invoice_number", original) or "").strip()
	if not cu_number:
		raise TremolValidationError(f"{subject} is missing its TIMS Fiscal Invoice Number.")
	if len(cu_number) != CU_INVOICE_NUMBER_LENGTH:
		raise TremolValidationError(
			f"{subject}'s TIMS Fiscal Invoice Number must be {CU_INVOICE_NUMBER_LENGTH} characters "
			f"(found {len(cu_number)})."
		)
	rin = (fields.get_value("rin", original) or "").strip()
	if not rin:
		raise TremolValidationError(f"{subject} is missing its Related Invoice Number (RIN).")


def validate_credit_note(invoice, original) -> None:
	if not invoice.is_return:
		raise TremolValidationError("This Sales Invoice is not marked as a return / credit note.")
	if not invoice.return_against:
		raise TremolValidationError(
			"Please select the original Sales Invoice in 'Return Against' before issuing a credit note."
		)
	if original is None:
		raise TremolValidationError("The original Sales Invoice for this credit note could not be found.")
	if original.docstatus != 1:
		raise TremolValidationError("The original Sales Invoice must be submitted before issuing a credit note.")
	if original.company != invoice.company:
		raise TremolValidationError("The credit note and original Sales Invoice must belong to the same Company.")
	if original.customer != invoice.customer:
		raise TremolValidationError("The credit note and original Sales Invoice must belong to the same Customer.")
	_validate_original_fiscal_identifiers(original)


def validate_cancellation_credit_note(invoice) -> None:
	"""Validate a fiscalized Sales Invoice being cancelled to issue a full credit note."""
	if invoice.is_return:
		raise TremolValidationError("Cannot issue a cancellation credit note for a credit note.")
	if not invoice.company:
		raise TremolValidationError("Sales Invoice is missing a Company.")
	if not invoice.customer:
		raise TremolValidationError("Sales Invoice is missing a Customer.")
	if not invoice.get("items"):
		raise TremolValidationError("Cannot issue a credit note for a Sales Invoice with no items.")
	if money(invoice.grand_total) == 0:
		raise TremolValidationError("Cannot issue a credit note for a Sales Invoice with a zero grand total.")
	_validate_original_fiscal_identifiers(invoice, subject="This Sales Invoice")
	serial = (fields.get_value("cu_serial_number", invoice) or "").strip()
	if not serial:
		raise TremolValidationError("This Sales Invoice is missing its Control Unit (CU) Serial Number.")


def resolve_hs_code(customer_doc, item_doc, fallback: str | None = None) -> str | None:
	"""Customer HS code overrides Item HS code; fallback only if authorised."""
	customer_hs = _clean(getattr(customer_doc, "custom_hs_code", None))
	item_hs = _clean(getattr(item_doc, "custom_hs_code", None))
	return customer_hs or item_hs or _clean(fallback)


def clean_hs_code(value, *, required: bool, context: str = "") -> str:
	cleaned = _clean(value)
	if required and not cleaned:
		raise TremolValidationError(
			f"Missing mandatory HS code{(' for ' + context) if context else ''}. "
			"Please set an HS Code on the Customer or Item."
		)
	return cleaned


def validate_device_config(device) -> None:
	if not device:
		raise TremolValidationError("No Tremol TIM device is configured.")
	if not device.enabled:
		raise TremolValidationError(
			f"Tremol TIM Device '{device.name}' is disabled. Please enable it in Tremol TIM Device settings."
		)
	url = (device.lab_server_url or "").strip()
	if not url:
		raise TremolValidationError(
			f"Tremol TIM Device '{device.name}' has no Lab Server URL configured."
		)
	if not device.device_ip:
		raise TremolValidationError(
			f"Tremol TIM Device '{device.name}' has no Device IP configured."
		)


def validate_mapped_totals(mapped_grand_total: Decimal, erpnext_grand_total: Decimal, tolerance="0.01") -> None:
	delta = abs(money(mapped_grand_total) - money(erpnext_grand_total))
	if delta > Decimal(str(tolerance)):
		raise TremolValidationError(
			f"Mapped fiscal total {mapped_grand_total} does not reconcile with "
			f"ERPNext total {erpnext_grand_total} (difference {delta})."
		)


def _clean(value) -> str | None:
	if value is None:
		return None
	value = str(value).strip()
	return value or None
