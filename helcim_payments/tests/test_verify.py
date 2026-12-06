# Copyright (c) 2026, SetKernel Digital Inc. and contributors
# License: MIT. See LICENSE
"""The checks that decide whether money is recorded. Expected values are computed independently here."""

import base64
import hashlib
import hmac
import json
import unittest

from helcim_payments.verify import (
	paying_transaction,
	response_hash,
	split_event_message,
	transaction_problem,
	verify_response_hash,
	verify_webhook,
)

DATA = {"transactionId": "20163175", "amount": "100.00", "currency": "CAD", "cardHolderName": "Zoë Tremblay"}
SECRET = "abc123secret"
# Helcim's documented encoding: compact JSON, key order kept, non-ASCII escaped, then the secret appended.
COMPACT = (
	'{"transactionId":"20163175","amount":"100.00","currency":"CAD","cardHolderName":"Zo\\u00eb Tremblay"}'
)


class TestResponseHash(unittest.TestCase):
	def test_matches_documented_encoding(self):
		self.assertEqual(response_hash(DATA, SECRET), hashlib.sha256((COMPACT + SECRET).encode()).hexdigest())

	def test_verifies_and_rejects(self):
		good = hashlib.sha256((COMPACT + SECRET).encode()).hexdigest()
		self.assertTrue(verify_response_hash(DATA, SECRET, good))
		self.assertFalse(verify_response_hash(dict(DATA, amount="1.00"), SECRET, good))
		self.assertFalse(verify_response_hash(DATA, "other-secret", good))
		self.assertFalse(verify_response_hash(DATA, SECRET, ""))

	def test_key_order_from_json_is_kept(self):
		raw = json.dumps({"hash": "h", "data": DATA})
		data, received = split_event_message(raw)
		self.assertEqual(list(data), list(DATA))
		self.assertEqual(received, "h")

	def test_wrapped_event_message(self):
		data, received = split_event_message({"status": 200, "data": {"data": DATA, "hash": "h"}})
		self.assertEqual((data, received), (DATA, "h"))

	def test_event_message_without_hash_is_rejected(self):
		with self.assertRaises(ValueError):
			split_event_message({"data": DATA})


KEY = base64.b64encode(b"verifier-key-bytes").decode()
BODY = '{"id":"25764674","type":"cardTransaction"}'


def sign(webhook_id, ts, body):
	digest = hmac.new(b"verifier-key-bytes", f"{webhook_id}.{ts}.{body}".encode(), hashlib.sha256).digest()
	return "v1," + base64.b64encode(digest).decode()


class TestWebhook(unittest.TestCase):
	def test_valid_signature(self):
		self.assertTrue(
			verify_webhook(KEY, "msg_1", "1700000000", BODY, sign("msg_1", 1700000000, BODY), now=1700000100)
		)

	def test_any_of_several_signatures(self):
		header = "v1,bm90LWl0 " + sign("msg_1", 1700000000, BODY)
		self.assertTrue(verify_webhook(KEY, "msg_1", "1700000000", BODY, header, now=1700000000))

	def test_tampered_body_stale_or_missing(self):
		sig = sign("msg_1", 1700000000, BODY)
		self.assertFalse(
			verify_webhook(KEY, "msg_1", "1700000000", BODY.replace("25764674", "1"), sig, now=1700000000)
		)
		self.assertFalse(verify_webhook(KEY, "msg_1", "1700000000", BODY, sig, now=1700000000 + 301))
		self.assertFalse(verify_webhook("", "msg_1", "1700000000", BODY, sig, now=1700000000))
		self.assertFalse(verify_webhook(KEY, "msg_1", "not-a-time", BODY, sig, now=1700000000))


TXN = {
	"status": "APPROVED",
	"type": "purchase",
	"invoiceNumber": "ACC-PRQ-2026-00001",
	"currency": "CAD",
	"amount": 4674.0,
}


class TestTransactionMatch(unittest.TestCase):
	def test_match(self):
		self.assertIsNone(transaction_problem(TXN, "ACC-PRQ-2026-00001", 4674.00, "CAD"))

	def test_approval_spelling_also_pays(self):
		# Helcim's schemas say APPROVED, some of its examples APPROVAL.
		self.assertIsNone(
			transaction_problem(dict(TXN, status="APPROVAL"), "ACC-PRQ-2026-00001", 4674.00, "CAD")
		)

	def test_mismatches(self):
		for txn in (
			dict(TXN, status="DECLINED"),
			dict(TXN, status=None),
			dict(TXN, type="preauth"),
			dict(TXN, type="verify"),
			dict(TXN, invoiceNumber="ACC-PRQ-2026-00002"),
			dict(TXN, currency="USD"),
			dict(TXN, amount=4673.99),
			dict(TXN, amount=None),
		):
			self.assertIsNotNone(transaction_problem(txn, "ACC-PRQ-2026-00001", 4674.00, "CAD"), txn)

	def test_paying_transaction_skips_declines(self):
		declined = dict(TXN, status="DECLINED", transactionId=1)
		approved = dict(TXN, transactionId=2)
		self.assertEqual(
			paying_transaction([declined, approved], "ACC-PRQ-2026-00001", 4674, "CAD"), approved
		)
		self.assertIsNone(paying_transaction([declined], "ACC-PRQ-2026-00001", 4674, "CAD"))


if __name__ == "__main__":
	unittest.main()
