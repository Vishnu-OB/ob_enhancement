# Copyright (c) 2026, vishnu and contributors
# For license information, please see license.txt

import json

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, flt

from ob_enhancement.bom_tree import (
	_get_item_prices_map,
	_get_items_map,
	_get_stock_map,
	_resolve_stock,
)

VALID_NODE_TYPES = {"Finished Good", "Sub-BOM", "Operation", "Raw Material", "By-Product", "Scrap"}
BOM_CONTAINER_TYPES = {"Finished Good", "Sub-BOM"}
PARENT_CAPABLE_TYPES = {"Finished Good", "Sub-BOM", "Operation"}
SECONDARY_TYPES = {"By-Product", "Scrap"}


class VisualBOMBuilder(Document):
	def validate(self):
		if not self.company:
			self.company = frappe.defaults.get_user_default("Company")

		if not self.title and self.finished_good:
			self.title = self.finished_good_name or self.finished_good

		if not self.nodes and self.finished_good:
			stock_uom = frappe.get_cached_value("Item", self.finished_good, "stock_uom")
			self.append(
				"nodes",
				{
					"node_id": "root",
					"node_type": "Finished Good",
					"node_label": self.finished_good_name or self.finished_good,
					"item_code": self.finished_good,
					"qty": flt(self.quantity) or 1,
					"uom": stock_uom,
					"warehouse": self.warehouse,
					"pos_x": 400,
					"pos_y": 40,
				},
			)

		self._validate_structure()
		self._update_amounts()

	def _validate_structure(self):
		nodes = list(self.nodes or [])
		if not nodes:
			return

		nodes_by_id = {}
		roots = []
		for row in nodes:
			if row.node_type not in VALID_NODE_TYPES:
				frappe.throw(_("Invalid Node Type: {0}").format(row.node_type))
			if not row.node_id:
				frappe.throw(_("Every node must have a Node ID."))
			if row.node_id in nodes_by_id:
				frappe.throw(_("Duplicate Node ID: {0}").format(row.node_id))
			nodes_by_id[row.node_id] = row
			if row.node_type == "Finished Good":
				roots.append(row)

		if len(roots) != 1:
			frappe.throw(_("Visual BOM Builder must have exactly one Finished Good root node."))

		root = roots[0]
		if root.parent_node:
			frappe.throw(_("Finished Good root node cannot have a Parent Node."))

		for row in nodes:
			if row.node_id == root.node_id:
				continue
			if not row.parent_node:
				frappe.throw(_("Node {0} must have a Parent Node.").format(row.node_label or row.node_id))
			if row.parent_node == row.node_id:
				frappe.throw(_("Node {0} cannot be its own parent.").format(row.node_label or row.node_id))
			parent = nodes_by_id.get(row.parent_node)
			if not parent:
				frappe.throw(
					_("Parent Node {0} for {1} does not exist.").format(
						row.parent_node, row.node_label or row.node_id
					)
				)
			if parent.node_type not in PARENT_CAPABLE_TYPES:
				frappe.throw(
					_("Node {0} ({1}) cannot have child nodes.").format(
						parent.node_label or parent.node_id, parent.node_type
					)
				)

		# Cycle detection and item-level circularity check
		for row in nodes:
			visited = set()
			ancestor_items = set()
			curr = row
			while curr:
				if curr.node_id in visited:
					frappe.throw(_("Circular parent relationship detected involving {0}.").format(curr.node_id))
				visited.add(curr.node_id)
				if curr.node_id != row.node_id and curr.node_type in BOM_CONTAINER_TYPES and curr.item_code:
					ancestor_items.add(curr.item_code)
				curr = nodes_by_id.get(curr.parent_node) if curr.parent_node else None

			if row.node_type == "Sub-BOM" and row.item_code and row.item_code in ancestor_items:
				frappe.throw(
					_("Circular BOM item detected: Sub-BOM {0} cannot contain ancestor item {1}.").format(
						row.node_label or row.node_id, row.item_code
					)
				)

	def _update_amounts(self):
		for row in self.nodes or []:
			if row.node_type == "Operation":
				row.amount = flt(row.operating_cost)
			else:
				row.amount = flt(row.qty) * flt(row.rate)


