"""Orders in the kitchen: what Barista POS sends, and what Barista KDS and OSD show and change.

The contract is in barista_kds/docs/api.md, barista_osd/docs/api.md and, for Barista POS, docs/pos_api.md here.
"""

import json
import random
import time
from collections.abc import Callable
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

import frappe
from frappe.model.naming import getseries
from frappe.utils import get_system_timezone, now_datetime, nowdate

API_VERSION = 1
KITCHEN_ROLE = "Barista Kitchen"
DISPLAY_ROLE = "Barista Order Display"
POS_ROLE = "Accounts User"  # what Barista POS needs anyway, to send sales

TICKET = "Barista Kitchen Ticket"
ITEM = "Barista Kitchen Ticket Item"
REQUEST = "Barista Kitchen Request"
NEW, READY, COMPLETED, SERVED = "new", "ready", "completed", "served"
ORDER_TYPES = ("dine_in", "to_go", "retail")

SERVING_MINUTES = 20  # then an order nobody marked served leaves the displays
RECENT = 30  # completed tickets a kitchen can always recall
MAX_REQUESTS = 100
KEEP_REQUESTS_DAYS = 90
TRIES = 6
# Two tills or displays wrote at the same moment. Nothing is wrong with either request.
CLASHES = (
	frappe.QueryDeadlockError,
	frappe.QueryTimeoutError,
	frappe.DuplicateEntryError,
	frappe.UniqueValidationError,
	frappe.TimestampMismatchError,
)


class Refused(Exception):
	"""The message is shown to the staff who made the request."""


# Who may see what


def allowed_profiles() -> list[str]:
	"""Enabled POS Profiles for this user: those that name them, or name nobody."""
	profiles = frappe.get_all("POS Profile", filters={"disabled": 0}, pluck="name", order_by="name")
	user = frappe.session.user
	if user == "Administrator":
		return profiles
	named: dict[str, set] = {}
	for row in frappe.get_all("POS Profile User", fields=["parent", "user"], parent_doctype="POS Profile"):
		if row.user:
			named.setdefault(row.parent, set()).add(row.user)
	limits = frappe.permissions.get_user_permissions(user).get("POS Profile")
	only = {limit.get("doc") for limit in limits} if limits else None
	return [p for p in profiles if user in named.get(p, {user}) and (only is None or p in only)]


def chosen_profiles(pos_profiles: str | list) -> list[str]:
	wanted = parse_list(pos_profiles, "pos_profiles")
	return [p for p in allowed_profiles() if p in wanted]


# Values


def parse_list(value: str | list, name: str) -> list:
	try:
		value = json.loads(value) if isinstance(value, str) else value
	except ValueError:
		value = None
	if not isinstance(value, list):
		frappe.throw(f"{name} must be a JSON list.", frappe.ValidationError)
	return value


def iso(value: datetime | None) -> str:
	"""Stored times have no offset and are in the site's time zone."""
	if not value:
		return ""
	return value.replace(tzinfo=ZoneInfo(get_system_timezone())).astimezone(ZoneInfo("UTC")).isoformat()


def from_iso(text: str) -> datetime:
	"""The time in the site's time zone. Never later than now, in case the sender's clock is ahead."""
	try:
		value = datetime.fromisoformat(text)
	except (TypeError, ValueError):
		raise Refused("The time it was sent isn't valid.") from None
	if value.tzinfo is None:
		raise Refused("The time it was sent has no UTC offset.")
	return min(value.astimezone(ZoneInfo(get_system_timezone())).replace(tzinfo=None), now_datetime())


def quantity(value) -> str:
	return f"{Decimal(str(value or 0)).normalize():f}"


# Handling a request once


def answer_each(requests: str | list, name: str, handle: Callable[[dict], dict]) -> dict:
	"""Handle each in turn. One that was handled before changes nothing and gets the same answer.

	A refusal is an answer too. Anything unexpected fails the whole call and undoes it, so it can be sent again.
	"""
	requests = parse_list(requests, name)
	if len(requests) > MAX_REQUESTS:
		frappe.throw(f"Send at most {MAX_REQUESTS} at a time.", frappe.ValidationError)
	return retrying(lambda: {"api_version": API_VERSION, "results": [_answer_once(r, handle) for r in requests]})


def retrying(work: Callable[[], dict]) -> dict:
	"""Do all the work of a call, again if it clashed with another one."""
	for left in reversed(range(TRIES)):
		try:
			return work()
		except CLASHES:
			if not left:
				raise
			frappe.db.rollback()  # all of this call, which then starts again
			frappe.clear_messages()
			time.sleep(random.uniform(0.02, 0.15))


