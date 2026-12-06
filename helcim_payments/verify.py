"""Money rules: checks on what Helcim sends back and what the app asks it for. No Frappe imports, so these run
and test anywhere.

- HelcimPay.js result: SHA-256 hex of the compact JSON of the response ``data`` plus the checkout's
  ``secretToken`` must equal the ``hash`` Helcim returns (devdocs.helcim.com/docs/validate-helcimpayjs).
- Webhooks: ``webhook-signature`` is ``v1,<base64 HMAC-SHA256>`` over ``{webhook-id}.{webhook-timestamp}.{body}``,
  keyed with the base64-decoded verifier token (devdocs.helcim.com/docs/webhooks).
- Refunds: a reverse cancels a whole transaction while its card batch is open; a refund, full or partial, needs the
  batch closed (devdocs.helcim.com/docs/available-payment-types-and-methods-through-helcimpayjs).
- Invoice lines sent to Helcim must add up to the amount charged.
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


CENT = Decimal("0.01")


def _money(value) -> Decimal:
	return Decimal(str(value or 0)).quantize(CENT)


def refund_action(
	amount, transaction_amount, already_refunded, batch_closed: bool
) -> tuple[str | None, str | None]:
	"""("reverse" or "refund", None) for a refund Helcim allows, or (None, why not)."""
	amount, paid, refunded = _money(amount), _money(transaction_amount), _money(already_refunded)
	if amount <= 0:
		return None, "nothing to refund"
	if amount > paid - refunded:
		return None, f"{amount} is more than the {paid - refunded} left to refund on this card payment"
	if batch_closed:
		return "refund", None
	if refunded == 0 and amount == paid:
		return "reverse", None
	return None, "a partial refund is possible once Helcim settles the day's card batch"


def itemized_lines(items: list[dict], tax, amount) -> list[dict] | None:
	"""Helcim line items for ``items`` (sku, description, qty, rate, amount), or None unless lines plus tax come
	to ``amount`` to the cent. A line whose rate times quantity misses its total is sent as one unit."""
	lines = []
	for item in items:
		total = _money(item.get("amount"))
		quantity = Decimal(str(item.get("qty") or 0))
		price = _money(item.get("rate"))
		if quantity <= 0 or (price * quantity).quantize(CENT) != total:
			quantity, price = Decimal(1), total
		line = {
			"description": str(item.get("description") or item.get("sku") or "Item")[:140],
			"quantity": float(quantity),
			"price": float(price),
			"total": float(total),
		}
		if item.get("sku"):
			line["sku"] = str(item["sku"])[:140]
		lines.append(line)
	if not lines or sum(_money(line["total"]) for line in lines) + _money(tax) != _money(amount):
		return None
	return lines
