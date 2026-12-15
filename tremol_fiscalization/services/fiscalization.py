"""Fiscalization orchestration.

This module owns the state machine that turns an ERPNext Sales Invoice into a
Tremol device receipt. It never fabricates fiscal identifiers and distinguishes
confirmed failures from uncertain outcomes.
"""

from __future__ import annotations

import json
import re
import time
from contextlib import nullcontext
from datetime import datetime as _datetime

import frappe
from frappe.utils import get_datetime, now_datetime

from tremol_fiscalization.config import settings as settings_module
from tremol_fiscalization.services import credit_note as credit_note_service
from tremol_fiscalization.services import device_manager, transaction
from tremol_fiscalization.services.invoice_mapper import FiscalReceipt, map_invoice
from tremol_fiscalization.services.locking import lab_server_lock, transaction_lock
from tremol_fiscalization.services.log import log_event
from tremol_fiscalization.services.tax_mapper import TaxMapper
from tremol_fiscalization.services.tremol_client import DeviceConfig, TremolClient
from tremol_fiscalization.utils.constants import (
	POLICY_SHARED,
	RECON_NOT_REQUIRED,
	RECON_PENDING,
	STAGE_AWAITING_RESULT,
	STAGE_CONFIRMED_FAILURE,
	STAGE_CONFIRMED_SUCCESS,
	STAGE_DEVICE_COMMAND_SENT,
	STAGE_PROCESSING,
	STAGE_UNKNOWN_RESULT,
	STATUS_FAILED,
	STATUS_PROCESSING,
	STATUS_RECONCILIATION_REQUIRED,
	STATUS_SUCCESS,
	STATUS_UNCERTAIN,
	TRANSACTION_CREDIT_NOTE,
	TRANSACTION_INVOICE,
)
from tremol_fiscalization.utils.exceptions import (
	TremolConnectionError,
	TremolDeviceError,
	TremolError,
	TremolProtocolError,
	TremolProtocolNotVerified,
	TremolTimeoutError,
	TremolUncertain,
	TremolValidationError,
)
from tremol_fiscalization.utils.validation import validate_invoice


class _DriveState:
	def __init__(self):
		self.sent = False
		self.receipt_opened = False
		self.closing = False


def fiscalize_invoice(
	invoice_name: str,
	force: bool = False,
	user: str | None = None,
	commit_on_error: bool = True,
) -> dict:
	ctx = settings_module.get_settings()
	invoice = frappe.get_doc("Sales Invoice", invoice_name)

	if invoice.docstatus != 1:
		raise TremolValidationError("Only submitted Sales Invoices can be fiscalized.")
	if not ctx.enabled and not force:
		return {"status": "skipped", "reason": "Tremol fiscalization is disabled.", "invoice": invoice_name}

	validate_invoice(invoice)
	transaction_type = TRANSACTION_CREDIT_NOTE if invoice.is_return else TRANSACTION_INVOICE
	return _fiscalize_transaction(
		invoice,
		transaction_type,
		ctx,
		force=force,
		user=user,
		commit_on_error=commit_on_error,
		cancellation_credit_note=False,
	)


def fiscalize_cancellation_credit_note(
	invoice_name: str,
	force: bool = False,
	user: str | None = None,
	commit_on_error: bool = True,
) -> dict:
	"""Issue a full fiscal credit note on the Tremol device when cancelling a fiscalized invoice."""
	ctx = settings_module.get_settings()
	invoice = frappe.get_doc("Sales Invoice", invoice_name)

	if invoice.docstatus not in (1, 2):
		raise TremolValidationError("Only submitted or cancelling Sales Invoices can issue a credit note.")
	if invoice.is_return:
		raise TremolValidationError("Cannot issue a cancellation credit note for a credit note.")
	if not ctx.enabled and not force:
		return {"status": "skipped", "reason": "Tremol fiscalization is disabled.", "invoice": invoice_name}

	return _fiscalize_transaction(
		invoice,
		TRANSACTION_CREDIT_NOTE,
		ctx,
		force=force,
		user=user,
		commit_on_error=commit_on_error,
		cancellation_credit_note=True,
	)


