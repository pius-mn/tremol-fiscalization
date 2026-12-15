app_name = "tremol_fiscalization"
app_title = "Tremol Fiscalization"
app_publisher = "Your Apps Ltd"
app_description = "Tremol TIMS fiscalization integration for ERPNext v16"
app_email = "info@yourapps.co.ke"
app_license = "mit"

after_install = "tremol_fiscalization.install.after_install"
after_migrate = "tremol_fiscalization.install.after_migrate"

doc_events = {
	"Sales Invoice": {
		"on_submit": "tremol_fiscalization.events.sales_invoice.on_submit",
		"on_cancel": "tremol_fiscalization.events.sales_invoice.on_cancel",
	}
}

scheduler_events = {
	"cron": {
		"*/15 * * * *": [
			"tremol_fiscalization.services.reconciliation.sweep_stuck_transactions"
		]
	}
}

doctype_js = {
	"Sales Invoice": "public/js/sales_invoice.js",
}

default_log_clearing_doctypes = {
	"TIMS Fiscalization Log": 90,
}
