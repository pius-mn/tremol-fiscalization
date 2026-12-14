"""Map ERPNext taxes to Tremol device VAT classes.

VAT classes are configuration-driven (Tremol Settings -> VAT Class Mapping) and
are never hardcoded. Zero-rated and exempt are treated as distinct.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from tremol_fiscalization.config import settings as settings_module
from tremol_fiscalization.utils.calculations import to_decimal
from tremol_fiscalization.utils.constants import VAT_STANDARD
from tremol_fiscalization.utils.exceptions import TremolValidationError


@dataclass
class VatClass:
	device_class: str
	classification: str
	rate: Decimal


class TaxMapper:
	def __init__(self, mappings: list[dict] | None = None, fallback: str | None = None):
		self.mappings = mappings if mappings is not None else settings_module.get_vat_mapping()
		self.fallback = fallback if fallback is not None else settings_module.get_fallback_vat_class()

	def classify(self, rate, account: str | None = None, description: str | None = None) -> VatClass:
		rate = to_decimal(rate)
		description = (description or "").strip().lower()

		for mapping in self.mappings:
			if not self._matches(mapping, rate, account, description):
				continue
			return VatClass(
				device_class=mapping["device_vat_class"],
				classification=mapping["classification"],
				rate=rate,
			)

		if self.fallback:
			return VatClass(device_class=self.fallback, classification=VAT_STANDARD, rate=rate)

		raise TremolValidationError(
			f"Tax rate {rate}%"
			+ (f" (account '{account}')" if account else "")
			+ " is not mapped to a Tremol VAT class. Please configure it in Tremol Settings -> VAT Class Mapping."
		)

	@staticmethod
	def _matches(mapping: dict, rate: Decimal, account: str | None, description: str) -> bool:
		criteria_used = 0
		if mapping.get("tax_rate") not in (None, Decimal("0")) or mapping.get("tax_rate") == Decimal("0"):
			if mapping.get("tax_rate") is not None:
				criteria_used += 1
				if to_decimal(mapping["tax_rate"]) != rate:
					return False
		if mapping.get("tax_account"):
			criteria_used += 1
			if account and mapping["tax_account"] != account:
				return False
			if not account:
				return False
		# tax_description is a soft criterion: if specified and matches, it counts;
		# if specified but doesn't match, rate+account still provide the match.
		# This prevents silent fallback when description is the item_tax_template name
		# rather than a human-readable tax description.
		if mapping.get("tax_description"):
			if mapping["tax_description"] in description:
				criteria_used += 1
		return criteria_used > 0