def _fiscalize_transaction(
	invoice,
	transaction_type: str,
	ctx,
	*,
	force: bool,
	user: str | None,
	commit_on_error: bool,
	cancellation_credit_note: bool,
) -> dict:
	txn = transaction.get_or_create(invoice, transaction_type)

	if txn.status == STATUS_SUCCESS:
		return _result(txn, invoice, status="success", already=True)
	if txn.status in (STATUS_UNCERTAIN, STATUS_RECONCILIATION_REQUIRED):
		raise TremolUncertain(
			f"Transaction {txn.name} has an uncertain outcome and must be reconciled before retrying."
		)
	if txn.status == STATUS_PROCESSING:
		if not force:
			return _result(txn, invoice, status="in_progress")
		_claimed = txn.get("claimed_at")
		from frappe.utils import add_to_date as _add

		if _claimed and get_datetime(_claimed) > _add(now_datetime(), minutes=-15):
			return _result(txn, invoice, status="in_progress")

	with transaction_lock(txn.unique_key):
		txn.reload()
		if txn.status == STATUS_SUCCESS:
			return _result(txn, invoice, status="success", already=True)
		if txn.status in (STATUS_UNCERTAIN, STATUS_RECONCILIATION_REQUIRED):
			raise TremolUncertain(
				f"Transaction {txn.name} has an uncertain outcome and must be reconciled before retrying."
			)
		if (
			txn.status == STATUS_FAILED
			and not force
			and int(txn.attempt_count or 0) >= int(ctx.max_retry_attempts or 0)
		):
			raise TremolValidationError(
				f"Transaction {txn.name} reached the maximum retry attempts "
				f"({ctx.max_retry_attempts}); use force to override."
			)
		return _execute(
			invoice,
			txn,
			ctx,
			force=force,
			user=user,
			commit_on_error=commit_on_error,
			cancellation_credit_note=cancellation_credit_note,
		)


def preview_invoice(invoice_name: str) -> dict:
	ctx = settings_module.get_settings()
	invoice = frappe.get_doc("Sales Invoice", invoice_name)
	tax_mapper = TaxMapper()
	if invoice.is_return:
		receipt = credit_note_service.map_credit_note(invoice, tax_mapper, ctx.require_hs_code)
	else:
		validate_invoice(invoice)
		receipt = map_invoice(invoice, tax_mapper, ctx.require_hs_code)

	device_name = None
	try:
		device_name = device_manager.select_device(invoice, ctx).name
	except TremolError:
		device_name = None
	return {"invoice": invoice_name, "device": device_name, "payload": receipt.invoice_payload()}


def enqueue_fiscalization(invoice_name: str, user: str | None = None) -> None:
	ctx = settings_module.get_settings()
	frappe.enqueue(
		"tremol_fiscalization.services.fiscalization.fiscalize_invoice",
		queue=ctx.fiscalization_queue or "default",
		invoice_name=invoice_name,
		user=user or frappe.session.user,
		enqueue_after_commit=True,
		job_name=f"tremol-fiscalize-{invoice_name}",
	)


# Execution -----------------------------------------------------------------
def _execute(
	invoice,
	txn,
	ctx,
	*,
	force: bool,
	user: str | None,
	commit_on_error: bool = True,
	cancellation_credit_note: bool = False,
) -> dict:
	try:
		device = device_manager.select_device(invoice, ctx)
		config = DeviceConfig.from_device(device.name)
		if cancellation_credit_note:
			receipt = credit_note_service.map_full_cancellation_credit_note(
				invoice, TaxMapper(), ctx.require_hs_code
			)
		elif invoice.is_return:
			receipt = credit_note_service.map_credit_note(invoice, TaxMapper(), ctx.require_hs_code)
		else:
			receipt = map_invoice(invoice, TaxMapper(), ctx.require_hs_code)
	except TremolError as exc:
		_preflight_failure(
			txn,
			invoice,
			str(exc),
			getattr(exc, "error_code", None),
			commit=commit_on_error,
			preserve_invoice_status=cancellation_credit_note,
		)
		raise

	_lock_timeout = max(
		120, int(config.connection_timeout or 5) + int(config.response_timeout or 30) + 30
	)
	lock = (
		nullcontext()
		if ctx.device_connection_policy == POLICY_SHARED
		else lab_server_lock(device, timeout=_lock_timeout, blocking_timeout=30)
	)
	with lock:
		with TremolClient(config) as client:
			transaction.touch_attempt(txn.name)
			context_fields = {}
			if receipt.is_return:
				context_fields = {
					"original_invoice": receipt.return_against,
					"original_cu_invoice_number": receipt.original_cu_invoice_number,
					"original_serial_number": receipt.original_serial_number,
					"storno_reason": "1",
				}
			transaction.update(
				txn.name,
				status=STATUS_PROCESSING,
				stage=STAGE_PROCESSING,
				device=device.name,
				request_payload=json.dumps(receipt.invoice_payload(), default=str, sort_keys=True, indent=2),
				claimed_by=user or frappe.session.user,
				claimed_at=now_datetime(),
				last_error=None,
				**context_fields,
			)
			log_event(
				transaction=txn.name,
				stage=STAGE_PROCESSING,
				status=STATUS_PROCESSING,
				device=device.name,
			)
			return _run(
				client,
				invoice,
				txn,
				receipt,
				device,
				force=force,
				user=user,
				commit_on_error=commit_on_error,
				cancellation_credit_note=cancellation_credit_note,
			)


