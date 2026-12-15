// Repair saved list views that still reference removed log fields.

const REMOVED_SORT_FIELDS = new Set([
	"timestamp",
	"sales_invoice",
	"command",
	"request_url",
	"request_payload",
	"response_payload",
]);

frappe.listview_settings["TIMS Fiscalization Log"] = {
	onload(listview) {
		if (!REMOVED_SORT_FIELDS.has(listview.sort_by)) {
			return;
		}
		listview.sort_by = "creation";
		listview.sort_order = "desc";
		frappe.model.user_settings.save(listview.doctype, "List", {
			sort_by: "creation",
			sort_order: "desc",
		});
	},
};
