<div align="center">

<img src=".github/assets/logo.svg" alt="Helcim Payments for ERPNext logo: a payment card with a check mark" width="96" height="96">

# Helcim Payments for ERPNext and Frappe

**Accept credit card payments through Helcim on ERPNext Payment Requests, and refund them from Credit Notes.**
An open-source Helcim payment gateway integration for Frappe Framework and ERPNext v16, built for businesses in
Canada and the United States.

[![CI](https://github.com/setkernel/helcim-payments/actions/workflows/ci.yml/badge.svg)](https://github.com/setkernel/helcim-payments/actions/workflows/ci.yml)
[![Linters](https://github.com/setkernel/helcim-payments/actions/workflows/linter.yml/badge.svg)](https://github.com/setkernel/helcim-payments/actions/workflows/linter.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-0F1419.svg)](LICENSE)
[![Frappe v16](https://img.shields.io/badge/Frappe-v16-7A1F2A.svg)](https://frappe.io/framework)
[![ERPNext v16](https://img.shields.io/badge/ERPNext-v16-7A1F2A.svg)](https://frappe.io/erpnext)

[Features](#features) · [How it works](#how-it-works) · [Install](#install) · [Set up Helcim](#set-up-helcim) ·
[Refunds](#refunds) · [FAQ](#faq) · [Security](#security-and-pci-compliance)

</div>

---

## What is Helcim Payments for ERPNext?

Helcim Payments is a Frappe app that adds [Helcim](https://www.helcim.com) as a payment gateway in ERPNext. Your
customers open the payment link from a Payment Request, pay by card in Helcim's secure payment window
(HelcimPay.js), and ERPNext records the Payment Entry against the invoice automatically, but only after the server
has confirmed the payment with Helcim. Refunds start from a standard Credit Note and go back to the original card.

It uses ERPNext's own payment flow (Payment Request, Payment Gateway Account, Payment Entry) and Frappe's
`payments` app, so there are no custom fields and nothing in ERPNext is overridden.

## Features

- **Card payments on Payment Requests.** Email or share a Payment Request; the customer pays the exact amount by
  card in CAD or USD. Google Pay can be turned on.
- **Verified before it is recorded.** The amount and currency come from the Payment Request, never the browser.
  A payment is recorded only when Helcim's own transaction record is an approved purchase for that request, amount
  and currency.
- **Never charged twice.** Before opening a checkout, the app asks Helcim whether the request was already paid. A
  signed webhook and an hourly check record payments whose browser tab closed early.
- **Refunds from Credit Notes.** One click on a submitted Credit Note refunds the card: a same-day **reverse** (no
  fee) while the card batch is open, otherwise a full or partial **refund**. The return Payment Entry is created
  for you. Only Accounts Managers and System Managers can refund.
- **Lower fees on business cards.** When a request pays a whole Sales Invoice, Helcim receives the invoice lines,
  tax and customer, which qualifies corporate and purchasing cards for Level 2 and Level 3 interchange rates.
- **Your brand in the payment window.** Set a brand colour and upload a logo from Helcim Settings.
- **Audit trail.** Every checkout, payment and refund is logged as an Integration Request with Helcim's
  transaction ID.
- **No card data on your server.** Card details are entered in Helcim's window, which keeps you in the reduced
  PCI DSS scope (SAQ-A).

## Screenshots

| Customer checkout | Refund from a Credit Note |
| --- | --- |
| <img src=".github/assets/checkout.png" alt="ERPNext payment page for a Payment Request with a Pay button for the exact invoice amount" width="420"> | <img src=".github/assets/refund-confirmation.png" alt="ERPNext confirmation dialog: send $170.00 back to the card ending 0028 through Helcim" width="420"> |

<details>
<summary>Helcim Settings in ERPNext</summary>

<img src=".github/assets/helcim-settings.png" alt="Helcim Settings form in ERPNext with API token, webhook URL, Google Pay, brand colour and logo" width="480">

</details>

## How it works

```mermaid
sequenceDiagram
    autonumber
    actor Customer
    participant ERPNext as ERPNext (helcim_payments)
    participant Helcim
    Customer->>ERPNext: Opens the Payment Request link
    ERPNext->>Helcim: Already paid? (look up by request number)
    ERPNext->>Helcim: Start checkout for the request's amount and currency
    Helcim-->>ERPNext: checkoutToken and secretToken
    Customer->>Helcim: Pays by card in Helcim's window
    Helcim-->>Customer: Signed result
    Customer->>ERPNext: Result
    ERPNext->>Helcim: Fetch the transaction
    ERPNext->>ERPNext: Approved purchase, right amount and currency: record the Payment Entry
    Helcim-->>ERPNext: Signed webhook (backup for closed tabs)
```

1. A Payment Request uses the gateway **Helcim-&lt;Account Name&gt;**. Its link opens
   `/helcim_checkout?payment_request=<name>`.
2. The server starts a HelcimPay.js checkout for the request's grand total. The Helcim API token never leaves the
   server, and Helcim keeps an invoice numbered after the Payment Request.
3. The customer pays in Helcim's window.
4. The server checks Helcim's hash on the result, fetches the transaction from Helcim, and records the payment only
   if it matches. ERPNext then creates the Payment Entry.
5. The webhook (`/api/method/card_payment_events`) and an hourly job cover payments whose tab closed before step 4.

## Requirements

| | Version |
| --- | --- |
| Frappe Framework | v16 |
| ERPNext | v16 |
| Frappe [payments](https://github.com/frappe/payments) app | version-16 branch |
| Python | 3.14 |
| Helcim account | Canada or United States; CAD or USD |

## Install

**Self-hosted bench**

```bash
bench get-app --branch version-16 payments
bench get-app https://github.com/setkernel/helcim-payments
bench --site your-site.com install-app helcim_payments
```

**Frappe Cloud:** add the app to a private bench from GitHub. The Marketplace listing is tracked in
[issue #1](https://github.com/setkernel/helcim-payments/issues/1).

## Set up Helcim

1. **Create an API access configuration** in Helcim: **All Tools › Integrations › API Access Configurations**.

   | Access | Set to | Why |
   | --- | --- | --- |
   | Transaction Processing | **Admin** (refunds) or **Positive Transaction** (payments only) | Refund and reverse need Admin |
   | General | **Read** | Looks up transactions, invoices and customers so nothing is charged twice |
   | Settings | **Read & Write** only to upload a logo, otherwise **No access** | Logo upload |
   | Allowed domains | Your site's domain | HelcimPay.js only runs on listed domains |

2. **Add Helcim Settings** in ERPNext: an account name (it cannot contain the word "Helcim") and the API token.
   Saving checks the token with Helcim and creates the payment gateway **Helcim-&lt;Account Name&gt;**.
3. **Turn on the webhook** (recommended): in Helcim, **All Tools › Integrations › Webhooks**, paste the
   **Webhook Deliver URL** shown in Helcim Settings
   (`https://your-site.com/api/method/card_payment_events?account=<Account Name>`), tick **Card Transaction**, and
   copy the verifier token back into Helcim Settings.
4. **Create a Payment Gateway Account** for the gateway in CAD or USD, with the bank or clearing account where
   Helcim deposits, and use it on Payment Requests.
5. Optional, under **Payment Window**: Google Pay, brand colour, logo (PNG or JPG under 2 MB).

> [!NOTE]
> Helcim refuses webhook URLs that contain "Helcim". The app's webhook therefore has the neutral name
> `card_payment_events` (Frappe's `override_whitelisted_methods` hook), and your site's domain must not contain the
> word either.

## Refunds

Open a submitted **Credit Note** (a return against an invoice that was paid through Helcim) and choose
**Create › Refund to card via Helcim**. The dialog shows the exact amount, the card and the kind of refund before
anything happens.

| When | What Helcim does | Fee |
| --- | --- | --- |
| Same day, card batch still open, full amount | **Reverse**: cancels the payment before it settles | None |
| Same day, partial amount | Not possible until Helcim settles the batch | |
| After the batch settles | **Refund**, full or partial | Original processing fee stays |

After Helcim approves, the return Payment Entry is created against the Credit Note. Refund calls carry an
idempotency key, so a repeated click within Helcim's five-minute window returns the first result instead of
refunding again, and a Credit Note that was already refunded is refused.

## FAQ

**Does ERPNext support Helcim?**
Not out of the box. This app adds Helcim as a payment gateway for ERPNext v16 using ERPNext's standard Payment
Request and Payment Entry flow.

**How do I accept credit card payments in ERPNext in Canada?**
Install this app with Frappe's `payments` app, connect a Helcim account in **Helcim Settings**, and send Payment
Requests that use the Helcim gateway. Customers pay by card in CAD or USD, and ERPNext records the payment.

**Can I refund a Helcim payment from ERPNext?**
Yes. Make a Credit Note against the paid invoice and use **Refund to card via Helcim**. Same-day full refunds are
reversed with no fee; later refunds can be full or partial.

**Is it PCI compliant?**
Card details are entered in Helcim's HelcimPay.js window and never reach your site or server, which is the
reduced PCI DSS scope Helcim describes as SAQ-A. Your PCI questionnaire is completed in your Helcim account.

**What happens if the customer closes the tab right after paying?**
The payment is still recorded: by the signed Helcim webhook, by the hourly check, or the next time anyone opens
the payment link. The customer is never charged twice for the same request.

**Does it support Interac, ACH or EFT bank payments?**
Not yet. Helcim's bank payments stay pending for days and send no webhook, so they need their own confirmation
path. Interac Debit through Helcim is in person only.

**Can customers pay part of an invoice?**
Yes, through ERPNext: create a Payment Request for part of the invoice and the customer pays exactly that amount.

**Does it lower my card processing fees?**
For corporate and purchasing cards, Helcim gives lower Level 2 and Level 3 rates when it receives the tax amount,
customer and invoice lines. The app sends them whenever a request pays a whole Sales Invoice.

**Does it work on Frappe Cloud?**
Yes, on a private bench added from GitHub. See [Install](#install).

**How much does it cost?**
The app is free and MIT licensed. Helcim charges its usual processing fees.

## Limits

- Payment Requests only; saved cards and recurring charges are not supported.
- One refund comes from one card payment. A Credit Note larger than any single payment is refunded in Helcim and
  recorded by hand.
- CAD and USD only (Helcim's limit). Cards only; no bank payments.

## Testing

```bash
bench --site your-site.com set-config allow_tests 1
bench --site your-site.com run-tests --app helcim_payments
```

The checks that decide whether money is recorded live in `helcim_payments/verify.py` and have no Frappe imports,
so `python -m unittest helcim_payments.tests.test_verify` also runs on plain Python 3.14.

To test against Helcim itself, ask Helcim for a
[developer test account](https://devdocs.helcim.com/docs/developer-testing) and use its
[test cards](https://devdocs.helcim.com/docs/test-credit-card-numbers). Helcim does not call `localhost`, so serve
the site over an HTTPS tunnel and add that domain to the API configuration.

## Security and PCI compliance

- The API token and webhook verifier token are stored as Frappe Password fields and never sent to the browser.
- Webhooks are verified with Helcim's HMAC-SHA256 signature and rejected after five minutes.
- Every payment is confirmed by fetching the transaction from Helcim, not by trusting the browser.

Report vulnerabilities privately as described in [SECURITY.md](SECURITY.md).

## Contributing

Issues and pull requests are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md).

## License and trademarks

[MIT](LICENSE) © SetKernel Digital Inc.

Helcim is a trademark of Helcim Inc. This project is independent and is not affiliated with, endorsed by or
sponsored by Helcim Inc. Frappe and ERPNext are trademarks of Frappe Technologies Pvt. Ltd.

---

<div align="center">
Built in Canada by <a href="https://setkernel.com">SetKernel Digital Inc.</a>
</div>
