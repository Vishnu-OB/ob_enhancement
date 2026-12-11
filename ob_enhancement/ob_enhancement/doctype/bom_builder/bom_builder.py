# Copyright (c) 2026, vishnu and contributors
# For license information, please see license.txt

import hashlib
import json

import frappe
from erpnext.manufacturing.doctype.bom.bom import get_bom_item_rate, get_valuation_rate
from erpnext.stock.get_item_details import get_conversion_factor
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, cstr, flt, now_datetime, strip_html

SECONDARY_TYPES = {"Co-Product", "By-Product", "Scrap", "Additional Finished Good"}
BOM_CONTAINER_TYPES = {"Finished Good", "Sub-BOM"}
PARENT_CAPABLE_TYPES = {"Finished Good", "Sub-BOM", "Operation"}
VALID_NODE_TYPES = {"Finished Good", "Sub-BOM", "Operation", "Raw Material"} | SECONDARY_TYPES
LOCKED_STATUSES = {"Generating", "Generated", "Archived"}
APPROVER_ROLES = {"System Manager", "Manufacturing Manager"}
BOM_SETTING_FIELDS = (
	"target_warehouse",
	"routing",
	"project",
	"is_phantom_bom",
	"is_active",
	"is_default",
	"set_rate_based_on_warehouse",
	"track_semi_finished_goods",
	"process_loss_percentage",
	"allow_alternative_item",
	"transfer_material_against",
	"backflush_based_on",
	"fg_based_operating_cost",
	"operating_cost_per_bom_quantity",
	"inspection_required",
	"quality_inspection_template",
	"show_in_website",
	"website_image",
	"show_items",
	"show_operations",
	"web_long_description",
)
COST_CONFIG_FIELDS = (
	"company",
	"currency",
	"conversion_rate",
	"rm_cost_as_per",
	"buying_price_list",
	"price_list_currency",
	"plc_conversion_rate",
	"set_rate_of_sub_assembly_item_based_on_bom",
	"set_rate_based_on_warehouse",
)
NODE_DEFAULT_ONES = {
	"is_active",
	"is_default",
	"include_item_in_manufacturing",
	"batch_size",
	"finished_good_qty",
}
NODE_FLOAT_FIELDS = {
	"rate",
	"cost_allocation_per",
	"process_loss_per",
	"process_loss_percentage",
	"hour_rate",
	"time_in_mins",
	"operating_cost",
	"pos_x",
	"pos_y",
	"operating_cost_per_bom_quantity",
	"batch_size",
	"finished_good_qty",
}
NODE_INT_FIELDS = {
	"sequence_id",
	"is_collapsed",
	"is_expanded_details",
	"is_phantom_bom",
	"is_active",
	"is_default",
	"set_rate_based_on_warehouse",
	"track_semi_finished_goods",
	"allow_alternative_item",
	"sourced_by_supplier",
	"do_not_explode",
	"include_item_in_manufacturing",
	"is_phantom_item",
	"exclude_from_bom",
	"fg_based_operating_cost",
	"inspection_required",
	"show_in_website",
	"show_items",
	"show_operations",
	"fixed_time",
	"set_cost_based_on_bom_qty",
	"is_subcontracted",
	"quality_inspection_required",
	"skip_material_transfer",
	"backflush_from_wip_warehouse",
	"is_final_finished_good",
}
NODE_STRING_FIELDS = (
	"node_id",
	"node_type",
	"node_label",
	"parent_node",
	"item_code",
	"uom",
	"warehouse",
	"target_warehouse",
	"description",
	"generated_bom",
	"last_generated_hash",
	"scrap_items_json",
	"operation",
	"from_routing",
	"workstation_type",
	"workstation",
	"routing",
	"transfer_material_against",
	"backflush_based_on",
	"quality_inspection_template",
	"project",
	"website_image",
	"web_long_description",
	"finished_good",
	"source_warehouse",
	"wip_warehouse",
	"fg_warehouse",
)


def _serialize_node_row(src):
	"""Normalize a dict or BOMNode document into a flat BOM Node payload."""
	getter = src.get if isinstance(src, dict) else src.get
	row = {"valuation_type": getter("valuation_type") or "Valuation Rate"}
	row["qty"] = flt(getter("qty")) if getter("node_type") != "Operation" else 0
	for f in NODE_STRING_FIELDS:
		val = getter(f)
		row[f] = val if val is not None else ""
	for f in NODE_FLOAT_FIELDS:
		val = getter(f)
		row[f] = (1.0 if f in NODE_DEFAULT_ONES else 0.0) if val is None else (flt(val) or (1.0 if f == "batch_size" else 0.0))
	for f in NODE_INT_FIELDS:
		val = getter(f)
		row[f] = (1 if f in NODE_DEFAULT_ONES else 0) if val is None else cint(val)
	return row


class BOMBuilder(Document):
	def validate(self):
		if not self.is_new() and not getattr(self.flags, "ignore_lock", False):
			prev = self.get_doc_before_save()
			prev_status = prev.status if prev else frappe.db.get_value("BOM Builder", self.name, "status")
			if prev_status in LOCKED_STATUSES:
				frappe.throw(
					_("BOM Builder {0} is locked in {1} status. Create a new revision to edit.").format(
						self.name, prev_status
					)
				)

		if not self.company:
			self.company = frappe.defaults.get_user_default("Company")

		if not self.currency and self.company:
			self.currency = frappe.get_cached_value("Company", self.company, "default_currency")

		if not self.rm_cost_as_per:
			self.rm_cost_as_per = "Valuation Rate"

		if self.company:
			bom_proxy = _make_bom_cost_proxy(self)
			self.conversion_rate = flt(bom_proxy.conversion_rate) or 1.0
			self.price_list_currency = bom_proxy.price_list_currency
			self.plc_conversion_rate = flt(bom_proxy.plc_conversion_rate) or 1.0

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
		if (
			self.previous_revision
			and self.status not in LOCKED_STATUSES
			and not getattr(self.flags, "ignore_lock", False)
		):
			self.change_log = _compute_revision_diff(self.previous_revision, self)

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
			frappe.throw(_("BOM Builder must have exactly one Finished Good root node."))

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
				if flt(row.hour_rate) > 0 and flt(row.time_in_mins) > 0 and not flt(row.operating_cost):
					row.operating_cost = flt(row.hour_rate) * flt(row.time_in_mins) / 60.0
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
			if cint(child.get("exclude_from_bom")):
				req_qty[child.node_id] = 0.0
				continue
			if child.node_type == "Operation":
				req_qty[child.node_id] = parent_qty
				stack.append(child.node_id)
			else:
				req_qty[child.node_id] = parent_qty * flt(child.qty or 0)
				if child.node_type == "Sub-BOM":
					stack.append(child.node_id)
	return req_qty


def _make_bom_cost_proxy(cfg):
	"""Build an unsaved BOM instance populated with Cost Configuration to reuse ERPNext BOM helpers."""
	company = cfg.get("company") or frappe.defaults.get_user_default("Company")
	default_currency = frappe.get_cached_value("Company", company, "default_currency") if company else None
	bom_doc = frappe.new_doc("BOM")
	bom_doc.company = company
	bom_doc.currency = cfg.get("currency") or default_currency
	bom_doc.conversion_rate = flt(cfg.get("conversion_rate")) or 1.0
	bom_doc.rm_cost_as_per = cfg.get("rm_cost_as_per") or "Valuation Rate"
	bom_doc.buying_price_list = cfg.get("buying_price_list")
	bom_doc.price_list_currency = cfg.get("price_list_currency")
	bom_doc.plc_conversion_rate = flt(cfg.get("plc_conversion_rate")) or 1.0
	sub_bom_rate = cfg.get("set_rate_of_sub_assembly_item_based_on_bom")
	bom_doc.set_rate_of_sub_assembly_item_based_on_bom = 1 if sub_bom_rate is None else cint(sub_bom_rate)
	bom_doc.set_rate_based_on_warehouse = cint(cfg.get("set_rate_based_on_warehouse"))
	bom_doc.default_source_warehouse = cfg.get("warehouse")
	bom_doc.default_target_warehouse = cfg.get("target_warehouse") or cfg.get("warehouse")
	if company and bom_doc.currency:
		bom_doc.set_conversion_rate()
		bom_doc.set_plc_conversion_rate()
	return bom_doc


