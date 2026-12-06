"""Checks on what Helcim sends back. No Frappe imports, so these run and test anywhere.

- HelcimPay.js result: SHA-256 hex of the compact JSON of the response ``data`` plus the checkout's
  ``secretToken`` must equal the ``hash`` Helcim returns (devdocs.helcim.com/docs/validate-helcimpayjs).
- Webhooks: ``webhook-signature`` is ``v1,<base64 HMAC-SHA256>`` over ``{webhook-id}.{webhook-timestamp}.{body}``,
  keyed with the base64-decoded verifier token (devdocs.helcim.com/docs/webhooks).
- A transaction only pays a Payment Request when Helcim's own record is an approved purchase for that request,
  amount and currency.
"""

import base64
import hashlib
import hmac
import json
import time
from decimal import Decimal

WEBHOOK_TOLERANCE_SECONDS = 300
# Helcim's schemas say APPROVED; some of its examples show APPROVAL. Anything else never pays.
APPROVED_STATUSES = ("APPROVED", "APPROVAL")


def is_approved(txn: dict) -> bool:
	return str(txn.get("status", "")).upper() in APPROVED_STATUSES


def response_hash(data: dict, secret_token: str) -> str:
	"""Hash Helcim computes over a HelcimPay.js response ``data`` object."""
	# Compact, key order kept; ensure_ascii escapes accented characters, as Helcim does.
	encoded = json.dumps(data, separators=(",", ":"))
	return hashlib.sha256((encoded + secret_token).encode()).hexdigest()


def verify_response_hash(data: dict, secret_token: str, received_hash: str) -> bool:
	if not (secret_token and received_hash and isinstance(data, dict)):
		return False
	return hmac.compare_digest(response_hash(data, secret_token), received_hash)


def split_event_message(event_message: str | dict) -> tuple[dict, str]:
	"""Return (data, hash) from a HelcimPay.js SUCCESS ``eventMessage``.

	Helcim's docs show the response both as ``{"data": {...}, "hash": "..."}`` and wrapped as
	``{"status": 200, "data": {"data": {...}, "hash": "..."}}``; accept either and nothing else.
	"""
	msg = json.loads(event_message) if isinstance(event_message, str) else event_message
	if not isinstance(msg, dict):
		raise ValueError("eventMessage is not an object")
	inner = msg.get("data")
	if isinstance(inner, dict) and "hash" in inner and isinstance(inner.get("data"), dict):
		return inner["data"], inner["hash"]
	if "hash" in msg and isinstance(inner, dict):
		return inner, msg["hash"]
	raise ValueError("eventMessage has no data and hash")


def webhook_signature(verifier_token: str, webhook_id: str, timestamp: str, body: str) -> str:
	key = base64.b64decode(verifier_token)
	signed = f"{webhook_id}.{timestamp}.{body}".encode()
	return base64.b64encode(hmac.new(key, signed, hashlib.sha256).digest()).decode()


def verify_webhook(
	verifier_token: str,
	webhook_id: str,
	timestamp: str,
	body: str,
	signature_header: str,
	now: float | None = None,
) -> bool:
	"""True when one ``v1,<sig>`` in the header matches and the timestamp is within five minutes."""
	if not (verifier_token and webhook_id and timestamp and signature_header):
		return False
	try:
		sent = int(timestamp)
		expected = webhook_signature(verifier_token, webhook_id, timestamp, body)
	except (ValueError, TypeError):
		return False
	if abs((now if now is not None else time.time()) - sent) > WEBHOOK_TOLERANCE_SECONDS:
		return False
	for part in signature_header.split():
		version, _, sig = part.partition(",")
		if version == "v1" and hmac.compare_digest(sig, expected):
			return True
	return False


def transaction_problem(txn: dict, invoice_number: str, amount, currency: str) -> str | None:
	"""Why ``txn`` (Helcim's card-transaction record) must not pay this request, or None when it may."""
	if not is_approved(txn):
		return f"transaction status is {txn.get('status')!r}, not approved"
	if str(txn.get("type") or "").lower() != "purchase":
		# A preauth holds funds without capturing them; a verify is $0.
		return f"transaction type is {txn.get('type')!r}, not purchase"
	if str(txn.get("invoiceNumber") or "") != invoice_number:
		return f"transaction is for {txn.get('invoiceNumber')!r}, not {invoice_number!r}"
	if str(txn.get("currency") or "").upper() != currency.upper():
		return f"transaction currency {txn.get('currency')!r} differs from {currency!r}"
	try:
		paid = Decimal(str(txn.get("amount"))).quantize(Decimal("0.01"))
	except ArithmeticError:
		return f"transaction amount {txn.get('amount')!r} is not a number"
	if paid != Decimal(str(amount)).quantize(Decimal("0.01")):
		return f"transaction amount {txn.get('amount')} differs from {amount}"
	return None


def paying_transaction(txns: list[dict], invoice_number: str, amount, currency: str) -> dict | None:
	"""The first of ``txns`` that would pay this request, if any."""
	for txn in txns:
		if transaction_problem(txn, invoice_number, amount, currency) is None:
			return txn
	return None
