"""App installation hooks for Tremol Fiscalization."""

from __future__ import annotations

import frappe

from tremol_fiscalization.utils.constants import INVOICE_FISCAL_STATUSES


def _create_custom_field(doctype: str, fieldname: str, fieldtype: str, label: str, **kwargs) -> None:
	"""Create a custom field if it does not already exist; sync placement/options if it does."""
	existing = frappe.db.get_value("Custom Field", {"dt": doctype, "fieldname": fieldname}, "name")
	if existing:
		updates = {}
		if kwargs.get("options") is not None:
			updates["options"] = kwargs["options"]
		if kwargs.get("insert_after") is not None:
			updates["insert_after"] = kwargs["insert_after"]
		if "hidden" in kwargs:
			updates["hidden"] = kwargs["hidden"]
		if "collapsible" in kwargs:
			updates["collapsible"] = kwargs["collapsible"]
		if updates:
			frappe.db.set_value("Custom Field", existing, updates, update_modified=False)
		return
	frappe.get_doc(
		{
			"doctype": "Custom Field",
			"dt": doctype,
			"fieldname": fieldname,
			"fieldtype": fieldtype,
			"label": label,
			"options": kwargs.get("options"),
			"insert_after": kwargs.get("insert_after"),
			"collapsible": kwargs.get("collapsible", 0),
			"hidden": kwargs.get("hidden", 0),
			"read_only": kwargs.get("read_only", 0),
			"no_copy": kwargs.get("no_copy", 1),
			"permlevel": kwargs.get("permlevel", 0),
		}
	).insert(ignore_permissions=True)


# Misspelled duplicate created manually during development; the canonical
# field is custom_tims_fiscal_invoice_num. Removed on install/migrate.
_STALE_FIELDS = [("Sales Invoice", "cutsom_tims_fiscal_invoice_num")]


def _drop_stale_fields() -> None:
	for doctype, fieldname in _STALE_FIELDS:
		name = frappe.db.get_value("Custom Field", {"dt": doctype, "fieldname": fieldname}, "name")
		if name:
			frappe.delete_doc("Custom Field", name, ignore_permissions=True, force=True)


def after_install() -> None:
	"""Run after app installation."""
	_drop_stale_fields()

	# Collapsible TIMS Fiscalization section on the Sales Invoice form.
	# Anchor: ignore_pricing_rule keeps it with the pricing/tax area on
	# fresh installs; existing sites keep their current placement.
	_create_custom_field(
		"Sales Invoice",
		"tims_fiscalization_section",
		"Section Break",
		"TIMS Fiscalization",
		insert_after="ignore_pricing_rule",
		collapsible=1,
	)
	_create_custom_field(
		"Sales Invoice",
		"custom_tims_device",
		"Link",
		"TIMS Device",
		options="Tremol TIM Device",
		insert_after="tims_fiscalization_section",
	)
	_create_custom_field(
		"Sales Invoice",
		"custom_fiscal_status",
		"Select",
		"Fiscal Status",
		options="\n".join(INVOICE_FISCAL_STATUSES),
		insert_after="custom_tims_device",
	)
	_create_custom_field(
		"Sales Invoice",
		"custom_tims_fiscal_invoice_num",
		"Data",
		"CU Fiscal Invoice Number",
		read_only=1,
		insert_after="custom_fiscal_status",
	)
	_create_custom_field(
		"Sales Invoice",
		"custom_cu_serial_number",
		"Data",
		"CU Serial Number",
		read_only=1,
		insert_after="custom_tims_fiscal_invoice_num",
	)
	_create_custom_field(
		"Sales Invoice",
		"custom_related_invoice_num",
		"Data",
		"Related Invoice Number (RIN)",
		read_only=1,
		insert_after="custom_cu_serial_number",
	)
	_create_custom_field(
		"Sales Invoice",
		"tims_details_column",
		"Column Break",
		"TIMS Details",
		insert_after="custom_related_invoice_num",
	)
	_create_custom_field(
		"Sales Invoice",
		"custom_fiscal_datetime",
		"Datetime",
		"Fiscal Datetime",
		read_only=1,
		insert_after="tims_details_column",
	)
	_create_custom_field(
		"Sales Invoice",
		"custom_qr_code",
		"Data",
		"QR Code",
		read_only=1,
		insert_after="custom_fiscal_datetime",
	)
	_create_custom_field(
		"Sales Invoice",
		"custom_tims_trader_reference",
		"Data",
		"TIMS Trader Reference",
		read_only=1,
		insert_after="custom_qr_code",
	)
	_create_custom_field(
		"Sales Invoice",
		"custom_tims_transaction",
		"Link",
		"TIMS Transaction",
		options="TIMS Transaction",
		read_only=1,
		insert_after="custom_tims_trader_reference",
	)
	_create_custom_field(
		"Sales Invoice",
		"custom_fiscal_attempts",
		"Int",
		"Fiscal Attempts",
		read_only=1,
		hidden=1,
		insert_after="custom_tims_transaction",
	)
	_create_custom_field(
		"Sales Invoice",
		"custom_fiscal_last_attempt",
		"Datetime",
		"Fiscal Last Attempt",
		read_only=1,
		hidden=1,
		insert_after="custom_fiscal_attempts",
	)
	_create_custom_field(
		"Sales Invoice",
		"custom_fiscal_error",
		"Small Text",
		"Fiscal Error",
		read_only=1,
		hidden=1,
		insert_after="custom_fiscal_last_attempt",
	)

	_create_custom_field(
		"POS Profile",
		"custom_tims_device",
		"Link",
		"Tims Device",
		options="Tremol TIM Device",
	)

	_create_custom_field(
		"Item",
		"custom_hs_code",
		"Data",
		"HS Code",
	)
	_create_custom_field(
		"Customer",
		"custom_hs_code",
		"Data",
		"HS Code",
	)

	frappe.db.commit()


def before_migrate() -> None:
	"""Run before migration."""
	pass


def after_migrate() -> None:
	"""Run after migration."""
	after_install()


def before_uninstall() -> None:
	"""Run before uninstall."""
	pass
