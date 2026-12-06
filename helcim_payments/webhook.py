# Copyright (c) 2026, SetKernel Digital Inc. and contributors
# License: MIT. See LICENSE
"""Helcim webhook receiver at /payment-events?account=<Helcim Settings name>.

Helcim refuses webhook URLs that contain "Helcim" (devdocs.helcim.com/docs/webhooks), which rules out
/api/method/helcim_payments..., so the endpoint is a page renderer (Frappe's page_renderer hook) on a neutral path.
Frappe commits after POST requests; a failure returns 5xx and Helcim retries for up to 10 hours.
"""

import json

import frappe
from frappe.website.page_renderers.base_renderer import BaseRenderer
from werkzeug.wrappers import Response

from helcim_payments.verify import is_approved, verify_webhook

WEBHOOK_ROUTE = "payment-events"


class WebhookRenderer(BaseRenderer):
	def can_render(self):
		return self.path == WEBHOOK_ROUTE

	def render(self):
		if frappe.request.method != "POST":
			return Response(status=405)
		try:
			result = handle(frappe.request.args.get("account"))
		except frappe.PermissionError:
			return Response(status=401)
		return Response(json.dumps(result), status=200, mimetype="application/json")


def handle(account: str | None) -> dict:
	from helcim_payments.api import complete_payment

	if not account or not frappe.db.exists("Helcim Settings", account):
		raise frappe.PermissionError
	settings = frappe.get_doc("Helcim Settings", account)
	headers = frappe.request.headers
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
