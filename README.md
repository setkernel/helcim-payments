# Helcim Payments

Take card payments through [Helcim](https://www.helcim.com) on ERPNext Payment Requests. Customers pay
on Helcim's secure payment window, and the payment is recorded in ERPNext only after it is verified server-side.

Built by [SetKernel Digital Inc.](https://setkernel.com) for Frappe Framework and ERPNext version 16. MIT licensed.

## How it works

1. A Payment Request uses the payment gateway **Helcim-&lt;Account&gt;**. Its email or portal link opens
   `/helcim_checkout?payment_request=<name>`.
2. The server starts a HelcimPay.js checkout for the request's **grand total and currency**, taken from the Payment
   Request itself, never from the browser. The API token stays on the server.
3. The customer pays by card in Helcim's window. Card details never reach your site.
4. The server checks Helcim's hash on the result, then fetches the transaction from Helcim and records the payment
   only when Helcim's record is an approved purchase for that request, amount and currency. ERPNext then creates the Payment Entry
   (and the invoice, if the request is set to make one).
5. A signed Helcim webhook covers payments whose browser tab closed before step 4. Every check runs again, and a
   request is never paid twice.

Each attempt is logged as an Integration Request (service "Helcim").

## Setup

1. Install: `bench get-app https://github.com/setkernel/helcim-payments` then
   `bench --site <site> install-app helcim_payments`. It needs ERPNext and Frappe's `payments` app.
2. In Helcim, open **All Tools > Integrations > API Access Configurations** and create a configuration:
   - Transaction Processing: **Positive Transaction**; General and Settings: **No access**.
   - Allowed domains: add your site's domain.
3. In ERPNext, open **Helcim Settings**, add an account name (it cannot contain the word "Helcim", see step 4)
   and paste the API token. Saving checks the token with
   Helcim and creates the payment gateway **Helcim-&lt;Account Name&gt;**.
4. Webhook (recommended): in Helcim, open **All Tools > Integrations > Webhooks**, paste the **Webhook Deliver URL**
   shown in Helcim Settings (`https://<site>/payment-events?account=<Account Name>`), select **Card Transaction**,
   and copy the verifier token into Helcim Settings. Helcim requires HTTPS and refuses any webhook URL containing
   "Helcim", which is why the path is neutral.
5. Create a **Payment Gateway Account** for the new gateway (CAD or USD), and use it on Payment Requests.

## Limits in this version

- Payment Requests only. Partial payments, refunds from ERPNext and saved cards are not supported yet.
- Currencies: CAD and USD (Helcim's own limit).
- Cards only. Bank (ACH/EFT) payments can stay pending for days, are looked up through a different Helcim endpoint
  and send no webhook, so they need their own confirmation path before they are offered.
- Each payment creates a Helcim invoice numbered after the Payment Request (one line for the full amount), and
  payments are matched on that number. Before opening a checkout, the app asks Helcim for an approved payment on that
  number and records it instead of charging again.

## Testing with Helcim

Ask Helcim support for a developer test account (devdocs.helcim.com/docs/developer-testing), create an API
configuration there, and use Helcim's published test cards. Helcim does not call `localhost`: serve the site over an
HTTPS tunnel and add that domain to the configuration. Mind Helcim's limits of 5 concurrent requests, 100 a minute
and 3,000 an hour.

## Development

Server tests run in CI on a Frappe 16 bench with ERPNext and payments. The checks that decide whether money is
recorded live in `helcim_payments/verify.py` and have no Frappe imports, so `helcim_payments/tests/test_verify.py`
also runs with plain Python 3.14.

## Security

See [SECURITY.md](SECURITY.md) for how to report a vulnerability.

## License

MIT. See [LICENSE](LICENSE).
