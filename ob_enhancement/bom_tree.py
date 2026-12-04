import json

import frappe
from frappe import _
from frappe.utils import cint, flt, fmt_money

ITEM_NODE_PREFIX = "__bom_item__::"
OPS_GROUP_PREFIX = "__bom_ops__::"
OP_NODE_PREFIX = "__bom_op__::"


@frappe.whitelist()
def get_children(doctype=None, parent=None, is_root=False, **filters):
	if not parent or parent == "BOM":
		return []

	if parent.startswith(ITEM_NODE_PREFIX):
		_prefix, bom_name, bom_item_name = parent.split("::", 2)
		return _get_item_detail_nodes(bom_name, bom_item_name)

	if parent.startswith(OPS_GROUP_PREFIX):
		_prefix, bom_name = parent.split("::", 1)
		return _get_operation_nodes(bom_name)

	return _get_bom_children(parent)


def _get_bom_children(bom_name):
	bom_doc = frappe.get_cached_doc("BOM", bom_name)
	frappe.has_permission("BOM", doc=bom_doc, throw=True)

	bom_items = list(bom_doc.items or [])
	nodes = []

	if bom_items:
		item_codes = list({d.item_code for d in bom_items})
		items_by_code = _get_items_map(item_codes)
		stock_by_key = _get_stock_map(item_codes, bom_doc.company)
		prices_by_code = _get_item_prices_map(item_codes, bom_doc.buying_price_list, bom_doc.currency)

		for row in bom_items:
			item = items_by_code.get(row.item_code, {})
			stock = _resolve_stock(stock_by_key, row.item_code, row.source_warehouse)
			unit_price = _resolve_unit_price(row, prices_by_code, item, stock)
			is_bom = 1 if row.bom_no else 0

			node = frappe._dict(
				{
					"name": row.name,
					"bom_name": bom_name,
					"item_code": row.item_code,
					"item_name": row.item_name or item.get("item_name"),
					"description": item.get("description"),
					"image": item.get("image"),
					"bom_no": row.bom_no,
					"qty": row.qty,
					"uom": row.uom,
					"stock_qty": row.stock_qty,
					"stock_uom": row.stock_uom or item.get("stock_uom"),
					"is_phantom_item": row.is_phantom_item,
					"is_sub_contracted_item": item.get("is_sub_contracted_item"),
					"operation": row.operation,
					"available_stock": stock["available_stock"],
					"reserved_stock": stock["reserved_stock"],
					"unit_price": unit_price,
					"currency": bom_doc.currency,
					"parent_bom_qty": bom_doc.quantity,
					"node_type": "bom_item",
					"is_bom": is_bom,
					"value": row.bom_no or f"{ITEM_NODE_PREFIX}{bom_name}::{row.name}",
					"expandable": 1,
				}
			)
			if not is_bom:
				node["preloaded_children"] = _build_item_detail_nodes(
					bom_name, row, item, stock, unit_price, bom_doc.currency
				)
			nodes.append(node)

	if bom_doc.with_operations and bom_doc.operations:
		nodes.append(
			frappe._dict(
				{
					"value": f"{OPS_GROUP_PREFIX}{bom_name}",
					"bom_name": bom_name,
					"item_code": _("Operations"),
					"node_type": "operations_group",
					"operations_count": len(bom_doc.operations),
					"is_bom": 0,
					"expandable": 1,
					"preloaded_children": _build_operation_nodes(bom_name, bom_doc),
				}
			)
		)

	return nodes


def _get_item_detail_nodes(bom_name, bom_item_name):
	bom_doc = frappe.get_cached_doc("BOM", bom_name)
	frappe.has_permission("BOM", doc=bom_doc, throw=True)

	row = next((d for d in bom_doc.items if d.name == bom_item_name), None)
	if not row:
		return []

	item = _get_items_map([row.item_code]).get(row.item_code, {})
	stock_by_key = _get_stock_map([row.item_code], bom_doc.company)
	stock = _resolve_stock(stock_by_key, row.item_code, row.source_warehouse)
	prices_by_code = _get_item_prices_map([row.item_code], bom_doc.buying_price_list, bom_doc.currency)
	unit_price = _resolve_unit_price(row, prices_by_code, item, stock)

	return _build_item_detail_nodes(bom_name, row, item, stock, unit_price, bom_doc.currency)


