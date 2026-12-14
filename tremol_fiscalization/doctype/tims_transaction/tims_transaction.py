"""TIMS Transaction DocType."""

from __future__ import annotations

import frappe


class TimsTransaction(frappe.model.document.Document):
	"""TIMS Transaction - canonical record of fiscalization per invoice + type."""

	pass
