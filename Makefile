# Checks that run without a Frappe bench. The bench tests (bench run-tests) run in CI's Server job.
PYTHON ?= python3

.PHONY: check lint test

check: lint test

# The hooks CI's Linters job runs: ruff, ruff format, prettier, eslint and file hygiene.
lint:
	pre-commit run --all-files

# Tests with no Frappe imports: the money rules in verify.py and the Helcim client.
test:
	$(PYTHON) -m unittest helcim_payments.tests.test_verify helcim_payments.tests.test_helcim_client
