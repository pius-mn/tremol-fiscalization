"""Drop obsolete log columns and clean saved user settings."""

from __future__ import annotations

import json

import frappe
from frappe.model.utils.user_settings import clear_user_settings_cache

DOCTYPE = "TIMS Fiscalization Log"
OBSOLETE_COLUMNS = [
	"sales_invoice",
	"command",
	"request_url",
	"request_payload",
	"response_payload",
]
REMOVED_FIELDS = {
	"timestamp",
	"sales_invoice",
	"command",
	"request_url",
	"request_payload",
	"response_payload",
}


def execute() -> None:
	columns = [column for column in OBSOLETE_COLUMNS if frappe.db.has_column(DOCTYPE, column)]
	if columns:
		frappe.db.drop_columns(DOCTYPE, columns)

	_clean_user_settings()
	frappe.clear_cache(doctype=DOCTYPE)


def _clean_user_settings() -> None:
	rows = frappe.db.sql(
		"SELECT `user`, data FROM `__UserSettings` WHERE doctype=%s",
		(DOCTYPE,),
		as_dict=True,
	)
	for row in rows:
		try:
			data = json.loads(row.data or "{}")
		except (TypeError, ValueError):
			continue
		if not isinstance(data, dict):
			continue

		changed = False
		for view in data.values():
			if not isinstance(view, dict):
				continue

			if view.get("sort_by") in REMOVED_FIELDS:
				view["sort_by"] = "creation"
				changed = True

			filters = view.get("filters")
			if isinstance(filters, list):
				clean_filters = [
					item
					for item in filters
					if not (isinstance(item, (list, tuple)) and len(item) > 1 and item[1] in REMOVED_FIELDS)
				]
				if clean_filters != filters:
					view["filters"] = clean_filters
					changed = True

		if changed:
			frappe.db.sql(
				"UPDATE `__UserSettings` SET data=%s WHERE `user`=%s AND doctype=%s",
				(json.dumps(data), row.user, DOCTYPE),
			)

	clear_user_settings_cache(DOCTYPE)