def _answer_once(request: dict, handle: Callable[[dict], dict]) -> dict:
	request_id = request.get("id") if isinstance(request, dict) else None
	if not isinstance(request_id, str) or not 0 < len(request_id) <= 140:
		frappe.throw("Every request needs an id.", frappe.ValidationError)
	if earlier := frappe.db.get_value(REQUEST, request_id, "result"):
		return json.loads(earlier)
	# Stored first: if the same one arrives twice at once, the second fails here and then finds this answer.
	record = frappe.get_doc({"doctype": REQUEST, "request_id": request_id}).insert(ignore_permissions=True)
	frappe.db.savepoint("barista_request")
	try:
		answer = {"id": request_id, "ok": True, "reason": "", **handle(request)}
	except Refused as e:
		frappe.db.rollback(save_point="barista_request")
		answer = {"id": request_id, "ok": False, "reason": str(e)}
	record.db_set("result", json.dumps(answer), update_modified=False)
	return answer


def forget_old_requests() -> None:
	"""Daily. Nothing is sent again after this long."""
	frappe.db.delete(REQUEST, {"creation": ("<", now_datetime() - timedelta(days=KEEP_REQUESTS_DAYS))})


# From Barista POS


def receive_order(request: dict) -> dict:
	"""New items become a ticket. Negative quantities void what was sent before."""
	order_id, profile = _text(request, "order_id", required=True), _text(request, "pos_profile", required=True)
	if profile not in allowed_profiles():
		raise Refused(f"This user can't send orders for the POS Profile {profile}.")
	if request.get("order_type") not in ORDER_TYPES:
		raise Refused("The order type isn't known.")
	lines = [_order_line(x) for x in request.get("lines") or []]
	if not lines:
		raise Refused("The order has no items.")

	for line in lines:
		if line["qty"] < 0:
			_void(order_id, profile, line["line_id"], -line["qty"])
	added = [x for x in lines if x["qty"] > 0]
	number = frappe.db.get_value(TICKET, {"order_id": order_id, "pos_profile": profile}, "number")
	if not added:
		return {"ticket_id": "", "number": number or ""}
	ticket = frappe.get_doc(
		{
			"doctype": TICKET,
			"order_id": order_id,
			"pos_profile": profile,
			"number": number or _next_number(profile),
			"order_type": request["order_type"],
			"table_name": _text(request, "table"),
			"customer_name": _text(request, "customer_name"),
			"server_name": _text(request, "server"),
			"sent_at": from_iso(request.get("sent_at")),
			"items": added,
		}
	).insert(ignore_permissions=True)
	return {"ticket_id": ticket.name, "number": ticket.number}


def _text(source: dict, key: str, required: bool = False) -> str:
	value = str(source.get(key) or "").strip()[:140]
	if required and not value:
		raise Refused(f"The order has no {key}.")
	return value


def _order_line(raw: dict) -> dict:
	try:
		qty = Decimal(str(raw["qty"]))
	except (KeyError, InvalidOperation):
		raise Refused("An item has no valid quantity.") from None
	if not qty.is_finite() or not qty or abs(qty) > 99999:
		raise Refused("An item has no valid quantity.")
	return {
		"line_id": _text(raw, "line_id", required=True),
		"item_code": _text(raw, "item_code", required=True),
		"item_name": _text(raw, "name") or _text(raw, "item_code"),
		"item_group": _text(raw, "item_group"),
		"note": _text(raw, "note"),
		"qty": qty,
		"state": NEW,
	}


def _next_number(profile: str) -> str:
	"""001, 002 and so on, from the start each day for each POS Profile."""
	return getseries(f"BARISTA-{nowdate()}-{profile}"[:140], 3)


def _void(order_id: str, profile: str, line_id: str, qty: Decimal) -> None:
	"""Take it from what is still being prepared first, the latest ticket before earlier ones."""
	names = frappe.get_all(TICKET, {"order_id": order_id, "pos_profile": profile}, pluck="name", order_by="name desc")
	tickets = [frappe.get_doc(TICKET, name, for_update=True) for name in names]
	rows = [(t, x) for t in tickets for x in t.items if x.line_id == line_id]
	for ticket, row in sorted(rows, key=lambda pair: pair[1].state == COMPLETED):
		take = min(qty, Decimal(str(row.qty)) - Decimal(str(row.void_qty or 0)))
		if take <= 0:
			continue
		row.void_qty = Decimal(str(row.void_qty or 0)) + take
		if row.state == READY:  # so that the kitchen notices
			row.state, row.state_at = NEW, now_datetime()
		ticket.save(ignore_permissions=True)
		qty -= take


# From Barista KDS


