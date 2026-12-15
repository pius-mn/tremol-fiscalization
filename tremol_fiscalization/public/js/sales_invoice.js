frappe.ui.form.on("Sales Invoice", {
	refresh(frm) {
		// Hide "Fiscalize with TIMS" once successfully fiscalized (invoice or
		// credit note). Uncertain/Processing docs are handled server-side.
		if (frm.doc.docstatus !== 1 || frm.doc.custom_fiscal_status === "Success") {
			return;
		}
		frm.add_custom_button(__("Fiscalize with TIMS"), () => {
			frappe.call({
				method: "tremol_fiscalization.api.fiscalize",
				args: {
					invoice: frm.doc.name,
				},
				freeze: true,
				freeze_message: __("Fiscalizing invoice with TIMS..."),
				callback(r) {
					if (r.message && r.message.status === "success") {
						frm.refresh();
						frappe.msgprint(__("Invoice fiscalized successfully"));
					}
				},
			});
		});
	},
});