def _build_item_detail_nodes(bom_name, row, item, stock, unit_price, currency):
	uom = row.uom or row.stock_uom or item.get("stock_uom") or ""
	stock_uom = row.stock_uom or item.get("stock_uom") or uom
	price_str = fmt_money(unit_price, currency=currency)
	if uom:
		price_str = f"{price_str}/{uom}"

	details = [
		("req_qty", _("Required Qty"), f"{flt(row.qty):g} {uom}".strip()),
		("unit_price", _("Unit Price"), price_str),
		("avail_stock", _("Available Stock"), f"{flt(stock['available_stock']):g} {stock_uom}".strip()),
		("res_stock", _("Reserved Stock"), f"{flt(stock['reserved_stock']):g} {stock_uom}".strip()),
	]
	if row.operation:
		details.append(("operation", _("Operation"), row.operation))

	return [
		frappe._dict(
			{
				"value": f"{ITEM_NODE_PREFIX}{bom_name}::{row.name}::{key}",
				"node_type": "detail",
				"detail_label": label,
				"detail_value": value,
				"expandable": 0,
			}
		)
		for key, label, value in details
	]


def _get_operation_nodes(bom_name):
	bom_doc = frappe.get_cached_doc("BOM", bom_name)
	frappe.has_permission("BOM", doc=bom_doc, throw=True)
	return _build_operation_nodes(bom_name, bom_doc)


def _build_operation_nodes(bom_name, bom_doc):
	ops = sorted(bom_doc.operations or [], key=lambda d: (d.sequence_id or 0, d.idx or 0))
	return [
		frappe._dict(
			{
				"value": f"{OP_NODE_PREFIX}{bom_name}::{op.name}",
				"node_type": "operation",
				"operation": op.operation,
				"workstation": op.workstation,
				"time_in_mins": flt(op.time_in_mins),
				"operating_cost": flt(op.operating_cost),
				"currency": bom_doc.currency,
				"expandable": 0,
			}
		)
		for op in ops
	]


def _get_items_map(item_codes):
	items = frappe.get_all(
		"Item",
		fields=[
			"name",
			"image",
			"description",
			"stock_uom",
			"item_name",
			"is_sub_contracted_item",
			"valuation_rate",
			"last_purchase_rate",
		],
		filters={"name": ["in", item_codes]},
	)
	return {d.name: d for d in items}


def _get_stock_map(item_codes, company=None):
	warehouses = (
		frappe.get_all("Warehouse", filters={"company": company}, pluck="name") if company else None
	)
	if warehouses is not None and not warehouses:
		return {}

	bin_filters = {"item_code": ["in", item_codes]}
	if warehouses is not None:
		bin_filters["warehouse"] = ["in", warehouses]

	bins = frappe.get_all(
		"Bin",
		fields=[
			"item_code",
			"warehouse",
			"actual_qty",
			"reserved_qty",
			"reserved_qty_for_production",
			"reserved_qty_for_sub_contract",
			"reserved_qty_for_production_plan",
			"reserved_stock",
			"valuation_rate",
		],
		filters=bin_filters,
	)

	stock_map = {}
	for b in bins:
		# Avoid double-counting when Stock Reservation Entries overlap order-level reservations.
		order_reserved = (
			flt(b.reserved_qty)
			+ flt(b.reserved_qty_for_production)
			+ flt(b.reserved_qty_for_sub_contract)
			+ flt(b.reserved_qty_for_production_plan)
		)
		reserved = max(order_reserved, flt(b.reserved_stock))
		entry = {
			"available_stock": flt(b.actual_qty),
			"reserved_stock": reserved,
			"valuation_rate": flt(b.valuation_rate),
		}
		stock_map[(b.item_code, b.warehouse)] = entry

		agg = stock_map.setdefault(
			(b.item_code, None),
			{"available_stock": 0.0, "reserved_stock": 0.0, "valuation_rate": 0.0},
		)
		agg["available_stock"] += entry["available_stock"]
		agg["reserved_stock"] += entry["reserved_stock"]
		if not agg["valuation_rate"] and entry["valuation_rate"]:
			agg["valuation_rate"] = entry["valuation_rate"]

	return stock_map


