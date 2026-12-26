"""For Barista KDS. The contract is barista_kds/docs/api.md."""

import frappe

from barista_app import kitchen


@frappe.whitelist(methods=["GET"])
def info() -> dict:
	frappe.only_for(kitchen.KITCHEN_ROLE)
	return {
		"api_version": kitchen.API_VERSION,
		"pos_profiles": kitchen.allowed_profiles(),
		"item_groups": frappe.get_all("Item Group", filters={"is_group": 0}, pluck="name", order_by="name"),
	}


@frappe.whitelist(methods=["GET"])
def get_tickets(pos_profiles: str | list) -> dict:
	frappe.only_for(kitchen.KITCHEN_ROLE)
	return kitchen.kitchen_tickets(kitchen.chosen_profiles(pos_profiles))


@frappe.whitelist(methods=["POST"])
def apply_actions(actions: str | list) -> dict:
	frappe.only_for(kitchen.KITCHEN_ROLE)
	return kitchen.answer_each(actions, "actions", kitchen.apply_action)
