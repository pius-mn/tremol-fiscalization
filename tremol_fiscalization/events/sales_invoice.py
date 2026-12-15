"""Sales Invoice event handlers."""

from __future__ import annotations

import frappe

from tremol_fiscalization.config import settings as settings_module
from tremol_fiscalization.services import fiscalization
from tremol_fiscalization.utils.constants import (
	STATUS_FAILED,
	STATUS_PROCESSING,
	STATUS_RECONCILIATION_REQUIRED,
	STATUS_SUCCESS,
	STATUS_UNCERTAIN,
)
from tremol_fiscalization.utils.exceptions import format_user_error


def _run_sync_fiscalization(doc, runner, *, error_title: str) -> None:
	try:
		res = runner(
			doc.name,
			user=frappe.session.user,
			commit_on_error=False,
		)
	except Exception as exc:
		frappe.throw(format_user_error(exc), title=error_title)

	status = (res or {}).get("status")
	if status != "success":
		reason = (res or {}).get("reason") or status or "unknown reason"
		frappe.throw(
			f"{error_title}: {reason}.",
			title=error_title,
		)


def on_submit(doc, method=None):
	ctx = settings_module.get_settings()
	if not ctx.enabled or not ctx.automatic_fiscalization:
		return

	if doc.get("custom_fiscal_status") == STATUS_SUCCESS:
		return

	_run_sync_fiscalization(
		doc,
		fiscalization.fiscalize_invoice,
		error_title="TIMS Fiscalization Failed",
	)


def on_cancel(doc, method=None):
	status = doc.get("custom_fiscal_status")
	if status == STATUS_PROCESSING:
		frappe.throw(
			"Cannot cancel this Sales Invoice because its TIMS fiscalization is still Processing. "
			"Wait for the fiscalization result or reconcile the TIMS Transaction first.",
			title="TIMS Fiscalization In Progress",
		)
	if status in (STATUS_UNCERTAIN, STATUS_RECONCILIATION_REQUIRED):
		frappe.throw(
			"Cannot cancel this Sales Invoice because its TIMS fiscalization outcome is uncertain. "
			"Please check the physical fiscal device and reconcile before cancelling.",
			title="TIMS Reconciliation Required",
		)

	if status == STATUS_SUCCESS:
		ctx = settings_module.get_settings()
		if not ctx.enabled:
			frappe.throw(
				"Cannot cancel a fiscalized Sales Invoice while Tremol TIMS fiscalization is disabled "
				"in Tremol Settings. Enable it so a full credit note can be issued to the fiscal device.",
				title="TIMS Fiscalization Disabled",
			)
		_run_sync_fiscalization(
			doc,
			fiscalization.fiscalize_cancellation_credit_note,
			error_title="TIMS Cancellation Credit Note Failed",
		)
		return
