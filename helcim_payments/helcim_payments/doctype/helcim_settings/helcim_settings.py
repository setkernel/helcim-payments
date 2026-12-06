# Copyright (c) 2026, SetKernel Digital Inc. and contributors
# License: MIT. See LICENSE

import re
from urllib.parse import urlencode

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import call_hook_method, get_url
from payments.utils import create_payment_gateway

from helcim_payments.helcim_client import HelcimClient, HelcimError
from helcim_payments.webhook import WEBHOOK_METHOD

GATEWAY_PREFIX = "Helcim-"
LOGO_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}
LOGO_MAX_BYTES = 2 * 1024 * 1024


class HelcimSettings(Document):
	supported_currencies = ("CAD", "USD")

	@property
	def webhook_url(self):
		query = urlencode({"account": self.gateway_name}) if self.gateway_name else ""
		return get_url(f"/api/method/{WEBHOOK_METHOD}?{query}")

	def validate(self):
		if "helcim" in (self.gateway_name or "").lower():
			# The name goes into the webhook URL, and Helcim refuses webhook URLs containing "Helcim".
			frappe.throw(
				_("Account Name cannot contain the word Helcim: Helcim refuses webhook URLs that do.")
			)
		if not self.flags.ignore_mandatory and self.has_value_changed("api_token"):
			self.validate_credentials()
		if self.brand_color:
			self.brand_color = self.brand_color.strip().lstrip("#").upper()
			if not re.fullmatch(r"[0-9A-F]{3}|[0-9A-F]{6}", self.brand_color):
				frappe.throw(_("Brand Colour must be a 3 or 6 digit hex code, such as 0B5FFF."))
		if self.checkout_logo and self.has_value_changed("checkout_logo"):
			self.upload_logo()

	def upload_logo(self):
		file = frappe.get_doc("File", {"file_url": self.checkout_logo})
		ext = "." + (file.file_name or "").rsplit(".", 1)[-1].lower()
		content = file.get_content()
		if ext not in LOGO_TYPES or len(content) >= LOGO_MAX_BYTES:
			frappe.throw(_("Helcim takes a PNG or JPG logo under 2 MB."))
		try:
			self.client().upload_logo(file.file_name, content, LOGO_TYPES[ext])
		except (HelcimError, OSError) as e:
			frappe.throw(_("Helcim did not accept the logo: {0}").format(str(e)))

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
