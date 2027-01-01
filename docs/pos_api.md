# Order API for Barista POS, version 1

How Barista POS tells the kitchen what was ordered. The methods are in `barista_app/api/pos.py` and are called as
`/api/method/barista_app.api.pos.<name>` with `Authorization: token <key>:<secret>`. The user needs the role
**Accounts User**, which Barista POS needs anyway, and must be allowed to use the POS Profile.

What the displays do with these orders is in the API documents of Barista KDS and Barista OSD.

## GET info

```json
{"api_version": 1, "version": "0.0.1", "pos_profiles": ["Main branch"], "walk_in_customer": "Walk-in Customer"}
```

**`walk_in_customer`** is who to sell to when the POS Profile has no customer. It is empty if that customer was removed
or disabled.

## GET loyalty_card

`?pos_profile=Main branch&card=90001234`. Whose card it is, by the **Loyalty Card** field of the customer.

```json
{
  "api_version": 1, "ok": true, "reason": "", "customer": "CUST-0001", "customer_name": "Maria",
  "loyalty_program": "Club", "points": 120, "point_value": "0.5", "note": ""
}
```

- **`points`** can be used now: those ERPNext has that aren't expired, less those used on draft invoices.
- **`point_value`** is what one is worth in the company's currency. It is `"0"` if points can't be used, and `note` says why.
- **`ok: false`** has only a `reason`, for the staff: no such card, or its customer is disabled or has no Loyalty Program
  for the profile's company.

Barista POS sends the sale for this `customer` and `loyalty_program`. Points that were used go in ERPNext's own fields
`redeem_loyalty_points`, `loyalty_points` and `loyalty_amount`.

## POST send_orders

Body: `{"requests": [request]}`, at most 100, oldest first. One request is one press of **Send order**, or one void.

```json
{
  "id": "5f0c…", "order_id": "9b1c…", "pos_profile": "Main branch", "order_type": "dine_in",
  "table": "T1", "customer_name": "", "server": "Ana", "sent_at": "2026-12-26T10:42:00+00:00",
  "lines": [
    {"line_id": "12", "item_code": "LATTE", "name": "Latte", "item_group": "Drinks", "qty": "2", "note": ""},
    {"line_id": "9", "item_code": "FRIES", "name": "Fries", "item_group": "Food", "qty": "-1", "note": ""}
  ]
}
```

- **`qty`** is the change. Above zero is for the kitchen to prepare, and all of those become one new ticket. Below
  zero voids that many of the same `line_id` sent earlier. What is still being prepared is voided first.
- **`order_id`** is the same for everything sent for an order, and `line_id` for everything sent for a line.
- **`order_type`** is `dine_in`, `to_go` or `retail`.
- **Cancelling** an order is a void of everything that was sent.

Answer, with one result per request:

```json
{"api_version": 1, "results": [{"id": "5f0c…", "ok": true, "reason": "", "ticket_id": "KT-00000042", "number": "042"}]}
```

- **`number`** is what the customer is called by. It starts at `001` each day for each POS Profile, by the site's
  date, and stays the same for the whole order.
- **`ok: false`** is final, with a `reason` for the staff. The other requests are still handled.
- **Any other error** means nothing was done. Send the same requests again, with the same ids.
- **Sending an id again** changes nothing and gets the first answer, for 90 days.

## POST submit_invoice

Body: `{"name": "ACC-SINV-2026-00001"}`. Submits one draft that Barista POS made with ERPNext's own API. The POS first
checks that the invoice's total matches the sale.

```json
{"api_version": 1, "name": "ACC-SINV-2026-00001", "submitted": true}
```

An invoice that is submitted already gives the same answer. If ERPNext refuses, for example because stock is short, the
invoice stays a draft and the error says why. It must be a POS invoice of a profile this user may use.
