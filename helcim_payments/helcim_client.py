"""Minimal Helcim API v2 client (devdocs.helcim.com). The API token never leaves the server."""

import requests

BASE_URL = "https://api.helcim.com/v2"
TIMEOUT = 20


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

	def _request(self, method: str, path: str, **kwargs) -> dict:
		resp = self.session.request(method, f"{self.base_url}/{path.lstrip('/')}", timeout=TIMEOUT, **kwargs)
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
