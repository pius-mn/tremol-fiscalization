# Copyright (c) 2026, Your Apps Ltd and Contributors
# See license.txt

from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from tremol_fiscalization.services.fiscalization import (
	_register_hs_codes,
	_run,
)
from tremol_fiscalization.services import retry
from tremol_fiscalization.utils.constants import STATUS_FAILED, TRANSACTION_CREDIT_NOTE
from tremol_fiscalization.utils.exceptions import (
	TremolDeviceError,
	TremolTimeoutError,
	TremolUncertain,
)


class TestFiscalizationReliability(TestCase):

	def test_missing_optional_hs_code_is_not_registered(self):
		client = Mock()
		receipt = SimpleNamespace(items=[SimpleNamespace(hs_code=None, item_name="Service")])

		_register_hs_codes(client, receipt)

		client.ensure_hs_code.assert_not_called()

	def test_open_receipt_timeout_requires_reconciliation(self):
		client = Mock()
		client.open_invoice.side_effect = TremolTimeoutError("timeout")
		receipt = SimpleNamespace(
			is_return=False,
			trader_reference="SI-1",
			customer_name=None,
			customer_pin=None,
			customer_address=None,
			items=[],
			invoice_payload=lambda: {},
		)
		txn = SimpleNamespace(name="txn-1")
		invoice = SimpleNamespace(name="SI-1")
		device = SimpleNamespace(name="device-1")
		with (
			patch("tremol_fiscalization.services.fiscalization.transaction.update"),
			patch("tremol_fiscalization.services.fiscalization.log_event"),
			patch("tremol_fiscalization.services.fiscalization._register_hs_codes"),
			patch("tremol_fiscalization.services.fiscalization._mark_uncertain") as mark_uncertain,
		):
			with self.assertRaises(TremolUncertain):
				_run(
					client,
					invoice,
					txn,
					receipt,
					device,
					force=False,
					user="test@example.com",
				)

		mark_uncertain.assert_called_once()

	def test_device_error_after_opening_receipt_requires_reconciliation(self):
		client = Mock()
		client.sell_item.side_effect = TremolDeviceError("rejected", code="E402")
		receipt = SimpleNamespace(
			is_return=False,
			trader_reference="SI-1",
			customer_name=None,
			customer_pin=None,
			customer_address=None,
			items=[
				SimpleNamespace(
					hs_code=None,
					item_name="Service",
					item_code="SVC",
					vat_class="A",
					unit_price=1,
					qty=1,
					uom="Nos",
					tax_rate=0,
				)
			],
			invoice_payload=lambda: {},
		)
		txn = SimpleNamespace(name="txn-1")
		invoice = SimpleNamespace(name="SI-1")
		device = SimpleNamespace(name="device-1")
		with (
			patch("tremol_fiscalization.services.fiscalization.transaction.update"),
			patch("tremol_fiscalization.services.fiscalization.log_event"),
			patch("tremol_fiscalization.services.fiscalization._register_hs_codes"),
			patch("tremol_fiscalization.services.fiscalization._mark_uncertain") as mark_uncertain,
		):
			with self.assertRaises(TremolUncertain):
				_run(
					client,
					invoice,
					txn,
					receipt,
					device,
					force=False,
					user="test@example.com",
				)

		mark_uncertain.assert_called_once()

	def test_retry_routes_cancellation_credit_note_to_credit_note_flow(self):
		txn = SimpleNamespace(
			status=STATUS_FAILED,
			sales_invoice="SI-1",
			transaction_type=TRANSACTION_CREDIT_NOTE,
		)
		invoice = SimpleNamespace(is_return=False)
		with (
			patch.object(retry.transaction_service, "get_transaction_by_name", return_value=txn),
			patch("tremol_fiscalization.services.retry.frappe.get_doc", return_value=invoice),
			patch.object(
				retry.fiscalization,
				"fiscalize_cancellation_credit_note",
				return_value={"status": "success"},
			) as issue_credit_note,
			patch.object(retry.fiscalization, "fiscalize_invoice") as issue_invoice,
		):
			result = retry.retry_transaction("txn-1")

		self.assertEqual(result["status"], "success")
		issue_credit_note.assert_called_once_with("SI-1", force=False)
		issue_invoice.assert_not_called()
