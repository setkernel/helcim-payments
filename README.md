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
5. A signed Helcim webhook, and an hourly check of every checkout opened in the last week, cover payments whose
   browser tab closed before step 4. Every check runs again, and a request is never paid twice: before opening a
   checkout the app also asks Helcim whether the request was already paid.

Helcim keeps an invoice numbered after the Payment Request. When the request pays a whole Sales Invoice, Helcim also
gets its lines, tax and customer, which qualifies business cards for lower fees; if Helcim refuses the detail, the
checkout falls back to one line for the amount.

## Refunds

On a submitted Credit Note (a return against an invoice paid through Helcim), Accounts Managers and System Managers
get **Create > Refund to card via Helcim**. It shows the amount, card and kind of refund before anything happens:

- the same day, before Helcim settles the card batch, a full refund is a **reverse** (no fee); a partial one has to
  wait until the batch settles;
- after settlement, a full or partial **refund**.

Once Helcim approves, the app records the return Payment Entry against the Credit Note. Each refund is logged as an
Integration Request.

Each attempt is logged as an Integration Request (service "Helcim").

## Setup

1. Install: `bench get-app https://github.com/setkernel/helcim-payments` then
   `bench --site <site> install-app helcim_payments`. It needs ERPNext and Frappe's `payments` app.
2. In Helcim, open **All Tools > Integrations > API Access Configurations** and create a configuration:
   - Transaction Processing: **Admin** to refund from ERPNext, otherwise **Positive Transaction**.
   - General: **Read** (looks up transactions, invoices and customers so nothing is charged twice).
   - Settings: **Read & Write** only if you upload a payment window logo, otherwise **No access**.
   - Allowed domains: add your site's domain.
3. In ERPNext, open **Helcim Settings**, add an account name (it cannot contain the word "Helcim", see step 4)
   and paste the API token. Saving checks the token with
   Helcim and creates the payment gateway **Helcim-&lt;Account Name&gt;**.
4. Webhook (recommended): in Helcim, open **All Tools > Integrations > Webhooks**, paste the **Webhook Deliver URL**
   shown in Helcim Settings (`https://<site>/api/method/card_payment_events?account=<Account Name>`), select **Card Transaction**,
   and copy the verifier token into Helcim Settings. Helcim requires HTTPS and refuses any webhook URL containing
   "Helcim", so the app gives its webhook method that neutral name through Frappe's `override_whitelisted_methods`
   hook. Your site's own domain must not contain "Helcim" either.
5. Create a **Payment Gateway Account** for the new gateway (CAD or USD), and use it on Payment Requests.
6. Optional, under **Payment Window**: offer Google Pay, set a brand colour, upload a logo.

## Limits in this version

- Payment Requests only. A Payment Request for part of an invoice charges exactly that part; customers cannot
  choose their own amount. Saved cards and recurring charges are not supported yet.
- A refund comes from one card payment; a Credit Note larger than any single payment is refunded in Helcim and
  recorded by hand.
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
