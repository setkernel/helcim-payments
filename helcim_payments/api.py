# Copyright (c) 2026, SetKernel Digital Inc. and contributors
# License: MIT. See LICENSE
"""Checkout endpoints for Helcim payments on Payment Requests.

The flow never trusts the browser for money: the amount and currency come from the Payment Request, the
HelcimPay.js result must carry Helcim's hash, and the payment is recorded only after Helcim's own transaction
record (fetched server-side) matches the request. Webhooks (webhook.py) reach the same check for tabs that closed early.
"""

import frappe
from frappe import _
from frappe.integrations.utils import create_request_log
from frappe.utils import flt

from helcim_payments.helcim_client import HelcimError
from helcim_payments.helcim_payments.doctype.helcim_settings.helcim_settings import get_settings_for_gateway
from helcim_payments.verify import (
	paying_transaction,
	split_event_message,
	transaction_problem,
	verify_response_hash,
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


def invoice_fields(client, pr, amount: float) -> dict:
	"""Tie the checkout to a Helcim invoice numbered after the Payment Request.

	Helcim's top-level ``invoiceNumber`` only links an invoice that already exists in Helcim; ``invoiceRequest``
	creates one on a successful payment, and its line items must add up to the amount
	(devdocs.helcim.com/docs/managing-customers-and-invoices-through-helcimpayjs).
	"""
	if client.invoice_exists(pr.name):
		return {"invoiceNumber": pr.name}
	description = f"Payment Request {pr.name}"
	if pr.reference_doctype and pr.reference_name:
		description = f"{pr.reference_doctype} {pr.reference_name}"
	return {
		"invoiceRequest": {
			"invoiceNumber": pr.name,
			"lineItems": [{"description": description, "quantity": 1, "price": amount, "total": amount}],
		}
	}


# Guest checkout: payers have no site account. Only a submitted, unpaid Payment Request can start one.
@frappe.whitelist(allow_guest=True, methods=["POST"])  # nosemgrep
def initialize(payment_request: str) -> dict:
	pr = payable_request(payment_request)
	settings = get_settings_for_gateway(pr.payment_gateway)
	settings.validate_transaction_currency(pr.currency)
	amount = amount_due(pr)
	client = settings.client()
	try:
		# A payment Helcim approved but this site never recorded (closed tab, no webhook) must not be charged twice.
		paid = paying_transaction(client.find_card_transactions(pr.name), pr.name, amount, pr.currency)
		if paid:
			return complete_payment(pr.name, paid.get("transactionId"))
		resp = client.initialize_checkout(
			paymentType="purchase",
			amount=amount,
			currency=pr.currency,
			paymentMethod="cc",  # bank (ACH) payments settle later and need their own confirmation path
			**invoice_fields(client, pr, amount),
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
def confirm(payment_request: str, checkout_token: str, event_message: str) -> dict:
	try:
		data, received_hash = split_event_message(event_message)
	except ValueError:
		frappe.throw(_("The payment result could not be read."))
	entry = frappe.cache.get_value(_cache_key(checkout_token))
	if entry:
		if entry["payment_request"] != payment_request or not verify_response_hash(
			data, entry["secret"], received_hash
		):
			frappe.log_error(
				title="Helcim result failed hash check", message=f"Payment Request {payment_request}"
			)
			frappe.throw(_("The payment result could not be verified."))
	# Without the cached secret (cache cleared or expired) the hash cannot be checked, but nothing is recorded on the
	# browser's word either way: complete_payment fetches the transaction from Helcim and checks it in full.
	result = complete_payment(payment_request, data.get("transactionId"))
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
