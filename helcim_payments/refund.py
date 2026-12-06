# Copyright (c) 2026, SetKernel Digital Inc. and contributors
# License: MIT. See LICENSE
"""Refund a submitted Credit Note to the card that paid the original invoice.

Helcim decides the kind of refund (devdocs.helcim.com/docs/available-payment-types-and-methods-through-helcimpayjs):
a reverse cancels the whole payment while its card batch is open (same day, no fee); a refund, full or partial,
needs the batch closed. The refund is logged and committed as soon as Helcim approves it, then the return Payment
Entry is made the standard way (get_payment_entry against the Credit Note). If that entry fails, the money has still
gone back, and the message says which Helcim transaction to record.
"""

import json
import uuid

import frappe
from frappe import _
from frappe.integrations.utils import create_request_log
from frappe.utils import flt, fmt_money, get_url, nowdate

from helcim_payments.api import PAYMENT
from helcim_payments.helcim_client import HelcimError
from helcim_payments.helcim_payments.doctype.helcim_settings.helcim_settings import get_settings_for_gateway
from helcim_payments.verify import is_approved, refund_action

REFUND_ROLES = ("Accounts Manager", "System Manager")
REFUND_KINDS = ("Refund", "Reverse")


def _credit_note(name: str):
	frappe.only_for(REFUND_ROLES)
	note = frappe.get_doc("Sales Invoice", name)
	note.check_permission("submit")
	if not (note.docstatus == 1 and note.is_return and note.return_against):
		frappe.throw(
			_("Only a submitted Credit Note (a return against an invoice) can be refunded to a card.")
		)
	amount = flt(-note.outstanding_amount, 2)
	if amount <= 0:
		frappe.throw(_("Nothing is left to refund on {0}.").format(name))
	return note, amount


def _card_payments(invoice: str) -> list[dict]:
	"""Helcim payments recorded against the original invoice: Payment Request, gateway account, transaction id."""
	requests = frappe.get_all(
		"Payment Request",
		filters={
			"reference_doctype": "Sales Invoice",
			"reference_name": invoice,
			"docstatus": 1,
			"status": "Paid",
			"payment_gateway": ("like", "Helcim-%"),
		},
		fields=["name", "payment_gateway", "payment_account"],
	)
	payments = []
	for pr in requests:
		for txn_id in frappe.get_all(
			"Integration Request",
			filters={
				"integration_request_service": "Helcim",
				"request_description": PAYMENT,
				"status": "Completed",
				"reference_doctype": "Payment Request",
				"reference_docname": pr.name,
			},
			pluck="request_id",
		):
			payments.append({**pr, "transaction_id": txn_id})
	return payments


def _refunded(transaction_id: str) -> float:
	total = 0.0
	for data in frappe.get_all(
		"Integration Request",
		filters={
			"integration_request_service": "Helcim",
			"request_description": ("in", REFUND_KINDS),
			"status": "Completed",
		},
		pluck="data",
	):
		row = json.loads(data or "{}")
		if str(row.get("original_transaction_id")) == str(transaction_id):
			total += flt(row.get("amount"))
	return total


def _plan(note, amount: float) -> dict:
	payments = _card_payments(note.return_against)
	if not payments:
		frappe.throw(_("{0} was not paid by card through Helcim.").format(note.return_against))
	reasons = []
	for payment in payments:
		client = get_settings_for_gateway(payment["payment_gateway"]).client()
		try:
			txn = client.get_card_transaction(payment["transaction_id"])
			batch = client.get_card_batch(txn.get("cardBatchId"))
		except (HelcimError, ValueError, TypeError) as e:
			frappe.throw(_("Helcim could not be reached: {0}").format(str(e)))
		if str(txn.get("currency") or "").upper() != note.currency.upper():
			reasons.append(
				_("transaction {0} is in {1}").format(payment["transaction_id"], txn.get("currency"))
			)
			continue
		action, why = refund_action(
			amount, txn.get("amount"), _refunded(payment["transaction_id"]), bool(batch.get("closed"))
		)
		if action:
			return {**payment, "action": action, "client": client, "txn": txn}
		reasons.append(why)
	frappe.throw(
		_("Helcim cannot refund {0} to the card: {1}.").format(
			fmt_money(amount, currency=note.currency), "; ".join(reasons)
		)
	)


