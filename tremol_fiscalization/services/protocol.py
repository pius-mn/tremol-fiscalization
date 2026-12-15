"""Tremol ZFPLabServer HTTP protocol primitives.

Confirmed against Tremol's published documentation:

* The Lab Server exposes HTTP GET commands: ``http://host:4444/Command(arg=value,...)``.
* ``/settings(tcp=1,ip=...,port=...,password=...)`` selects the device connection
  (this is server-level state, hence the whole server is locked during use).
* Successful responses are XML ``<Res Code="0">...</Res>``. Any other ``Code`` is a
  device error; an HTTP 200 alone never proves fiscalization success.
* The exact G03/KRA command/parameter surface is discovered at runtime from the
  server's ``/`` command listing; unknown commands raise ``TremolProtocolNotVerified``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import quote

from tremol_fiscalization.utils.exceptions import (
	TremolDeviceError,
	TremolProtocolError,
	TremolProtocolNotVerified,
)

# Logical operation -> candidate command names, in preference order.
#
# These are the command names exposed by the ZFP Lab Server for the Kenya
# (KE CU) definitions (XML/ in ZFPLABServerLinux). Notably there is no separate
# ``Payment`` command in this protocol: the amount is captured by the sale /
# subtotal and the receipt is finalised by ``CloseReceipt``.
COMMAND_CANDIDATES: dict[str, tuple[str, ...]] = {
	"settings": ("settings",),
	"read_status": ("ReadStatus",),
	"read_version": ("ReadVersion",),
	"read_serial": ("ReadCUnumbers",),
	"read_vat_number": ("ReadCUnumbers",),
	"read_vat_rates": ("ReadVATrates",),
	"read_diagnostics": ("ReadDiagnostics",),
	"read_datetime": ("ReadDateTime",),
	"read_last_invoice_number": ("ReadCUinvoiceNumber", "ReadLastAndTotalReceiptNum"),
	"open_receipt": ("OpenReceipt",),
	"open_invoice_customer": ("OpenInvoiceWithFreeCustomerData",),
	"add_hs_code": ("AddNewHScode",),
	"prog_hs_code": ("ProgHScode",),
	"sell_item": ("SellPLUfromExtDB", "SellPLUfromExtDB_HS"),
	"subtotal": ("Subtotal",),
	"close_receipt": ("CloseReceipt",),
	"cancel_receipt": ("CancelReceipt",),
	"open_credit_note": ("OpenCreditNoteWithFreeCustomerData",),
	"read_current_receipt": ("ReadCurrentReceiptInfo",),
	"read_last_qr": ("InfoLastReceiptDuplicate",),
}

# Commands that must be present before attempting a fiscal invoice.
REQUIRED_FOR_INVOICE = ("open_receipt", "sell_item", "subtotal", "close_receipt")

# Published device/command error codes (subset, extensible) -------------------
DEVICE_ERRORS: dict[str, str] = {
	"E401": "Invalid command syntax sent to the fiscal device.",
	"E402": "Unsupported or invalid command for the fiscal device.",
	"E403": "Fiscal device input limit exceeded (register overflow).",
	"E404": "Fiscal device already has an open receipt or rejected the command sequence. Cancel any open receipt on the device and try again.",
	"E405": "Fiscal device preconditions were not met (insufficient conditions).",
	"E406": "Payment amount does not match the receipt total on the fiscal device.",
	"E408": "Incorrect device password configured for the Tremol device.",
	"E301": "Fiscal printer is out of paper or has a printer error. Check the paper roll and cover.",
	"E103": "Fiscal device clock failure or invalid date and time.",
	"E299": "Fiscal memory hardware failure on the Tremol device.",
	"E502": "24-hour fiscal block active: print a daily Z report on the Tremol device before issuing new receipts.",
	"E304": "Fiscal printer thermal head is overheated. Wait for it to cool down and try again.",
	"E206": "Electronic journal is full on the fiscal device.",
	# ZFP Lab Server / CU protocol codes (see protocol_description_KE).
	"10": "The Lab Server does not recognise this command for the loaded device definitions.",
	"11": "A required command argument is missing for the fiscal device.",
	"12": "A command argument value is invalid for the fiscal device.",
	"40": "The fiscal device rejected the command.",
	"53": "The Lab Server connection is not initialised; run the settings() command first.",
}


@dataclass
class LabResponse:
	code: str
	data: dict[str, str] = field(default_factory=dict)
	raw: str = ""

	@property
	def ok(self) -> bool:
		return str(self.code).strip() in ("0", "0.0", "")

	def error_message(self) -> str:
		code = str(self.code)
		# Prefer the message the device/server actually returned.
		detail = self.data.get("_error") if self.data else None
		if detail:
			return f"Tremol fiscal device error ({code}): {detail}"
		known = DEVICE_ERRORS.get(code)
		if known:
			return f"Tremol fiscal device error ({code}): {known}"
		return f"Tremol fiscal device rejected the request (error code {code})."


def build_query(params: dict) -> str:
	"""Encode ``name=value`` pairs into a ZFPLabServer argument list."""
	parts = []
	for key, value in params.items():
		if value is None:
			continue
		encoded = quote(str(value), safe="")
		parts.append(f"{key}={encoded}")
	return ",".join(parts)


def build_url(base_url: str, command: str, params: dict | None = None) -> str:
	base = base_url.rstrip("/")
	query = build_query(params or {})
	return f"{base}/{command}({query})" if query else f"{base}/{command}()"


def parse_response(raw: str) -> LabResponse:
	"""Parse an XML ``<Res>`` response, tolerating a few server variations."""
	if raw is None:
		raise TremolProtocolError("Empty response from Lab Server.")
	text = raw.decode("utf-8", errors="replace") if isinstance(raw, (bytes, bytearray)) else str(raw)
	text = text.strip()
	if not text:
		raise TremolProtocolError("Empty response from Lab Server.")
	if "<!doctype" in text.lower():
		raise TremolProtocolError("Lab Server response contains a DOCTYPE declaration; refusing to parse.")

	# Fast path: some servers answer a bare status code.
	if re.fullmatch(r"[-+]?\d+(\.\d+)?", text):
		return LabResponse(code=text, raw=text)

	try:
		from xml.etree import ElementTree as ET

		root = ET.fromstring(text)
		code = root.attrib.get("Code", root.attrib.get("code", ""))
		data: dict[str, str] = {}
		for child in root:
			tag = child.tag.split("}")[-1]
			name = child.attrib.get("Name")
			if name is not None:
				# Real ZFP responses look like <Res Name="InvoiceNum" Value="..."/>
				value = child.attrib.get("Value")
				if value is None:
					value = (child.text or "").strip()
			else:
				# Simpler responses use the tag as the field name.
				key = tag
				value = (child.text or "").strip() or (child.attrib.get("Value") or "").strip()
				data[key] = value.strip()
				continue
			data[name] = (value or "").strip()

		# Surface the server/device error detail so messages are actionable.
		for node in root.iter():
			if node.tag.split("}")[-1] == "Err":
				message = ""
				for sub in node:
					if sub.tag.split("}")[-1] == "Message":
						message = (sub.text or "").strip()
						break
				data["_error"] = message
				data["_error_type"] = node.attrib.get("Type", "")
				data["_error_source"] = node.attrib.get("Source", "")
				break

		return LabResponse(code=code, data=data, raw=text)
	except Exception:
		pass

	# Tolerant fallback: pull a Code attribute out of loosely-formed XML.
	match = re.search(r'Code\s*=\s*"([^"]*)"', text)
	if match:
		data = {m.group(1): (m.group(2) or "").strip() for m in re.finditer(r"<(\w+)>([^<]*)</\1>", text)}
		for name, value in re.findall(r'<Res\s+[^>]*Name="([^"]*)"[^>]*Value="([^"]*)"', text):
			data[name] = value.strip()
		err = re.search(r'<Message>([^<]*)</Message>', text)
		if err:
			data["_error"] = err.group(1).strip()
		return LabResponse(code=match.group(1), data=data, raw=text)

	raise TremolProtocolError(f"Unrecognised Lab Server response: {text[:200]}")


def raise_for_code(response: LabResponse) -> LabResponse:
	if not response.ok:
		raise TremolDeviceError(
			response.error_message(),
			code=str(response.code),
		)
	return response


def resolve_command(operation: str, capabilities: set[str], verified: bool) -> str:
	"""Pick the command name for an operation, honouring the capability probe."""
	candidates = COMMAND_CANDIDATES.get(operation)
	if not candidates:
		raise TremolProtocolNotVerified(f"Unknown operation '{operation}'.")

	if verified:
		for candidate in candidates:
			if candidate in capabilities:
				return candidate
		raise TremolProtocolNotVerified(
			f"Lab Server does not expose a supported command for '{operation}' "
			f"(tried: {', '.join(candidates)})."
		)

	# Capabilities unavailable: use the best-known candidate but remain explicit.
	return candidates[0]