def _compute_required_quantities(builder):
	"""Compute cumulative required quantity for every node top-down from production quantity."""
	nodes_by_id = {n.node_id: n for n in builder.nodes or []}
	children_map = {}
	root = None
	for n in builder.nodes or []:
		if n.node_type == "Finished Good":
			root = n
		else:
			children_map.setdefault(n.parent_node, []).append(n)

	req_qty = {}
	if not root:
		return req_qty

	root_qty = flt(builder.quantity) or flt(root.qty) or 1.0
	req_qty[root.node_id] = root_qty

	stack = [root.node_id]
	while stack:
		nid = stack.pop()
		parent_qty = req_qty[nid]
		for child in children_map.get(nid, []):
			if child.node_type == "Operation":
				req_qty[child.node_id] = parent_qty
				stack.append(child.node_id)
			else:
				req_qty[child.node_id] = parent_qty * flt(child.qty or 0)
				if child.node_type == "Sub-BOM":
					stack.append(child.node_id)
	return req_qty


def _parse_scrap_items(raw):
	if not raw:
		return []
	data = json.loads(raw) if isinstance(raw, str) else raw
	if not isinstance(data, list):
		return []
	out = []
	for row in data:
		if not isinstance(row, dict) or not row.get("item_code"):
			continue
		qty = flt(row.get("qty"))
		if qty <= 0:
			continue
		out.append(
			{
				"output_type": "By-Product" if row.get("output_type") == "By-Product" else "Scrap",
				"item_code": row.get("item_code"),
				"qty": qty,
				"rate": flt(row.get("rate")),
			}
		)
	return out


def _resolve_unit_price_with_basis(node, prices_by_code, item, stock, rm_cost_as_per="Last Purchase Rate"):
	if flt(node.rate) > 0:
		return flt(node.rate), "Configured Rate"

	lpr_rate = flt(item.get("last_purchase_rate"))
	if lpr_rate > 0:
		return lpr_rate, "Last Purchase Rate"
	return 0.0, "Not Set"


def _compute_stock_metrics(required_qty, available_stock, reserved_stock, unit_price):
	net_available = flt(available_stock) - flt(reserved_stock)
	stock_after = net_available - flt(required_qty)
	shortage = max(flt(required_qty) - net_available, 0.0)
	total_amount = flt(required_qty) * flt(unit_price)

	if flt(required_qty) <= 0:
		status = "Sufficient"
	elif net_available >= flt(required_qty):
		status = "Sufficient"
	elif net_available > 0:
		status = "Partial Availability"
	else:
		status = "Shortage"

	return {
		"required_qty": flt(required_qty),
		"available_stock": flt(available_stock),
		"reserved_stock": flt(reserved_stock),
		"net_available_stock": net_available,
		"stock_after_requirement": stock_after,
		"shortage_qty": shortage,
		"total_amount": total_amount,
		"stock_status": status,
	}


def _get_uom_conversion_factor(item_code, from_uom, to_uom):
	if not from_uom or not to_uom or from_uom == to_uom:
		return 1.0
	factor = frappe.db.get_value(
		"UOM Conversion Detail",
		{"parent": item_code, "uom": from_uom},
		"conversion_factor",
	)
	to_factor = frappe.db.get_value(
		"UOM Conversion Detail",
		{"parent": item_code, "uom": to_uom},
		"conversion_factor",
	)
	return (flt(factor) or 1.0) / (flt(to_factor) or 1.0)


