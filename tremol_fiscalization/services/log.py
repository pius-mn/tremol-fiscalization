"""Append-only audit logging for every fiscal operation."""

from __future__ import annotations

import json

import frappe

from tremol_fiscalization.utils.security import sanitize_payload


def log_event(
	*,
	transaction: str | None = None,
	sales_invoice: str | None = None,
	stage: str | None = None,
	status: str | None = None,
	device: str | None = None,
	command: str | None = None,
	request_url: str | None = None,
	request_payload=None,
	response_code: str | None = None,
	response_payload=None,
	error_code: str | None = None,
	error_message: str | None = None,
	duration_ms: int | None = None,
):
	doc = frappe.get_doc(
		{
			"doctype": "TIMS Fiscalization Log",
			"transaction": transaction,
			"sales_invoice": sales_invoice,
			"stage": stage,
			"status": status,
			"device": device,
			"command": command,
			"request_url": request_url,
			"request_payload": _serialize(request_payload),
			"response_code": response_code,
			"response_payload": _serialize(response_payload),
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
			message=f"transaction={transaction} invoice={sales_invoice} stage={stage}",
		)
		return None


def _serialize(payload) -> str | None:
	if payload is None:
		return None
	if isinstance(payload, str):
		return payload
	try:
		return json.dumps(sanitize_payload(payload), default=str, sort_keys=True, indent=2)
	except Exception:
		return str(payload)
