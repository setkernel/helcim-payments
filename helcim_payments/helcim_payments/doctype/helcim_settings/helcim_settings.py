# Copyright (c) 2026, SetKernel Digital Inc. and contributors
# License: MIT. See LICENSE

from urllib.parse import urlencode

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import call_hook_method, get_url
from payments.utils import create_payment_gateway

from helcim_payments.helcim_client import HelcimClient, HelcimError

GATEWAY_PREFIX = "Helcim-"


class HelcimSettings(Document):
	supported_currencies = ("CAD", "USD")

	@property
	def webhook_url(self):
		query = urlencode({"account": self.gateway_name}) if self.gateway_name else ""
		return get_url(f"/payment-events?{query}")

	def validate(self):
		if "helcim" in (self.gateway_name or "").lower():
			# The name goes into the webhook URL, and Helcim refuses webhook URLs containing "Helcim".
			frappe.throw(
				_("Account Name cannot contain the word Helcim: Helcim refuses webhook URLs that do.")
			)
		if not self.flags.ignore_mandatory and self.has_value_changed("api_token"):
			self.validate_credentials()

	def on_update(self):
		create_payment_gateway(
			GATEWAY_PREFIX + self.gateway_name, settings="Helcim Settings", controller=self.gateway_name
		)
		call_hook_method("payment_gateway_enabled", gateway=GATEWAY_PREFIX + self.gateway_name)

	def client(self) -> HelcimClient:
		return HelcimClient(self.get_password("api_token", raise_exception=False))

	def validate_credentials(self):
		try:
			self.client().connection_test()
		except (HelcimError, OSError) as e:
			frappe.throw(_("Helcim rejected the API token: {0}").format(str(e)))

	def validate_transaction_currency(self, currency):
		if currency not in self.supported_currencies:
			frappe.throw(
				_("Helcim accepts CAD and USD only, not {0}. Please choose another payment method.").format(
					currency
				)
			)

	def get_payment_url(self, **kwargs):
		"""Checkout link for a Payment Request. Amount and currency are read from the request, never the URL."""
		if kwargs.get("reference_doctype") != "Payment Request":
			frappe.throw(_("Helcim checkout supports Payment Requests only."))
		return get_url(f"./helcim_checkout?{urlencode({'payment_request': kwargs.get('reference_docname')})}")


def get_settings_for_gateway(payment_gateway: str) -> HelcimSettings:
	controller = frappe.db.get_value(
		"Payment Gateway",
		{"name": payment_gateway, "gateway_settings": "Helcim Settings"},
		"gateway_controller",
	)
	if not controller:
		frappe.throw(_("{0} is not a Helcim payment gateway.").format(payment_gateway))
	return frappe.get_doc("Helcim Settings", controller)
