"""Append-only audit logging for every fiscal operation."""

from __future__ import annotations

import frappe


def log_event(
	*,
	transaction: str | None = None,
	stage: str | None = None,
	status: str | None = None,
	device: str | None = None,
	response_code: str | None = None,
	error_code: str | None = None,
	error_message: str | None = None,
	duration_ms: int | None = None,
):
	doc = frappe.get_doc(
		{
			"doctype": "TIMS Fiscalization Log",
			"transaction": transaction,
			"stage": stage,
			"status": status,
			"device": device,
			"response_code": response_code,
			"error_code": error_code,
			"error_message": (str(error_message)[:1000] if error_message else None),
			"duration_ms": duration_ms,
		}
	)
	doc.flags.ignore_permissions = True
	try:
		doc.insert(ignore_permissions=True)
		return doc
	except Exception:
		# An audit failure must be visible but must not corrupt the fiscal workflow.
		frappe.log_error(
			title="TIMS Fiscalization Log write failed",
			message=f"transaction={transaction} stage={stage}",
		)
		return None
