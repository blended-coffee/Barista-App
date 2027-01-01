import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_field

from barista_app.kitchen import DISPLAY_ROLE, KITCHEN_ROLE
from barista_app.loyalty import CARD_FIELD

WALK_IN = "Walk-in Customer"


def set_up() -> None:
	"""After install and after each migrate. Adds only what is missing."""
	add_roles()
	add_walk_in_customer()
	add_loyalty_card()


def add_roles() -> None:
	"""For the users of the displays. Neither can open the desk."""
	for role in (KITCHEN_ROLE, DISPLAY_ROLE):
		if not frappe.db.exists("Role", role):
			frappe.get_doc({"doctype": "Role", "role_name": role, "desk_access": 0}).insert(ignore_permissions=True)


def add_walk_in_customer() -> None:
	"""Barista POS sells to this customer when the POS Profile has none."""
	if not frappe.db.exists("Customer", {"customer_name": WALK_IN}):
		customer = frappe.get_doc({"doctype": "Customer", "customer_name": WALK_IN, "customer_type": "Individual"})
		customer.insert(ignore_permissions=True)


def add_loyalty_card() -> None:
	"""The number on a customer's card. ERPNext has loyalty points, but no cards."""
	if not frappe.db.exists("Custom Field", {"dt": "Customer", "fieldname": CARD_FIELD}):
		create_custom_field(
			"Customer",
			{
				"fieldname": CARD_FIELD,
				"label": "Loyalty Card",
				"fieldtype": "Data",
				"insert_after": "loyalty_program",
				"description": "The number on the card, which Barista POS scans.",
				"unique": 1,
				"no_copy": 1,
				"module": "Barista App",
			},
		)


def walk_in_customer() -> str:
	"""Its id, which differs from its name if customers are numbered. Empty if it was removed or disabled."""
	return frappe.db.get_value("Customer", {"customer_name": WALK_IN, "disabled": 0}) or ""