def _resolve_unit_price_with_basis(node, item, bom_proxy, eff_warehouse=None, conv=1.0):
	if node.get("node_type") in SECONDARY_TYPES:
		val_type = node.get("valuation_type") or ("Manual" if flt(node.get("rate")) > 0 else "Valuation Rate")
		if val_type == "% of Component Cost":
			return 0.0, f"{flt(node.get('cost_allocation_per')):g}% of Component Cost"
		if val_type == "Manual":
			rate = flt(node.get("rate"))
			return rate, ("Manual" if rate > 0 else "Manual (0)")
		rate = get_valuation_rate(
			{
				"item_code": node.get("item_code"),
				"company": bom_proxy.company,
				"warehouse": eff_warehouse or bom_proxy.default_target_warehouse,
				"set_rate_based_on_warehouse": 1,
			}
		)
		rate = (flt(rate) * (flt(conv) or 1.0)) / (flt(bom_proxy.conversion_rate) or 1.0)
		return rate, ("Valuation Rate" if rate > 0 else "Not Set")

	if flt(node.get("rate")) > 0:
		return flt(node.get("rate")), "Configured Rate"

	rm_cost_as_per = bom_proxy.rm_cost_as_per or "Valuation Rate"
	if node.get("node_type") == "Sub-BOM" and cint(bom_proxy.set_rate_of_sub_assembly_item_based_on_bom):
		bom_no = node.get("generated_bom") or item.get("default_bom")
		if bom_no:
			bom_rate = (
				flt(bom_proxy.get_bom_unitcost(bom_no))
				* (flt(conv) or 1.0)
				/ (flt(bom_proxy.conversion_rate) or 1.0)
			)
			if bom_rate > 0:
				return bom_rate, "BOM Cost"

	if rm_cost_as_per == "Price List" and not bom_proxy.buying_price_list:
		return 0.0, "Price List (Not Set)"

	stock_uom = item.get("stock_uom") or node.get("uom")
	args = {
		"company": bom_proxy.company,
		"item_code": node.get("item_code"),
		"qty": flt(node.get("qty")) or 1.0,
		"uom": node.get("uom") or stock_uom,
		"stock_uom": stock_uom,
		"conversion_factor": flt(conv) or 1.0,
		"source_warehouse": eff_warehouse or bom_proxy.default_source_warehouse,
		"last_purchase_rate": item.get("last_purchase_rate"),
		"set_rate_based_on_warehouse": cint(getattr(bom_proxy, "set_rate_based_on_warehouse", 0)),
	}
	rate = get_bom_item_rate(args, bom_proxy)
	if rm_cost_as_per == "Price List":
		rate = flt(rate) * flt(bom_proxy.plc_conversion_rate or 1.0)
	rate = flt(rate) / (flt(bom_proxy.conversion_rate) or 1.0)
	return (rate, rm_cost_as_per) if rate > 0 else (0.0, "Not Set")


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


@frappe.whitelist()
def get_enriched_graph(builder_name):
	builder = frappe.get_doc("BOM Builder", builder_name)
	frappe.has_permission("BOM Builder", "read", doc=builder, throw=True)

	nodes = list(builder.nodes or [])
	item_codes = list({n.item_code for n in nodes if n.item_code})
	items_by_code = _get_items_map(item_codes) if item_codes else {}
	stock_by_key = _get_stock_map(item_codes, builder.company) if item_codes else {}
	bom_proxy = _make_bom_cost_proxy(builder)
	req_qty_map = _compute_required_quantities(builder)

	enriched_nodes = []
	consolidated = {}

	for n in nodes:
		item = items_by_code.get(n.item_code, {})
		eff_warehouse = n.warehouse or builder.warehouse
		stock_uom = item.get("stock_uom") or n.uom
		conv = (
			flt(get_conversion_factor(n.item_code, n.uom).get("conversion_factor")) or 1.0
			if n.item_code and n.uom and stock_uom and n.uom != stock_uom
			else 1.0
		)
		stock = _resolve_stock(stock_by_key, n.item_code, eff_warehouse) if n.item_code else {
			"available_stock": 0.0,
			"reserved_stock": 0.0,
			"valuation_rate": 0.0,
		}
		unit_price, rate_basis = (
			_resolve_unit_price_with_basis(n, item, bom_proxy, eff_warehouse, conv)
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
		node_dict["stock_uom"] = stock_uom
		node_dict["image"] = item.get("image") or ""
		enriched_nodes.append(node_dict)

		if n.node_type == "Raw Material" and n.item_code and not cint(n.get("exclude_from_bom")):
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
			"currency": bom_proxy.currency or builder.currency,
			"conversion_rate": flt(bom_proxy.conversion_rate) or 1.0,
			"buying_price_list": builder.buying_price_list,
			"price_list_currency": bom_proxy.price_list_currency or builder.price_list_currency,
			"plc_conversion_rate": flt(bom_proxy.plc_conversion_rate) or 1.0,
			"rm_cost_as_per": bom_proxy.rm_cost_as_per or "Valuation Rate",
			"set_rate_of_sub_assembly_item_based_on_bom": cint(
				bom_proxy.set_rate_of_sub_assembly_item_based_on_bom
			),
			"status": builder.status,
			"version": builder.version,
			"previous_revision": builder.previous_revision,
			"next_revision": frappe.db.get_value("BOM Builder", {"previous_revision": builder.name}, "name") or "",
			"approved_by": builder.approved_by,
			"approved_on": str(builder.approved_on) if builder.approved_on else "",
			"change_log": builder.change_log or "",
			"generation_error": builder.generation_error or "",
			"allow_shortage_override": builder.allow_shortage_override,
			"notes": builder.notes or "",
			"generated_bom": builder.generated_bom,
			"cad_file": builder.cad_file or "",
			"cad_mapping_json": builder.cad_mapping_json or "",
			**{f: builder.get(f) for f in BOM_SETTING_FIELDS},
		},
		"nodes": enriched_nodes,
		"consolidated_materials": consolidated_list,
	}


def _node_desc(node):
	name = node.node_label or node.item_code or node.operation or node.node_id
	return f"{node.node_type} '{name}'"


