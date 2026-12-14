"""Retry workflows for confirmed failures only."""

from __future__ import annotations

import frappe

from tremol_fiscalization.services import fiscalization, transaction as transaction_service
from tremol_fiscalization.utils.constants import STATUS_FAILED, TRANSACTION_CREDIT_NOTE
from tremol_fiscalization.utils.exceptions import TremolValidationError


def retry_transaction(transaction_name: str, force: bool = False) -> dict:
	txn = transaction_service.get_transaction_by_name(transaction_name)
	if not txn:
		raise TremolValidationError(f"TIMS Transaction {transaction_name} not found.")
	if txn.status != STATUS_FAILED:
		raise TremolValidationError(
			f"Only Failed transactions can be retried automatically (transaction is {txn.status})."
		)
	invoice = frappe.get_doc("Sales Invoice", txn.sales_invoice)
	if txn.transaction_type == TRANSACTION_CREDIT_NOTE and not invoice.is_return:
		return fiscalization.fiscalize_cancellation_credit_note(txn.sales_invoice, force=force)
	return fiscalization.fiscalize_invoice(txn.sales_invoice, force=force)


def retry_invoice(invoice_name: str, force: bool = False) -> dict:
	txn = transaction_service.get_transaction(invoice_name, "Invoice") or transaction_service.get_transaction(
		invoice_name, "Credit Note"
	)
	if not txn:
		raise TremolValidationError(f"No TIMS transaction exists for {invoice_name}.")
	return retry_transaction(txn.name, force=force)


def retry_failed_transactions(limit: int = 50) -> dict:
	names = frappe.get_all(
		"TIMS Transaction",
		filters={"status": STATUS_FAILED},
		order_by="last_attempt_at asc",
		pluck="name",
		limit=limit,
	)
	results = []
	for name in names:
		try:
			results.append({"transaction": name, "result": retry_transaction(name)})
		except Exception as exc:  # noqa: BLE001 - one failure must not stop the batch
			results.append({"transaction": name, "error": str(exc)})
	return {"attempted": len(names), "results": results}