@frappe.whitelist()
def get_enriched_graph(builder_name):
	builder = frappe.get_doc("Visual BOM Builder", builder_name)
	frappe.has_permission("Visual BOM Builder", "read", doc=builder, throw=True)

	nodes = list(builder.nodes or [])
	item_codes = list({n.item_code for n in nodes if n.item_code})
	items_by_code = _get_items_map(item_codes) if item_codes else {}
	stock_by_key = _get_stock_map(item_codes, builder.company) if item_codes else {}
	prices_by_code = (
		_get_item_prices_map(item_codes, builder.buying_price_list, builder.currency)
		if item_codes
		else {}
	)
	req_qty_map = _compute_required_quantities(builder)

	enriched_nodes = []
	consolidated = {}

	for n in nodes:
		item = items_by_code.get(n.item_code, {})
		eff_warehouse = n.warehouse or builder.warehouse
		stock = _resolve_stock(stock_by_key, n.item_code, eff_warehouse) if n.item_code else {
			"available_stock": 0.0,
			"reserved_stock": 0.0,
			"valuation_rate": 0.0,
		}
		unit_price, rate_basis = (
			_resolve_unit_price_with_basis(
				n, prices_by_code, item, stock, builder.rm_cost_as_per or "Valuation Rate"
			)
			if n.item_code and n.node_type != "Operation"
			else (0.0, "N/A")
		)
		req_qty = req_qty_map.get(n.node_id, flt(n.qty))
		metrics = _compute_stock_metrics(
			req_qty, stock["available_stock"], stock["reserved_stock"], unit_price
		)

		node_dict = n.as_dict()
		node_dict.update(metrics)
		node_dict["unit_price"] = unit_price
		node_dict["rate_basis"] = rate_basis
		node_dict["effective_warehouse"] = eff_warehouse
		node_dict["stock_uom"] = item.get("stock_uom") or n.uom
		enriched_nodes.append(node_dict)

		if n.node_type == "Raw Material" and n.item_code:
			stock_uom = item.get("stock_uom") or n.uom
			conv = _get_uom_conversion_factor(n.item_code, n.uom, stock_uom)
			req_in_stock_uom = flt(req_qty) * conv
			key = (n.item_code, eff_warehouse or "")
			if key not in consolidated:
				consolidated[key] = {
					"item_code": n.item_code,
					"item_name": n.item_name or item.get("item_name") or n.item_code,
					"warehouse": eff_warehouse or _("All Company Warehouses"),
					"stock_uom": stock_uom,
					"required_qty": 0.0,
					"available_stock": stock["available_stock"],
					"reserved_stock": stock["reserved_stock"],
					"unit_price": unit_price,
					"rate_basis": rate_basis,
				}
			consolidated[key]["required_qty"] += req_in_stock_uom

	consolidated_list = []
	for entry in consolidated.values():
		c_metrics = _compute_stock_metrics(
			entry["required_qty"],
			entry["available_stock"],
			entry["reserved_stock"],
			entry["unit_price"],
		)
		entry.update(c_metrics)
		consolidated_list.append(entry)

	consolidated_list.sort(key=lambda d: (d["stock_status"] != "Shortage", d["item_code"]))

	return {
		"builder": {
			"name": builder.name,
			"title": builder.title,
			"finished_good": builder.finished_good,
			"finished_good_name": builder.finished_good_name,
			"company": builder.company,
			"warehouse": builder.warehouse,
			"quantity": builder.quantity,
			"currency": builder.currency,
			"buying_price_list": builder.buying_price_list,
			"rm_cost_as_per": builder.rm_cost_as_per,
			"status": builder.status,
			"version": builder.version,
			"allow_shortage_override": builder.allow_shortage_override,
			"generated_bom": builder.generated_bom,
		},
		"nodes": enriched_nodes,
		"consolidated_materials": consolidated_list,
	}


@frappe.whitelist()
def save_builder_nodes(builder_name, nodes, builder_fields=None):
	builder = frappe.get_doc("Visual BOM Builder", builder_name)
	frappe.has_permission("Visual BOM Builder", "write", doc=builder, throw=True)

	if builder_fields:
		fields_dict = json.loads(builder_fields) if isinstance(builder_fields, str) else builder_fields
		for k in ("title", "warehouse", "quantity", "buying_price_list", "rm_cost_as_per", "allow_shortage_override", "notes"):
			if k in fields_dict:
				builder.set(k, fields_dict[k])

	nodes_list = json.loads(nodes) if isinstance(nodes, str) else list(nodes or [])
	builder.set("nodes", [])
	for n in nodes_list:
		builder.append(
			"nodes",
			{
				"node_id": n.get("node_id"),
				"node_type": n.get("node_type"),
				"node_label": n.get("node_label"),
				"parent_node": n.get("parent_node"),
				"item_code": n.get("item_code"),
				"qty": flt(n.get("qty")) if n.get("node_type") != "Operation" else 0,
				"uom": n.get("uom"),
				"warehouse": n.get("warehouse"),
				"rate": flt(n.get("rate")),
				"generated_bom": n.get("generated_bom"),
				"scrap_items_json": n.get("scrap_items_json") or "",
				"operation": n.get("operation"),
				"workstation": n.get("workstation"),
				"time_in_mins": flt(n.get("time_in_mins")),
				"operating_cost": flt(n.get("operating_cost")),
				"pos_x": flt(n.get("pos_x")),
				"pos_y": flt(n.get("pos_y")),
				"is_collapsed": cint(n.get("is_collapsed")),
				"is_expanded_details": cint(n.get("is_expanded_details")),
			},
		)

	builder.save()
	return get_enriched_graph(builder.name)