def _resolve_stock(stock_map, item_code, source_warehouse=None):
	key = (item_code, source_warehouse) if source_warehouse else (item_code, None)
	return stock_map.get(key) or {"available_stock": 0.0, "reserved_stock": 0.0, "valuation_rate": 0.0}


def _get_item_prices_map(item_codes, price_list=None, currency=None):
	filters = {"item_code": ["in", item_codes], "buying": 1}
	if price_list:
		filters["price_list"] = price_list
	if currency:
		filters["currency"] = currency

	prices = frappe.get_all(
		"Item Price",
		fields=["item_code", "price_list_rate"],
		filters=filters,
		order_by="valid_from desc, modified desc",
	)
	price_map = {}
	for p in prices:
		price_map.setdefault(p.item_code, flt(p.price_list_rate))
	return price_map


def _resolve_unit_price(bom_item, prices_by_code, item, stock):
	return (
		flt(bom_item.get("rate"))
		or flt(prices_by_code.get(bom_item.get("item_code")))
		or flt(stock.get("valuation_rate"))
		or flt(item.get("valuation_rate"))
	)


def _parse_json_list(val):
	if isinstance(val, str):
		return json.loads(val) if val.strip() else []
	return list(val or [])


def _build_bom_doc(
	item,
	items,
	company=None,
	quantity=1,
	currency=None,
	rm_cost_as_per="Valuation Rate",
	buying_price_list=None,
	with_operations=0,
	routing=None,
	operations=None,
	transfer_material_against="Work Order",
	is_active=1,
	is_default=1,
	allow_alternative_item=0,
	submit_bom=0,
):
	frappe.has_permission("BOM", "create", throw=True)
	items_list = [d for d in _parse_json_list(items) if d.get("item_code")]
	if not items_list:
		frappe.throw(_("Please add at least one raw material."))

	ops_list = [d for d in _parse_json_list(operations) if d.get("operation")]
	use_ops = 1 if (cint(with_operations) or ops_list or routing) else 0

	bom_dict = {
		"doctype": "BOM",
		"item": item,
		"company": company or frappe.defaults.get_user_default("Company"),
		"quantity": flt(quantity) or 1,
		"rm_cost_as_per": rm_cost_as_per or "Valuation Rate",
		"buying_price_list": buying_price_list,
		"with_operations": use_ops,
		"routing": routing,
		"transfer_material_against": transfer_material_against or "Work Order",
		"is_active": cint(is_active),
		"is_default": cint(is_default),
		"allow_alternative_item": cint(allow_alternative_item),
		"items": [
			{
				"item_code": d.get("item_code"),
				"qty": flt(d.get("qty")) or 1,
				"uom": d.get("uom") or frappe.get_cached_value("Item", d.get("item_code"), "stock_uom"),
				"source_warehouse": d.get("source_warehouse"),
				"bom_no": d.get("bom_no"),
				"operation": d.get("operation"),
			}
			for d in items_list
		],
	}
	if currency:
		bom_dict["currency"] = currency
	if ops_list:
		bom_dict["operations"] = [
			{
				"operation": op.get("operation"),
				"workstation": op.get("workstation"),
				"time_in_mins": flt(op.get("time_in_mins")),
				"operating_cost": flt(op.get("operating_cost")),
			}
			for op in ops_list
		]

	bom_doc = frappe.get_doc(bom_dict)
	bom_doc.insert()
	if cint(submit_bom):
		bom_doc.submit()
	return bom_doc


@frappe.whitelist()
def create_bom(
	item,
	items,
	company=None,
	quantity=1,
	rm_cost_as_per="Valuation Rate",
	buying_price_list=None,
	with_operations=0,
	routing=None,
	operations=None,
	transfer_material_against="Work Order",
	is_active=1,
	is_default=1,
	allow_alternative_item=0,
	submit_bom=0,
):
	bom_doc = _build_bom_doc(
		item=item,
		items=items,
		company=company,
		quantity=quantity,
		rm_cost_as_per=rm_cost_as_per,
		buying_price_list=buying_price_list,
		with_operations=with_operations,
		routing=routing,
		operations=operations,
		transfer_material_against=transfer_material_against,
		is_active=is_active,
		is_default=is_default,
		allow_alternative_item=allow_alternative_item,
		submit_bom=submit_bom,
	)
	return bom_doc.name


