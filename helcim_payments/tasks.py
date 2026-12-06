# Copyright (c) 2026, SetKernel Digital Inc. and contributors
# License: MIT. See LICENSE
"""Hourly check with Helcim for payments that were approved but never recorded here.

A payment can be approved while the customer's tab closes and no webhook is set up (or it failed for 10 hours).
Each checkout opened in the last week is looked up by its invoice number; an approved purchase that matches the
Payment Request is recorded through the same path as the browser and the webhook.
"""

import frappe
from frappe.utils import add_days, flt, now_datetime

from helcim_payments.api import CHECKOUT, PAYABLE_STATUSES, close_checkouts, complete_payment
from helcim_payments.helcim_client import HelcimError
from helcim_payments.helcim_payments.doctype.helcim_settings.helcim_settings import get_settings_for_gateway
from helcim_payments.verify import paying_transaction

LOOKBACK_DAYS = 7
# Helcim allows 100 calls a minute per account; each check uses one or two.
MAX_PER_RUN = 40


def reconcile_checkouts():
	names = frappe.get_all(
		"Integration Request",
		filters={
			"integration_request_service": "Helcim",
			"request_description": CHECKOUT,
			"status": "Queued",
			"creation": (">=", add_days(now_datetime(), -LOOKBACK_DAYS)),
		},
		pluck="reference_docname",
		order_by="creation desc",
	)
	for name in list(dict.fromkeys(names))[:MAX_PER_RUN]:
		try:
			reconcile(name)
		except HelcimError as e:
			frappe.db.rollback()
			frappe.log_error(title="Helcim hourly check failed", message=f"Payment Request {name}: {e}")
			if e.status_code in (401, 403):
				break  # the token cannot read transactions; every other request would fail the same way
		except Exception:
			frappe.db.rollback()
			frappe.log_error(title="Helcim hourly check failed", message=f"Payment Request {name}")


def reconcile(payment_request: str):
	pr = frappe.db.get_value(
		"Payment Request",
		payment_request,
		["docstatus", "status", "payment_gateway", "grand_total", "currency"],
		as_dict=True,
	)
	if not pr or pr.docstatus != 1 or pr.status not in PAYABLE_STATUSES:
		close_checkouts(payment_request, "Completed" if pr and pr.status == "Paid" else "Cancelled")
		# scheduled job: keep each request's outcome
		frappe.db.commit()  # nosemgrep
		return
	client = get_settings_for_gateway(pr.payment_gateway).client()
	paid = paying_transaction(
		client.find_card_transactions(payment_request), payment_request, flt(pr.grand_total, 2), pr.currency
	)
	if paid:
		complete_payment(payment_request, paid.get("transactionId"))
