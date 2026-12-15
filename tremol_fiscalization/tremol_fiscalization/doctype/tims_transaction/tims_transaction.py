# Copyright (c) 2026, Your Apps Ltd and contributors
# For license information, please see license.txt

from frappe.model.document import Document

from tremol_fiscalization.utils.constants import TRANSACTION_CREDIT_NOTE


class TIMSTransaction(Document):
	def autoname(self):
		if not self.sales_invoice:
			return
		prefix = (
			"TIMS-CREDIT"
			if self.transaction_type == TRANSACTION_CREDIT_NOTE
			else "TIMS-INVOICE"
		)
		self.name = f"{prefix}-{self.sales_invoice}"
