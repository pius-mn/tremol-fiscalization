"""Backfill device names and rename existing randomized device records."""

from __future__ import annotations

import frappe

DEVICE_DOCTYPE = "Tremol TIM Device"
SETTINGS_DOCTYPE = "Tremol Settings"

# Explicit renames for devices created before autoname was based on device_name.
RENAMES = {
	"i0b6rurt2v": "Tremol-demo",
}


def execute() -> None:
	for row in frappe.get_all(DEVICE_DOCTYPE, fields=["name", "device_name"]):
		old_name = row.name
		target = RENAMES.get(old_name) or row.device_name or old_name

		if row.device_name != target:
			frappe.db.set_value(
				DEVICE_DOCTYPE, old_name, "device_name", target, update_modified=False
			)

		if target == old_name:
			continue

		if frappe.db.exists(DEVICE_DOCTYPE, target) and target != old_name:
			frappe.log_error(
				title="Tremol TIM Device rename skipped",
				message=f"Cannot rename {old_name} to {target}: target already exists.",
			)
			continue

		if not frappe.db.exists(DEVICE_DOCTYPE, target):
			frappe.db.delete("__Auth", {"doctype": DEVICE_DOCTYPE, "name": target})

		frappe.rename_doc(DEVICE_DOCTYPE, old_name, target, force=True, merge=False)

		if frappe.db.get_single_value(SETTINGS_DOCTYPE, "default_device") == old_name:
			frappe.db.set_single_value(SETTINGS_DOCTYPE, "default_device", target)

	frappe.db.commit()
