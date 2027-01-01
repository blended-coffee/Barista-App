"""Loyalty cards, with ERPNext's own points and invoices. Everything is rolled back."""

import unittest

import frappe
from frappe.utils import add_days, today

from barista_app import loyalty
from barista_app.api import pos
from barista_app.install import set_up


class TestLoyalty(unittest.TestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		set_up()
		self.profile = frappe.db.get_value("POS Profile", {"disabled": 0}, ["name", "company", "currency"], as_dict=True)
		if not self.profile:
			self.skipTest("The site has no POS Profile.")
		company = self.profile.company
		self.program = frappe.get_doc({
			"doctype": "Loyalty Program", "loyalty_program_name": "_Test Barista Club", "company": company,
			"loyalty_program_type": "Single Tier Program", "from_date": add_days(today(), -400), "conversion_factor": 0.5,
			"expiry_duration": 1000, "collection_rules": [{"tier_name": "All", "min_spent": 0, "collection_factor": 10}],
			"expense_account": frappe.db.get_value("Account", {"company": company, "root_type": "Expense", "is_group": 0}),
			"cost_center": frappe.db.get_value("Cost Center", {"company": company, "is_group": 0}),
		}).insert()
		self.customer = frappe.get_doc({
			"doctype": "Customer", "customer_name": "_Test Maria", "customer_type": "Individual",
			"loyalty_program": self.program.name, loyalty.CARD_FIELD: "_T90001234",
		}).insert()

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()

	def look_up(self, card="_T90001234"):
		return pos.loyalty_card(self.profile.name, card)

	def earn(self, points):
		frappe.get_doc({
			"doctype": "Loyalty Point Entry", "company": self.profile.company, "loyalty_program": self.program.name,
			"loyalty_program_tier": "All", "customer": self.customer.name, "loyalty_points": points, "purchase_amount": 1,
			"posting_date": add_days(today(), -2), "expiry_date": add_days(today(), 30),
		}).insert(ignore_mandatory=True)  # there is no invoice

	def test_a_card(self):
		self.earn(120)
		found = self.look_up(" _T90001234 ")
		self.assertTrue(found["ok"])
		self.assertEqual(
			(found["customer"], found["customer_name"], found["points"], found["point_value"], found["note"]),
			(self.customer.name, "_Test Maria", 120, "0.5", ""),
		)

	def test_points_in_drafts_are_taken(self):
		self.earn(120)
		draft = frappe.new_doc("Sales Invoice")
		draft.update({
			"name": "_Test Draft", "customer": self.customer.name, "loyalty_program": self.program.name,
			"redeem_loyalty_points": 1, "loyalty_points": 100,
		})
		draft.db_insert()
		self.assertEqual(self.look_up()["points"], 20)

	def test_refused(self):
		for card in ("", "  ", "_T-unknown"):
			self.assertFalse(self.look_up(card)["ok"])
		self.customer.db_set("disabled", 1)
		self.assertIn("disabled", self.look_up()["reason"])
		self.customer.db_set({"disabled": 0, "loyalty_program": None})
		self.assertIn("isn't in a Loyalty Program", self.look_up()["reason"])
		self.customer.db_set("loyalty_program", self.program.name)
		self.program.db_set("expense_account", None)
		self.assertEqual(self.look_up()["point_value"], "0")
		self.program.db_set("company", None)
		self.assertIn("another company", self.look_up()["reason"])

	def test_one_customer_per_card(self):
		with self.assertRaises(frappe.UniqueValidationError):
			frappe.get_doc({
				"doctype": "Customer", "customer_name": "_Test Jo", loyalty.CARD_FIELD: "_T90001234",
			}).insert()

	def test_who_may_ask(self):
		with self.assertRaises(frappe.PermissionError):
			pos.loyalty_card("_Test no such profile", "_T90001234")
		frappe.set_user("Guest")
		with self.assertRaises(frappe.PermissionError):
			self.look_up()
