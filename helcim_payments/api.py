# Copyright (c) 2026, SetKernel Digital Inc. and contributors
# License: MIT. See LICENSE
"""Checkout endpoints for Helcim payments on Payment Requests.

The flow never trusts the browser for money: the amount and currency come from the Payment Request, the
HelcimPay.js result must carry Helcim's hash, and the payment is recorded only after Helcim's own transaction
record (fetched server-side) matches the request. Webhooks reach the same check for tabs that closed early.
"""

import json

import frappe
from frappe import _
from frappe.integrations.utils import create_request_log
from frappe.utils import flt

from helcim_payments.helcim_client import HelcimError
from helcim_payments.helcim_payments.doctype.helcim_settings.helcim_settings import get_settings_for_gateway
from helcim_payments.verify import (
	split_event_message,
	transaction_problem,
	verify_response_hash,
	verify_webhook,
)

CHECKOUT_TTL_SECONDS = 3600
PAYABLE_STATUSES = ("Initiated", "Requested")  # partial payments are not supported yet


def _cache_key(checkout_token: str) -> str:
	return f"helcim_payments:checkout:{checkout_token}"


def payable_request(name: str):
	pr = frappe.get_doc("Payment Request", name)
	if pr.docstatus != 1 or pr.status not in PAYABLE_STATUSES:
		frappe.throw(_("This payment request cannot be paid online."), title=_("Not payable"))
	return pr


def amount_due(pr) -> float:
	"""The request's grand total, in the request's currency (outstanding_amount is in the party account's)."""
	return flt(pr.grand_total, 2)


# Guest checkout: payers have no site account. Only a submitted, unpaid Payment Request can start one.
@frappe.whitelist(allow_guest=True, methods=["POST"])  # nosemgrep
def initialize(payment_request: str) -> dict:
	pr = payable_request(payment_request)
	settings = get_settings_for_gateway(pr.payment_gateway)
	settings.validate_transaction_currency(pr.currency)
	try:
		resp = settings.client().initialize_checkout(
			paymentType="purchase",
			amount=amount_due(pr),
			currency=pr.currency,
			invoiceNumber=pr.name,
			paymentMethod=settings.payment_method or "cc",
		)
	except HelcimError:
		frappe.log_error(title="Helcim checkout could not start")
		frappe.throw(_("The payment page could not be opened. Please try again later."))
	frappe.cache.set_value(
		_cache_key(resp["checkoutToken"]),
		{"secret": resp["secretToken"], "payment_request": pr.name},
		expires_in_sec=CHECKOUT_TTL_SECONDS,
	)
	return {"checkout_token": resp["checkoutToken"]}


# Guest checkout: the browser reports Helcim's result; it is verified before anything is recorded.
@frappe.whitelist(allow_guest=True, methods=["POST"])  # nosemgrep
def confirm(checkout_token: str, event_message: str) -> dict:
	entry = frappe.cache.get_value(_cache_key(checkout_token))
	if not entry:
		frappe.throw(_("This checkout has expired. Please start the payment again."))
	try:
		data, received_hash = split_event_message(event_message)
	except ValueError:
		frappe.throw(_("The payment result could not be read."))
	if not verify_response_hash(data, entry["secret"], received_hash):
		frappe.log_error(
			title="Helcim result failed hash check", message=f"Payment Request {entry['payment_request']}"
		)
		frappe.throw(_("The payment result could not be verified."))
	result = complete_payment(entry["payment_request"], data.get("transactionId"))
	frappe.cache.delete_value(_cache_key(checkout_token))
	return result


def complete_payment(payment_request: str, transaction_id) -> dict:
	"""Record the payment once Helcim's transaction record matches the request. Safe to call twice."""
	if not transaction_id:
		frappe.throw(_("The payment result has no transaction."))
	frappe.db.get_value("Payment Request", payment_request, "name", for_update=True)
	pr = frappe.get_doc("Payment Request", payment_request)
	success = {
		"redirect_to": f"/payment-success?doctype=Payment Request&docname={pr.name}",
		"status": "Completed",
	}
	if pr.status == "Paid":
		return success
	if pr.docstatus != 1 or pr.status not in PAYABLE_STATUSES:
		frappe.throw(_("This payment request cannot be paid online."))

	settings = get_settings_for_gateway(pr.payment_gateway)
	try:
		txn = settings.client().get_card_transaction(transaction_id)
	except (HelcimError, ValueError):
		frappe.log_error(title="Helcim transaction lookup failed", message=f"Payment Request {pr.name}")
		frappe.throw(_("The payment could not be confirmed with Helcim yet."))

	problem = transaction_problem(txn, pr.name, amount_due(pr), pr.currency)
	log = create_request_log(
		{"payment_request": pr.name, "transaction_id": str(transaction_id), "status": txn.get("status")},
		service_name="Helcim",
		reference_doctype="Payment Request",
		reference_docname=pr.name,
	)
	if problem:
		log.db_set({"status": "Failed", "error": problem}, update_modified=False)
		# Keep the failed attempt in the log even though the request below raises.
		frappe.db.commit()  # nosemgrep
		frappe.throw(_("The payment could not be matched to this request."))

	log.db_set("status", "Completed", update_modified=False)
	redirect = pr.run_method("on_payment_authorized", "Completed")
	# Guest endpoint: the payment must be recorded before the response goes back.
	frappe.db.commit()  # nosemgrep
	if redirect:
		success["redirect_to"] = redirect
	return success


# Called by Helcim's servers, which sign each delivery; unsigned or stale calls are rejected.
@frappe.whitelist(allow_guest=True, methods=["POST"])  # nosemgrep
def webhook(account: str | None = None):
	headers = frappe.request.headers
	body = frappe.request.get_data(as_text=True)
	if not account or not frappe.db.exists("Helcim Settings", account):
		raise frappe.PermissionError
	settings = frappe.get_doc("Helcim Settings", account)
	verifier = settings.get_password("webhook_verifier_token", raise_exception=False)
	if not verify_webhook(
		verifier,
		headers.get("webhook-id"),
		headers.get("webhook-timestamp"),
		body,
		headers.get("webhook-signature") or "",
	):
		raise frappe.PermissionError

	event = json.loads(body or "{}")
	if event.get("type") != "cardTransaction" or not event.get("id"):
		return {"ignored": True}
	txn = settings.client().get_card_transaction(event["id"])
	name = str(txn.get("invoiceNumber") or "")
	if not name or not frappe.db.exists("Payment Request", name):
		return {"ignored": True}
	pr_gateway = frappe.db.get_value("Payment Request", name, "payment_gateway")
	if pr_gateway != f"Helcim-{account}":
		return {"ignored": True}
	if str(txn.get("status", "")).upper() != "APPROVED":
		return {"ignored": True}
	complete_payment(name, event["id"])
	return {"ok": True}