def _compute_revision_diff(prev_name, curr_doc):
	"""Return a human-readable list of header and node changes vs the previous revision."""
	if not prev_name or not frappe.db.exists("BOM Builder", prev_name):
		return ""
	prev_doc = frappe.get_doc("BOM Builder", prev_name)
	changes = []

	header_checks = (
		("quantity", "Production Qty", flt),
		("warehouse", "Source Warehouse", cstr),
		("target_warehouse", "Target Warehouse", cstr),
		("currency", "Currency", cstr),
		("rm_cost_as_per", "RM Cost Based On", cstr),
		("buying_price_list", "Price List", cstr),
		("set_rate_of_sub_assembly_item_based_on_bom", "Sub-Assembly BOM Rate", cint),
		("set_rate_based_on_warehouse", "Warehouse Rate Lookup", cint),
		("routing", "Routing", cstr),
		("project", "Project", cstr),
		("is_phantom_bom", "Phantom BOM", cint),
		("is_active", "Active", cint),
		("is_default", "Default", cint),
		("track_semi_finished_goods", "Produce Item per Op", cint),
		("process_loss_percentage", "Process Loss %", flt),
		("allow_alternative_item", "Allow Alternative Item", cint),
		("transfer_material_against", "Transfer Material Against", cstr),
		("backflush_based_on", "Backflush Based On", cstr),
		("fg_based_operating_cost", "FG Based Op. Cost", cint),
		("operating_cost_per_bom_quantity", "FG Op. Cost Qty", flt),
		("inspection_required", "Inspection Required", cint),
		("quality_inspection_template", "QI Template", cstr),
		("show_in_website", "Show in Website", cint),
		("website_image", "Website Image", cstr),
		("show_items", "Show Items", cint),
		("show_operations", "Show Operations", cint),
	)
	for field, label, cast in header_checks:
		old_val, new_val = cast(prev_doc.get(field)), cast(curr_doc.get(field))
		if old_val != new_val:
			o_disp = f"{old_val:g}" if cast is flt else (old_val or "-")
			n_disp = f"{new_val:g}" if cast is flt else (new_val or "-")
			changes.append(f"~ {label}: {o_disp} -> {n_disp}")

	prev_map = {n.node_id: n for n in prev_doc.nodes or []}
	curr_map = {n.node_id: n for n in curr_doc.nodes or []}

	for nid, node in curr_map.items():
		if nid not in prev_map:
			detail = f"{flt(node.time_in_mins):g}m" if node.node_type == "Operation" else f"{flt(node.qty):g} {node.uom or ''}".strip()
			changes.append(f"+ Added {_node_desc(node)} ({detail})")

	for nid, node in prev_map.items():
		if nid not in curr_map:
			changes.append(f"- Removed {_node_desc(node)}")

	node_checks = (
		("item_code", "Item", cstr),
		("qty", "Qty", flt),
		("uom", "UOM", cstr),
		("warehouse", "Warehouse", cstr),
		("target_warehouse", "Target Warehouse", cstr),
		("include_item_in_manufacturing", "Include in Mfg", cint),
		("is_phantom_item", "Phantom Item", cint),
		("exclude_from_bom", "Exclude from BOM", cint),
		("rate", "Rate", flt),
		("operation", "Operation", cstr),
		("sequence_id", "Seq", cint),
		("workstation_type", "WS Type", cstr),
		("workstation", "Workstation", cstr),
		("time_in_mins", "Time (mins)", flt),
		("operating_cost", "Op. Cost", flt),
		("fixed_time", "Fixed Time", cint),
		("batch_size", "Batch Size", flt),
		("set_cost_based_on_bom_qty", "Cost on BOM Qty", cint),
		("is_subcontracted", "Subcontracted", cint),
		("quality_inspection_required", "Op QI Required", cint),
		("skip_material_transfer", "Skip Transfer", cint),
		("backflush_from_wip_warehouse", "Backflush from WIP", cint),
		("finished_good", "Step FG", cstr),
		("finished_good_qty", "Step FG Qty", flt),
		("is_final_finished_good", "Final FG", cint),
		("parent_node", "Parent", cstr),
		("valuation_type", "Valuation Type", cstr),
		("cost_allocation_per", "Cost Alloc %", flt),
		("process_loss_per", "Process Loss %", flt),
		("routing", "Routing", cstr),
		("is_phantom_bom", "Phantom BOM", cint),
		("is_active", "Active", cint),
		("is_default", "Default", cint),
		("track_semi_finished_goods", "Produce Item per Op", cint),
		("process_loss_percentage", "BOM Loss %", flt),
		("allow_alternative_item", "Allow Alternative", cint),
		("sourced_by_supplier", "Sourced by Supplier", cint),
		("do_not_explode", "Do Not Explode", cint),
		("transfer_material_against", "Transfer Against", cstr),
		("backflush_based_on", "Backflush On", cstr),
		("fg_based_operating_cost", "FG Op. Cost", cint),
		("operating_cost_per_bom_quantity", "FG Op. Cost Qty", flt),
		("inspection_required", "QI Required", cint),
		("quality_inspection_template", "QI Template", cstr),
		("project", "Project", cstr),
		("show_in_website", "Website", cint),
	)
	for nid, curr in curr_map.items():
		prev = prev_map.get(nid)
		if not prev:
			continue
		node_diffs = []
		for field, label, cast in node_checks:
			old_val, new_val = cast(prev.get(field)), cast(curr.get(field))
			if old_val != new_val:
				o_disp = f"{old_val:g}" if cast is flt else (old_val or "-")
				n_disp = f"{new_val:g}" if cast is flt else (new_val or "-")
				node_diffs.append(f"{label} {o_disp} -> {n_disp}")
		if node_diffs:
			changes.append(f"~ Updated {_node_desc(curr)}: {', '.join(node_diffs)}")

	if not changes:
		return _("No changes from Rev {0} yet.").format(cint(prev_doc.version or 1))
	if len(changes) > 50:
		return "\n".join(changes[:50]) + f"\n...and {len(changes) - 50} more change(s)"
	return "\n".join(changes)


@frappe.whitelist()
def save_builder_nodes(builder_name, nodes, builder_fields=None):
	builder = frappe.get_doc("BOM Builder", builder_name)
	frappe.has_permission("BOM Builder", "write", doc=builder, throw=True)
	if builder.status in LOCKED_STATUSES:
		frappe.throw(
			_("BOM Builder {0} is locked in {1} status. Create a new revision to edit.").format(
				builder.name, builder.status
			)
		)

	if builder_fields:
		fields_dict = json.loads(builder_fields) if isinstance(builder_fields, str) else builder_fields
		allowed_builder_fields = (
			"title",
			"finished_good",
			"warehouse",
			"quantity",
			"currency",
			"conversion_rate",
			"buying_price_list",
			"price_list_currency",
			"plc_conversion_rate",
			"rm_cost_as_per",
			"set_rate_of_sub_assembly_item_based_on_bom",
			"allow_shortage_override",
			"notes",
			"cad_file",
			"cad_mapping_json",
			*BOM_SETTING_FIELDS,
		)
		for k in allowed_builder_fields:
			if k in fields_dict:
				builder.set(k, fields_dict[k])
		if fields_dict.get("finished_good"):
			builder.finished_good_name = frappe.get_cached_value("Item", builder.finished_good, "item_name") or builder.finished_good

	nodes_list = json.loads(nodes) if isinstance(nodes, str) else list(nodes or [])
	builder.set("nodes", [])
	for n in nodes_list:
		builder.append("nodes", _serialize_node_row(n))

	# Any edit after validation, approval, or failure returns to Draft so it is re-checked and re-approved
	if builder.status in ("Validated", "Approved", "Failed"):
		builder.status = "Draft"
		builder.approved_by = None
		builder.approved_on = None
		builder.generation_error = ""

	builder.save()
	return get_enriched_graph(builder.name)


@frappe.whitelist()
def validate_design(builder_name):
	builder = frappe.get_doc("BOM Builder", builder_name)
	frappe.has_permission("BOM Builder", "write", doc=builder, throw=True)
	result = _run_design_validation(builder)
	if result["valid"] and builder.status in ("Draft", "Failed"):
		builder.status = "Validated"
		builder.generation_error = ""
		builder.save()
		result["status"] = builder.status
	return result


@frappe.whitelist()
def approve_design(builder_name):
	"""Validate and approve a BOM Builder design before BOM generation."""
	builder = frappe.get_doc("BOM Builder", builder_name)
	frappe.has_permission("BOM Builder", "write", doc=builder, throw=True)
	if frappe.session.user != "Administrator" and not (set(frappe.get_roles()) & APPROVER_ROLES):
		frappe.throw(
			_("Only a Manufacturing Manager or System Manager can approve a BOM Builder design."),
			frappe.PermissionError,
		)
	if builder.status in LOCKED_STATUSES:
		frappe.throw(_("Design {0} is locked in {1} status.").format(builder.name, builder.status))

	validation = _run_design_validation(builder)
	if not validation["valid"]:
		frappe.throw("<br>".join(validation["errors"]), title=_("Validation Failed"))

	builder.status = "Approved"
	builder.approved_by = frappe.session.user
	builder.approved_on = now_datetime()
	builder.generation_error = ""
	builder.flags.ignore_lock = True
	builder.save()
	return get_enriched_graph(builder.name)


