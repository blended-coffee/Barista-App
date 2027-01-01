"""Loyalty cards for Barista POS. ERPNext keeps the points; this adds the card's number to its customers."""

import frappe
from erpnext.accounts.doctype.loyalty_program.loyalty_program import get_loyalty_details
from frappe.utils import cint

from barista_app.kitchen import allowed_profiles, quantity

CARD_FIELD = "barista_loyalty_card"


def look_up(pos_profile: str, card: str) -> dict:
	"""Whose card it is and what its points are worth, or why it can't be used."""
	if pos_profile not in allowed_profiles():
		frappe.throw(f"This user can't use the POS Profile {pos_profile}.", frappe.PermissionError)
	card = card.strip()
	customer = card and frappe.db.get_value(
		"Customer", {CARD_FIELD: card}, ["name", "customer_name", "loyalty_program", "disabled"], as_dict=True
	)
	if not customer:
		return _refused(f"No customer in ERPNext has the loyalty card {card}.")
	if customer.disabled:
		return _refused(f"{customer.customer_name} is disabled in ERPNext.")
	if not customer.loyalty_program:
		return _refused(f"{customer.customer_name} isn't in a Loyalty Program in ERPNext.")
	company, currency = frappe.db.get_value("POS Profile", pos_profile, ["company", "currency"])
	program = frappe.db.get_value(
		"Loyalty Program", customer.loyalty_program, ["company", "conversion_factor", "expense_account"], as_dict=True
	)
	if program.company != company:
		return _refused(f"The Loyalty Program {customer.loyalty_program} is for another company.")

	note = ""
	if not program.expense_account:
		note = f"Points can't be used: the Loyalty Program {customer.loyalty_program} has no expense account."
	elif currency != frappe.get_cached_value("Company", company, "default_currency"):
		note = "Points can't be used: the POS Profile isn't in the company's currency."
	points = cint(get_loyalty_details(customer.name, customer.loyalty_program, company=company)["loyalty_points"])
	return {
		"ok": True,
		"reason": "",
		"customer": customer.name,
		"customer_name": customer.customer_name,
		"loyalty_program": customer.loyalty_program,
		"points": max(0, points - _in_drafts(customer.name, customer.loyalty_program)),
		"point_value": "0" if note else quantity(program.conversion_factor),
		"note": note,
	}


def _in_drafts(customer: str, loyalty_program: str) -> int:
	"""Points already used on invoices that aren't submitted, which ERPNext doesn't subtract yet."""
	used = frappe.get_all(
		"Sales Invoice",
		filters={"customer": customer, "loyalty_program": loyalty_program, "redeem_loyalty_points": 1, "docstatus": 0},
		pluck="loyalty_points",
	)
	return sum(cint(points) for points in used)


def _refused(reason: str) -> dict:
	return {"ok": False, "reason": reason}