@frappe.whitelist()
def validate_design(builder_name):
	builder = frappe.get_doc("Visual BOM Builder", builder_name)
	frappe.has_permission("Visual BOM Builder", "write", doc=builder, throw=True)
	result = _run_design_validation(builder)
	if result["valid"] and builder.status == "Draft":
		builder.status = "Validated"
		builder.save()
		result["status"] = builder.status
	return result


def _run_design_validation(builder):
	errors = []
	warnings = []
	nodes = list(builder.nodes or [])
	children_map = {}
	for n in nodes:
		if n.parent_node:
			children_map.setdefault(n.parent_node, []).append(n)

	item_codes = list({n.item_code for n in nodes if n.item_code})
	items_disabled = {}
	if item_codes:
		for d in frappe.get_all("Item", fields=["name", "disabled", "stock_uom"], filters={"name": ["in", item_codes]}):
			items_disabled[d.name] = d

	warehouses = list({n.warehouse for n in nodes if n.warehouse} | ({builder.warehouse} if builder.warehouse else set()))
	wh_companies = {}
	if warehouses:
		for w in frappe.get_all("Warehouse", fields=["name", "company"], filters={"name": ["in", warehouses]}):
			wh_companies[w.name] = w.company

	for wh, comp in wh_companies.items():
		if builder.company and comp and comp != builder.company:
			errors.append(_("Warehouse {0} belongs to {1}, not {2}.").format(wh, comp, builder.company))

	for n in nodes:
		label = n.node_label or n.node_id
		if n.node_type == "Operation":
			if not n.operation:
				errors.append(_("Operation node '{0}' requires an Operation.").format(label))
			if not n.workstation:
				errors.append(_("Operation node '{0}' requires a Workstation.").format(label))
			if flt(n.time_in_mins) < 0:
				errors.append(_("Operation node '{0}' cannot have negative time.").format(label))
		else:
			if not n.item_code:
				errors.append(_("{0} '{1}' requires an Item.").format(n.node_type, label))
			else:
				item_info = items_disabled.get(n.item_code)
				if not item_info:
					errors.append(_("Item {0} on '{1}' does not exist.").format(n.item_code, label))
				elif item_info.disabled:
					errors.append(_("Item {0} on '{1}' is disabled.").format(n.item_code, label))
			if flt(n.qty) <= 0:
				errors.append(_("{0} '{1}' must have Quantity > 0.").format(n.node_type, label))
			if not n.uom:
				errors.append(_("{0} '{1}' requires a UOM.").format(n.node_type, label))

		if n.node_type in BOM_CONTAINER_TYPES:
			item_children, _ops, _sec = _collect_bom_children(n.node_id, children_map)
			if not item_children:
				errors.append(
					_("{0} '{1}' must have at least one Raw Material or Sub-BOM child.").format(n.node_type, label)
				)

	graph = get_enriched_graph(builder.name)
	shortages = [m for m in graph["consolidated_materials"] if m["shortage_qty"] > 0]
	for s in shortages:
		warnings.append(
			_("Shortage for {0}: required {1:g} {2}, net available {3:g} {2} (short {4:g}).").format(
				s["item_code"], s["required_qty"], s["stock_uom"], s["net_available_stock"], s["shortage_qty"]
			)
		)

	return {
		"valid": len(errors) == 0,
		"errors": errors,
		"warnings": warnings,
		"shortages": shortages,
		"status": builder.status,
	}