@frappe.whitelist()
def create_revision(builder_name):
	"""Clone a Generated BOM Builder into a new Draft revision and archive the source."""
	source = frappe.get_doc("BOM Builder", builder_name)
	frappe.has_permission("BOM Builder", "read", doc=source, throw=True)
	frappe.has_permission("BOM Builder", "create", throw=True)
	if source.status not in ("Generated", "Archived"):
		frappe.throw(_("Only Generated designs can create a new revision."))
	existing = frappe.db.get_value("BOM Builder", {"previous_revision": source.name}, "name")
	if existing:
		frappe.throw(_("Revision {0} already exists from {1}.").format(existing, source.name))

	rev = frappe.new_doc("BOM Builder")
	for field in (
		"title",
		"finished_good",
		"quantity",
		"company",
		"warehouse",
		"currency",
		"buying_price_list",
		"price_list_currency",
		"plc_conversion_rate",
		"rm_cost_as_per",
		"conversion_rate",
		"set_rate_of_sub_assembly_item_based_on_bom",
		"allow_shortage_override",
		"generated_bom",
		"notes",
		"cad_file",
		"cad_mapping_json",
		*BOM_SETTING_FIELDS,
	):
		rev.set(field, source.get(field))
	rev.version = cint(source.version or 1) + 1
	rev.previous_revision = source.name
	rev.status = "Draft"

	for n in source.nodes or []:
		rev.append("nodes", _serialize_node_row(n))

	rev.insert()
	source.status = "Archived"
	source.flags.ignore_lock = True
	source.save()
	return get_enriched_graph(rev.name)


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

	warehouses = {wh for n in nodes for wh in (n.warehouse, n.target_warehouse, n.source_warehouse, n.wip_warehouse, n.fg_warehouse) if wh}
	for wh in (builder.warehouse, builder.target_warehouse):
		if wh:
			warehouses.add(wh)
	warehouses = list(warehouses)
	wh_companies = {}
	if warehouses:
		for w in frappe.get_all("Warehouse", fields=["name", "company"], filters={"name": ["in", warehouses]}):
			wh_companies[w.name] = w.company

	for wh, comp in wh_companies.items():
		if builder.company and comp and comp != builder.company:
			errors.append(_("Warehouse {0} belongs to {1}, not {2}.").format(wh, comp, builder.company))

	nodes_by_id = {n.node_id: n for n in nodes}

	def _find_container(node):
		curr = nodes_by_id.get(node.parent_node)
		while curr:
			if curr.node_type in BOM_CONTAINER_TYPES:
				return curr
			curr = nodes_by_id.get(curr.parent_node)
		return None

	for n in nodes:
		label = n.node_label or n.node_id
		if n.node_type == "Operation":
			if not n.operation:
				errors.append(_("Operation node '{0}' requires an Operation.").format(label))
			if not n.workstation and not n.workstation_type:
				errors.append(_("Operation node '{0}' requires a Workstation or Workstation Type.").format(label))
			if flt(n.time_in_mins) < 0:
				errors.append(_("Operation node '{0}' cannot have negative time.").format(label))
			container = _find_container(n)
			src_cfg = builder if (container and container.node_type == "Finished Good") else container
			if src_cfg and cint(src_cfg.get("track_semi_finished_goods")) and not n.finished_good:
				errors.append(_("Operation '{0}' requires an Output Item when Track Semi-Finished Goods is enabled.").format(label))
		elif cint(n.get("exclude_from_bom")) and n.node_type in ("Raw Material", "Sub-BOM"):
			continue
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
			if n.node_type in SECONDARY_TYPES:
				if flt(n.process_loss_per) >= 100 or flt(n.process_loss_per) < 0:
					errors.append(_("{0} '{1}' Process Loss % must be between 0 and 100.").format(n.node_type, label))
				if flt(n.cost_allocation_per) < 0 or flt(n.cost_allocation_per) > 100:
					errors.append(_("{0} '{1}' Cost Allocation % must be between 0 and 100.").format(n.node_type, label))

		if n.node_type in BOM_CONTAINER_TYPES and (n.node_type == "Finished Good" or not cint(n.get("exclude_from_bom"))):
			item_children, op_children, _sec = _collect_bom_children(n.node_id, children_map)
			if not item_children:
				errors.append(
					_("{0} '{1}' must have at least one Raw Material or Sub-BOM child.").format(n.node_type, label)
				)
			src_cfg = builder if n.node_type == "Finished Good" else n
			if cint(src_cfg.get("track_semi_finished_goods")) and op_children:
				finals = [op for op in op_children if cint(op.get("is_final_finished_good"))]
				if len(finals) != 1 or finals[0].finished_good != n.item_code:
					errors.append(
						_("{0} '{1}' must mark exactly one Operation as Final Finished Good with output {2}.").format(
							n.node_type, label, n.item_code or label
						)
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


def _compute_bom_payload_hash(builder, bnode, header_fields, item_rows, op_rows, secondary_rows):
	payload = {
		"item": bnode.item_code,
		"company": builder.company,
		"header": header_fields,
		"items": item_rows,
		"operations": op_rows,
		"secondary_items": secondary_rows,
	}
	return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()[:16]


def _can_reuse_generated_bom(bnode, payload_hash, submit_boms):
	if not bnode.generated_bom or bnode.last_generated_hash != payload_hash:
		return False
	meta = frappe.db.get_value(
		"BOM", bnode.generated_bom, ["item", "docstatus", "is_active"], as_dict=True
	)
	if not meta or meta.item != bnode.item_code or meta.docstatus == 2 or not meta.is_active:
		return False
	if submit_boms and meta.docstatus != 1:
		return False
	return True


def _build_bom_inputs(builder, bnode, children_map):
	item_children, op_children, secondary_children = _collect_bom_children(bnode.node_id, children_map)
	op_children.sort(key=lambda c: (cint(c.sequence_id), c.idx or 0))
	op_row_id_by_nid = {op.node_id: idx for idx, op in enumerate(op_children, start=1)}

	src = builder if bnode.node_type == "Finished Good" else bnode
	track_sfg = cint(src.get("track_semi_finished_goods"))
	item_rows = [
		{
			"item_code": c.item_code,
			"qty": flt(c.qty),
			"uom": c.uom,
			"description": c.description or None,
			"source_warehouse": c.warehouse or src.warehouse or builder.warehouse,
			"bom_no": c.generated_bom if c.node_type == "Sub-BOM" else None,
			"operation": op_node.operation if op_node else None,
			"operation_row_id": op_row_id_by_nid.get(op_node.node_id) if op_node else None,
			"rate": flt(c.rate) if flt(c.rate) > 0 else None,
			"include_item_in_manufacturing": (
				1 if c.get("include_item_in_manufacturing") is None else cint(c.include_item_in_manufacturing)
			),
			"is_phantom_item": cint(c.get("is_phantom_item")),
			"allow_alternative_item": cint(c.allow_alternative_item),
			"sourced_by_supplier": cint(c.sourced_by_supplier),
			"do_not_explode": cint(c.do_not_explode) if c.node_type == "Sub-BOM" else 0,
		}
		for c, op_node in item_children
	]
	op_rows = []
	for c in op_children:
		row = {
			"operation": c.operation,
			"sequence_id": cint(c.sequence_id),
			"workstation_type": c.workstation_type,
			"workstation": c.workstation,
			"hour_rate": flt(c.hour_rate),
			"time_in_mins": flt(c.time_in_mins),
			"operating_cost": flt(c.operating_cost),
			"fixed_time": cint(c.get("fixed_time")),
			"batch_size": flt(c.get("batch_size")) or 1.0,
			"set_cost_based_on_bom_qty": cint(c.get("set_cost_based_on_bom_qty")),
			"is_subcontracted": cint(c.get("is_subcontracted")),
			"quality_inspection_required": cint(c.get("quality_inspection_required")),
			"skip_material_transfer": cint(c.get("skip_material_transfer")),
			"backflush_from_wip_warehouse": cint(c.get("backflush_from_wip_warehouse")),
		}
		if track_sfg:
			row.update(
				{
					"finished_good": c.get("finished_good"),
					"finished_good_qty": flt(c.get("finished_good_qty")) or 1.0,
					"is_final_finished_good": cint(c.get("is_final_finished_good")),
					"source_warehouse": c.get("source_warehouse") or None,
					"wip_warehouse": c.get("wip_warehouse") or None,
					"fg_warehouse": c.get("fg_warehouse") or None,
				}
			)
		op_rows.append(row)

	secondary_rows = []
	for c in secondary_children:
		stock_uom = frappe.get_cached_value("Item", c.item_code, "stock_uom")
		sec_uom = c.uom or stock_uom
		sec_conv = (
			flt(get_conversion_factor(c.item_code, sec_uom).get("conversion_factor")) or 1.0
			if sec_uom and stock_uom and sec_uom != stock_uom
			else 1.0
		)
		val_type = c.valuation_type or ("Manual" if flt(c.rate) > 0 else "Valuation Rate")
		secondary_rows.append(
			{
				"secondary_item_type": c.node_type,
				"item_code": c.item_code,
				"qty": flt(c.qty),
				"uom": sec_uom,
				"conversion_factor": sec_conv,
				"valuation_type": val_type,
				"cost_allocation_per": flt(c.cost_allocation_per) if val_type == "% of Component Cost" else 0,
				"process_loss_per": flt(c.process_loss_per),
				"cost": flt(c.rate) if val_type == "Manual" else 0,
			}
		)

	fg_op_cost = cint(src.fg_based_operating_cost)
	qi_required = cint(src.inspection_required)
	is_active = 1 if src.get("is_active") is None else cint(src.get("is_active"))
	is_default = (1 if src.get("is_default") is None else cint(src.get("is_default"))) if is_active else 0
	show_website = cint(src.show_in_website)
	header_fields = {
		"quantity": flt(bnode.qty) or 1,
		"uom": bnode.uom or frappe.get_cached_value("Item", bnode.item_code, "stock_uom"),
		"currency": builder.currency,
		"conversion_rate": flt(builder.conversion_rate) or 1.0,
		"rm_cost_as_per": builder.rm_cost_as_per or "Valuation Rate",
		"buying_price_list": builder.buying_price_list,
		"price_list_currency": builder.price_list_currency,
		"plc_conversion_rate": flt(builder.plc_conversion_rate) or 1.0,
		"set_rate_of_sub_assembly_item_based_on_bom": cint(builder.set_rate_of_sub_assembly_item_based_on_bom),
		"default_source_warehouse": src.warehouse or builder.warehouse,
		"default_target_warehouse": src.get("target_warehouse") or builder.get("target_warehouse") or src.warehouse or builder.warehouse,
		"with_operations": 1 if op_rows else 0,
		"routing": src.routing or None,
		"project": src.project or builder.project or None,
		"is_phantom_bom": cint(src.is_phantom_bom),
		"is_active": is_active,
		"is_default": is_default,
		"track_semi_finished_goods": track_sfg,
		"process_loss_percentage": flt(src.get("process_loss_percentage")),
		"allow_alternative_item": cint(src.allow_alternative_item),
		"transfer_material_against": src.transfer_material_against or builder.transfer_material_against or "Work Order",
		"backflush_based_on": src.backflush_based_on or builder.backflush_based_on or "",
		"fg_based_operating_cost": fg_op_cost,
		"operating_cost_per_bom_quantity": flt(src.operating_cost_per_bom_quantity) if fg_op_cost else 0,
		"inspection_required": qi_required,
		"quality_inspection_template": src.quality_inspection_template if qi_required else None,
		"show_in_website": show_website,
		"website_image": src.get("website_image") if show_website else None,
		"show_items": cint(src.get("show_items")) if show_website else 0,
		"show_operations": cint(src.get("show_operations")) if show_website else 0,
		"web_long_description": src.get("web_long_description") if show_website else None,
	}
	return header_fields, item_rows, op_rows, secondary_rows


@frappe.whitelist()
def get_routing_operations(routing):
	"""Return ordered BOM Operation rows from an ERPNext Routing template."""
	frappe.has_permission("Routing", "read", routing, throw=True)
	if not routing or not frappe.db.exists("Routing", routing):
		return []
	return frappe.get_all(
		"BOM Operation",
		fields=[
			"operation",
			"sequence_id",
			"workstation_type",
			"workstation",
			"time_in_mins",
			"hour_rate",
			"operating_cost",
		],
		filters={"parenttype": "Routing", "parent": routing},
		order_by="sequence_id asc, idx asc",
	)


@frappe.whitelist()
def import_from_bom(builder_name, bom_no):
	"""Populate a BOM Builder's tree recursively from an existing ERPNext BOM."""
	builder = frappe.get_doc("BOM Builder", builder_name)
	frappe.has_permission("BOM Builder", "write", doc=builder, throw=True)
	if builder.status in LOCKED_STATUSES:
		frappe.throw(_("BOM Builder {0} is locked ({1}). Create a new revision first.").format(builder.name, builder.status))
	bom = frappe.get_doc("BOM", bom_no)
	frappe.has_permission("BOM", "read", doc=bom, throw=True)

	builder.finished_good = bom.item
	builder.quantity = flt(bom.quantity) or 1.0
	builder.company = bom.company
	builder.warehouse = bom.default_source_warehouse or bom.default_target_warehouse or builder.warehouse
	builder.currency = bom.currency
	builder.conversion_rate = flt(bom.conversion_rate) or 1.0
	builder.rm_cost_as_per = bom.rm_cost_as_per or "Valuation Rate"
	builder.buying_price_list = bom.buying_price_list
	builder.price_list_currency = bom.price_list_currency
	builder.plc_conversion_rate = flt(bom.plc_conversion_rate) or 1.0
	builder.set_rate_of_sub_assembly_item_based_on_bom = cint(bom.set_rate_of_sub_assembly_item_based_on_bom)
	builder.generated_bom = bom.name
	for f in BOM_SETTING_FIELDS:
		builder.set(f, bom.get(f))

	builder.set("nodes", [])
	seq = [0]

	def next_id(prefix):
		seq[0] += 1
		return f"{prefix}_{seq[0]}"

	def walk_bom(bom_doc, node_id, parent_id, node_type, item_row, visited):
		qty = flt(item_row.qty) if item_row else flt(bom_doc.quantity) or 1.0
		uom = (item_row.uom if item_row else None) or bom_doc.uom or frappe.get_cached_value("Item", bom_doc.item, "stock_uom")
		container = {
			"node_id": node_id,
			"node_type": node_type,
			"node_label": bom_doc.item_name or bom_doc.item,
			"parent_node": parent_id,
			"item_code": bom_doc.item,
			"qty": qty,
			"uom": uom,
		"warehouse": (item_row.source_warehouse if item_row else None) or bom_doc.default_source_warehouse or "",
		"target_warehouse": bom_doc.default_target_warehouse or "",
		"description": (item_row.description if item_row else None) or "",
		"include_item_in_manufacturing": cint(item_row.include_item_in_manufacturing) if item_row else 1,
		"is_phantom_item": cint(item_row.is_phantom_item) if item_row else 0,
		"generated_bom": bom_doc.name,
		"allow_alternative_item": cint(item_row.allow_alternative_item) if item_row else cint(bom_doc.allow_alternative_item),
		"sourced_by_supplier": cint(item_row.sourced_by_supplier) if item_row else 0,
		"do_not_explode": cint(item_row.do_not_explode) if item_row else 0,
		}
		for f in BOM_SETTING_FIELDS:
			if f not in ("allow_alternative_item", "target_warehouse"):
				container[f] = bom_doc.get(f)
		builder.append("nodes", container)

		op_id_by_name = {}
		op_id_by_idx = {}
		for op in sorted(bom_doc.operations or [], key=lambda o: (cint(o.sequence_id), o.idx or 0)):
			op_nid = next_id("op")
			op_id_by_name.setdefault(op.operation, op_nid)
			if op.idx:
				op_id_by_idx[cint(op.idx)] = op_nid
			builder.append(
				"nodes",
				{
					"node_id": op_nid,
					"node_type": "Operation",
					"node_label": op.operation,
					"parent_node": node_id,
					"operation": op.operation,
					"sequence_id": cint(op.sequence_id),
					"workstation_type": op.workstation_type,
					"workstation": op.workstation,
					"hour_rate": flt(op.hour_rate),
					"time_in_mins": flt(op.time_in_mins),
					"operating_cost": flt(op.operating_cost),
					"fixed_time": cint(op.get("fixed_time")),
					"batch_size": flt(op.get("batch_size")) or 1.0,
					"set_cost_based_on_bom_qty": cint(op.get("set_cost_based_on_bom_qty")),
					"is_subcontracted": cint(op.get("is_subcontracted")),
					"quality_inspection_required": cint(op.get("quality_inspection_required")),
					"skip_material_transfer": cint(op.get("skip_material_transfer")),
					"backflush_from_wip_warehouse": cint(op.get("backflush_from_wip_warehouse")),
					"finished_good": op.get("finished_good") or "",
					"finished_good_qty": flt(op.get("finished_good_qty")) or 1.0,
					"is_final_finished_good": cint(op.get("is_final_finished_good")),
					"source_warehouse": op.get("source_warehouse") or "",
					"wip_warehouse": op.get("wip_warehouse") or "",
					"fg_warehouse": op.get("fg_warehouse") or "",
				},
			)

		for row in bom_doc.items or []:
			row_parent = op_id_by_idx.get(cint(row.get("operation_row_id"))) or op_id_by_name.get(row.operation) or node_id
			if row.bom_no and not cint(row.do_not_explode) and row.bom_no not in visited and frappe.db.exists("BOM", row.bom_no):
				child_bom = frappe.get_doc("BOM", row.bom_no)
				walk_bom(child_bom, next_id("sub"), row_parent, "Sub-BOM", row, visited | {row.bom_no})
			else:
				builder.append(
					"nodes",
					{
						"node_id": next_id("sub" if row.bom_no else "rm"),
						"node_type": "Sub-BOM" if row.bom_no else "Raw Material",
						"node_label": row.item_name or row.item_code,
						"parent_node": row_parent,
						"item_code": row.item_code,
						"description": row.description or "",
						"qty": flt(row.qty),
						"uom": row.uom,
						"warehouse": row.source_warehouse or "",
						"rate": flt(row.rate),
						"generated_bom": row.bom_no or "",
						"include_item_in_manufacturing": 1 if row.get("include_item_in_manufacturing") is None else cint(row.include_item_in_manufacturing),
						"is_phantom_item": cint(row.get("is_phantom_item")),
						"allow_alternative_item": cint(row.allow_alternative_item),
						"sourced_by_supplier": cint(row.sourced_by_supplier),
						"do_not_explode": cint(row.do_not_explode),
					},
				)

		for sec in bom_doc.secondary_items or []:
			builder.append(
				"nodes",
				{
					"node_id": next_id("sec"),
					"node_type": sec.secondary_item_type or "By-Product",
					"node_label": sec.item_name or sec.item_code,
					"parent_node": node_id,
					"item_code": sec.item_code,
					"qty": flt(sec.qty),
					"uom": sec.uom,
					"valuation_type": sec.valuation_type or "Valuation Rate",
					"cost_allocation_per": flt(sec.cost_allocation_per),
					"process_loss_per": flt(sec.process_loss_per),
					"rate": flt(sec.cost) if (sec.valuation_type == "Manual") else 0,
				},
			)

	walk_bom(bom, "root", None, "Finished Good", None, {bom.name})
	cmap = {}
	for n in builder.nodes:
		if n.parent_node:
			cmap.setdefault(n.parent_node, []).append(n)
	for bnode in builder.nodes:
		if bnode.node_type in BOM_CONTAINER_TYPES and bnode.generated_bom:
			hf, ir, orw, sr = _build_bom_inputs(builder, bnode, cmap)
			bnode.last_generated_hash = _compute_bom_payload_hash(builder, bnode, hf, ir, orw, sr)
	builder.status = "Draft"
	builder.approved_by = None
	builder.approved_on = None
	builder.generation_error = ""
	builder.save()
	return get_enriched_graph(builder.name)


@frappe.whitelist()
def generate_boms(builder_name, submit_boms=0, run_async=1):
	builder = frappe.get_doc("BOM Builder", builder_name)
	frappe.has_permission("BOM Builder", "write", doc=builder, throw=True)
	frappe.has_permission("BOM", "create", throw=True)
	if cint(submit_boms):
		frappe.has_permission("BOM", "submit", throw=True)

	if builder.status in LOCKED_STATUSES:
		frappe.throw(
			_("BOM Builder {0} is locked ({1}). Create a new revision to regenerate.").format(
				builder.name, builder.status
			)
		)
	if builder.status != "Approved" and not (builder.status == "Failed" and builder.approved_by):
		frappe.throw(_("Design must be Approved before generating BOMs."))

	validation = _run_design_validation(builder)
	if not validation["valid"]:
		frappe.throw("<br>".join(validation["errors"]), title=_("Validation Failed"))

	if validation["shortages"] and not cint(builder.allow_shortage_override):
		msg = "<br>".join(validation["warnings"])
		frappe.throw(
			msg + "<br><br>" + _("Enable 'Allow Generation on Stock Shortage' to proceed anyway."),
			title=_("Insufficient Stock"),
		)

	use_async = bool(cint(run_async)) and not frappe.flags.in_test
	builder.status = "Generating"
	builder.generation_error = ""
	builder.flags.ignore_lock = True
	builder.save()

	result = frappe.enqueue(
		"ob_enhancement.ob_enhancement.doctype.bom_builder.bom_builder.run_bom_generation_job",
		queue="default",
		timeout=1500,
		at_front=use_async,
		now=not use_async,
		enqueue_after_commit=use_async,
		deduplicate=use_async,
		job_id=f"bom_gen:{builder.name}" if use_async else None,
		builder_name=builder.name,
		submit_boms=cint(submit_boms),
		user=frappe.session.user,
	)
	if use_async:
		return {"queued": True, "status": "Generating", "builder_name": builder.name}
	return result


def run_bom_generation_job(builder_name, submit_boms=0, user=None):
	"""Generate/reuse ERPNext BOMs bottom-up and deactivate superseded BOMs top-down."""
	target_user = user or frappe.session.user
	frappe.db.savepoint("bom_builder_gen")
	try:
		builder = frappe.get_doc("BOM Builder", builder_name)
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

		bom_nodes = [
			n for n in builder.nodes
			if n.node_type in BOM_CONTAINER_TYPES and (n.node_type == "Finished Good" or not cint(n.get("exclude_from_bom")))
		]
		bom_nodes.sort(key=lambda n: get_depth(n.node_id), reverse=True)

		generated_summary = []
		boms_to_deactivate = []
		total = len(bom_nodes)

		for idx, bnode in enumerate(bom_nodes, start=1):
			frappe.publish_realtime(
				"bom_builder_generation",
				{
					"builder_name": builder_name,
					"status": "Generating",
					"progress": idx,
					"total": total,
					"current_item": bnode.item_code,
				},
				user=target_user,
			)
			header_fields, item_rows, op_rows, secondary_rows = _build_bom_inputs(
				builder, bnode, children_map
			)
			payload_hash = _compute_bom_payload_hash(
				builder, bnode, header_fields, item_rows, op_rows, secondary_rows
			)

			if _can_reuse_generated_bom(bnode, payload_hash, cint(submit_boms)):
				generated_summary.append(
					{
						"node_id": bnode.node_id,
						"item_code": bnode.item_code,
						"bom": bnode.generated_bom,
						"action": "reused",
					}
				)
				continue

			prev_bom = bnode.generated_bom
			bom_doc, was_created = _upsert_bom_for_node(
				builder, bnode, header_fields, item_rows, op_rows, secondary_rows, cint(submit_boms)
			)
			bnode.generated_bom = bom_doc.name
			bnode.last_generated_hash = payload_hash
			if cint(submit_boms) and prev_bom and prev_bom != bom_doc.name:
				boms_to_deactivate.append((get_depth(bnode.node_id), prev_bom))
			generated_summary.append(
				{
					"node_id": bnode.node_id,
					"item_code": bnode.item_code,
					"bom": bom_doc.name,
					"action": "created" if was_created else "updated",
				}
			)

		# Deactivate parent BOMs before child BOMs so ERPNext's active-link check passes
		boms_to_deactivate.sort(key=lambda t: t[0])
		deactivated_boms = []
		for _depth, old_bom in boms_to_deactivate:
			if frappe.db.exists("BOM", old_bom):
				old_doc = frappe.get_doc("BOM", old_bom)
				if old_doc.docstatus == 1 and (old_doc.is_active or old_doc.is_default):
					old_doc.is_active = 0
					old_doc.is_default = 0
					old_doc.save()
					deactivated_boms.append(old_bom)

		root_node = next((n for n in bom_nodes if n.node_type == "Finished Good"), None)
		if root_node:
			builder.generated_bom = root_node.generated_bom
		builder.status = "Generated"
		builder.generation_error = ""
		builder.flags.ignore_lock = True
		builder.save()

		result = {
			"generated_bom": builder.generated_bom,
			"boms": generated_summary,
			"deactivated_boms": deactivated_boms,
			"status": builder.status,
		}
		frappe.publish_realtime(
			"bom_builder_generation",
			{"builder_name": builder_name, **result},
			user=target_user,
		)
		return result
	except Exception as exc:
		frappe.db.rollback(save_point="bom_builder_gen")
		frappe.local.message_log = []
		err_msg = strip_html(cstr(exc)).strip() or str(exc) or exc.__class__.__name__
		frappe.log_error(
			title=_("BOM Builder Generation Failed: {0}").format(builder_name),
			message=frappe.get_traceback(),
		)
		builder = frappe.get_doc("BOM Builder", builder_name)
		builder.status = "Failed"
		builder.generation_error = err_msg[:1000]
		builder.flags.ignore_lock = True
		builder.save()
		frappe.publish_realtime(
			"bom_builder_generation",
			{"builder_name": builder_name, "status": "Failed", "error": err_msg},
			user=target_user,
		)
		return {"builder_name": builder_name, "status": "Failed", "error": err_msg}


def _preserve_bom_item_mfg_flags(bom_doc, excluded_indices):
	"""Restore explicit include_item_in_manufacturing=0 after BOM Item fetch_from overwrites."""
	for i in excluded_indices:
		if i < len(bom_doc.items):
			row = bom_doc.items[i]
			row.include_item_in_manufacturing = 0
			row.db_set("include_item_in_manufacturing", 0, update_modified=False)
			if bom_doc.docstatus == 1:
				frappe.db.set_value(
					"BOM Explosion Item",
					{"parent": bom_doc.name, "item_code": row.item_code},
					"include_item_in_manufacturing",
					0,
					update_modified=False,
				)


def _upsert_bom_for_node(builder, bnode, header_fields, item_rows, op_rows, secondary_rows, submit_bom):
	excluded_mfg_indices = {
		i for i, r in enumerate(item_rows) if r.get("include_item_in_manufacturing") is not None and cint(r.get("include_item_in_manufacturing")) == 0
	}
	bom_doc = None
	if bnode.generated_bom and frappe.db.exists("BOM", bnode.generated_bom):
		candidate = frappe.get_doc("BOM", bnode.generated_bom)
		if candidate.docstatus == 0 and candidate.item == bnode.item_code:
			bom_doc = candidate

	if bom_doc:
		was_created = False
		bom_doc.update(header_fields)
		for table_name, rows in (("items", item_rows), ("operations", op_rows), ("secondary_items", secondary_rows)):
			bom_doc.set(table_name, [])
			for r in rows:
				bom_doc.append(table_name, r)
		bom_doc.save()
	else:
		was_created = True
		bom_doc = frappe.get_doc(
			{
				"doctype": "BOM",
				"item": bnode.item_code,
				"company": builder.company,
				"items": item_rows,
				"operations": op_rows,
				"secondary_items": secondary_rows,
				**header_fields,
			}
		)
		bom_doc.insert()

	if submit_bom and bom_doc.docstatus == 0:
		bom_doc.submit()
	if excluded_mfg_indices:
		_preserve_bom_item_mfg_flags(bom_doc, excluded_mfg_indices)
	return bom_doc, was_created


def _collect_bom_children(bnode_id, children_map):
	"""Return ([(item_node, op_node_or_None)], [op_node], [secondary_node]) for a BOM container."""
	item_children = []
	op_children = []
	secondary_children = []

	def walk(parent_id, active_op):
		for child in children_map.get(parent_id, []):
			if cint(child.get("exclude_from_bom")):
				continue
			if child.node_type in ("Raw Material", "Sub-BOM"):
				item_children.append((child, active_op))
			elif child.node_type in SECONDARY_TYPES:
				secondary_children.append(child)
			elif child.node_type == "Operation":
				op_children.append(child)
				walk(child.node_id, child)

	walk(bnode_id, None)
	return item_children, op_children, secondary_children


@frappe.whitelist()
def get_palette_catalog(search=""):
	"""Fetch Items, active BOMs, and Operations for the drag-and-drop side palette."""
	frappe.has_permission("BOM Builder", "read", throw=True)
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
		fields=["name", "item_code", "item_name", "image", "stock_uom", "valuation_rate", "last_purchase_rate", "default_bom", "is_stock_item"],
		filters=item_filters,
		or_filters=or_item_filters,
		order_by="modified desc",
		limit_page_length=50,
	)
	boms = frappe.get_all(
		"BOM",
		fields=["name", "item", "item_name", "image", "uom", "quantity", "is_default"],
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
	conversion_rate=1,
	plc_conversion_rate=1,
	set_rate_of_sub_assembly_item_based_on_bom=1,
	node_type="Raw Material",
	uom=None,
	valuation_type=None,
	cost_allocation_per=0,
	generated_bom=None,
):
	"""Fetch live Bin available/reserved stock and BOM-configured unit price for a single item node."""
	frappe.has_permission("BOM Builder", "read", throw=True)
	if not item_code:
		return {}
	item = _get_items_map([item_code]).get(item_code, {})
	stock_by_key = _get_stock_map([item_code], company)
	stock = _resolve_stock(stock_by_key, item_code, warehouse or None)
	stock_uom = item.get("stock_uom") or uom or ""
	eff_uom = uom or stock_uom
	conv = (
		flt(get_conversion_factor(item_code, eff_uom).get("conversion_factor")) or 1.0
		if eff_uom and stock_uom and eff_uom != stock_uom
		else 1.0
	)
	bom_proxy = _make_bom_cost_proxy(
		{
			"company": company,
			"currency": currency,
			"conversion_rate": conversion_rate,
			"rm_cost_as_per": rm_cost_as_per or "Valuation Rate",
			"buying_price_list": buying_price_list,
			"plc_conversion_rate": plc_conversion_rate,
			"set_rate_of_sub_assembly_item_based_on_bom": set_rate_of_sub_assembly_item_based_on_bom,
			"warehouse": warehouse,
		}
	)
	fake_node = frappe._dict(
		{
			"item_code": item_code,
			"node_type": node_type,
			"qty": flt(qty) or 1,
			"uom": eff_uom,
			"rate": flt(rate),
			"valuation_type": valuation_type,
			"cost_allocation_per": flt(cost_allocation_per),
			"generated_bom": generated_bom,
		}
	)
	unit_price, rate_basis = _resolve_unit_price_with_basis(
		fake_node, item, bom_proxy, warehouse or None, conv
	)
	metrics = _compute_stock_metrics(flt(qty) or 1, stock["available_stock"], stock["reserved_stock"], unit_price)
	metrics.update(
		{
			"unit_price": unit_price,
			"rate_basis": rate_basis,
			"effective_warehouse": warehouse or "",
			"stock_uom": stock_uom,
			"image": item.get("image") or "",
		}
	)
	return metrics


