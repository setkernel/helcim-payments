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
	itemized_lines,
	paying_transaction,
	split_event_message,
	transaction_problem,
	verify_response_hash,
)

CHECKOUT_TTL_SECONDS = 3600
PAYABLE_STATUSES = ("Initiated", "Requested")
# Integration Request descriptions: one per checkout opened, one per payment recorded.
CHECKOUT, PAYMENT = "Checkout", "Payment"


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


def _lookup(call, default, what: str):
	"""Run an optional Helcim lookup. A token without General read access gets 401 or 403: carry on without it."""
	try:
		return call()
	except HelcimError as e:
		if e.status_code not in (401, 403):
			raise
		frappe.log_error(title=f"Helcim token cannot read {what}", message=str(e))
		return default


def _reference_invoice(pr, amount: float):
	"""The Sales Invoice this request pays in full, or None (partial requests, orders, other currencies)."""
	if pr.reference_doctype != "Sales Invoice" or not pr.reference_name:
		return None
	invoice = frappe.get_doc("Sales Invoice", pr.reference_name)
	total = (
		invoice.grand_total
		if invoice.disable_rounded_total
		else (invoice.rounded_total or invoice.grand_total)
	)
	if invoice.currency != pr.currency or flt(total, 2) != amount:
		return None
	return invoice


def checkout_attempts(client, pr, amount: float) -> list[dict]:
	"""Invoice, customer and tax fields for the checkout, richest first.

	Helcim's top-level ``invoiceNumber`` and ``customerCode`` only link records that already exist in Helcim;
	``invoiceRequest`` and ``customerRequest`` create them on a successful payment, and invoice lines must add up to
	the amount (devdocs.helcim.com/docs/managing-customers-and-invoices-through-helcimpayjs). The tax amount,
	customer code and line items qualify business cards for lower fees (devdocs.helcim.com/docs/level-2-and-3-
	optimized-payments). If Helcim refuses the extra detail, the next, plainer attempt is used.
	"""
	invoice = _reference_invoice(pr, amount)
	richer = {}
	if invoice:
		richer["taxAmount"] = flt(invoice.total_taxes_and_charges, 2)
	if pr.party_type == "Customer" and pr.party:
		if _lookup(lambda: client.customer_exists(pr.party), False, "customers"):
			richer["customerCode"] = pr.party
		else:
			name = frappe.db.get_value("Customer", pr.party, ["customer_name", "customer_type"], as_dict=True)
			customer = {"customerCode": pr.party, "contactName": (name and name.customer_name) or pr.party}
			if name and name.customer_type == "Company":
				customer["businessName"] = name.customer_name
			richer["customerRequest"] = customer

	if _lookup(lambda: client.invoice_exists(pr.name), False, "invoices"):
		plain = {"invoiceNumber": pr.name}
		return [{**plain, **richer}, plain] if richer else [plain]

	label = (
		f"{pr.reference_doctype} {pr.reference_name}" if pr.reference_name else f"Payment Request {pr.name}"
	)
	one_line = [{"description": label, "quantity": 1, "price": amount, "total": amount}]
	attempts = []
	if invoice:
		items = [
			{
				"sku": row.item_code,
				"description": row.item_name,
				"qty": row.qty,
				"rate": row.net_rate,
				"amount": row.net_amount,
			}
			for row in invoice.items
		]
		if invoice.rounding_adjustment and not invoice.disable_rounded_total:
			# ERPNext rounds the total (1,807.99 is billed as 1,808.00); the difference is a line of its own.
			adjustment = flt(invoice.rounding_adjustment, 2)
			items.append(
				{"description": "Rounding adjustment", "qty": 1, "rate": adjustment, "amount": adjustment}
			)
		lines = itemized_lines(items, invoice.total_taxes_and_charges, amount)
		if lines:
			tax = {"amount": flt(invoice.total_taxes_and_charges, 2), "details": "Tax"}
			invoice_request = {"invoiceNumber": pr.name, "lineItems": lines, "tax": tax}
			attempts.append({"invoiceRequest": invoice_request, **richer})
	plain = {"invoiceRequest": {"invoiceNumber": pr.name, "lineItems": one_line}}
	if richer:
		attempts.append({**plain, **richer})
	attempts.append(plain)
	return attempts


def checkout_options(settings) -> dict:
	options = {}
	if settings.enable_google_pay:
		options["digitalWallet"] = {"google-pay": 1}
	if settings.brand_color:
		options["customStyling"] = {"brandColor": settings.brand_color}
	return options


def start_checkout(client, settings, pr, amount: float) -> dict:
	base = {
		"paymentType": "purchase",
		"amount": amount,
		"currency": pr.currency,
		"paymentMethod": "cc",  # bank (ACH) payments settle later and need their own confirmation path
		# The checkout link is open to anyone holding it: never show the customer's saved cards there.
		"hideExistingPaymentDetails": 1,
	}
	options = checkout_options(settings)
	plain = checkout_attempts(client, pr, amount)
	attempts = [{**options, **fields} for fields in plain]
	if options:
		attempts.append(plain[-1])  # last resort: the plainest invoice without wallet or styling options
	for i, fields in enumerate(attempts):
		try:
			return client.initialize_checkout(**base, **fields)
		except HelcimError as e:
			if e.status_code != 400 or i == len(attempts) - 1:
				raise
			frappe.log_error(title="Helcim refused checkout details, retrying with fewer", message=str(e))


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
		txns = _lookup(lambda: client.find_card_transactions(pr.name), [], "card transactions")
		paid = paying_transaction(txns, pr.name, amount, pr.currency)
		if paid:
			return complete_payment(pr.name, paid.get("transactionId"))
		resp = start_checkout(client, settings, pr, amount)
	except HelcimError:
		frappe.log_error(title="Helcim checkout could not start")
		frappe.throw(_("The payment page could not be opened. Please try again later."))
	frappe.cache.set_value(
		_cache_key(resp["checkoutToken"]),
		{"secret": resp["secretToken"], "payment_request": pr.name},
		expires_in_sec=CHECKOUT_TTL_SECONDS,
	)
	# Lets the hourly check (tasks.py) find payments Helcim approved that never reached this site.
	create_request_log(
		{"payment_request": pr.name, "amount": amount, "currency": pr.currency},
		service_name="Helcim",
		status="Queued",
		request_description=CHECKOUT,
		reference_doctype="Payment Request",
		reference_docname=pr.name,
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
		request_description=PAYMENT,
		request_id=str(transaction_id),
		reference_doctype="Payment Request",
		reference_docname=pr.name,
	)
	if problem:
		log.db_set({"status": "Failed", "error": problem}, update_modified=False)
		# Keep the failed attempt in the log even though the request below raises.
		frappe.db.commit()  # nosemgrep
		frappe.throw(_("The payment could not be matched to this request."))

	log.db_set("status", "Completed", update_modified=False)
	close_checkouts(pr.name, "Completed")
	redirect = pr.run_method("on_payment_authorized", "Completed")
	# Guest endpoint: the payment must be recorded before the response goes back.
	frappe.db.commit()  # nosemgrep
	if redirect:
		success["redirect_to"] = redirect
	return success


def close_checkouts(payment_request: str, status: str):
	frappe.db.set_value(
		"Integration Request",
		{
			"integration_request_service": "Helcim",
			"request_description": CHECKOUT,
			"reference_doctype": "Payment Request",
			"reference_docname": payment_request,
			"status": "Queued",
		},
		"status",
		status,
		update_modified=False,
	)
