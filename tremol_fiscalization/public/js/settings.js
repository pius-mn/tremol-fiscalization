frappe.ui.form.on("Tremol Settings", {
	refresh(frm) {
		frm.add_custom_button("Save Settings", () => {
			frm.save();
		});
	},
});