@frappe.whitelist()
def update_cad_settings(builder_name, cad_file=None, cad_mapping_json=None):
	"""Persist uploaded 3D model URL and BOM-node part mapping on BOM Builder."""
	builder = frappe.get_doc("BOM Builder", builder_name)
	frappe.has_permission("BOM Builder", "write", doc=builder, throw=True)
	if builder.status in LOCKED_STATUSES:
		frappe.throw(_("BOM Builder {0} is locked in {1} status.").format(builder.name, builder.status))
	if cad_file is not None:
		builder.cad_file = cad_file or ""
	if cad_mapping_json is not None:
		builder.cad_mapping_json = (
			cad_mapping_json if isinstance(cad_mapping_json, str) else json.dumps(cad_mapping_json)
		)
	builder.save()
	return {"cad_file": builder.cad_file or "", "cad_mapping_json": builder.cad_mapping_json or ""}


def _design_nodes_to_matcher_parts(nodes):
	return [
		frappe._dict(
			name=n.node_id,
			part_number=(n.node_label or "").strip(),
			part_name=(n.node_label or "").strip(),
			description=n.description or "",
		)
		for n in nodes
	]


@frappe.whitelist()
def import_design_file(builder_name, file_url=None, replace_existing=1):
	"""Import an assembly tree from an attached .step/.stp/.csv file into BOM Builder.nodes."""
	from erpnext.manufacturing.doctype.bom_creator.bom_creator import get_items_by_code, read_design_file
	from erpnext.manufacturing.doctype.bom_creator.item_matcher import ItemMatcher

	builder = frappe.get_doc("BOM Builder", builder_name)
	frappe.has_permission("BOM Builder", "write", doc=builder, throw=True)
	if builder.status in LOCKED_STATUSES:
		frappe.throw(_("BOM Builder {0} is locked in {1} status.").format(builder.name, builder.status))

	target_url = file_url or builder.cad_file
	if not target_url:
		frappe.throw(_("Attach a STEP (.step/.stp) or CSV file first."))

	design = read_design_file(target_url)
	parts = design.get("parts") or []
	if not parts:
		frappe.throw(_("No BOM parts found in {0}.").format(target_url))

	flat_parts = []
	seq = [0]

	def collect_flat(rows):
		for row in rows:
			seq[0] += 1
			nid = f"imp_{seq[0]}"
			row["_tmp_id"] = nid
			flat_parts.append(
				frappe._dict(
					name=nid,
					part_number=(row.get("part_number") or "").strip(),
					part_name=(row.get("part_name") or row.get("part_number") or "").strip(),
					description=row.get("description") or "",
				)
			)
			collect_flat(row.get("children") or [])

	collect_flat(parts)
	matches = ItemMatcher(flat_parts).get_matches()
	matched_codes = [m["item_code"] for m in matches.values() if m.get("item_code")]
	items_by_code = get_items_by_code(matched_codes) if matched_codes else {}
	item_names = (
		{
			d.name: d.item_name
			for d in frappe.get_all("Item", fields=["name", "item_name"], filters={"name": ["in", matched_codes]})
		}
		if matched_codes
		else {}
	)

	root_node = next((n for n in builder.nodes if n.node_type == "Finished Good"), None)
	root_id = root_node.node_id if root_node else "root"
	if cint(replace_existing):
		kept = [root_node] if root_node else []
		if not kept:
			root_item = builder.finished_good or (
				matches.get(parts[0]["_tmp_id"], {}).get("item_code") if len(parts) == 1 else ""
			)
			kept = [
				frappe._dict(
					_serialize_node_row(
						{
							"node_id": root_id,
							"node_type": "Finished Good",
							"node_label": design.get("design_name") or builder.title or root_item or "Finished Good",
							"item_code": root_item,
							"qty": flt(builder.quantity) or 1.0,
							"uom": frappe.get_cached_value("Item", root_item, "stock_uom") if root_item else "",
							"warehouse": builder.warehouse or "",
						}
					)
				)
			]
		builder.set("nodes", [])
		for k in kept:
			builder.append("nodes", _serialize_node_row(k))

	def append_tree(rows, parent_id):
		for row in rows:
			nid = row["_tmp_id"]
			has_children = bool(row.get("children"))
			match = matches.get(nid)
			item_code = match["item_code"] if (match and match.get("is_selected")) else ""
			item_meta = items_by_code.get(item_code)
			label = row.get("part_name") or row.get("part_number") or item_code or nid
			builder.append(
				"nodes",
				_serialize_node_row(
					{
						"node_id": nid,
						"node_type": "Sub-BOM" if has_children else "Raw Material",
						"node_label": label,
						"parent_node": parent_id,
						"item_code": item_code,
						"qty": flt(row.get("quantity")) or 1.0,
						"uom": (item_meta.stock_uom if item_meta else "") or (row.get("uom") or ""),
						"description": row.get("description") or item_names.get(item_code) or "",
					}
				),
			)
			if has_children:
				append_tree(row["children"], nid)

	# If top-level matches root part_number (e.g. STEP root assembly), import its children under root
	top_nodes = (
		parts[0]["children"]
		if len(parts) == 1 and parts[0].get("children") and (
			not design.get("part_number") or parts[0].get("part_number") == design.get("part_number")
		)
		else parts
	)
	append_tree(top_nodes, root_id)
	if not builder.title and design.get("design_name"):
		builder.title = design["design_name"]
	builder.save()
	return get_enriched_graph(builder.name)


