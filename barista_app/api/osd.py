"""For Barista OSD, which is a public screen. The contract is barista_osd/docs/api.md."""

import frappe

from barista_app import kitchen


@frappe.whitelist(methods=["GET"])
def info() -> dict:
	frappe.only_for(kitchen.DISPLAY_ROLE)
	return {"api_version": kitchen.API_VERSION, "pos_profiles": kitchen.allowed_profiles()}


@frappe.whitelist(methods=["GET"])
def get_orders(pos_profiles: str | list) -> dict:
	frappe.only_for(kitchen.DISPLAY_ROLE)
	return kitchen.customer_orders(kitchen.chosen_profiles(pos_profiles))
