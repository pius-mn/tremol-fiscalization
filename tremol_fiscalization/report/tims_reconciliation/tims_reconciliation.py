"""TIMS Reconciliation report."""

import frappe


def execute(filters=None):
	columns = [
		{"label": "Transaction", "fieldname": "name", "fieldtype": "Link", "options": "TIMS Transaction", "width": 150},
		{"label": "Sales Invoice", "fieldname": "sales_invoice", "fieldtype": "Link", "options": "Sales Invoice", "width": 150},
		{"label": "Type", "fieldname": "transaction_type", "fieldtype": "Data", "width": 100},
		{"label": "Status", "fieldname": "status", "fieldtype": "Data", "width": 100},
		{"label": "Stage", "fieldname": "stage", "fieldtype": "Data", "width": 100},
		{"label": "CU Invoice Number", "fieldname": "cu_invoice_number", "fieldtype": "Data", "width": 150},
		{"label": "CU Serial Number", "fieldname": "cu_serial_number", "fieldtype": "Data", "width": 150},
		{"label": "RIN", "fieldname": "rin", "fieldtype": "Data", "width": 120},
		{"label": "Fiscal Datetime", "fieldname": "fiscal_datetime", "fieldtype": "Datetime", "width": 150},
		{"label": "QR Code", "fieldname": "qr_code", "fieldtype": "Data", "width": 200},
		{"label": "Attempt Count", "fieldname": "attempt_count", "fieldtype": "Int", "width": 100},
		{"label": "Last Error", "fieldname": "last_error", "fieldtype": "Small Text", "width": 200},
		{"label": "Reconciliation Status", "fieldname": "reconciliation_status", "fieldtype": "Data", "width": 120},
	]

	data = frappe.get_all(
		"TIMS Transaction",
		fields=[
			"name", "sales_invoice", "transaction_type", "status", "stage",
			"cu_invoice_number", "cu_serial_number", "rin", "fiscal_datetime",
			"qr_code", "attempt_count", "last_error", "reconciliation_status",
			"creation"
		],
		order_by="creation desc",
	)

	return columns, data