@frappe.whitelist()
def suggest_missing_items(builder_name):
	"""Return fuzzy ERPNext Item suggestions for BOM Builder nodes missing item_code."""
	from erpnext.manufacturing.doctype.bom_creator.item_matcher import ItemMatcher

	builder = frappe.get_doc("BOM Builder", builder_name)
	frappe.has_permission("BOM Builder", "read", doc=builder, throw=True)
	missing = [
		n
		for n in builder.nodes or []
		if n.node_type != "Operation"
		and not n.item_code
		and not cint(n.get("exclude_from_bom"))
	]
	if not missing:
		return []

	matches = ItemMatcher(_design_nodes_to_matcher_parts(missing)).get_matches()
	item_codes = [m["item_code"] for m in matches.values() if m.get("item_code")]
	meta = (
		{
			d.name: d
			for d in frappe.get_all(
				"Item", fields=["name", "item_name", "stock_uom"], filters={"name": ["in", item_codes]}
			)
		}
		if item_codes
		else {}
	)
	out = []
	for n in missing:
		m = matches.get(n.node_id) or {}
		info = meta.get(m.get("item_code")) or {}
		out.append(
			{
				"node_id": n.node_id,
				"node_type": n.node_type,
				"node_label": n.node_label or n.node_id,
				"description": n.description or "",
				"qty": flt(n.qty) or 1.0,
				"uom": n.uom or "",
				"suggested_item_code": m.get("item_code") or "",
				"suggested_item_name": info.get("item_name") or "",
				"suggested_stock_uom": info.get("stock_uom") or "",
				"score": m.get("score") or 0,
				"matched_on": m.get("matched_on") or "",
				"is_selected": bool(m.get("is_selected")),
			}
		)
	return out