def apply_action(action: dict) -> dict:
	name, state = str(action.get("ticket_id") or ""), action.get("state")
	if not name or not frappe.db.exists(TICKET, name):
		raise Refused("That order no longer exists.")
	ticket = frappe.get_doc(TICKET, name, for_update=True)
	if ticket.pos_profile not in allowed_profiles():
		raise Refused("This display can't change orders of that branch.")
	if state == SERVED:
		if not ticket.completed_at:
			raise Refused(f"Order {ticket.number} is being prepared again.")
		ticket.served = 1
		ticket.save(ignore_permissions=True)
		return {}
	if state not in (NEW, READY, COMPLETED):
		raise Refused("This display and barista_app don't match. Update barista_app.")

	wanted = {str(x) for x in action.get("line_ids") or []}
	rows = [x for x in ticket.items if x.line_id in wanted]
	if not rows or len(rows) != len(wanted):
		raise Refused("That order no longer exists.")
	if state == COMPLETED:
		for row in ticket.items:
			if row.line_id not in wanted and row.state == NEW and row.void_qty < row.qty:
				raise Refused(f"{row.item_group or row.item_name} is still being prepared.")
		rows = ticket.items
	now = now_datetime()
	for row in rows:
		row.state, row.state_at = state, now
	if state == NEW:
		ticket.served = 0
	ticket.completed_at = now if all(x.state == COMPLETED for x in ticket.items) else None
	ticket.save(ignore_permissions=True)
	return {}


# What the displays show


def _serving_since() -> datetime:
	return now_datetime() - timedelta(minutes=SERVING_MINUTES)


def _with_items(tickets: list) -> list:
	items: dict[str, list] = {}
	if tickets:
		for row in frappe.get_all(
			ITEM,
			filters={"parent": ("in", [t.name for t in tickets]), "parenttype": TICKET},
			fields=["parent", "line_id", "item_code", "item_name", "item_group", "note", "qty", "void_qty", "state", "state_at"],
			order_by="idx",
		):
			items.setdefault(row.parent, []).append(row)
	for ticket in tickets:
		ticket["lines"] = items.get(ticket.name, [])
	return tickets


def _tickets(filters: dict, **options) -> list:
	return frappe.get_all(TICKET, filters=filters, fields=[
		"name", "order_id", "number", "pos_profile", "order_type", "table_name", "customer_name", "server_name",
		"sent_at", "completed_at", "served",
	], **options)


def kitchen_tickets(profiles: list[str]) -> dict:
	answer = {"api_version": API_VERSION, "now": iso(now_datetime()), "active": [], "completed": []}
	if not profiles:
		return answer
	mine, since = {"pos_profile": ("in", profiles)}, _serving_since()
	active = _tickets({**mine, "completed_at": ("is", "not set")}, order_by="sent_at, name")
	recent = _tickets({**mine, "completed_at": ("is", "set")}, order_by="completed_at desc", limit=RECENT)
	serving = _tickets({**mine, "completed_at": (">=", since), "served": 0}, order_by="completed_at desc")
	completed = list({t.name: t for t in [*recent, *serving]}.values())
	_with_items(active + completed)
	return {
		**answer,
		"active": [_ticket(t, since) for t in active],
		"completed": [_ticket(t, since) for t in completed],
	}


def _ticket(t, since: datetime) -> dict:
	return {
		"id": t.name,
		"order_id": t.order_id,
		"number": t.number or "",
		"pos_profile": t.pos_profile,
		"order_type": t.order_type,
		"table": t.table_name or "",
		"customer_name": t.customer_name or "",
		"server": t.server_name or "",
		"sent_at": iso(t.sent_at),
		"served": _served(t, since),
		"lines": [
			{
				"id": x.line_id,
				"item_code": x.item_code,
				"name": x.item_name,
				"item_group": x.item_group or "",
				"qty": quantity(x.qty),
				"void_qty": quantity(x.void_qty),
				"note": x.note or "",
				"state": x.state,
				"state_at": iso(x.state_at),
			}
			for x in t.lines
		],
	}


def _served(ticket, since: datetime) -> bool:
	return bool(ticket.completed_at and (ticket.served or ticket.completed_at < since))


def customer_orders(profiles: list[str]) -> dict:
	"""Numbers only: this is shown to the public."""
	answer = {"api_version": API_VERSION, "now": iso(now_datetime()), "preparing": [], "serving": []}
	if not profiles:
		return answer
	mine, since = {"pos_profile": ("in", profiles)}, _serving_since()
	shown = _tickets({**mine, "completed_at": ("is", "not set")})
	shown += _tickets({**mine, "completed_at": (">=", since), "served": 0})
	if not shown:
		return answer
	orders: dict[str, list] = {}
	whole = _tickets({**mine, "order_id": ("in", list({t.order_id for t in shown}))}, order_by="sent_at, name")
	for ticket in _with_items(whole):
		orders.setdefault(ticket.order_id, []).append(ticket)
	for order_id, tickets in orders.items():
		if all(x.void_qty >= x.qty for t in tickets for x in t.lines) or all(_served(t, since) for t in tickets):
			continue
		ready = all(t.completed_at for t in tickets)
		when = max(t.completed_at for t in tickets) if ready else min(t.sent_at for t in tickets)
		answer["serving" if ready else "preparing"].append(
			{"id": order_id, "number": tickets[0].number, "since": iso(when)}
		)
	return answer
