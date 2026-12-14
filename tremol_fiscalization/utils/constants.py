"""Shared enums and constants for the fiscalization workflow."""

from __future__ import annotations

# Fiscalization statuses (spec section 7) ------------------------------------
STATUS_NOT_FISCALIZED = "Not Fiscalized"
STATUS_PENDING = "Pending"
STATUS_PROCESSING = "Processing"
STATUS_SUCCESS = "Success"
STATUS_FAILED = "Failed"
STATUS_UNCERTAIN = "Uncertain"
STATUS_RECONCILIATION_REQUIRED = "Reconciliation Required"

FISCAL_STATUSES = [
	STATUS_PENDING,
	STATUS_PROCESSING,
	STATUS_SUCCESS,
	STATUS_FAILED,
	STATUS_UNCERTAIN,
	STATUS_RECONCILIATION_REQUIRED,
]

# Statuses used on the Sales Invoice custom field (includes the pristine state).
INVOICE_FISCAL_STATUSES = [STATUS_NOT_FISCALIZED, *FISCAL_STATUSES]

# Statuses that must never be retried automatically.
BLOCKING_STATUSES = {
	STATUS_PROCESSING,
	STATUS_SUCCESS,
	STATUS_UNCERTAIN,
	STATUS_RECONCILIATION_REQUIRED,
}

RETRYABLE_STATUSES = {STATUS_FAILED, STATUS_PENDING}

# Transaction types ---------------------------------------------------------
TRANSACTION_INVOICE = "Invoice"
TRANSACTION_CREDIT_NOTE = "Credit Note"
TRANSACTION_TYPES = [TRANSACTION_INVOICE, TRANSACTION_CREDIT_NOTE]

# Command / transaction stages ---------------------------------------------
STAGE_PENDING = "Pending"
STAGE_PROCESSING = "Processing"
STAGE_DEVICE_COMMAND_SENT = "Device Command Sent"
STAGE_AWAITING_RESULT = "Awaiting Result"
STAGE_CONFIRMED_SUCCESS = "Confirmed Success"
STAGE_CONFIRMED_FAILURE = "Confirmed Failure"
STAGE_UNKNOWN_RESULT = "Unknown Result"

COMMAND_STAGES = [
	STAGE_PENDING,
	STAGE_PROCESSING,
	STAGE_DEVICE_COMMAND_SENT,
	STAGE_AWAITING_RESULT,
	STAGE_CONFIRMED_SUCCESS,
	STAGE_CONFIRMED_FAILURE,
	STAGE_UNKNOWN_RESULT,
]

# Reconciliation statuses ---------------------------------------------------
RECON_NOT_REQUIRED = "Not Required"
RECON_PENDING = "Pending"
RECON_RECONCILED = "Reconciled"
RECON_STATUSES = [RECON_NOT_REQUIRED, RECON_PENDING, RECON_RECONCILED]

# VAT classifications -------------------------------------------------------
VAT_STANDARD = "Standard"
VAT_ZERO_RATED = "Zero-Rated"
VAT_EXEMPT = "Exempt"
VAT_CLASSIFICATIONS = [VAT_STANDARD, VAT_ZERO_RATED, VAT_EXEMPT]

# Connection policy ---------------------------------------------------------
POLICY_EXCLUSIVE = "Exclusive Lab Server"
POLICY_SHARED = "Allow Concurrent"
CONNECTION_POLICIES = [POLICY_EXCLUSIVE, POLICY_SHARED]

# Lock / worker tuning ------------------------------------------------------
LOCK_PREFIX = "tremol_fiscalization:labserver:"
TRANSACTION_LOCK_PREFIX = "tremol_fiscalization:transaction:"
DEFAULT_LOCK_TIMEOUT = 120
DEFAULT_LOCK_WAIT = 30
