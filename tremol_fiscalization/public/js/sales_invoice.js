frappe.ui.form.on("Sales Invoice", {
	refresh(frm) {
		if (frm.doc.docstatus === 1) {
			frm.add_custom_button("Fiscalize with TIMS", () => {
				frappe.call("tremol_fiscalization.api.fiscalize", {
					invoice: frm.doc.name,
				}).then((r) => {
					if (r.message && r.message.status === "success") {
						frm.refresh();
						frappe.msgprint("Invoice fiscalized successfully");
					}
				});
			});
		}
	},
});