@frappe.whitelist()
def generate_boms(builder_name, submit_boms=0):
	builder = frappe.get_doc("Visual BOM Builder", builder_name)
	frappe.has_permission("Visual BOM Builder", "write", doc=builder, throw=True)
	frappe.has_permission("BOM", "create", throw=True)
	if cint(submit_boms):
		frappe.has_permission("BOM", "submit", throw=True)

	validation = _run_design_validation(builder)
	if not validation["valid"]:
		frappe.throw("<br>".join(validation["errors"]), title=_("Validation Failed"))

	if validation["shortages"] and not cint(builder.allow_shortage_override):
		msg = "<br>".join(validation["warnings"])
		frappe.throw(
			msg + "<br><br>" + _("Enable 'Allow Generation on Stock Shortage' to proceed anyway."),
			title=_("Insufficient Stock"),
		)

	nodes_by_id = {n.node_id: n for n in builder.nodes or []}
	children_map = {}
	for n in builder.nodes or []:
		if n.parent_node:
			children_map.setdefault(n.parent_node, []).append(n)

	def get_depth(node_id):
		d = 0
		curr = nodes_by_id.get(node_id)
		while curr and curr.parent_node:
			d += 1
			curr = nodes_by_id.get(curr.parent_node)
		return d

	bom_nodes = [n for n in builder.nodes if n.node_type in BOM_CONTAINER_TYPES]
	bom_nodes.sort(key=lambda n: get_depth(n.node_id), reverse=True)

	generated_summary = []
	for bnode in bom_nodes:
		item_children, op_children, secondary_children = _collect_bom_children(bnode.node_id, children_map)
		# When multiple operations are grouped under one OP node, assign materials overall to the BOM rather than one operation
		direct_ops = [c for c in children_map.get(bnode.node_id, []) if c.node_type == "Operation"]
		assign_op_on_items = len(direct_ops) == 1
		item_rows = [
			{
				"item_code": c.item_code,
				"qty": flt(c.qty),
				"uom": c.uom,
				"source_warehouse": c.warehouse or builder.warehouse,
				"bom_no": c.generated_bom if c.node_type == "Sub-BOM" else None,
				"operation": op_name if assign_op_on_items else None,
				"rate": flt(c.rate) if flt(c.rate) > 0 else None,
			}
			for c, op_name in item_children
		]
		op_rows = [
			{
				"operation": c.operation,
				"workstation": c.workstation,
				"time_in_mins": flt(c.time_in_mins),
				"operating_cost": flt(c.operating_cost),
			}
			for c in op_children
		]

		secondary_rows = [
			{
				"secondary_item_type": c.node_type,
				"item_code": c.item_code,
				"qty": flt(c.qty),
				"uom": c.uom or frappe.get_cached_value("Item", c.item_code, "stock_uom"),
				"valuation_type": "Manual" if flt(c.rate) > 0 else "Valuation Rate",
				"cost": flt(c.rate) if flt(c.rate) > 0 else 0,
			}
			for c in secondary_children
		]
		for s in _parse_scrap_items(bnode.scrap_items_json):
			secondary_rows.append(
				{
					"secondary_item_type": s["output_type"],
					"item_code": s["item_code"],
					"qty": s["qty"],
					"uom": frappe.get_cached_value("Item", s["item_code"], "stock_uom"),
					"valuation_type": "Manual" if s["rate"] > 0 else "Valuation Rate",
					"cost": s["rate"] if s["rate"] > 0 else 0,
				}
			)

		bom_doc = _upsert_bom_for_node(
			builder, bnode, item_rows, op_rows, secondary_rows, cint(submit_boms)
		)
		bnode.generated_bom = bom_doc.name
		generated_summary.append({"node_id": bnode.node_id, "item_code": bnode.item_code, "bom": bom_doc.name})

	root_node = next((n for n in bom_nodes if n.node_type == "Finished Good"), None)
	if root_node:
		builder.generated_bom = root_node.generated_bom
	builder.status = "Generated"
	builder.save()

	return {
		"generated_bom": builder.generated_bom,
		"boms": generated_summary,
		"status": builder.status,
	}


def _upsert_bom_for_node(builder, bnode, item_rows, op_rows, secondary_rows, submit_bom):
	existing = None
	if bnode.generated_bom and frappe.db.exists("BOM", bnode.generated_bom):
		candidate = frappe.get_doc("BOM", bnode.generated_bom)
		if candidate.docstatus == 0:
			existing = candidate

	if existing:
		bom_doc = existing
		bom_doc.quantity = flt(bnode.qty) or 1
		bom_doc.rm_cost_as_per = builder.rm_cost_as_per or "Last Purchase Rate"
		bom_doc.buying_price_list = builder.buying_price_list
		bom_doc.with_operations = 1 if op_rows else 0
		bom_doc.set("items", [])
		for r in item_rows:
			bom_doc.append("items", r)
		bom_doc.set("operations", [])
		for op in op_rows:
			bom_doc.append("operations", op)
		bom_doc.set("secondary_items", [])
		for s in secondary_rows:
			bom_doc.append("secondary_items", s)
		bom_doc.save()
	else:
		bom_doc = frappe.get_doc(
			{
				"doctype": "BOM",
				"item": bnode.item_code,
				"company": builder.company,
				"currency": builder.currency,
				"quantity": flt(bnode.qty) or 1,
				"rm_cost_as_per": builder.rm_cost_as_per or "Last Purchase Rate",
				"buying_price_list": builder.buying_price_list,
				"with_operations": 1 if op_rows else 0,
				"is_active": 1,
				"is_default": 1,
				"items": item_rows,
				"operations": op_rows,
				"secondary_items": secondary_rows,
			}
		)
		bom_doc.insert()

	if submit_bom and bom_doc.docstatus == 0:
		bom_doc.submit()
	return bom_doc


