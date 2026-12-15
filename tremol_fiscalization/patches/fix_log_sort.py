"""Repair saved list-view sort settings that reference the removed timestamp field."""

from __future__ import annotations

import json

import frappe
from frappe.model.utils.user_settings import clear_user_settings_cache

DOCTYPE = "TIMS Fiscalization Log"
STALE_FIELD = "timestamp"
VALID_FIELD = "creation"


def execute() -> None:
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

			if view.get("sort_by") == STALE_FIELD:
				view["sort_by"] = VALID_FIELD
				changed = True

			filters = view.get("filters")
			if isinstance(filters, list):
				clean_filters = [
					item
					for item in filters
					if not (isinstance(item, (list, tuple)) and len(item) > 1 and item[1] == STALE_FIELD)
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
