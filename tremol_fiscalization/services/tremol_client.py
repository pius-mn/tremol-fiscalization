"""Reusable Tremol ZFPLabServer client.

Only commands that the connected server advertises (or that are documented for
the base protocol) are sent. Fiscal identifiers are never fabricated: a caller
must treat :class:`TremolUncertain` and :class:`TremolDeviceError` distinctly.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

import frappe
import requests

from tremol_fiscalization.config import settings as settings_module
from tremol_fiscalization.services import protocol
from tremol_fiscalization.utils.exceptions import (
	TremolConfigurationError,
	TremolConnectionError,
	TremolDeviceError,
	TremolProtocolError,
	TremolProtocolNotVerified,
	TremolTimeoutError,
)
from tremol_fiscalization.utils.exceptions import TremolValidationError
from tremol_fiscalization.utils.security import sanitize_payload, validate_safe_url

DEFAULT_TIMEOUTS = (5, 30)
MAX_TIMEOUT = 120
MAX_RESPONSE_BYTES = 1_048_576

_REFERENCE_ALLOWED = re.compile(r"[^A-Za-z0-9]")


def _bounded_int(value, default: int, *, lo: int, hi: int, label: str) -> int:
	if value in (None, ""):
		return default
	try:
		n = int(value)
	except (TypeError, ValueError) as exc:
		raise TremolValidationError(f"{label} must be an integer.") from exc
	if not lo <= n <= hi:
		raise TremolValidationError(f"{label} must be between {lo} and {hi}.")
	return n


def _read_capped(response) -> str:
	chunks: list[bytes] = []
	total = 0
	for chunk in response.iter_content(chunk_size=8192):
		if not chunk:
			continue
		total += len(chunk)
		if total > MAX_RESPONSE_BYTES:
			raise TremolProtocolError("Lab Server response exceeded the maximum allowed size.")
		chunks.append(chunk)
	return b"".join(chunks).decode("utf-8", errors="replace")


def device_reference(value: str | None) -> str:
	"""Return a TraderSystemInvNum the CU accepts (alphanumeric, max 15).

	The device rejects references containing hyphens or other punctuation with
	``Illegal command``, so ``SI-ACC-SINV-2026-00013`` becomes
	``SIACCSINV202600``.
	"""
	return _REFERENCE_ALLOWED.sub("", value or "")[:15]


@dataclass(repr=False)
class DeviceConfig:
	name: str
	company: str | None
	device_ip: str | None
	device_port: int
	device_password: str | None
	lab_server_url: str
	cu_serial_number: str | None = None
	connection_timeout: int = DEFAULT_TIMEOUTS[0]
	response_timeout: int = DEFAULT_TIMEOUTS[1]
	enabled: bool = True

	def __repr__(self) -> str:
		return (
			f"DeviceConfig(name={self.name!r}, company={self.company!r}, "
			f"device_ip={self.device_ip!r}, device_port={self.device_port!r}, "
			f"device_password='***', lab_server_url={self.lab_server_url!r})"
		)

	@classmethod
	def from_values(
		cls,
		*,
		name: str | None = None,
		company: str | None = None,
		device_ip: str | None = None,
		device_port: int | None = None,
		device_password: str | None = None,
		lab_server_url: str | None = None,
		cu_serial_number: str | None = None,
		connection_timeout: int | None = None,
		response_timeout: int | None = None,
		enabled: bool = True,
	) -> "DeviceConfig":
		"""Build a config from form values, falling back to code defaults."""
		url = validate_safe_url(lab_server_url or settings_module.DEFAULT_LAB_SERVER_URL)
		return cls(
			name=name or "",
			company=company,
			device_ip=device_ip,
			device_port=_bounded_int(device_port, 0, lo=0, hi=65535, label="Device port"),
			device_password=device_password or None,
			lab_server_url=url,
			cu_serial_number=cu_serial_number or None,
			connection_timeout=_bounded_int(
				connection_timeout,
				settings_module.DEFAULT_CONNECTION_TIMEOUT,
				lo=1,
				hi=MAX_TIMEOUT,
				label="Connection timeout",
			),
			response_timeout=_bounded_int(
				response_timeout,
				settings_module.DEFAULT_RESPONSE_TIMEOUT,
				lo=1,
				hi=MAX_TIMEOUT,
				label="Response timeout",
			),
			enabled=bool(enabled),
		)

	@classmethod
	def from_device(cls, device_name: str) -> "DeviceConfig":
		if not frappe.db.exists("Tremol TIM Device", device_name):
			raise TremolConfigurationError(f"Tremol TIM Device '{device_name}' not found.")
		device = frappe.get_doc("Tremol TIM Device", device_name)
		return cls.from_values(
			name=device.name,
			company=device.company,
			device_ip=device.device_ip,
			device_port=device.device_port,
			device_password=device.get_password("device_password", raise_exception=False),
			lab_server_url=device.lab_server_url,
			cu_serial_number=device.cu_serial_number,
			connection_timeout=device.connection_timeout,
			response_timeout=device.response_timeout,
			enabled=bool(device.enabled),
		)

	def timeout(self) -> tuple[float, float]:
		return (self.connection_timeout, self.response_timeout)


def _mask_url(url: str) -> str:
	"""Return a URL safe for logging (sensitive argument values masked)."""
	return re.sub(r"((?:device_)?password=)[^,)&]*", r"\1***", url, flags=re.IGNORECASE)


@dataclass
class TremolClient:
	config: DeviceConfig
	session: any = None

	def __init__(self, config: DeviceConfig):
		self.config = config
		self.session = requests.Session()
		self._capabilities: set[str] | None = None
		self._capabilities_verified = False
		self._registered_hs: set[str] = set()
		self.last_request_url: str | None = None
		self.last_response_raw: str | None = None

	def close(self) -> None:
		self.session.close()

	def __enter__(self) -> "TremolClient":
		return self

	def __exit__(self, *exc) -> None:
		self.close()

	def _is_html_response(self, text: str) -> bool:
		"""Detect an HTML page (e.g. the Lab Server admin UI) vs a command list."""
		html_indicators = ["<!doctype html", "<html>", "<head>", "<body>", "<title>"]
		text_lower = (text or "").lower()
		return any(indicator in text_lower for indicator in html_indicators)

	def _safe_read(self, operation: str) -> protocol.LabResponse | None:
		"""Run a read-only operation, returning ``None`` if the server cannot do it."""
		try:
			return self._command(operation)
		except (TremolProtocolNotVerified, TremolDeviceError):
			return None

	def capabilities(self, refresh: bool = False) -> tuple[set[str], bool]:
		"""Return (advertised commands, verified). Cached after the first probe."""
		if self._capabilities is not None and not refresh:
			return self._capabilities, self._capabilities_verified

		url = self.config.lab_server_url.rstrip("/") + "/"
		try:
			response = self.session.get(url, timeout=self.config.timeout(), stream=True, allow_redirects=False)
			try:
				text = _read_capped(response)
			finally:
				response.close()
		except requests.exceptions.RequestException:
			self._capabilities = set()
			self._capabilities_verified = False
			return self._capabilities, self._capabilities_verified

		if self._is_html_response(text):
			# An admin UI gives us no authoritative command list: stay unverified
			# so the protocol falls back to the best-known command name.
			self._capabilities = set()
			self._capabilities_verified = False
			return self._capabilities, self._capabilities_verified

		commands = set(re.findall(r"\b([A-Z][A-Za-z0-9_]{2,})\b", text))
		self._capabilities = commands
		self._capabilities_verified = bool(commands)
		return self._capabilities, self._capabilities_verified

	def _resolve(self, operation: str) -> str:
		capabilities, verified = self.capabilities()
		return protocol.resolve_command(operation, capabilities, verified)

	# Low level ------------------------------------------------------------
	def _command(self, operation: str, params: dict | None = None) -> protocol.LabResponse:
		command = self._resolve(operation)
		url = protocol.build_url(self.config.lab_server_url, command, params or {})
		self.last_request_url = _mask_url(url)
		try:
			response = self.session.get(url, timeout=self.config.timeout(), stream=True, allow_redirects=False)
		except requests.exceptions.ConnectTimeout as exc:
			raise TremolConnectionError(
				f"Timed out connecting to the Tremol Lab Server at {self.config.lab_server_url}. "
				"Please verify ZFPLabServer is running and reachable."
			) from exc
		except requests.exceptions.ReadTimeout as exc:
			raise TremolTimeoutError(
				"The Tremol fiscal device did not respond in time, so it is unknown whether the receipt "
				"completed. Please check the physical device/receipt and reconcile before retrying."
			) from exc
		except requests.exceptions.ConnectionError as exc:
			raise TremolConnectionError(
				f"Could not connect to the Tremol Lab Server at {self.config.lab_server_url}. "
				"Please verify the ZFPLabServer service is running and the URL is correct."
			) from exc
		except requests.exceptions.RequestException as exc:
			raise TremolProtocolError(f"Failed to communicate with the Tremol Lab Server: {exc}") from exc

		try:
			if response.status_code >= 500:
				raise TremolProtocolError(f"Lab Server returned HTTP {response.status_code}.")
			if response.status_code >= 400:
				raise TremolProtocolError(f"Lab Server rejected the request (HTTP {response.status_code}).")
			if 300 <= response.status_code < 400:
				raise TremolProtocolError("Lab Server returned an unexpected redirect.")
			raw_text = _read_capped(response)
		finally:
			response.close()

		self.last_response_raw = raw_text
		parsed = protocol.parse_response(raw_text)
		if (
			operation == "open_invoice_customer"
			and not parsed.ok
			and "illegal" in (parsed.data.get("_error") or "").lower()
		):
			detail = (parsed.data.get("_error") or "").rstrip(". ")
			parsed.data["_error"] = (
				f"{detail}. The fiscal invoice number range may be exhausted or not programmed on the "
				"CU; renew/set the invoice range with your KRA/TIMS service tool and retry."
			)
		self._debug_log(operation, command, params or {}, parsed)
		return protocol.raise_for_code(parsed)

	def _debug_log(self, operation: str, command: str, params: dict, parsed) -> None:
		try:
			ctx = settings_module.get_settings()
			if not ctx.enable_debug_logging:
				return
			frappe.logger("tremol_fiscalization").debug(
				{
					"operation": operation,
					"command": command,
					"params": sanitize_payload(params),
					"response_code": parsed.code,
					"response_data": sanitize_payload(parsed.data),
				}
			)
		except Exception:
			# Debug logging must never break fiscalization.
			pass

	# Device management ----------------------------------------------------
	def connect(self) -> protocol.LabResponse:
		if not self.config.device_ip:
			raise TremolConfigurationError("Device IP is not configured.")
		params = {"tcp": 1, "ip": self.config.device_ip, "port": self.config.device_port or 8000}
		if self.config.device_password:
			params["password"] = self.config.device_password
		return self._command("settings", params)

	def test_connection(self) -> dict:
		self.connect()
		status = self._safe_read("read_status")
		serial = self._safe_read("read_serial")
		version = self._safe_read("read_version")
		return {
			"connected": True,
			"status": status.data if status else {},
			"serial": serial.data if serial else {},
			"version": version.data if version else {},
		}

	def read_status(self) -> protocol.LabResponse:
		return self._command("read_status")

	def read_version(self) -> protocol.LabResponse:
		return self._command("read_version")

	def read_serial_and_fiscal_nums(self) -> protocol.LabResponse:
		return self._command("read_serial")

	def read_vat_rates(self) -> protocol.LabResponse:
		return self._command("read_vat_rates")

	def read_vat_number(self) -> protocol.LabResponse:
		return self._command("read_vat_number")

	def read_datetime(self) -> protocol.LabResponse:
		return self._command("read_datetime")

	def read_last_invoice_number(self) -> protocol.LabResponse:
		return self._command("read_last_invoice_number")

	def read_current_receipt_info(self) -> protocol.LabResponse:
		return self._command("read_current_receipt")

	def read_last_receipt_qr(self) -> protocol.LabResponse:
		return self._command("read_last_qr")

	# Receipt driving ------------------------------------------------------
	def open_invoice(
		self,
		trader_reference: str | None = None,
		*,
		company_name: str | None = None,
		client_pin: str | None = None,
		head_quarters: str | None = None,
		address: str | None = None,
		postal_code_city: str | None = None,
		exemption_num: str | None = None,
	) -> protocol.LabResponse:
		if company_name or client_pin:
			# KE fiscal invoice receipt carrying the customer's TIMS data.
			params = {
				"CompanyName": (company_name or "")[:30],
				"ClientPINnum": (client_pin or "")[:14],
				"HeadQuarters": (head_quarters or "")[:30],
				"Address": (address or "")[:30],
				"PostalCodeAndCity": (postal_code_city or "")[:30],
				"ExemptionNum": (exemption_num or "")[:30],
				"TraderSystemInvNum": device_reference(trader_reference),
			}
			return self._command("open_invoice_customer", params)
		params: dict = {"OptionReceiptFormat": 0}
		if trader_reference:
			params["TraderSystemInvNum"] = device_reference(trader_reference)
		return self._command("open_receipt", params)

	def add_hs_code(
		self,
		hs_code: str,
		hs_name: str,
		*,
		taxable: bool = True,
		measure_unit: str | None = None,
		vat_rate=None,
	) -> protocol.LabResponse:
		params = {
			"HS_Code": hs_code,
			"HS_Name": (hs_name or "")[:20],
			"OptionTaxable": 0 if taxable else 1,
			"MesureUnit": (measure_unit or "")[:3],
			"VAT_rate": vat_rate if vat_rate is not None else 0,
		}
		return self._command("add_hs_code", params)

	def ensure_hs_code(
		self,
		hs_code: str,
		hs_name: str,
		*,
		taxable: bool = True,
		measure_unit: str | None = None,
		vat_rate=None,
	) -> protocol.LabResponse | None:
		"""Register an HS code on the CU once per client session.

		The KE CU refuses to sell an article whose HS code is not registered
		(``Input register is zero``), so this must happen before ``SellPLU``.
		"""
		if not hs_code or hs_code in self._registered_hs:
			return None
		response = self.add_hs_code(
			hs_code,
			hs_name,
			taxable=taxable,
			measure_unit=measure_unit,
			vat_rate=vat_rate,
		)
		self._registered_hs.add(hs_code)
		return response

	def sell_item(
		self,
		name: str,
		vat_class: str,
		price,
		quantity,
		*,
		measure_unit: str | None = None,
		hs_code: str | None = None,
		hs_name: str | None = None,
		vat_rate=None,
	) -> protocol.LabResponse:
		params = {
			"NamePLU": (name or "")[:36],
			"OptionVATClass": vat_class,
			"Price": price,
			"MeasureUnit": (measure_unit or "")[:3],
			"HSCode": hs_code or "",
			"HSName": (hs_name or "")[:20],
			"VATGrRate": vat_rate if vat_rate is not None else 0,
			"Quantity": quantity,
		}
		return self._command("sell_item", params)

	def subtotal(self) -> protocol.LabResponse:
		return self._command("subtotal", {"OptionDisplay": 0})

	def payment(self, amount) -> protocol.LabResponse:
		# The KE CU protocol has no standalone payment command: the amount is
		# captured by the sale/subtotal and finalised by CloseReceipt.
		return protocol.LabResponse(code="0")

	def close_invoice(self) -> protocol.LabResponse:
		return self._command("close_receipt")

	def open_credit_note(
		self,
		original_cu_invoice_number: str,
		original_serial_number: str | None = None,
		storno_reason: str = "1",
		trader_reference: str | None = None,
		*,
		company_name: str | None = None,
		client_pin: str | None = None,
		head_quarters: str | None = None,
		address: str | None = None,
		postal_code_city: str | None = None,
		exemption_num: str | None = None,
	) -> protocol.LabResponse:
		# ``storno_reason``/``original_serial_number`` are kept for callers that
		# do not map onto this CU credit-note command, which binds the return to
		# the original CU invoice number instead.
		params = {
			"CompanyName": (company_name or "")[:30],
			"ClientPINnum": (client_pin or "")[:14],
			"HeadQuarters": (head_quarters or "")[:30],
			"Address": (address or "")[:30],
			"PostalCodeAndCity": (postal_code_city or "")[:30],
			"ExemptionNum": (exemption_num or "")[:30],
			"RelatedInvoiceNum": original_cu_invoice_number,
			"TraderSystemInvNum": device_reference(trader_reference),
		}
		return self._command("open_credit_note", params)
