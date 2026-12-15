// Copyright (c) 2026, Your Apps Ltd and contributors
// For license information, please see license.txt

frappe.ui.form.on("Tremol TIM Device", {
	refresh(frm) {
		if (!frm.is_new()) {
			frm.add_custom_button(__("Test Connection"), () => test_saved_device(frm));
		} else if (frm.doc.device_ip) {
			schedule_new_device_test(frm, 300);
		}
	},
	device_ip(frm) {
		schedule_new_device_test(frm);
	},
	device_port(frm) {
		schedule_new_device_test(frm);
	},
	lab_server_url(frm) {
		schedule_new_device_test(frm);
	},
	device_password(frm) {
		schedule_new_device_test(frm);
	},
});

function get_device_password(frm) {
	const password = frm.doc.device_password;
	if (!password || /^\*+$/.test(password)) {
		return null;
	}
	return password;
}

function schedule_new_device_test(frm, delay = 600) {
	if (!frm.is_new()) {
		return;
	}
	clearTimeout(frm.__tremol_test_timer);
	frm.__tremol_test_timer = setTimeout(() => run_new_device_test(frm), delay);
}

function run_new_device_test(frm) {
	if (!frm.is_new() || !(frm.doc.device_ip || "").trim()) {
		return;
	}
	if (frm.__tremol_testing) {
		frm.__tremol_test_pending = true;
		return;
	}

	frm.__tremol_testing = true;
	frappe
		.call({
			method: "tremol_fiscalization.api.test_device_connection",
			args: {
				device_ip: (frm.doc.device_ip || "").trim(),
				device_port: frm.doc.device_port || null,
				lab_server_url: frm.doc.lab_server_url || null,
				device_password: get_device_password(frm),
				connection_timeout: frm.doc.connection_timeout || null,
				response_timeout: frm.doc.response_timeout || null,
			},
			freeze: true,
			freeze_message: __("Testing device connection..."),
		})
		.then((response) => {
			const data = response.message || {};
			const device_serial = data.device_cu_serial_number;
			const existing_serial = frm.doc.cu_serial_number;

			frm.set_value("last_connection_status", "Connected");
			frm.set_value("last_seen", frappe.datetime.now_datetime());
			if (device_serial && !existing_serial) {
				frm.set_value("cu_serial_number", device_serial);
			}

			if (device_serial && existing_serial && device_serial !== existing_serial) {
				frappe.msgprint({
					title: __("CU Serial Mismatch"),
					message: __(
						"The device reports CU serial {0}, but this record has {1}. The existing value was kept.",
						[device_serial.bold(), existing_serial.bold()]
					),
					indicator: "orange",
				});
			} else if (device_serial) {
				frappe.show_alert({
					message: __("Connected. CU serial: {0}", [device_serial.bold()]),
					indicator: "green",
				});
			} else {
				frappe.show_alert({ message: __("Connected to device."), indicator: "green" });
			}
		})
		.catch(() => {
			frm.set_value("last_connection_status", "Failed");
			frm.set_value("last_seen", frappe.datetime.now_datetime());
		})
		.finally(() => {
			frm.__tremol_testing = false;
			if (frm.__tremol_test_pending) {
				frm.__tremol_test_pending = false;
				schedule_new_device_test(frm, 300);
			}
		});
}

function test_saved_device(frm) {
	if (frm.__tremol_testing) {
		return;
	}

	frm.__tremol_testing = true;
	frappe
		.call({
			method: "tremol_fiscalization.api.test_device",
			args: { device: frm.doc.name },
			freeze: true,
			freeze_message: __("Testing device connection..."),
		})
		.then((response) => {
			const data = response.message || {};
			const device_serial = data.device_cu_serial_number;
			const existing_serial = frm.doc.cu_serial_number;

			set_saved_connection_state(frm, "Connected", device_serial, existing_serial);

			if (data.cu_serial_mismatch) {
				frappe.msgprint({
					title: __("CU Serial Mismatch"),
					message: __(
						"The device reports CU serial {0}, but this record has {1}. The existing value was kept.",
						[device_serial.bold(), existing_serial.bold()]
					),
					indicator: "orange",
				});
			} else if (device_serial) {
				frappe.show_alert({
					message: __("Connected. CU serial: {0}", [device_serial.bold()]),
					indicator: "green",
				});
			} else {
				frappe.show_alert({ message: __("Connected to device."), indicator: "green" });
			}
		})
		.catch(() => {
			set_saved_connection_state(frm, "Failed");
		})
		.finally(() => {
			frm.__tremol_testing = false;
		});
}

function set_saved_connection_state(frm, status, device_serial = null, existing_serial = null) {
	frm.doc.last_connection_status = status;
	frm.doc.last_seen = frappe.datetime.now_datetime();
	if (device_serial && !existing_serial) {
		frm.doc.cu_serial_number = device_serial;
	}
	frm.refresh_field("last_connection_status");
	frm.refresh_field("last_seen");
	frm.refresh_field("cu_serial_number");
}