def _collect_bom_children(bnode_id, children_map):
	"""Return ([(item_node, operation_name_or_None)], [op_node], [secondary_node]) for a BOM container."""
	item_children = []
	op_children = []
	secondary_children = []

	def walk(parent_id, active_op):
		for child in children_map.get(parent_id, []):
			if child.node_type in ("Raw Material", "Sub-BOM"):
				item_children.append((child, active_op))
			elif child.node_type in SECONDARY_TYPES:
				secondary_children.append(child)
			elif child.node_type == "Operation":
				op_children.append(child)
				walk(child.node_id, child.operation)

	walk(bnode_id, None)
	return item_children, op_children, secondary_children


@frappe.whitelist()
def get_palette_catalog(search=""):
	"""Fetch Items, active BOMs, and Operations for the drag-and-drop side palette."""
	frappe.has_permission("Visual BOM Builder", "read", throw=True)
	item_filters = {"disabled": 0}
	bom_filters = {"is_active": 1, "docstatus": ["<", 2]}
	op_filters = {}
	or_item_filters = None
	or_bom_filters = None
	if search:
		like = f"%{search}%"
		or_item_filters = [["item_code", "like", like], ["item_name", "like", like]]
		or_bom_filters = [["name", "like", like], ["item", "like", like], ["item_name", "like", like]]
		op_filters = {"name": ["like", like]}

	items = frappe.get_all(
		"Item",
		fields=["name", "item_code", "item_name", "stock_uom", "valuation_rate", "last_purchase_rate", "default_bom", "is_stock_item"],
		filters=item_filters,
		or_filters=or_item_filters,
		order_by="modified desc",
		limit_page_length=50,
	)
	boms = frappe.get_all(
		"BOM",
		fields=["name", "item", "item_name", "uom", "quantity", "is_default"],
		filters=bom_filters,
		or_filters=or_bom_filters,
		order_by="is_default desc, modified desc",
		limit_page_length=50,
	)
	operations = frappe.get_all(
		"Operation",
		fields=["name", "workstation"],
		filters=op_filters,
		order_by="name asc",
		limit_page_length=50,
	)
	return {"items": items, "boms": boms, "operations": operations}


@frappe.whitelist()
def get_item_stock_details(
	item_code,
	qty=1,
	warehouse=None,
	company=None,
	rate=0,
	buying_price_list=None,
	currency=None,
	rm_cost_as_per="Valuation Rate",
):
	"""Fetch live Bin available/reserved stock and unit price for a single item node."""
	frappe.has_permission("Visual BOM Builder", "read", throw=True)
	if not item_code:
		return {}
	item = _get_items_map([item_code]).get(item_code, {})
	stock_by_key = _get_stock_map([item_code], company)
	stock = _resolve_stock(stock_by_key, item_code, warehouse or None)
	prices_by_code = _get_item_prices_map([item_code], buying_price_list, currency)
	fake_node = frappe._dict({"item_code": item_code, "rate": flt(rate)})
	unit_price, rate_basis = _resolve_unit_price_with_basis(
		fake_node, prices_by_code, item, stock, rm_cost_as_per or "Valuation Rate"
	)
	metrics = _compute_stock_metrics(flt(qty) or 1, stock["available_stock"], stock["reserved_stock"], unit_price)
	metrics.update(
		{
			"unit_price": unit_price,
			"rate_basis": rate_basis,
			"effective_warehouse": warehouse or "",
			"stock_uom": item.get("stock_uom") or "",
		}
	)
	return metrics
