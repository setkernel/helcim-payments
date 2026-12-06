app_name = "helcim_payments"
app_title = "Helcim Payments"
app_publisher = "SetKernel Digital Inc."
app_description = (
	"Helcim payments for Frappe and ERPNext: card payments on Payment Requests, verified server-side"
)
app_email = "hello@setkernel.com"
app_license = "mit"

# Payment Request comes from ERPNext; the Payment Gateway framework from Frappe's payments app.
required_apps = ["frappe/erpnext", "frappe/payments"]

# Webhook receiver at /api/method/card_payment_events: Helcim refuses webhook URLs containing "Helcim", so the
# dotted path of helcim_payments.webhook.receive gets a neutral name.
override_whitelisted_methods = {"card_payment_events": "helcim_payments.webhook.receive"}

# "Refund to card via Helcim" on submitted Credit Notes.
doctype_js = {"Sales Invoice": "public/js/sales_invoice.js"}

scheduler_events = {"hourly": ["helcim_payments.tasks.reconcile_checkouts"]}
