### Barista App

Open-source Frappe app that connects Barista POS to ERPNext 16, with live kitchen orders, order status screens and POS
invoice submission.

- **Kitchen orders:** Barista POS sends orders to Barista KDS, the kitchen display.
- **Order status:** Barista OSD shows customers the progress of their order.
- **Loyalty cards:** finds the customer and their points by the number on their card.
- **Sales:** submits the Sales Invoices that Barista POS sends, and says why if ERPNext refuses one.

Tested with ERPNext 16, the only version supported.

### Users and roles

| Used by | Endpoints | Role its user needs |
|---|---|---|
| Barista POS | `barista_app.api.pos` ([contract](docs/pos_api.md)) | Accounts User |
| Barista KDS | `barista_app.api.kds` | Barista Kitchen |
| Barista OSD | `barista_app.api.osd` | Barista Order Display |

Give each display a user of its own with only that role, and generate its API key in the user's **Settings** tab.
A user sees every enabled POS Profile, unless the profile's **Applicable for Users** lists others or the user has User
Permissions for POS Profile.

### What is kept in ERPNext

**Kitchen orders** are **Barista Kitchen Ticket** records, which a System Manager can read in the desk.

**Sales** are ordinary Sales Invoices with *Include Payment* ticked. Barista POS creates them with ERPNext's own API, then
asks this app to submit those whose total matches the sale.

- **Remarks** link an invoice to its sale: they start with the receipt number and end with `ref` and the start of the
  order's ID. Don't change either on a draft, as they stop Barista POS from sending a sale twice. The register keeps the
  invoice's name in its own database.
- **Allow Zero Valuation Rate** is ticked on the items, so one with no known cost doesn't stop the invoice. Its cost of
  goods sold is then zero, so receive stock with its cost before selling it.
- **An invoice that ERPNext refuses to submit** stays a draft, and Barista POS shows the reason. Fix the cause, then press
  **Send to ERPNext** there again.

**Loyalty cards** are numbers in the **Loyalty Card** field that this app adds to Customer. The points are ERPNext's own, from
the customer's Loyalty Program.

### Installation

You can install this app using the [bench](https://github.com/frappe/bench) CLI:

```bash
cd $PATH_TO_YOUR_BENCH
bench get-app $URL_OF_THIS_REPO --branch main
bench install-app barista_app
```

Installing it adds the two display roles, the *Loyalty Card* field on Customer and a customer named **Walk-in Customer**, which Barista POS uses when the POS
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

[MIT](license.txt)
