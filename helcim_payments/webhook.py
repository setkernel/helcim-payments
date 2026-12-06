# Copyright (c) 2026, SetKernel Digital Inc. and contributors
# License: MIT. See LICENSE
"""Helcim webhook receiver at /api/method/card_payment_events?account=<Helcim Settings name>.

Helcim refuses webhook URLs that contain "Helcim" (devdocs.helcim.com/docs/webhooks), so the dotted path
/api/method/helcim_payments.webhook.receive cannot be used. hooks.py maps the neutral name card_payment_events to this
function through Frappe's override_whitelisted_methods hook; the request takes Frappe's normal API path (v1 and v2).
A failure returns a non-2xx status and Helcim retries for up to 10 hours.
"""

import json

import frappe

from helcim_payments.verify import is_approved, verify_webhook

WEBHOOK_METHOD = "card_payment_events"


# Called by Helcim's servers, which have no session; the signature below is the authentication.
@frappe.whitelist(allow_guest=True, methods=["POST"])  # nosemgrep
def receive(**kwargs) -> dict:
	from helcim_payments.api import complete_payment

	# For a JSON body Frappe passes only the body's keys as arguments (app.make_form_dict), so the account named in
	# the webhook URL's query string is read from the request itself.
	account = frappe.request.args.get("account")
	if not account or not frappe.db.exists("Helcim Settings", account):
		raise frappe.PermissionError
	settings = frappe.get_doc("Helcim Settings", account)
	headers = frappe.request.headers
	# The signature covers the exact body Helcim sent, not the parsed arguments.
	body = frappe.request.get_data(as_text=True)
	if not verify_webhook(
		settings.get_password("webhook_verifier_token", raise_exception=False),
		headers.get("webhook-id"),
		headers.get("webhook-timestamp"),
		body,
		headers.get("webhook-signature") or "",
	):
		raise frappe.PermissionError

	event = json.loads(body or "{}")
	if event.get("type") != "cardTransaction" or not event.get("id"):
		return {"ignored": "event type"}
	txn = settings.client().get_card_transaction(event["id"])
	name = str(txn.get("invoiceNumber") or "")
	if not name or not frappe.db.exists("Payment Request", name):
		return {"ignored": "no matching payment request"}
	if frappe.db.get_value("Payment Request", name, "payment_gateway") != f"Helcim-{account}":
		return {"ignored": "another gateway"}
	if not is_approved(txn):
		return {"ignored": "not approved"}
	complete_payment(name, event["id"])
	return {"ok": True}