@frappe.whitelist()
def preview_refund(credit_note: str) -> dict:
	note, amount = _credit_note(credit_note)
	plan = _plan(note, amount)
	txn = plan["txn"]
	return {
		"amount": amount,
		"currency": note.currency,
		"kind": plan["action"],
		"card": f"{txn.get('cardType') or ''} {str(txn.get('cardNumber') or '')[-4:]}".strip(),
		"transaction_id": plan["transaction_id"],
	}


@frappe.whitelist(methods=["POST"])
def refund_credit_note(credit_note: str) -> dict:
	note, amount = _credit_note(credit_note)
	frappe.db.get_value("Sales Invoice", note.name, "name", for_update=True)
	if frappe.db.exists(
		"Integration Request",
		{
			"integration_request_service": "Helcim",
			"request_description": ("in", REFUND_KINDS),
			"status": "Completed",
			"reference_doctype": "Sales Invoice",
			"reference_docname": note.name,
		},
	):
		frappe.throw(
			_("{0} was already refunded through Helcim. Record its Payment Entry if it is missing.").format(
				note.name
			)
		)
	plan = _plan(note, amount)
	# Same key for the same refund, so a repeat within Helcim's five-minute window returns the first result.
	key = str(
		uuid.uuid5(uuid.NAMESPACE_URL, f"{get_url()}|{note.name}|{plan['transaction_id']}|{amount:.2f}")
	)
	ip = frappe.local.request_ip or "127.0.0.1"
	try:
		if plan["action"] == "reverse":
			result = plan["client"].reverse(plan["transaction_id"], ip, key)
		else:
			result = plan["client"].refund(plan["transaction_id"], amount, ip, key)
	except HelcimError as e:
		frappe.throw(_("Helcim did not refund the payment: {0}").format(str(e)))

	kind = plan["action"].title()
	log = create_request_log(
		{
			"credit_note": note.name,
			"original_transaction_id": plan["transaction_id"],
			"amount": amount,
			"currency": note.currency,
			"status": result.get("status"),
		},
		service_name="Helcim",
		request_description=kind,
		request_id=str(result.get("transactionId") or ""),
		reference_doctype="Sales Invoice",
		reference_docname=note.name,
	)
	if not is_approved(result):
		log.db_set({"status": "Failed", "error": str(result.get("errors") or result.get("status"))})
		# keep the declined attempt in the log; the request below raises
		frappe.db.commit()  # nosemgrep
		frappe.throw(
			_("Helcim declined the refund: {0}").format(result.get("errors") or result.get("status"))
		)
	log.db_set("status", "Completed")
	# money has moved: the log must survive a Payment Entry failure below
	frappe.db.commit()  # nosemgrep

	try:
		from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry

		entry = get_payment_entry("Sales Invoice", note.name, bank_account=plan["payment_account"])
		entry.reference_no = str(result.get("transactionId"))
		entry.reference_date = nowdate()
		entry.remarks = _("Helcim {0} {1} of transaction {2}").format(
			kind.lower(), result.get("transactionId"), plan["transaction_id"]
		)
		entry.insert()
		entry.submit()
	except Exception:
		frappe.db.rollback()
		frappe.log_error(title="Helcim refund recorded without Payment Entry", message=note.name)
		return {
			"kind": kind,
			"transaction_id": result.get("transactionId"),
			"payment_entry": None,
			"message": _(
				"Helcim refunded {0}, transaction {1}, but the Payment Entry could not be created. Create it against {2} with that reference."
			).format(fmt_money(amount, currency=note.currency), result.get("transactionId"), note.name),
		}
	return {"kind": kind, "transaction_id": result.get("transactionId"), "payment_entry": entry.name}
