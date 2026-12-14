"""App installation hooks for Tremol Fiscalization."""

from __future__ import annotations

import frappe

from tremol_fiscalization.utils.constants import INVOICE_FISCAL_STATUSES


def _create_custom_field(doctype: str, fieldname: str, fieldtype: str, label: str, **kwargs) -> None:
	"""Create a custom field if it does not already exist."""
	existing = frappe.db.get_value("Custom Field", {"dt": doctype, "fieldname": fieldname}, "name")
	if existing:
		if kwargs.get("options") is not None:
			frappe.db.set_value(
				"Custom Field", existing, "options", kwargs["options"], update_modified=False
			)
		return
	frappe.get_doc(
		{
			"doctype": "Custom Field",
			"dt": doctype,
			"fieldname": fieldname,
			"fieldtype": fieldtype,
			"label": label,
			"options": kwargs.get("options"),
			"hidden": kwargs.get("hidden", 0),
			"read_only": kwargs.get("read_only", 0),
			"no_copy": kwargs.get("no_copy", 1),
			"permlevel": kwargs.get("permlevel", 0),
		}
	).insert(ignore_permissions=True)


def after_install() -> None:
	"""Run after app installation."""
	_create_custom_field(
		"Sales Invoice",
		"custom_fiscal_status",
		"Select",
		"Fiscal Status",
		options="\n".join(INVOICE_FISCAL_STATUSES),
	)
	_create_custom_field(
		"Sales Invoice",
		"custom_tims_fiscal_invoice_num",
		"Data",
		"CU Fiscal Invoice Number",
		read_only=1,
	)
	_create_custom_field(
		"Sales Invoice",
		"custom_cu_serial_number",
		"Data",
		"CU Serial Number",
		read_only=1,
	)
	_create_custom_field(
		"Sales Invoice",
		"custom_related_invoice_num",
		"Data",
		"Related Invoice Number (RIN)",
		read_only=1,
	)
	_create_custom_field(
		"Sales Invoice",
		"custom_fiscal_datetime",
		"Datetime",
		"Fiscal Datetime",
		read_only=1,
	)
	_create_custom_field(
		"Sales Invoice",
		"custom_qr_code",
		"Data",
		"QR Code",
		read_only=1,
	)
	_create_custom_field(
		"Sales Invoice",
		"custom_tims_trader_reference",
		"Data",
		"Tims Trader Reference",
		read_only=1,
	)
	_create_custom_field(
		"Sales Invoice",
		"custom_tims_transaction",
		"Link",
		"TIMS Transaction",
		options="TIMS Transaction",
		read_only=1,
	)
	_create_custom_field(
		"Sales Invoice",
		"custom_fiscal_attempts",
		"Int",
		"Fiscal Attempts",
		read_only=1,
		hidden=1,
	)
	_create_custom_field(
		"Sales Invoice",
		"custom_fiscal_last_attempt",
		"Datetime",
		"Fiscal Last Attempt",
		read_only=1,
		hidden=1,
	)
	_create_custom_field(
		"Sales Invoice",
		"custom_fiscal_error",
		"Small Text",
		"Fiscal Error",
		read_only=1,
		hidden=1,
	)
	_create_custom_field(
		"Sales Invoice",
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