@frappe.whitelist()
def create_missing_items(builder_name, mappings, item_group=None, stock_uom="Nos"):
	"""Map existing Items or bulk-create new Items for unlinked nodes, then save BOM Builder."""
	from erpnext.manufacturing.doctype.bom_creator.bom_creator import get_items_by_code, make_item

	builder = frappe.get_doc("BOM Builder", builder_name)
	frappe.has_permission("BOM Builder", "write", doc=builder, throw=True)
	if builder.status in LOCKED_STATUSES:
		frappe.throw(_("BOM Builder {0} is locked in {1} status.").format(builder.name, builder.status))

	rows = json.loads(mappings) if isinstance(mappings, str) else list(mappings or [])
	default_group = item_group or frappe.db.get_single_value("Stock Settings", "item_group") or "All Item Groups"
	default_uom = stock_uom or frappe.db.get_single_value("Stock Settings", "stock_uom") or "Nos"

	node_map = {n.node_id: n for n in builder.nodes or []}
	codes_needed = []
	for r in rows:
		n = node_map.get(r.get("node_id"))
		if not n or cint(r.get("exclude_from_bom")):
			continue
		code = (r.get("item_code") or (n.node_label if cint(r.get("create_new", 1)) else "") or "").strip()
		if code:
			codes_needed.append(code)
	existing = get_items_by_code(list(set(codes_needed))) if codes_needed else {}
	created = []
	changed = False

	for r in rows:
		n = node_map.get(r.get("node_id"))
		if not n:
			continue
		if cint(r.get("exclude_from_bom")):
			n.exclude_from_bom = 1
			changed = True
			continue
		create_new = cint(r.get("create_new", 1))
		code = (r.get("item_code") or (n.node_label if create_new else "") or "").strip()
		if not code:
			continue
		if code in existing:
			item_meta = existing[code]
		elif create_new:
			frappe.has_permission("Item", "create", throw=True)
			grp = r.get("item_group") or default_group
			uom = r.get("stock_uom") or n.uom or default_uom
			new_code = make_item(code, r.get("item_name") or n.node_label or code, r.get("description") or n.description, grp, uom)
			item_meta = frappe._dict(name=new_code, stock_uom=uom)
			existing[new_code] = item_meta
			created.append(new_code)
		else:
			frappe.throw(_("Item {0} does not exist. Select an existing Item or enable 'Create if new'.").format(code))
		n.item_code = item_meta.name
		n.uom = n.uom or item_meta.stock_uom
		n.item_name = frappe.get_cached_value("Item", item_meta.name, "item_name") or n.node_label or item_meta.name
		if n.node_type == "Finished Good":
			builder.finished_good = item_meta.name
			builder.finished_good_name = n.item_name
		changed = True

	if changed and builder.status in ("Validated", "Approved", "Failed"):
		builder.status = "Draft"
		builder.approved_by = None
		builder.approved_on = None
		builder.generation_error = ""

	builder.save()
	graph = get_enriched_graph(builder.name)
	graph["created_items"] = created
	return graph


