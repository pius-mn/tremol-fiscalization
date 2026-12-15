"""Map an ERPNext Sales Invoice into a fiscal receipt model.

ERPNext remains the authoritative accounting source. The mapper never mutates
ERPNext records and reconciles every mapped total back to ERPNext before the
payload is allowed to reach the device.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

import frappe

from tremol_fiscalization.config import fields
from tremol_fiscalization.services.tax_mapper import TaxMapper, VatClass
from tremol_fiscalization.utils.calculations import allocate_discount, money, to_decimal
from tremol_fiscalization.utils.constants import TRANSACTION_CREDIT_NOTE, TRANSACTION_INVOICE
from tremol_fiscalization.utils.exceptions import TremolValidationError
from tremol_fiscalization.utils.validation import resolve_hs_code

TOLERANCE = Decimal("0.02")


@dataclass
class FiscalItem:
	item_code: str
	item_name: str
	hs_code: str | None
	qty: Decimal
	uom: str | None
	unit_price: Decimal
	discount_amount: Decimal
	net_amount: Decimal
	tax_rate: Decimal
	tax_amount: Decimal
	vat_class: str
	classification: str


@dataclass
class FiscalReceipt:
	transaction_type: str
	trader_reference: str
	invoice_name: str
	company: str
	customer: str
	customer_name: str
	customer_pin: str | None
	customer_address: str | None
	currency: str
	exchange_rate: Decimal
	is_return: bool
	items: list[FiscalItem] = field(default_factory=list)
	net_total: Decimal = Decimal("0")
	tax_total: Decimal = Decimal("0")
	discount_total: Decimal = Decimal("0")
	grand_total: Decimal = Decimal("0")
	rounding_adjustment: Decimal = Decimal("0")
	return_against: str | None = None
	original_cu_invoice_number: str | None = None
	original_serial_number: str | None = None

	def invoice_payload(self) -> dict:
		"""Normalised, JSON-safe description used for auditing/tests."""
		return {
			"transaction_type": self.transaction_type,
			"trader_reference": self.trader_reference,
			"invoice": self.invoice_name,
			"company": self.company,
			"customer": self.customer,
			"currency": self.currency,
			"is_return": self.is_return,
			"return_against": self.return_against,
			"net_total": str(self.net_total),
			"tax_total": str(self.tax_total),
			"discount_total": str(self.discount_total),
			"grand_total": str(self.grand_total),
			"items": [
				{
					"item_code": i.item_code,
					"hs_code": i.hs_code,
					"qty": str(i.qty),
					"unit_price": str(i.unit_price),
					"vat_class": i.vat_class,
					"tax_rate": str(i.tax_rate),
					"tax_amount": str(i.tax_amount),
					"discount": str(i.discount_amount),
					"net_amount": str(i.net_amount),
				}
				for i in self.items
			],
		}


def build_trader_reference(invoice) -> str:
	prefix = "CN" if _get(invoice, "is_return") else "SI"
	name = _get(invoice, "name") or "UNKNOWN"
	raw = f"{prefix}-{name}"
	safe = "".join(ch if ch.isalnum() or ch in "-_." else "-" for ch in raw)
	return safe[:40]


def map_invoice(
	invoice,
	tax_mapper: TaxMapper | None = None,
	hs_required: bool = False,
	customer_doc=None,
	original=None,
) -> FiscalReceipt:
	tax_mapper = tax_mapper or TaxMapper()
	is_return = bool(_get(invoice, "is_return"))
	customer = _get(invoice, "customer")
	customer_doc = customer_doc or _safe_get_doc("Customer", customer)

	items_raw = list(_get(invoice, "items") or [])
	if not items_raw:
		raise TremolValidationError("No items to fiscalize.")

	# Base net amounts per item (tax-exclusive, after item discount), positive values.
	base_items: list[dict] = []
	base_nets: list[Decimal] = []
	for row in items_raw:
		qty = abs(to_decimal(_get(row, "qty")))
		if qty == 0:
			continue
		net = abs(money(_get(row, "net_amount")))
		rate = abs(to_decimal(_get(row, "rate")))
		discount = abs(money(_get(row, "discount_amount")))
		base_items.append({"row": row, "qty": qty, "net": net, "rate": rate, "discount": discount})
		base_nets.append(net)

	if not base_items:
		raise TremolValidationError("Invoice has no non-zero quantity items.")

	# Invoice-level discount applied deterministically across items.
	invoice_discount = abs(money(_get(invoice, "discount_amount")))
	allocations = allocate_discount(invoice_discount, base_nets)

	tax_rate_default = _invoice_blended_rate(invoice)
	fiscal_items: list[FiscalItem] = []
	for entry, allocation in zip(base_items, allocations):
		row = entry["row"]
		adjusted_net = money(entry["net"] - allocation)
		tax_rate = _item_tax_rate(row, tax_rate_default)
		vat: VatClass = tax_mapper.classify(
			tax_rate,
			account=_item_tax_account(row),
			description=_get(row, "item_tax_template") or "",
		)
		item_doc = _safe_get_doc("Item", _get(row, "item_code"))
		hs_code = resolve_hs_code(customer_doc, item_doc, fallback=None)
		if hs_required and not hs_code:
			raise TremolValidationError(
				f"Missing HS code for item {_get(row, 'item_code') or _get(row, 'item_name')}."
			)
		unit_price = money(adjusted_net / entry["qty"]) if entry["qty"] else money(adjusted_net)
		tax_amount = money(adjusted_net * vat.rate / Decimal("100"))
		fiscal_items.append(
			FiscalItem(
				item_code=_get(row, "item_code") or "",
				item_name=_get(row, "item_name") or _get(row, "item_code") or "",
				hs_code=hs_code,
				qty=entry["qty"],
				uom=_get(row, "uom"),
				unit_price=unit_price,
				discount_amount=money(entry["discount"] + allocation),
				net_amount=adjusted_net,
				tax_rate=vat.rate,
				tax_amount=tax_amount,
				vat_class=vat.device_class,
				classification=vat.classification,
			)
		)

	mapped_net = money(sum((i.net_amount for i in fiscal_items), Decimal("0")))
	mapped_tax = money(sum((i.tax_amount for i in fiscal_items), Decimal("0")))
	target_tax = abs(money(_get(invoice, "total_taxes_and_charges")))
	target_net = abs(money(_get(invoice, "net_total"))) - invoice_discount
	target_grand = abs(money(_get(invoice, "grand_total")))

	if abs(mapped_net - target_net) > TOLERANCE:
		raise TremolValidationError(
			f"Mapped net total {mapped_net} does not reconcile with ERPNext net {target_net}."
		)
	if abs(mapped_tax - target_tax) > TOLERANCE:
		raise TremolValidationError(
			f"Mapped tax total {mapped_tax} does not reconcile with ERPNext tax {target_tax}."
		)
	if abs(money(mapped_net + mapped_tax) - target_grand) > TOLERANCE:
		raise TremolValidationError(
			f"Mapped grand total {money(mapped_net + mapped_tax)} does not reconcile "
			f"with ERPNext grand total {target_grand}."
		)

	receipt = FiscalReceipt(
		transaction_type=TRANSACTION_CREDIT_NOTE if is_return else TRANSACTION_INVOICE,
		trader_reference=build_trader_reference(invoice),
		invoice_name=_get(invoice, "name") or "",
		company=_get(invoice, "company") or "",
		customer=customer or "",
		customer_name=_get(invoice, "customer_name") or "",
		customer_pin=_get(customer_doc, "tax_id") if customer_doc else None,
		customer_address=_get(invoice, "address_display") or None,
		currency=_get(invoice, "currency") or "",
		exchange_rate=to_decimal(_get(invoice, "conversion_rate") or 1),
		is_return=is_return,
		items=fiscal_items,
		net_total=mapped_net,
		tax_total=target_tax,
		discount_total=money(invoice_discount + sum((e["discount"] for e in base_items), Decimal("0"))),
		grand_total=target_grand,
		rounding_adjustment=money(_get(invoice, "rounding_adjustment")),
		return_against=_get(invoice, "return_against"),
	)
	if is_return and original is not None:
		receipt.original_cu_invoice_number = fields.get_value("cu_invoice_number", original)
		receipt.original_serial_number = _get(original, "custom_cu_serial_number")
	return receipt


# Helpers -------------------------------------------------------------------
def _invoice_blended_rate(invoice) -> Decimal:
	net = abs(to_decimal(_get(invoice, "net_total")))
	tax = abs(to_decimal(_get(invoice, "total_taxes_and_charges")))
	if net == 0:
		return Decimal("0")
	return (tax / net * Decimal("100")).quantize(Decimal("0.0001"))


def _item_tax_rate(row, default: Decimal) -> Decimal:
	for key in ("vat_rate", "tax_rate"):
		value = _get(row, key)
		if value not in (None, ""):
			return to_decimal(value)
	template = _get(row, "item_tax_template")
	if template:
		rate = _template_rate(template)
		if rate is not None:
			return rate
	return default


def _item_tax_account(row) -> str | None:
	template = _get(row, "item_tax_template")
	if not template:
		return None
	return _template_account(template)


_template_cache: dict[str, list[dict]] = {}


def _template_taxes(template: str) -> list[dict]:
	if template in _template_cache:
		return _template_cache[template]
	try:
		if not template or not frappe.db.exists("Item Tax Template", template):
			_template_cache[template] = []
			return []
		doc = frappe.get_doc("Item Tax Template", template)
		taxes = [dict(t) for t in (doc.get("taxes") or [])]
	except Exception:
		taxes = []
	_template_cache[template] = taxes
	return taxes


def _template_rate(template: str) -> Decimal | None:
	for tax in _template_taxes(template):
		if tax.get("tax_rate") not in (None, ""):
			return to_decimal(tax.get("tax_rate"))
	return None


def _template_account(template: str) -> str | None:
	for tax in _template_taxes(template):
		if tax.get("tax_type"):
			return tax.get("tax_type")
	return None


def _safe_get_doc(doctype: str, name: str | None):
	if not name:
		return None
	try:
		if frappe.db.exists(doctype, name):
			return frappe.get_doc(doctype, name)
	except Exception:
		return None
	return None


def _get(obj, key, default=None):
	if obj is None:
		return default
	if isinstance(obj, dict):
		return obj.get(key, default)
	return getattr(obj, key, default)
