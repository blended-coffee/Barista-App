"""The contract with Barista POS, KDS and OSD. Everything is rolled back."""

import json
import unittest
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

import frappe
from frappe.utils import now_datetime

from barista_app import kitchen
from barista_app.api import kds, osd, pos
from barista_app.install import WALK_IN, set_up

MAIN, OTHER = "_Test Barista Main", "_Test Barista Other"


class TestKitchen(unittest.TestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		set_up()
		for name in (MAIN, OTHER):
			profile = frappe.new_doc("POS Profile")
			profile.update({"name": name, "disabled": 0})
			profile.db_insert()  # without the company and accounts that a real one needs
		self.users = {
			role: self.user(f"_test_{role.lower().replace(' ', '_')}@example.com", role)
			for role in (kitchen.POS_ROLE, kitchen.KITCHEN_ROLE, kitchen.DISPLAY_ROLE)
		}
		self.count = 0

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()

	def user(self, email, role):
		user = frappe.new_doc("User")
		user.update({"email": email, "first_name": role, "send_welcome_email": 0, "roles": [{"role": role}]})
		user.flags.no_welcome_mail = True
		return user.insert(ignore_permissions=True).name

	def as_(self, role):
		frappe.set_user(self.users[role])

	def send(self, *lines, order="o1", request=None, profile=MAIN, **more):
		"""Lines are (line id, item, group, quantity)."""
		self.count += 1
		self.as_(kitchen.POS_ROLE)
		body = {
			"id": request or f"r{self.count}", "order_id": order, "pos_profile": profile, "order_type": "dine_in",
			"table": "T1", "customer_name": "Miguel", "server": "Ana", "sent_at": datetime.now(UTC).isoformat(),
			"lines": [
				{"line_id": n, "item_code": item.upper(), "name": item, "item_group": group, "qty": qty}
				for n, item, group, qty in lines
			],
			**more,
		}
		return pos.send_orders(json.dumps([body]))["results"][0]

	def act(self, ticket, state, *lines, action=None):
		self.count += 1
		self.as_(kitchen.KITCHEN_ROLE)
		body = {"id": action or f"a{self.count}", "ticket_id": ticket, "line_ids": lines, "state": state}
		return kds.apply_actions([body])["results"][0]

	def tickets(self, *profiles):
		self.as_(kitchen.KITCHEN_ROLE)
		return kds.get_tickets(json.dumps(profiles or [MAIN]))

	def orders(self):
		self.as_(kitchen.DISPLAY_ROLE)
		answer = osd.get_orders([MAIN])
		return [o["number"] for o in answer["preparing"]], [o["number"] for o in answer["serving"]]

	def test_an_order_from_pos_to_customer(self):
		sent = self.send(("1", "Latte", "Drinks", "2"), ("2", "Carbonara", "Food", "0.5"))
		self.assertEqual((sent["ok"], sent["number"]), (True, "001"))
		answer = self.tickets()
		(ticket,) = answer["active"]
		self.assertEqual(
			{k: ticket[k] for k in ("id", "number", "table", "customer_name", "server", "order_type", "served")},
			{"id": sent["ticket_id"], "number": "001", "table": "T1", "customer_name": "Miguel", "server": "Ana",
			 "order_type": "dine_in", "served": False},
		)
		self.assertEqual([(x["id"], x["name"], x["item_group"], x["qty"], x["void_qty"], x["state"], x["state_at"])
			for x in ticket["lines"]],
			[("1", "Latte", "Drinks", "2", "0", "new", ""), ("2", "Carbonara", "Food", "0.5", "0", "new", "")])
		age = datetime.fromisoformat(answer["now"]) - datetime.fromisoformat(ticket["sent_at"])
		self.assertTrue(timedelta(0) <= age < timedelta(seconds=30))
		self.assertEqual(self.orders(), (["001"], []))

		self.assertEqual(self.act(ticket["id"], "completed", "1")["reason"], "Food is still being prepared.")
		self.assertTrue(self.act(ticket["id"], "ready", "2")["ok"])
		self.assertFalse(self.act(ticket["id"], "served")["ok"])
		self.assertTrue(self.act(ticket["id"], "completed", "1")["ok"])
		self.assertEqual(self.tickets()["active"], [])
		self.assertEqual({x["state"] for x in self.tickets()["completed"][0]["lines"]}, {"completed"})
		self.assertEqual(self.orders(), ([], ["001"]))

		self.assertTrue(self.act(ticket["id"], "served")["ok"])
		self.assertTrue(self.tickets()["completed"][0]["served"])
		self.assertEqual(self.orders(), ([], []))
		self.assertTrue(self.act(ticket["id"], "new", "1")["ok"])  # recalled
		self.assertFalse(self.tickets()["active"][0]["served"])
		self.assertEqual(self.orders(), (["001"], []))

	def test_sending_twice_changes_nothing(self):
		first = self.send(("1", "Latte", "Drinks", 1), request="same")
		self.assertEqual(self.send(("1", "Latte", "Drinks", 1), request="same"), first)
		self.assertEqual(len(self.tickets()["active"]), 1)
		done = self.act(first["ticket_id"], "completed", "1", action="tap")
		self.act(first["ticket_id"], "new", "1")
		self.assertEqual(self.act(first["ticket_id"], "completed", "1", action="tap"), done)
		self.assertEqual(len(self.tickets()["active"]), 1)

	def test_numbers(self):
		self.assertEqual(self.send(("1", "Latte", "Drinks", 1))["number"], "001")
		self.assertEqual(self.send(("1", "Latte", "Drinks", 1), order="o2")["number"], "002")
		self.assertEqual(self.send(("2", "Mocha", "Drinks", 1))["number"], "001")  # more for the first order
		self.assertEqual(self.send(("1", "Latte", "Drinks", 1), order="o3", profile=OTHER)["number"], "001")
		self.assertEqual({t["pos_profile"] for t in self.tickets()["active"]}, {MAIN})
		self.assertEqual(len(self.tickets(MAIN, OTHER)["active"]), 4)

	def test_voids(self):
		first = self.send(("1", "Latte", "Drinks", 2), ("2", "Fries", "Food", 1))["ticket_id"]
		second = self.send(("1", "Latte", "Drinks", 1))["ticket_id"]
		self.act(first, "ready", "1")

		def voided():
			return {(t["id"], x["id"]): (x["void_qty"], x["state"]) for t in self.tickets()["active"] for x in t["lines"]}

		self.assertEqual(self.send(("1", "Latte", "Drinks", -2)), {
			"id": "r4", "ok": True, "reason": "", "ticket_id": "", "number": "001"})
		self.assertEqual(voided(), {(first, "1"): ("1", "new"), (first, "2"): ("0", "new"), (second, "1"): ("1", "new")})
		self.send(("1", "Latte", "Drinks", -1), ("2", "Fries", "Food", -1))  # cancelled
		self.assertEqual({v[0] for v in voided().values()}, {"1", "2"})
		self.assertEqual(self.orders(), ([], []))

	def test_void_spares_what_is_completed(self):
		first = self.send(("1", "Latte", "Drinks", 1))["ticket_id"]
		self.act(first, "completed", "1")
		self.send(("1", "Latte", "Drinks", 1))
		self.send(("1", "Latte", "Drinks", -1))
		answer = self.tickets()
		self.assertEqual(answer["active"][0]["lines"][0]["void_qty"], "1")
		self.assertEqual((answer["completed"][0]["lines"][0]["void_qty"], answer["completed"][0]["lines"][0]["state"]),
			("0", "completed"))

	def test_forgotten_orders_leave_the_displays(self):
		ticket = self.send(("1", "Latte", "Drinks", 1))["ticket_id"]
		self.act(ticket, "completed", "1")
		self.assertEqual(self.orders(), ([], ["001"]))
		frappe.db.set_value(kitchen.TICKET, ticket, "completed_at", now_datetime() - timedelta(minutes=21))
		self.assertEqual(self.orders(), ([], []))
		self.assertTrue(self.tickets()["completed"][0]["served"])

	def test_refusals_are_answers_and_do_not_stop_the_rest(self):
		self.as_(kitchen.POS_ROLE)
		good = {"id": "g", "order_id": "x", "pos_profile": MAIN, "order_type": "to_go",
			"sent_at": "2026-01-01T08:00:00+08:00", "lines": [{"line_id": "1", "item_code": "A", "qty": "1"}]}
		bad = [
			{**good, "id": "b1", "pos_profile": "Nowhere"}, {**good, "id": "b2", "lines": []},
			{**good, "id": "b3", "sent_at": "2026-01-01T08:00:00"}, {**good, "id": "b4", "order_type": "?"},
			{**good, "id": "b5", "lines": [{"line_id": "1", "item_code": "A", "qty": "NaN"}]},
		]
		results = pos.send_orders([*bad, good])["results"]
		self.assertEqual([r["ok"] for r in results], [False] * 5 + [True])
		self.assertTrue(all(r["reason"] for r in results[:5]))
		self.assertEqual(self.tickets()["active"][0]["sent_at"], "2026-01-01T00:00:00+00:00")
		self.assertFalse(self.act("KT-none", "ready", "1")["ok"])

	def test_walk_in_customer(self):
		set_up()  # again: still one
		names = frappe.get_all("Customer", {"customer_name": WALK_IN}, pluck="name")
		self.assertEqual(len(names), 1)
		self.as_(kitchen.POS_ROLE)
		self.assertEqual(pos.info()["walk_in_customer"], names[0])
		frappe.db.set_value("Customer", names[0], "disabled", 1)
		self.assertEqual(pos.info()["walk_in_customer"], "")

	def test_submit_invoice(self):
		def invoice(profile=MAIN, is_pos=1, docstatus=0):
			self.count += 1
			doc = frappe.new_doc("Sales Invoice")
			doc.update({"name": f"_T-SINV-{self.count}", "is_pos": is_pos, "pos_profile": profile, "docstatus": docstatus})
			doc.db_insert()
			return doc.name

		done = []
		draft, finished, cancelled, desk = invoice(), invoice(docstatus=1), invoice(docstatus=2), invoice(is_pos=0)
		hidden = invoice(OTHER)
		frappe.get_doc(
			{"doctype": "POS Profile User", "parent": OTHER, "parenttype": "POS Profile", "parentfield": "applicable_for_users",
			"user": "Administrator"}
		).db_insert()
		self.as_(kitchen.POS_ROLE)
		with patch("erpnext.accounts.doctype.sales_invoice.sales_invoice.SalesInvoice.submit", lambda d: done.append(d.name)):
			self.assertTrue(pos.submit_invoice(draft)["submitted"])
			self.assertTrue(pos.submit_invoice(finished)["submitted"])
			self.assertRaises(frappe.ValidationError, pos.submit_invoice, cancelled)
			for name in (desk, hidden):
				self.assertRaises(frappe.PermissionError, pos.submit_invoice, name)
		self.assertEqual(done, [draft])

	def test_who_may_do_what(self):
		calls = {
			kitchen.POS_ROLE: [pos.info, lambda: pos.send_orders([])],
			kitchen.KITCHEN_ROLE: [kds.info, lambda: kds.get_tickets([MAIN]), lambda: kds.apply_actions([])],
			kitchen.DISPLAY_ROLE: [osd.info, lambda: osd.get_orders([MAIN])],
		}
		for role in calls:
			self.as_(role)
			for owner, methods in calls.items():
				for method in methods:
					if owner == role:
						method()
					else:
						self.assertRaises(frappe.PermissionError, method)

	def test_a_user_sees_only_their_branches(self):
		ticket = self.send(("1", "Latte", "Drinks", 1), order="o9", profile=OTHER)["ticket_id"]
		frappe.set_user("Administrator")
		row = frappe.new_doc("POS Profile User")
		row.update({"parent": OTHER, "parenttype": "POS Profile", "parentfield": "applicable_for_users",
			"user": self.users[kitchen.POS_ROLE]})
		row.db_insert()
		self.as_(kitchen.KITCHEN_ROLE)
		self.assertEqual([p for p in kds.info()["pos_profiles"] if p.startswith("_Test")], [MAIN])
		self.assertEqual(self.tickets(OTHER)["active"], [])
		self.assertFalse(self.act(ticket, "ready", "1")["ok"])


if __name__ == "__main__":
	unittest.main()
