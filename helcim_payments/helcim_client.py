"""Minimal Helcim API v2 client (devdocs.helcim.com). The API token never leaves the server."""

import time

import requests

BASE_URL = "https://api.helcim.com/v2"
TIMEOUT = 20
# Helcim allows 5 concurrent, 100 a minute, 3,000 an hour per account (devdocs.helcim.com/docs/api-rate-limits).
RATE_LIMIT_RETRY_SECONDS = 2


class HelcimError(Exception):
	pass


class HelcimClient:
	def __init__(self, api_token: str, base_url: str = BASE_URL):
		if not api_token:
			raise HelcimError("Helcim API token is not set")
		self.base_url = base_url.rstrip("/")
		self.session = requests.Session()
		self.session.headers.update(
			{"api-token": api_token, "accept": "application/json", "content-type": "application/json"}
		)

	def _request(self, method: str, path: str, **kwargs):
		# Every call here is a lookup or a checkout set-up, none moves money, so one retry after a 429 is safe.
		# Payment API calls (refund, reverse) would need an idempotency-key header before they could be retried.
		url = f"{self.base_url}/{path.lstrip('/')}"
		resp = self.session.request(method, url, timeout=TIMEOUT, **kwargs)
		if resp.status_code == 429:
			time.sleep(RATE_LIMIT_RETRY_SECONDS)
			resp = self.session.request(method, url, timeout=TIMEOUT, **kwargs)
		try:
			body = resp.json()
		except ValueError:
			body = {}
		if not resp.ok:
			errors = body.get("errors") if isinstance(body, dict) else None
			raise HelcimError(
				f"Helcim {method} {path} returned {resp.status_code}: {errors or resp.text[:200]}"
			)
		return body

	def connection_test(self) -> dict:
		return self._request("GET", "connection-test")

	def initialize_checkout(self, **fields) -> dict:
		"""POST helcim-pay/initialize; returns checkoutToken and secretToken."""
		body = self._request("POST", "helcim-pay/initialize", json=fields)
		if not body.get("checkoutToken") or not body.get("secretToken"):
			raise HelcimError("Helcim did not return a checkout token")
		return body

	def get_card_transaction(self, transaction_id: int | str) -> dict:
		return self._request("GET", f"card-transactions/{int(transaction_id)}")

	def find_card_transactions(self, invoice_number: str) -> list[dict]:
		"""Card transactions Helcim holds for an invoice number (GET card-transactions?invoiceNumber=)."""
		return _as_list(self._request("GET", "card-transactions", params={"invoiceNumber": invoice_number}))

	def invoice_exists(self, invoice_number: str) -> bool:
		"""Whether Helcim already has an invoice with this number (exact, case-insensitive match)."""
		return bool(_as_list(self._request("GET", "invoices", params={"invoiceNumber": invoice_number})))


def _as_list(body) -> list[dict]:
	if isinstance(body, list):
		return [row for row in body if isinstance(row, dict)]
	return []
