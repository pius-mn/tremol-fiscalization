"""Give TIMS transactions and logs stable, human-readable names."""

from __future__ import annotations

import frappe
from frappe.model.rename_doc import rename_doc
from frappe.utils import getdate, nowdate

TRANSACTION_DOCTYPE = "TIMS Transaction"
LOG_DOCTYPE = "TIMS Fiscalization Log"
LOG_PREFIX = "TIMS-LOG-"


def execute() -> None:
	_rename_transactions()
	_rename_logs()


def _rename_transactions() -> None:
	rows = frappe.get_all(
		TRANSACTION_DOCTYPE,
		fields=["name", "sales_invoice", "transaction_type"],
		order_by="creation asc",
	)
	for row in rows:
		if not row.sales_invoice:
			continue
		prefix = "TIMS-CREDIT" if row.transaction_type == "Credit Note" else "TIMS-INVOICE"
		new_name = f"{prefix}-{row.sales_invoice}"
		if row.name == new_name:
			continue
		if frappe.db.exists(TRANSACTION_DOCTYPE, new_name):
			raise RuntimeError(
				f"Cannot rename {row.name} to {new_name}: the target name already exists."
			)
		rename_doc(
			TRANSACTION_DOCTYPE,
			row.name,
			new_name,
			force=True,
			ignore_permissions=True,
			show_alert=False,
		)


def _rename_logs() -> None:
	rows = frappe.get_all(
		LOG_DOCTYPE,
		fields=["name", "creation"],
		order_by="creation asc",
	)
	counters: dict[int, int] = {}

	for row in rows:
		year = _year(row.creation)
		prefix = _log_prefix(year)
		suffix = row.name[len(prefix) :] if row.name.startswith(prefix) else ""
		if suffix.isdigit():
			counters[year] = max(counters.get(year, 0), int(suffix))

	for row in rows:
		year = _year(row.creation)
		prefix = _log_prefix(year)
		suffix = row.name[len(prefix) :] if row.name.startswith(prefix) else ""
		if suffix.isdigit():
			continue

		number = counters.get(year, 0) + 1
		new_name = f"{prefix}{number:05d}"
		while frappe.db.exists(LOG_DOCTYPE, new_name):
			number += 1
			new_name = f"{prefix}{number:05d}"

		frappe.db.sql(
			f"UPDATE `tab{LOG_DOCTYPE}` SET `name`=%s WHERE `name`=%s",
			(new_name, row.name),
		)
		counters[year] = number

	for year, current in counters.items():
		prefix = _log_prefix(year)
		frappe.db.sql(
			"INSERT INTO `tabSeries` (`name`, `current`) VALUES (%s, %s) "
			"ON DUPLICATE KEY UPDATE `current`=GREATEST(`current`, %s)",
			(prefix, current, current),
		)

	frappe.clear_cache(doctype=LOG_DOCTYPE)


def _year(creation) -> int:
	return getdate(creation).year if creation else getdate(nowdate()).year


def _log_prefix(year: int) -> str:
	return f"{LOG_PREFIX}{year}-"