def _preflight_failure(
	txn,
	invoice,
	message: str,
	error_code: str | None = None,
	*,
	commit: bool = True,
	preserve_invoice_status: bool = False,
) -> None:
	transaction.update(
		txn.name,
		status=STATUS_FAILED,
		stage=STAGE_CONFIRMED_FAILURE,
		last_error=message[:1000],
		reconciliation_status=RECON_NOT_REQUIRED,
	)
	if not preserve_invoice_status:
		frappe.db.set_value(
			"Sales Invoice",
			invoice.name,
			{
				"custom_fiscal_status": STATUS_FAILED,
				"custom_fiscal_error": str(message)[:1000],
				"custom_tims_transaction": txn.name,
			},
		)
	log_event(
		transaction=txn.name,
		stage=STAGE_CONFIRMED_FAILURE,
		status=STATUS_FAILED,
		error_code=error_code,
		error_message=message,
	)
	if commit:
		frappe.db.commit()


def _run(
	client,
	invoice,
	txn,
	receipt: FiscalReceipt,
	device,
	*,
	force: bool,
	user: str | None,
	commit_on_error: bool = True,
	cancellation_credit_note: bool = False,
) -> dict:
	state = _DriveState()
	started = time.monotonic()
	close_response = None
	try:
		client.connect()
		transaction.update(txn.name, stage=STAGE_DEVICE_COMMAND_SENT)
		log_event(
			transaction=txn.name,
			stage=STAGE_DEVICE_COMMAND_SENT,
			status=STATUS_PROCESSING,
			device=device.name,
		)

		_register_hs_codes(client, receipt)

		if receipt.is_return:
			close_response = credit_note_service.drive_credit_note(client, receipt, state)
		else:
			close_response = _drive_invoice(client, receipt, state)

		transaction.update(txn.name, stage=STAGE_AWAITING_RESULT)
		identifiers = _settle_identifiers(client, close_response)
		_require_identifiers(identifiers)
	except TremolUncertain as exc:
		_mark_uncertain(
			txn,
			invoice,
			device,
			str(exc),
			close_response,
			started,
			user,
			commit=commit_on_error,
			preserve_invoice_status=cancellation_credit_note,
		)
		raise
	except TremolDeviceError as exc:
		if state.receipt_opened and not state.closing:
			_mark_uncertain(
				txn,
				invoice,
				device,
				f"A device command failed after opening the receipt: {exc}",
				close_response,
				started,
				user,
				commit=commit_on_error,
				preserve_invoice_status=cancellation_credit_note,
			)
			raise TremolUncertain(
				"A device command failed after opening the fiscal receipt. "
				"Check the device and reconcile before retrying."
			) from exc
		_mark_failure(
			txn,
			invoice,
			device,
			str(exc),
			close_response,
			started,
			user,
			error_code=exc.device_code,
			commit=commit_on_error,
			preserve_invoice_status=cancellation_credit_note,
		)
		raise
	except (TremolTimeoutError, TremolProtocolError) as exc:
		if state.sent or state.closing:
			_mark_uncertain(
				txn,
				invoice,
				device,
				str(exc),
				close_response,
				started,
				user,
				commit=commit_on_error,
				preserve_invoice_status=cancellation_credit_note,
			)
			raise TremolUncertain(str(exc)) from exc
		_mark_failure(
			txn,
			invoice,
			device,
			str(exc),
			close_response,
			started,
			user,
			commit=commit_on_error,
			preserve_invoice_status=cancellation_credit_note,
		)
		raise
	except TremolConnectionError as exc:
		_mark_failure(
			txn,
			invoice,
			device,
			str(exc),
			close_response,
			started,
			user,
			error_code=exc.error_code,
			commit=commit_on_error,
			preserve_invoice_status=cancellation_credit_note,
		)
		raise
	except TremolProtocolNotVerified as exc:
		_mark_failure(
			txn,
			invoice,
			device,
			str(exc),
			close_response,
			started,
			user,
			error_code=exc.error_code,
			commit=commit_on_error,
			preserve_invoice_status=cancellation_credit_note,
		)
		raise
	except TremolError as exc:
		if state.sent or state.closing:
			_mark_uncertain(
				txn,
				invoice,
				device,
				str(exc),
				close_response,
				started,
				user,
				commit=commit_on_error,
				preserve_invoice_status=cancellation_credit_note,
			)
		else:
			_mark_failure(
				txn,
				invoice,
				device,
				str(exc),
				close_response,
				started,
				user,
				commit=commit_on_error,
				preserve_invoice_status=cancellation_credit_note,
			)
		raise
	except Exception as exc:  # noqa: BLE001 - classify unknown errors conservatively
		if state.sent or state.closing:
			_mark_uncertain(
				txn,
				invoice,
				device,
				str(exc),
				close_response,
				started,
				user,
				commit=commit_on_error,
				preserve_invoice_status=cancellation_credit_note,
			)
			raise TremolUncertain(f"Unexpected error after transmission: {exc}") from exc
		_mark_failure(
			txn,
			invoice,
			device,
			str(exc),
			close_response,
			started,
			user,
			commit=commit_on_error,
			preserve_invoice_status=cancellation_credit_note,
		)
		raise

	_mark_success(
		txn,
		invoice,
		device,
		receipt,
		identifiers,
		close_response,
		started,
		user,
		cancellation_credit_note=cancellation_credit_note,
	)
	if commit_on_error:
		frappe.db.commit()
	return _result(txn, invoice, status="success")


