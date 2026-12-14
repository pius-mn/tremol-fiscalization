frappe.ui.form.on("Tremol TIM Device", {
	refresh(frm) {
		frm.add_custom_button("Test Connection", () => {
			frappe.call("tremol_fiscalization.api.test_device", {
				device: frm.doc.name,
			}).then((r) => {
				if (r.message && r.message.connected) {
					frappe.msgprint("Device connected successfully");
				} else {
					frappe.msgprint("Device connection failed");
				}
			});
		});
		frm.add_custom_button("Probe Capabilities", () => {
			frappe.call("tremol_fiscalization.api.capabilities", {
				device: frm.doc.name,
			}).then((r) => {
				if (r.message) {
					frappe.msgprint(JSON.stringify(r.message, null, 2));
				}
			});
		});
	},
});
