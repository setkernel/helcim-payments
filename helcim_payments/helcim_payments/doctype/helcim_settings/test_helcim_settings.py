# Copyright (c) 2026, SetKernel Digital Inc. and contributors
# License: MIT. See LICENSE

from unittest.mock import patch
from urllib.parse import urlparse

import frappe
from frappe.tests import IntegrationTestCase


class TestHelcimSettings(IntegrationTestCase):
	def setUp(self):
		with patch("helcim_payments.helcim_client.HelcimClient.connection_test", return_value={}):
			self.settings = frappe.get_doc(
				{"doctype": "Helcim Settings", "gateway_name": "CI", "api_token": "test-token"}
			).insert(ignore_if_duplicate=True)

	def tearDown(self):
		frappe.db.rollback()

	def test_save_registers_payment_gateway(self):
		gateway = frappe.get_doc("Payment Gateway", "Helcim-CI")
		self.assertEqual((gateway.gateway_settings, gateway.gateway_controller), ("Helcim Settings", "CI"))

	def test_checkout_link_carries_no_amount(self):
		url = self.settings.get_payment_url(
			reference_doctype="Payment Request", reference_docname="ACC-PRQ-1", amount=1, currency="CAD"
		)
		self.assertIn("helcim_checkout?payment_request=ACC-PRQ-1", url)
		self.assertNotIn("amount", url)

	def test_only_cad_and_usd(self):
		self.settings.validate_transaction_currency("CAD")
		with self.assertRaises(frappe.ValidationError):
			self.settings.validate_transaction_currency("EUR")

	def test_webhook_url_is_served_and_avoids_helcim(self):
		from frappe.handler import is_whitelisted

		from helcim_payments.webhook import receive

		# The site's own domain is the merchant's; the path and query are what the app controls.
		url = urlparse(self.settings.webhook_url)
		self.assertEqual((url.path, url.query), ("/api/method/card_payment_events", "account=CI"))
		self.assertNotIn("helcim", f"{url.path}?{url.query}".lower())
		target = frappe.override_whitelisted_method("card_payment_events")
		self.assertEqual(frappe.get_attr(target), receive)
		is_whitelisted(receive)  # raises if guests could not reach it

	def test_account_name_with_helcim_is_refused(self):
		with self.assertRaises(frappe.ValidationError):
			frappe.get_doc(
				{"doctype": "Helcim Settings", "gateway_name": "My Helcim", "api_token": "x"}
			).insert()

	def test_rejected_token_blocks_save(self):
		from helcim_payments.helcim_client import HelcimError

		with patch(
			"helcim_payments.helcim_client.HelcimClient.connection_test", side_effect=HelcimError("401")
		):
			with self.assertRaises(frappe.ValidationError):
				frappe.get_doc(
					{"doctype": "Helcim Settings", "gateway_name": "Bad", "api_token": "x"}
				).insert()
