"""Structured exception hierarchy for the fiscalization integration.

The distinction between a confirmed failure and an uncertain result is
critical: uncertain results must never trigger an automatic retry.
"""

from __future__ import annotations


class TremolError(Exception):
	"""Base class for all Tremol integration errors."""

	error_code = "TREMOL_ERROR"


class TremolConfigurationError(TremolError):
	error_code = "TREMOL_CONFIG"


class TremolValidationError(TremolError):
	error_code = "TREMOL_VALIDATION"


class TremolProtocolNotVerified(TremolError):
	"""Raised when the connected Lab Server lacks a required command.

	We refuse to fabricate a fiscalization rather than guess the wire contract.
	"""

	error_code = "TREMOL_PROTOCOL_UNVERIFIED"


class TremolConnectionError(TremolError):
	"""Connection could not be established; no fiscal command was sent."""

	error_code = "TREMOL_CONNECTION"


class TremolTimeoutError(TremolError):
	"""A request timed out. Whether the device completed is unknown."""

	error_code = "TREMOL_TIMEOUT"


class TremolProtocolError(TremolError):
	"""Malformed or unexpected response from the Lab Server."""

	error_code = "TREMOL_PROTOCOL"


class TremolDeviceError(TremolError):
	"""Device returned a confirmed error code."""

	error_code = "TREMOL_DEVICE"

	def __init__(self, message: str, code: str | None = None, status: str | None = None):
		super().__init__(message)
		self.device_code = code or "UNKNOWN"
		self.status = status


class TremolUncertain(TremolError):
	"""The device may have completed the fiscal transaction."""

	error_code = "TREMOL_UNCERTAIN"


class TremolDuplicateTransaction(TremolError):
	error_code = "TREMOL_DUPLICATE"


class TremolLockError(TremolError):
	error_code = "TREMOL_LOCK"


def format_user_error(exc: Exception) -> str:
	"""Return a clear, actionable error message suitable for Desk users."""
	raw = str(exc).strip() if exc is not None else ""

	if isinstance(exc, TremolConnectionError):
		return raw or (
			"Could not reach the Tremol Lab Server. Please verify the Lab Server service is running "
			"and the device network settings are correct."
		)
	if isinstance(exc, TremolTimeoutError):
		return raw or (
			"The Tremol fiscal device did not respond in time, so it is unknown whether the receipt "
			"completed. Please check the physical device before retrying."
		)
	if isinstance(exc, TremolUncertain):
		return (
			raw
			or "The fiscalization outcome on the Tremol device is uncertain. "
			"Check the physical device/receipt and reconcile the TIMS Transaction before retrying."
		)
	if isinstance(exc, TremolDeviceError):
		if raw and not raw.startswith("Device returned code"):
			return raw
		return (
			f"The Tremol fiscal device rejected the receipt (error code {exc.device_code}). "
			"Please check the device status, paper, and daily Z-report, then try again."
		)
	if isinstance(exc, TremolProtocolNotVerified):
		return (
			"The connected Tremol Lab Server does not support a required fiscal command. "
			"Verify the ZFPLabServer version or run 'Probe Capabilities' on the Tremol TIM Device."
			+ (f" ({raw})" if raw else "")
		)
	if isinstance(exc, TremolProtocolError):
		return (
			"Received an unexpected or invalid response from the Tremol Lab Server. "
			"Please check the Lab Server and fiscal device connection."
			+ (f" ({raw})" if raw else "")
		)
	if isinstance(exc, TremolLockError):
		return (
			raw
			or "Another fiscalization is currently using this Tremol device. "
			"Please wait a moment and try again."
		)
	if isinstance(exc, TremolConfigurationError):
		return raw or (
			"Tremol fiscalization is not properly configured. "
			"Please check the device settings, Lab Server URL, and company configuration."
		)
	if isinstance(exc, TremolError):
		return raw or "TIMS fiscalization failed due to a configuration or validation error."

	if raw and raw != "None":
		return f"Unexpected TIMS fiscalization error: {raw}"
	return (
		f"An unexpected error ({type(exc).__name__}) occurred during TIMS fiscalization. "
		"Please check the Error Log for details."
	)
