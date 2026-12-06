# Copyright (c) 2026, SetKernel Digital Inc. and contributors
# License: MIT. See LICENSE
"""Checkout set-up: Helcim refusing extra detail falls back to a plainer request; other errors stop."""

from unittest.mock import MagicMock

import frappe
from frappe.tests import IntegrationTestCase

from helcim_payments.api import start_checkout
from helcim_payments.helcim_client import HelcimError

PR = frappe._dict(
	name="ACC-PRQ-T-1",
	currency="CAD",
	party_type=None,
	party=None,
	reference_doctype=None,
	reference_name=None,
)


def client(*results):
	fake = MagicMock()
	fake.invoice_exists.return_value = False
	fake.initialize_checkout.side_effect = list(results)
	return fake


class TestStartCheckout(IntegrationTestCase):
	def test_plain_request_creates_invoice_under_request_number(self):
		fake = client({"checkoutToken": "c", "secretToken": "s"})
		start_checkout(fake, frappe._dict(enable_google_pay=0, brand_color=None), PR, 113.0)
		sent = fake.initialize_checkout.call_args.kwargs
		self.assertEqual(sent["invoiceRequest"]["invoiceNumber"], "ACC-PRQ-T-1")
		self.assertEqual(sum(line["total"] for line in sent["invoiceRequest"]["lineItems"]), 113.0)
		self.assertEqual((sent["hideExistingPaymentDetails"], sent["paymentMethod"]), (1, "cc"))

	def test_refused_options_fall_back_to_plain(self):
		fake = client(HelcimError("bad wallet", 400), {"checkoutToken": "c", "secretToken": "s"})
		start_checkout(fake, frappe._dict(enable_google_pay=1, brand_color="0B5FFF"), PR, 113.0)
		first, second = (c.kwargs for c in fake.initialize_checkout.call_args_list)
		self.assertEqual(first["digitalWallet"], {"google-pay": 1})
		self.assertNotIn("digitalWallet", second)

	def test_auth_errors_do_not_retry(self):
		fake = client(HelcimError("Unauthorized", 401))
		with self.assertRaises(HelcimError):
			start_checkout(fake, frappe._dict(enable_google_pay=1, brand_color=None), PR, 113.0)
		self.assertEqual(fake.initialize_checkout.call_count, 1)
