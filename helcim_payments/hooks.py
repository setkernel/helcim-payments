app_name = "helcim_payments"
app_title = "Helcim Payments"
app_publisher = "SetKernel Digital Inc."
app_description = (
	"Helcim payments for Frappe and ERPNext: card and bank payments on Payment Requests, verified server-side"
)
app_email = "hello@setkernel.com"
app_license = "mit"

# Payment Request comes from ERPNext; the Payment Gateway framework from Frappe's payments app.
required_apps = ["frappe/erpnext", "frappe/payments"]
