# Contributing

Thanks for helping. Bug reports, fixes and improvements are welcome.

## Reporting a bug

Open an issue with the Frappe, ERPNext and app versions, what you did, what you expected and what happened.
Leave out API tokens, verifier tokens, card numbers and customer details. Report security problems privately as
described in [SECURITY.md](SECURITY.md), not in an issue.

## Making a change

1. Fork the repository and create a branch such as `fix/<short-name>` or `feat/<short-name>`.
2. Install the pre-commit hooks: `pre-commit install`. They run ruff, prettier and eslint as CI does.
3. Keep one focused change per pull request, and add a test where logic could silently break. The checks that
   decide whether money is recorded live in `helcim_payments/verify.py` and are tested in
   `helcim_payments/tests/test_verify.py` without Frappe.
4. Run the server tests on a Frappe 16 bench with ERPNext and payments:
   `bench --site <site> run-tests --app helcim_payments`.
5. Use [Conventional Commits](https://www.conventionalcommits.org) for commit messages and open a pull request.

By contributing, you agree that your contribution is licensed under the [MIT License](LICENSE).
