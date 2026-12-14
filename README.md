### Tremol Fiscalization

Tremol TIMS fiscalization integration for ERPNext v16

### Installation

You can install this app using the [bench](https://github.com/frappe/bench) CLI:

```bash
cd $PATH_TO_YOUR_BENCH
bench get-app $URL_OF_THIS_REPO --branch version-16
bench install-app tremol_fiscalization
```

### Production deployment

Before enabling fiscalization in a production site:

1. Keep a restorable site backup and run `bench migrate` after installing or upgrading the app.
2. Verify Redis is reachable by all web and scheduler processes. The app uses Redis locks to prevent concurrent commands to a Lab Server.
3. Install and secure the Tremol ZFPLabServer service. Restrict its HTTP endpoint to the bench host or a trusted device network; do not expose it publicly.
4. Configure the Lab Server URL, device IP/port, company, credentials, and fiscal settings in **Tremol Settings** and **Tremol TIM Device**. Fiscalization is disabled by default.
5. In a staging environment, test invoice submission, credit notes, cancellation, device timeouts, and manual reconciliation before enabling automatic fiscalization.
6. Keep the Frappe scheduler running. It marks transactions left in Processing for 15 minutes as Uncertain; reconcile these against the physical device before retrying.

Automatic fiscalization currently runs synchronously during Sales Invoice submit/cancel. Verify the effect on submit latency and rollback behavior with the deployed Frappe/ERPNext version and the actual fiscal device before enabling it.

### Contributing

This app uses `pre-commit` for code formatting and linting. Please [install pre-commit](https://pre-commit.com/#installation) and enable it for this repository:

```bash
cd apps/tremol_fiscalization
pre-commit install
```

Pre-commit is configured to use the following tools for checking and formatting your code:

- ruff
- eslint
- prettier
- pyupgrade

### License

mit
