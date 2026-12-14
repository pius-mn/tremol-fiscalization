"""Credit note mapping and device drive."""

from __future__ import annotations

import frappe

from tremol_fiscalization.config import fields
from tremol_fiscalization.services.invoice_mapper import (
	FiscalReceipt,
	build_trader_reference,
	map_invoice,
)
from tremol_fiscalization.services.tax_mapper import TaxMapper
from tremol_fiscalization.utils.constants import TRANSACTION_CREDIT_NOTE
from tremol_fiscalization.utils.exceptions import TremolValidationError
from tremol_fiscalization.utils.validation import validate_cancellation_credit_note, validate_credit_note

STORNO_REASON_GOODS_RETURN = "1"


def map_credit_note(invoice, tax_mapper: TaxMapper | None = None, hs_required: bool = False) -> FiscalReceipt:
	original = None
	if invoice.return_against:
		if not frappe.db.exists("Sales Invoice", invoice.return_against):
			raise TremolValidationError("The original Sales Invoice for this credit note could not be found.")
		original = frappe.get_doc("Sales Invoice", invoice.return_against)

	validate_credit_note(invoice, original)
	receipt = map_invoice(
		invoice,
		tax_mapper=tax_mapper,
		hs_required=hs_required,
		original=original,
	)
	if not receipt.original_cu_invoice_number:
		raise TremolValidationError("The original Sales Invoice is missing its TIMS Fiscal Invoice Number.")
	if not receipt.original_serial_number:
		# Serial is required by the device to bind the credit note to the original.
		raise TremolValidationError("The original Sales Invoice is missing its Control Unit (CU) Serial Number.")
	return receipt


def map_full_cancellation_credit_note(
	invoice, tax_mapper: TaxMapper | None = None, hs_required: bool = False
) -> FiscalReceipt:
	"""Build a full credit note receipt for a fiscalized Sales Invoice being cancelled."""
	validate_cancellation_credit_note(invoice)
	receipt = map_invoice(invoice, tax_mapper=tax_mapper, hs_required=hs_required)
	receipt.transaction_type = TRANSACTION_CREDIT_NOTE
	receipt.is_return = True
	receipt.return_against = getattr(invoice, "name", None) or invoice.get("name")
	receipt.trader_reference = build_trader_reference(
		{"is_return": True, "name": receipt.return_against}
	)
	receipt.original_cu_invoice_number = (fields.get_value("cu_invoice_number", invoice) or "").strip()
	receipt.original_serial_number = (fields.get_value("cu_serial_number", invoice) or "").strip()
	return receipt


def drive_credit_note(client, receipt: FiscalReceipt, state) -> object:
	state.sent = True
	response = client.open_credit_note(
		original_cu_invoice_number=receipt.original_cu_invoice_number,
		original_serial_number=receipt.original_serial_number,
		storno_reason=STORNO_REASON_GOODS_RETURN,
		trader_reference=receipt.trader_reference,
		company_name=receipt.customer_name,
		client_pin=receipt.customer_pin,
		address=receipt.customer_address,
	)
	state.receipt_opened = True
	for item in receipt.items:
		client.sell_item(
			item.item_name,
			item.vat_class,
			item.unit_price,
			item.qty,
			measure_unit=item.uom,
			hs_code=item.hs_code,
			hs_name=item.item_name,
			vat_rate=item.tax_rate,
		)
	client.subtotal()
	client.payment(receipt.grand_total)
	state.closing = True
	return client.close_invoice()
