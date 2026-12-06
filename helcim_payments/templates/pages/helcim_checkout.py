# Copyright (c) 2026, SetKernel Digital Inc. and contributors
# License: MIT. See LICENSE

import frappe
from frappe import _
from frappe.utils import fmt_money

from helcim_payments.api import PAYABLE_STATUSES, amount_due

no_cache = 1


def get_context(context):
	context.no_cache = 1
	name = frappe.form_dict.get("payment_request")
	if not name or not frappe.db.exists("Payment Request", name):
		frappe.redirect_to_message(
			_("Payment link not found"),
			_("This payment link is incomplete or no longer exists. Please ask the sender for a new one."),
		)
		frappe.local.flags.redirect_location = frappe.local.response.location
		raise frappe.Redirect

	pr = frappe.get_doc("Payment Request", name)
	context.payment_request = pr.name
	context.already_paid = pr.status == "Paid"
	context.payable = pr.docstatus == 1 and pr.status in PAYABLE_STATUSES
	context.company = pr.company
	context.payer_name = pr.party_name if pr.get("party_name") else pr.party
	context.reference = pr.reference_name
	context.amount = fmt_money(amount_due(pr), currency=pr.currency)
	context.title = _("Pay {0}").format(pr.company)
