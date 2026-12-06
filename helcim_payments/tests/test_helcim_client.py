# Copyright (c) 2026, SetKernel Digital Inc. and contributors
# License: MIT. See LICENSE
"""HelcimClient behaviour that does not need Helcim: rate-limit retry and list responses."""

import unittest
from unittest.mock import MagicMock, patch

from helcim_payments.helcim_client import HelcimClient, HelcimError


def response(status, body):
	resp = MagicMock(status_code=status, ok=200 <= status < 300, text=str(body))
	resp.json.return_value = body
	return resp


class TestHelcimClient(unittest.TestCase):
	def setUp(self):
		self.client = HelcimClient("token")
		self.client.session = MagicMock()

	@patch("helcim_payments.helcim_client.time.sleep")
	def test_retries_once_after_rate_limit(self, sleep):
		self.client.session.request.side_effect = [
			response(429, {"errors": "Too Many Requests"}),
			response(200, []),
		]
		self.assertEqual(self.client.find_card_transactions("ACC-PRQ-1"), [])
		self.assertEqual(self.client.session.request.call_count, 2)
		sleep.assert_called_once()

	@patch("helcim_payments.helcim_client.time.sleep")
	def test_second_rate_limit_raises(self, _sleep):
		self.client.session.request.return_value = response(429, {"errors": "Too Many Requests"})
		with self.assertRaises(HelcimError):
			self.client.connection_test()
		self.assertEqual(self.client.session.request.call_count, 2)

	def test_invoice_lookup_reads_a_list(self):
		self.client.session.request.return_value = response(200, [{"invoiceNumber": "ACC-PRQ-1"}])
		self.assertTrue(self.client.invoice_exists("ACC-PRQ-1"))
		self.client.session.request.return_value = response(200, {"errors": []})
		self.assertFalse(self.client.invoice_exists("ACC-PRQ-1"))


if __name__ == "__main__":
	unittest.main()
