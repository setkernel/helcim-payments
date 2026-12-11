# AGENTS.md

Helcim card payments for ERPNext v16: a Frappe app (`helcim_payments`) that pays Payment Requests through
HelcimPay.js and refunds Credit Notes to the card. The setkernel org rules apply; this file adds what is
particular to this repository. Status lives in GitHub issues on board 6, not here.

## Commands

| Command | What it does | Needs |
| --- | --- | --- |
| `make check` | `make lint` then `make test`: run it before every PR | the two below |
| `make lint` | `pre-commit run --all-files`: ruff, ruff format, prettier, eslint and file hygiene, as CI's Linters job | `pre-commit`, network to github.com the first time |
| `make test` | The tests with no Frappe imports: `test_verify` (money rules) and `test_helcim_client` | Python 3.14 with `requests` |
| `bench --site <site> run-tests --app helcim_payments` | Every test, including the Frappe ones | a Frappe 16 bench with ERPNext and payments, `allow_tests` on |

CI runs the pre-commit hooks and Semgrep (`.github/workflows/linter.yml`) and the bench tests on Frappe 16 with
ERPNext and payments (`.github/workflows/ci.yml`).

## Layout

| Path | What it holds |
| --- | --- |
| `helcim_payments/verify.py` | Every rule that decides whether money is recorded or refunded. No Frappe imports. |
| `helcim_payments/helcim_client.py` | The Helcim API v2 client; the API token stays on the server. |
| `helcim_payments/api.py` | Guest checkout endpoints (`initialize`, `confirm`) and `complete_payment`. |
| `helcim_payments/webhook.py` | Signed webhook, served as `/api/method/card_payment_events` through `hooks.py`. |
| `helcim_payments/tasks.py` | Hourly check for approved payments this site never recorded. |
| `helcim_payments/refund.py` | Reverse or refund from a submitted Credit Note. |
| `helcim_payments/helcim_payments/doctype/helcim_settings/` | Helcim Settings DocType; saving creates the `Helcim-<Account Name>` gateway. |
| `helcim_payments/templates/pages/helcim_checkout.*` | The payment page a Payment Request links to. |

## Traps

- **Every app file is an owner path.** The merge gate treats paths with a money word (payment, billing) as owner
  paths, and every file under `helcim_payments/` has one. A change there needs Raghav's approving review, and an
  agent run's workflow refuses to push it. Root files (`README.md`, `AGENTS.md`, `Makefile`, `pyproject.toml`)
  are not money paths.
- **Never trust the browser for money.** Amount and currency come from the Payment Request; a payment is
  recorded only after Helcim's own transaction record passes `verify.transaction_problem`. A new rule of this kind
  goes in `verify.py` with a test in `tests/test_verify.py`.
- **No "Helcim" in webhook URLs.** Helcim refuses them, so the webhook method is `card_payment_events` and an
  account name cannot contain the word.
- **Frappe style:** tabs for indentation, double quotes, line length 110 (`pyproject.toml`); Python 3.14.
- **No live Helcim calls in tests.** Mock `HelcimClient`; a real run needs a Helcim developer test account and
  its token, which is an owner item. Tokens never go in code, issues, logs or test fixtures.