@frappe.whitelist()
def add_bom_item(bom_name, item_code, qty=1, uom=None, source_warehouse=None, bom_no=None, operation=None):
	bom_doc = frappe.get_doc("BOM", bom_name)
	frappe.has_permission("BOM", "write", doc=bom_doc, throw=True)
	if bom_doc.docstatus != 0:
		frappe.throw(_("BOM {0} is submitted. Amend it or create a New Version to add materials.").format(bom_name))

	bom_doc.append(
		"items",
		{
			"item_code": item_code,
			"qty": flt(qty) or 1,
			"uom": uom or frappe.get_cached_value("Item", item_code, "stock_uom"),
			"source_warehouse": source_warehouse,
			"bom_no": bom_no,
			"operation": operation,
		},
	)
	bom_doc.save()
	return bom_doc.name


@frappe.whitelist()
def add_bom_operation(bom_name, operation, workstation=None, time_in_mins=0, operating_cost=0):
	bom_doc = frappe.get_doc("BOM", bom_name)
	frappe.has_permission("BOM", "write", doc=bom_doc, throw=True)
	if bom_doc.docstatus != 0:
		frappe.throw(_("BOM {0} is submitted. Amend it or create a New Version to add operations.").format(bom_name))

	bom_doc.with_operations = 1
	bom_doc.append(
		"operations",
		{
			"operation": operation,
			"workstation": workstation,
			"time_in_mins": flt(time_in_mins),
			"operating_cost": flt(operating_cost),
		},
	)
	bom_doc.save()
	return bom_doc.name


@frappe.whitelist()
def create_sub_bom(
	parent_bom,
	bom_item_name,
	items,
	quantity=1,
	rm_cost_as_per=None,
	buying_price_list=None,
	with_operations=0,
	routing=None,
	operations=None,
	submit_bom=1,
):
	parent_doc = frappe.get_doc("BOM", parent_bom)
	frappe.has_permission("BOM", "write", doc=parent_doc, throw=True)

	row = next((d for d in parent_doc.items if d.name == bom_item_name), None)
	if not row:
		frappe.throw(_("BOM Item {0} not found in {1}.").format(bom_item_name, parent_bom))

	sub_bom = _build_bom_doc(
		item=row.item_code,
		items=items,
		company=parent_doc.company,
		currency=parent_doc.currency,
		quantity=quantity,
		rm_cost_as_per=rm_cost_as_per or parent_doc.rm_cost_as_per,
		buying_price_list=buying_price_list or parent_doc.buying_price_list,
		with_operations=with_operations,
		routing=routing,
		operations=operations,
		submit_bom=submit_bom,
	)

	linked = False
	if parent_doc.docstatus == 0:
		row.bom_no = sub_bom.name
		parent_doc.save()
		linked = True

	return {"sub_bom": sub_bom.name, "linked": linked}


@frappe.whitelist()
def perform_bom_action(bom_name, action):
	bom_doc = frappe.get_doc("BOM", bom_name)

	if action == "submit":
		frappe.has_permission("BOM", "submit", doc=bom_doc, throw=True)
		bom_doc.submit()
		return {"bom": bom_doc.name, "message": _("BOM {0} submitted").format(bom_doc.name)}

	if action == "cancel":
		frappe.has_permission("BOM", "cancel", doc=bom_doc, throw=True)
		bom_doc.cancel()
		return {"bom": bom_doc.name, "message": _("BOM {0} cancelled").format(bom_doc.name)}

	if action in ("amend", "new_version"):
		frappe.has_permission("BOM", "create", throw=True)
		new_bom = frappe.copy_doc(bom_doc)
		if action == "amend":
			new_bom.amended_from = bom_doc.name
		new_bom.insert()
		return {"bom": new_bom.name, "message": _("Created Draft BOM {0}").format(new_bom.name)}

	if action == "update_cost":
		frappe.has_permission("BOM", "write", doc=bom_doc, throw=True)
		bom_doc.update_cost(update_parent=True, from_child_bom=False, save=True)
		return {"bom": bom_doc.name, "message": _("Updated cost for {0}").format(bom_doc.name)}

	frappe.throw(_("Unsupported BOM action: {0}").format(action))