@frappe.whitelist()
def update_generated_bom_cost(builder_name):
	"""Run ERPNext BOM.update_cost() bottom-up on BOMs generated from this design."""
	builder = frappe.get_doc("BOM Builder", builder_name)
	frappe.has_permission("BOM Builder", "write", doc=builder, throw=True)
	nodes_by_id = {n.node_id: n for n in builder.nodes or []}

	def depth(nid):
		d, curr = 0, nodes_by_id.get(nid)
		while curr and curr.parent_node:
			d += 1
			curr = nodes_by_id.get(curr.parent_node)
		return d

	bom_names = []
	seen = set()
	sorted_nodes = sorted(builder.nodes or [], key=lambda n: depth(n.node_id), reverse=True)
	for n in sorted_nodes:
		if n.generated_bom and n.generated_bom not in seen:
			seen.add(n.generated_bom)
			bom_names.append(n.generated_bom)
	if builder.generated_bom and builder.generated_bom not in seen:
		bom_names.append(builder.generated_bom)

	updated = []
	for bom_no in bom_names:
		if not frappe.db.exists("BOM", bom_no):
			continue
		bom_doc = frappe.get_doc("BOM", bom_no)
		frappe.has_permission("BOM", "write", doc=bom_doc, throw=True)
		if bom_doc.docstatus < 2:
			excluded_mfg_indices = {i for i, r in enumerate(bom_doc.items or []) if cint(r.include_item_in_manufacturing) == 0}
			bom_doc.update_cost(update_hour_rate=True, save=True)
			if excluded_mfg_indices:
				_preserve_bom_item_mfg_flags(bom_doc, excluded_mfg_indices)
			updated.append(bom_no)

	return {"updated": updated, "graph": get_enriched_graph(builder.name)}
