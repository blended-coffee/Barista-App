### Barista App

Connects Barista POS, Barista KDS (kitchen display) and Barista OSD (order status display) through ERPNext.

| Used by | Endpoints | Role its user needs |
|---|---|---|
| Barista POS | `barista_app.api.pos` ([contract](docs/pos_api.md)) | Accounts User |
| Barista KDS | `barista_app.api.kds` | Barista Kitchen |
| Barista OSD | `barista_app.api.osd` | Barista Order Display |

Give each display a user of its own with only that role, and generate its API key in the user's **Settings** tab.
A user sees every enabled POS Profile, unless the profile's **Applicable for Users** lists others or the user has User
Permissions for POS Profile.

Orders are kept as **Barista Kitchen Ticket** records, which a System Manager can read in the desk.

### Installation

You can install this app using the [bench](https://github.com/frappe/bench) CLI:

```bash
cd $PATH_TO_YOUR_BENCH
bench get-app $URL_OF_THIS_REPO --branch version-16
bench install-app barista_app
```

Installing it adds the two display roles and a customer named **Walk-in Customer**, which Barista POS uses when the POS
Profile has no customer.

After updating the app, run `bench --site your-site migrate`.

### Contributing

This app uses `pre-commit` for code formatting and linting. Please [install pre-commit](https://pre-commit.com/#installation) and enable it for this repository:

```bash
cd apps/barista_app
pre-commit install
```

Pre-commit is configured to use the following tools for checking and formatting your code:

- ruff
- eslint
- prettier
- pyupgrade

### License

mit
