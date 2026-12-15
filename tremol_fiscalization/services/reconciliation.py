"""Reconciliation: stuck transaction sweep and explicit manual resolution.

Manual resolution never invents values: an operator must read the fiscal
identifiers from the device/receipt and record them here, or confirm that no
fiscal receipt exists.
"""

from __future__ import annotations

import frappe
from frappe.utils import add_to_date, get_datetime, now_datetime

from tremol_fiscalization.services import transaction as transaction_service
from tremol_fiscalization.services.log import log_event
from tremol_fiscalization.utils.constants import (
	RECON_PENDING,
	RECON_RECONCILED,
	STAGE_CONFIRMED_FAILURE,
	STAGE_CONFIRMED_SUCCESS,
	STAGE_UNKNOWN_RESULT,
	STATUS_FAILED,
	STATUS_PROCESSING,
	STATUS_RECONCILIATION_REQUIRED,
	STATUS_SUCCESS,
	STATUS_UNCERTAIN,
)
from tremol_fiscalization.utils.exceptions import TremolValidationError
from tremol_fiscalization.utils.validation import CU_INVOICE_NUMBER_LENGTH


def sweep_stuck_transactions(stuck_minutes: int = 15, limit: int = 100) -> int:
	"""Move transactions left in Processing past a threshold to Uncertain."""
	limit = max(1, min(int(limit or 100), 500))
	cutoff = add_to_date(now_datetime(), minutes=-int(stuck_minutes))
	rows = frappe.get_all(
		"TIMS Transaction",
		filters={"status": STATUS_PROCESSING, "claimed_at": ("<", cutoff)},
		fields=["name", "sales_invoice", "device", "claimed_at"],
		limit=limit,
		order_by="claimed_at asc",
	)
	from frappe.query_builder import Field as QBField

	_table = frappe.qb.DocType("TIMS Transaction")
	for row in rows:
		now = now_datetime()
		updated = (
			frappe.qb.update(_table)
			.set(QBField("status"), STATUS_UNCERTAIN)
			.set(QBField("stage"), STAGE_UNKNOWN_RESULT)
			.set(QBField("reconciliation_status"), RECON_PENDING)
			.set(QBField("last_error"), "Worker stopped before recording a final result")
			.set(QBField("modified"), now)
			.where((QBField("name") == row.name) & (QBField("status") == STATUS_PROCESSING))
			.run()
		)
		if not updated:
			continue
		message = (
			"Worker stopped before recording a final result; device outcome is unknown. "
			f"Claimed at {row.claimed_at}."
		)
		transaction_service.update(row.name, last_error=message)
		frappe.db.set_value(
			"Sales Invoice",
			row.sales_invoice,
			{"custom_fiscal_status": STATUS_UNCERTAIN, "custom_fiscal_error": message},
		)
		log_event(
			transaction=row.name,
			stage=STAGE_UNKNOWN_RESULT,
			status=STATUS_UNCERTAIN,
			device=row.device,
			error_code="TREMOL_STUCK",
			error_message=message,
		)
	return len(rows)


def reconciliation_report(company=None, status=None, from_date=None, to_date=None, limit=500) -> list[dict]:
	filters: dict = {}
	if company:
		filters["company"] = company
	if status:
		filters["status"] = status
	else:
		filters["reconciliation_status"] = ("in", [RECON_PENDING])
	if from_date and to_date:
		filters["creation"] = ("between", [from_date, to_date])
	return frappe.get_list(
		"TIMS Transaction",
		filters=filters,
		fields=[
			"name",
			"sales_invoice",
			"transaction_type",
			"company",
			"customer",
			"device",
			"status",
			"stage",
			"reconciliation_status",
			"cu_invoice_number",
			"cu_serial_number",
			"attempt_count",
			"last_attempt_at",
			"last_error",
		],
		order_by="modified desc",
		limit=limit,
	)


