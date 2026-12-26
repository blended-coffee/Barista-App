"""Sales that Barista POS has sent as Sales Invoices."""

import frappe

from barista_app.kitchen import allowed_profiles, retrying


def submit(name: str) -> dict:
	"""Submit a draft. One that is submitted already is left as it is, so this can be repeated."""

	def work() -> dict:
		invoice = frappe.get_doc("Sales Invoice", name, for_update=True)
		if not invoice.is_pos or invoice.pos_profile not in allowed_profiles():
			frappe.throw(f"This user can't submit {name}.", frappe.PermissionError)
		if invoice.docstatus.is_cancelled():
			frappe.throw(f"{name} was cancelled.")
		if invoice.docstatus.is_draft():
			invoice.submit()  # checks the user's own permission to submit
		return {"name": name, "submitted": True}

	return retrying(work)
