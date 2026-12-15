"""Tremol TIM Device DocType."""

from __future__ import annotations

import frappe
from frappe.model.document import Document
from frappe.utils import now_datetime

from tremol_fiscalization.services.tremol_client import DeviceConfig, TremolClient


class TremolTIMDevice(Document):
	def get_device_config(self) -> DeviceConfig:
		"""Build a client config from the current in-memory document."""
		return DeviceConfig.from_values(
			name=self.name,
			company=self.company,
			device_ip=self.device_ip,
			device_port=self.device_port,
			device_password=self.get_password("device_password", raise_exception=False),
			lab_server_url=self.lab_server_url,
			cu_serial_number=self.cu_serial_number,
			connection_timeout=self.connection_timeout,
			response_timeout=self.response_timeout,
			enabled=bool(self.enabled),
		)

	def set_connection_result(self, updates: dict, persist: bool = True) -> None:
		for fieldname, value in updates.items():
			self.set(fieldname, value)
		if persist and not self.is_new():
			frappe.db.set_value(
				"Tremol TIM Device", self.name, updates, update_modified=False
			)

	def test_connection(self, persist: bool = True) -> dict:
		config = self.get_device_config()
		try:
			with TremolClient(config) as client:
				result = client.test_connection()
		except Exception:
			self.set_connection_result(
				{"last_connection_status": "Failed", "last_seen": now_datetime()},
				persist=persist,
			)
			raise

		device_serial = (result.get("serial") or {}).get("SerialNumber")
		existing_serial = self.cu_serial_number
		mismatch = bool(device_serial and existing_serial and device_serial != existing_serial)

		updates = {
			"last_connection_status": "Connected",
			"last_seen": now_datetime(),
		}
		if device_serial and not existing_serial:
			updates["cu_serial_number"] = device_serial
		self.set_connection_result(updates, persist=persist)

		result["device_cu_serial_number"] = device_serial
		result["cu_serial_number"] = self.cu_serial_number
		result["cu_serial_mismatch"] = mismatch
		return result