def _register_hs_codes(client, receipt: FiscalReceipt) -> None:
	"""Register each item's HS code on the CU before selling.

	The KE CU rejects a sale whose HS code is not programmed with
	``Input register is zero``, and rejects an unformatted code (e.g.
	``84713000``) with ``Syntax error``. It expects ``XXXX.XX.XX``.
	"""
	for item in receipt.items:
		if not item.hs_code:
			continue
		normalized = _normalize_hs_code(item.hs_code)
		if not normalized:
			raise TremolValidationError(
				f"Item '{item.item_name}' has an invalid HS code ({item.hs_code!r}). "
				"Use the 8-digit format XXXX.XX.XX (for example 8471.30.00)."
			)
		item.hs_code = normalized
		client.ensure_hs_code(
			normalized,
			item.item_name,
			taxable=(item.tax_rate or 0) > 0,
			measure_unit=item.uom,
			vat_rate=item.tax_rate,
		)


def _normalize_hs_code(raw) -> str | None:
	"""Return an HS code in the CU's ``XXXX.XX.XX`` format, or ``None``."""
	if raw in (None, ""):
		return None
	text = str(raw).strip()
	if re.fullmatch(r"\d{4}\.\d{2}\.\d{2}", text):
		return text
	digits = re.sub(r"\D", "", text)
	if len(digits) == 8:
		return f"{digits[:4]}.{digits[4:6]}.{digits[6:]}"
	return None


def _drive_invoice(client, receipt: FiscalReceipt, state: _DriveState):
	state.sent = True
	client.open_invoice(
		receipt.trader_reference,
		company_name=receipt.customer_name,
		client_pin=receipt.customer_pin,
		address=receipt.customer_address,
	)
	state.receipt_opened = True
	for item in receipt.items:
		client.sell_item(
			item.item_name,
			item.vat_class,
			item.unit_price,
			item.qty,
			measure_unit=item.uom,
			hs_code=item.hs_code,
			hs_name=item.item_name,
			vat_rate=item.tax_rate,
		)
	client.subtotal()
	client.payment(receipt.grand_total)
	state.closing = True
	return client.close_invoice()