def resolve_uncertain(
	transaction_name: str,
	cu_invoice_number: str,
	cu_serial_number: str,
	fiscal_datetime,
	qr_code: str,
	rin: str | None = None,
	notes: str | None = None,
) -> dict:
	"""Record fiscal identifiers read from the device for an uncertain transaction."""
	txn = transaction_service.get_transaction_by_name(transaction_name)
	if not txn:
		raise TremolValidationError(f"TIMS Transaction {transaction_name} not found.")
	if txn.status not in (STATUS_UNCERTAIN, STATUS_RECONCILIATION_REQUIRED):
		raise TremolValidationError("Only Uncertain transactions can be manually reconciled as Success.")

	cu_invoice_number = (cu_invoice_number or "").strip()
	cu_serial_number = (cu_serial_number or "").strip()
	qr_code = (qr_code or "").strip()
	if len(cu_invoice_number) != CU_INVOICE_NUMBER_LENGTH:
		raise TremolValidationError(
			f"CU invoice number must be {CU_INVOICE_NUMBER_LENGTH} characters."
		)
	if not cu_serial_number:
		raise TremolValidationError("CU serial number is required.")
	if not qr_code:
		raise TremolValidationError("QR code is required.")
	fiscal_dt = get_datetime(fiscal_datetime) if fiscal_datetime else None
	if not fiscal_dt:
		raise TremolValidationError("Fiscal datetime is required.")

	frappe.db.set_value(
		"Sales Invoice",
		txn.sales_invoice,
		{
			"custom_fiscal_status": STATUS_SUCCESS,
			"custom_tims_fiscal_invoice_num": cu_invoice_number,
			"custom_cu_serial_number": cu_serial_number,
			"custom_related_invoice_num": rin,
			"custom_fiscal_datetime": fiscal_dt,
			"custom_qr_code": qr_code,
			"custom_tims_transaction": txn.name,
			"custom_fiscal_error": None,
		},
	)
	transaction_service.update(
		txn.name,
		status=STATUS_SUCCESS,
		stage=STAGE_CONFIRMED_SUCCESS,
		cu_invoice_number=cu_invoice_number,
		cu_serial_number=cu_serial_number,
		rin=rin,
		fiscal_datetime=fiscal_dt,
		qr_code=qr_code,
		reconciliation_status=RECON_RECONCILED,
		completed_at=now_datetime(),
		notes=notes,
		last_error=None,
	)
	log_event(
		transaction=txn.name,
		stage=STAGE_CONFIRMED_SUCCESS,
		status=STATUS_SUCCESS,
		device=txn.device,
		error_message=f"Manually reconciled: {notes or ''}".strip(),
	)
	return {"transaction": txn.name, "status": STATUS_SUCCESS, "reconciliation_status": RECON_RECONCILED}


def mark_confirmed_failure(transaction_name: str, notes: str | None = None) -> dict:
	"""Confirm from the device that no fiscal receipt exists for this transaction."""
	txn = transaction_service.get_transaction_by_name(transaction_name)
	if not txn:
		raise TremolValidationError(f"TIMS Transaction {transaction_name} not found.")
	if txn.status not in (STATUS_UNCERTAIN, STATUS_RECONCILIATION_REQUIRED):
		raise TremolValidationError("Only Uncertain transactions can be confirmed as failures.")

	frappe.db.set_value(
		"Sales Invoice",
		txn.sales_invoice,
		{"custom_fiscal_status": STATUS_FAILED, "custom_fiscal_error": notes or "Confirmed failure."},
	)
	transaction_service.update(
		txn.name,
		status=STATUS_FAILED,
		stage=STAGE_CONFIRMED_FAILURE,
		reconciliation_status=RECON_RECONCILED,
		last_error=notes or "Confirmed failure.",
		completed_at=now_datetime(),
	)
	log_event(
		transaction=txn.name,
		stage=STAGE_CONFIRMED_FAILURE,
		status=STATUS_FAILED,
		device=txn.device,
		error_message=f"Manually confirmed failure: {notes or ''}".strip(),
	)
	return {"transaction": txn.name, "status": STATUS_FAILED, "reconciliation_status": RECON_RECONCILED}
