"""Money helpers.

All fiscal arithmetic uses Decimal. ERPNext stores currency values as floats, so
we convert at the boundary and quantize consistently with ROUND_HALF_UP.
"""

from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP

TWO_PLACES = Decimal("0.01")
FOUR_PLACES = Decimal("0.0001")


def to_decimal(value) -> Decimal:
	if value is None or value == "":
		return Decimal("0")
	if isinstance(value, Decimal):
		return value
	return Decimal(str(value))


def money(value) -> Decimal:
	return to_decimal(value).quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


def rate(value) -> Decimal:
	return to_decimal(value).quantize(FOUR_PLACES, rounding=ROUND_HALF_UP)


def sum_money(values) -> Decimal:
	return money(sum((to_decimal(v) for v in values), Decimal("0")))


def allocate_discount(total_discount, weights) -> list[Decimal]:
	"""Deterministically allocate ``total_discount`` across ``weights``.

	Uses the largest-remainder method so allocated amounts always sum exactly to
	the requested discount after rounding to two decimal places.
	"""
	total_discount = money(total_discount)
	weights = [to_decimal(w) for w in weights]
	weight_sum = sum(weights, Decimal("0"))

	if total_discount == 0 or weight_sum == 0:
		return [Decimal("0.00") for _ in weights]

	raw = [(w / weight_sum) * total_discount for w in weights]
	floored = [r.quantize(TWO_PLACES, rounding=ROUND_HALF_UP) for r in raw]
	remainder = total_discount - sum(floored, Decimal("0"))

	# Fix rounding drift by adjusting the largest fractional parts.
	if remainder != 0:
		order = sorted(
			range(len(raw)),
			key=lambda i: (raw[i] - floored[i]),
			reverse=remainder > 0,
		)
		step = TWO_PLACES if remainder > 0 else -TWO_PLACES
		for i in order:
			if remainder == 0:
				break
			if step > 0 or floored[i] > 0:
				floored[i] += step
				remainder -= step

	return floored