# Identifier handling -------------------------------------------------------
def _settle_identifiers(client, close_response) -> dict:
	data = _lower(close_response.data if close_response else {})
	identifiers = _extract(data)

	# CloseReceipt returns InvoiceNum + QRcode; the remaining identifiers are
	# read back from the device when the close response does not carry them.
	if not identifiers["cu_serial_number"]:
		_merge_read(client, "read_serial_and_fiscal_nums", data)
	if not identifiers["fiscal_datetime"]:
		_merge_read(client, "read_datetime", data)
	if not identifiers["cu_invoice_number"]:
		_merge_read(client, "read_last_invoice_number", data)
	if not identifiers["qr_code"]:
		_merge_read(client, "read_last_receipt_qr", data)

	return _extract(data)


def _merge_read(client, method_name: str, data: dict) -> None:
	try:
		response = getattr(client, method_name)()
	except (AttributeError, TremolError):
		return
	data.update(_lower(response.data))


def _extract(data: dict) -> dict:
	def pick(*names):
		for name in names:
			value = data.get(name.lower())
			if value not in (None, ""):
				return str(value).strip()
		return None

	dt_raw = pick("cuDateTime", "FiscalDateTime", "DateTime", "Date")
	if not dt_raw:
		date_part = pick("Date", "FiscalDate")
		time_part = pick("Time", "FiscalTime")
		if date_part and time_part:
			dt_raw = f"{date_part} {time_part}"

	fiscal_dt = _parse_fiscal_datetime(dt_raw) if dt_raw else None

	return {
		"cu_invoice_number": pick(
			"cuInvoiceNumber",
			"CuInvoiceNumber",
			"InvoiceNumber",
			"InvoiceNum",
			"CU_InvoiceNumber",
			"FiscalInvoiceNumber",
			"LastCUInvoiceNum",
		),
		"cu_serial_number": pick(
			"cuSerialNumber", "CuSerialNumber", "SerialNumber", "FiscalSerialNumber"
		),
		"rin": pick("RIN", "Rin", "RelatedInvoiceNumber"),
		"fiscal_datetime": fiscal_dt,
		"qr_code": pick("cuQRcode", "QRCode", "QRcode", "QR"),
	}


def _parse_fiscal_datetime(raw):
	if not raw:
		return None
	try:
		return get_datetime(raw)
	except Exception:
		pass
	for fmt in ("%d-%m-%Y %H:%M", "%d-%m-%Y %H:%M:%S", "%d-%m-%Y"):
		try:
			return _datetime.strptime(str(raw).strip(), fmt)
		except Exception:
			continue
	return None


def _require_identifiers(identifiers: dict) -> None:
	missing = [
		label
		for key, label in (
			("cu_invoice_number", "CU invoice number"),
			("cu_serial_number", "CU serial number"),
			("fiscal_datetime", "fiscal datetime"),
			("qr_code", "QR code"),
		)
		if not identifiers.get(key)
	]
	if missing:
		raise TremolUncertain(
			"Device reported success but did not return required fiscal identifiers "
			f"({', '.join(missing)}); manual reconciliation required."
		)


def _attempt_fields(txn_name: str) -> dict:
	row = frappe.db.get_value(
		"TIMS Transaction", txn_name, ["attempt_count", "last_attempt_at"], as_dict=True
	) or {}
	return {
		"custom_fiscal_attempts": int(row.get("attempt_count") or 0),
		"custom_fiscal_last_attempt": row.get("last_attempt_at"),
	}


def _mark_success(
	txn,
	invoice,
	device,
	receipt,
	identifiers,
	close_response,
	started,
	user,
	*,
	cancellation_credit_note: bool = False,
) -> None:
	duration = int((time.monotonic() - started) * 1000)
	if cancellation_credit_note:
		invoice_fields = {
			"custom_tims_transaction": txn.name,
			"custom_fiscal_error": None,
			**_attempt_fields(txn.name),
		}
	else:
		invoice_fields = {
			"custom_fiscal_status": STATUS_SUCCESS,
			"custom_tims_fiscal_invoice_num": identifiers["cu_invoice_number"],
			"custom_cu_serial_number": identifiers["cu_serial_number"],
			"custom_related_invoice_num": identifiers["rin"],
			"custom_fiscal_datetime": identifiers["fiscal_datetime"],
			"custom_qr_code": identifiers["qr_code"],
			"custom_tims_trader_reference": receipt.trader_reference,
			"custom_tims_transaction": txn.name,
			"custom_fiscal_error": None,
			**_attempt_fields(txn.name),
		}
	if not invoice.get("custom_tims_device"):
		invoice_fields["custom_tims_device"] = device.name
	frappe.db.set_value("Sales Invoice", invoice.name, invoice_fields)

	transaction.update(
		txn.name,
		status=STATUS_SUCCESS,
		stage=STAGE_CONFIRMED_SUCCESS,
		cu_invoice_number=identifiers["cu_invoice_number"],
		cu_serial_number=identifiers["cu_serial_number"],
		rin=identifiers["rin"],
		fiscal_datetime=identifiers["fiscal_datetime"],
		qr_code=identifiers["qr_code"],
		response_payload=json.dumps(close_response.raw if close_response else "", indent=None),
		completed_at=now_datetime(),
		reconciliation_status=RECON_NOT_REQUIRED,
		last_error=None,
	)
	log_event(
		transaction=txn.name,
		stage=STAGE_CONFIRMED_SUCCESS,
		status=STATUS_SUCCESS,
		device=device.name,
		response_code=close_response.code if close_response else None,
		duration_ms=duration,
	)


