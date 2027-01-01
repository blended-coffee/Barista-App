"""For Barista POS. The contract is docs/pos_api.md."""

import frappe

from barista_app import __version__, kitchen, loyalty, sales
from barista_app.install import walk_in_customer


@frappe.whitelist(methods=["GET"])
def info() -> dict:
	frappe.only_for(kitchen.POS_ROLE)
	return {
		"api_version": kitchen.API_VERSION,
		"version": __version__,
		"pos_profiles": kitchen.allowed_profiles(),
		"walk_in_customer": walk_in_customer(),
	}


@frappe.whitelist(methods=["POST"])
def send_orders(requests: str | list) -> dict:
	frappe.only_for(kitchen.POS_ROLE)
	return kitchen.answer_each(requests, "requests", kitchen.receive_order)


@frappe.whitelist(methods=["POST"])
def submit_invoice(name: str) -> dict:
	frappe.only_for(kitchen.POS_ROLE)
	return {"api_version": kitchen.API_VERSION, **sales.submit(name)}


@frappe.whitelist(methods=["GET"])
def loyalty_card(pos_profile: str, card: str) -> dict:
	frappe.only_for(kitchen.POS_ROLE)
	return {"api_version": kitchen.API_VERSION, **loyalty.look_up(pos_profile, card)}