def _mark_failure(
	txn,
	invoice,
	device,
	message,
	response,
	started,
	user,
	error_code: str | None = None,
	*,
	commit: bool = True,
	preserve_invoice_status: bool = False,
) -> None:
	duration = int((time.monotonic() - started) * 1000)
	if not preserve_invoice_status:
		frappe.db.set_value(
			"Sales Invoice",
			invoice.name,
			{
				"custom_fiscal_status": STATUS_FAILED,
				"custom_fiscal_error": str(message)[:1000],
				"custom_tims_transaction": txn.name,
				**_attempt_fields(txn.name),
			},
		)
	transaction.update(
		txn.name,
		status=STATUS_FAILED,
		stage=STAGE_CONFIRMED_FAILURE,
		last_error=str(message)[:1000],
		reconciliation_status=RECON_NOT_REQUIRED,
		response_payload=json.dumps(response.raw if response else "", indent=None),
	)
	log_event(
		transaction=txn.name,
		stage=STAGE_CONFIRMED_FAILURE,
		status=STATUS_FAILED,
		device=device.name,
		response_code=response.code if response else None,
		error_code=error_code,
		error_message=message,
		duration_ms=duration,
	)
	if commit:
		frappe.db.commit()


def _mark_uncertain(
	txn,
	invoice,
	device,
	message,
	response,
	started,
	user,
	*,
	commit: bool = True,
	preserve_invoice_status: bool = False,
) -> None:
	duration = int((time.monotonic() - started) * 1000)
	if not preserve_invoice_status:
		frappe.db.set_value(
			"Sales Invoice",
			invoice.name,
			{
				"custom_fiscal_status": STATUS_UNCERTAIN,
				"custom_fiscal_error": str(message)[:1000],
				"custom_tims_transaction": txn.name,
				**_attempt_fields(txn.name),
			},
		)
	transaction.update(
		txn.name,
		status=STATUS_UNCERTAIN,
		stage=STAGE_UNKNOWN_RESULT,
		last_error=str(message)[:1000],
		reconciliation_status=RECON_PENDING,
		response_payload=json.dumps(response.raw if response else "", indent=None),
	)
	log_event(
		transaction=txn.name,
		stage=STAGE_UNKNOWN_RESULT,
		status=STATUS_UNCERTAIN,
		device=device.name,
		response_code=response.code if response else None,
		error_code="TREMOL_UNCERTAIN",
		error_message=message,
		duration_ms=duration,
	)
	if commit:
		frappe.db.commit()


def _result(txn, invoice, *, status: str, already: bool = False) -> dict:
	row = (
		frappe.db.get_value(
			"TIMS Transaction",
			txn.name,
			["cu_invoice_number", "cu_serial_number", "rin", "fiscal_datetime", "qr_code"],
			as_dict=True,
		)
		or {}
	)
	return {
		"status": status,
		"invoice": invoice.name,
		"transaction": txn.name,
		"already_fiscalized": already,
		"cu_invoice_number": row.get("cu_invoice_number"),
		"cu_serial_number": row.get("cu_serial_number"),
		"rin": row.get("rin"),
		"fiscal_datetime": row.get("fiscal_datetime"),
		"qr_code": row.get("qr_code"),
	}


def _lower(data: dict) -> dict:
	return {str(k).lower(): v for k, v in (data or {}).items()}
