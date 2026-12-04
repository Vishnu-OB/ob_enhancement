# Copyright (c) 2026, vishnu and contributors
# For license information, please see license.txt

import unittest

import frappe

from ob_enhancement.ob_enhancement.doctype.visual_bom_builder.visual_bom_builder import (
	_compute_stock_metrics,
	generate_boms,
	get_enriched_graph,
	get_palette_catalog,
	validate_design,
)


def _ensure_item(item_code, item_name=None, stock_uom="Nos", valuation_rate=0):
	if frappe.db.exists("Item", item_code):
		return item_code
	if not frappe.db.exists("UOM", stock_uom):
		frappe.get_doc({"doctype": "UOM", "uom_name": stock_uom}).insert(ignore_permissions=True)
	item_group = frappe.db.get_value("Item Group", {"is_group": 0}, "name") or "All Item Groups"
	frappe.get_doc(
		{
			"doctype": "Item",
			"item_code": item_code,
			"item_name": item_name or item_code,
			"item_group": item_group,
			"stock_uom": stock_uom,
			"is_stock_item": 1,
			"valuation_rate": valuation_rate,
		}
	).insert(ignore_permissions=True)
	return item_code


def _ensure_operation(op_name):
	if frappe.db.exists("Operation", op_name):
		return op_name
	frappe.get_doc({"doctype": "Operation", "name": op_name}).insert(ignore_permissions=True)
	return op_name


def _ensure_workstation(ws_name):
	if frappe.db.exists("Workstation", ws_name):
		return ws_name
	frappe.get_doc({"doctype": "Workstation", "workstation_name": ws_name, "hour_rate": 100}).insert(
		ignore_permissions=True
	)
	return ws_name


def _get_company():
	return (
		frappe.defaults.get_user_default("Company")
		or frappe.db.get_value("Company", {}, "name")
		or frappe.throw("No Company found for tests")
	)


class TestVisualBOMBuilder(unittest.TestCase):
	def setUp(self):
		frappe.db.savepoint("vbb_test")
		self.company = _get_company()
		self.fg = _ensure_item("_TEST_VBB_NECKLACE", "Gold Necklace", "Nos")
		self.chain = _ensure_item("_TEST_VBB_CHAIN", "Gold Chain", "Nos")
		self.link = _ensure_item("_TEST_VBB_LINK", "Gold Link", "Nos")
		self.gold = _ensure_item("_TEST_VBB_GOLD22K", "Gold 22K", "Nos", valuation_rate=7200)
		self.clasp = _ensure_item("_TEST_VBB_CLASP", "Gold Clasp", "Nos", valuation_rate=500)
		self.op_link = _ensure_operation("_TEST_VBB_LINK_MAKING")
		self.ws = _ensure_workstation("_TEST_VBB_BENCH")

	def tearDown(self):
		frappe.db.rollback(save_point="vbb_test")

	def test_auto_seeds_root_and_rejects_cycles(self):
		doc = frappe.get_doc(
			{
				"doctype": "Visual BOM Builder",
				"finished_good": self.fg,
				"company": self.company,
				"quantity": 1,
			}
		).insert()
		self.assertEqual(len(doc.nodes), 1)
		self.assertEqual(doc.nodes[0].node_type, "Finished Good")
		self.assertEqual(doc.nodes[0].node_id, "root")

		# Self-parent should fail
		doc.append(
			"nodes",
			{
				"node_id": "sub1",
				"node_type": "Sub-BOM",
				"parent_node": "sub1",
				"item_code": self.chain,
				"qty": 1,
				"uom": "Nos",
			},
		)
		self.assertRaises(frappe.ValidationError, doc.save)

	def test_rejects_item_circularity_in_nested_sub_bom(self):
		doc = frappe.get_doc(
			{
				"doctype": "Visual BOM Builder",
				"finished_good": self.fg,
				"company": self.company,
				"nodes": [
					{
						"node_id": "root",
						"node_type": "Finished Good",
						"item_code": self.fg,
						"qty": 1,
						"uom": "Nos",
					},
					{
						"node_id": "sub1",
						"node_type": "Sub-BOM",
						"parent_node": "root",
						"item_code": self.fg,
						"qty": 1,
						"uom": "Nos",
					},
				],
			}
		)
		self.assertRaises(frappe.ValidationError, doc.insert)

	def test_nested_sub_bom_enriched_graph_and_bottom_up_generation(self):
		doc = frappe.get_doc(
			{
				"doctype": "Visual BOM Builder",
				"finished_good": self.fg,
				"company": self.company,
				"quantity": 2,
				"allow_shortage_override": 1,
				"nodes": [
					{
						"node_id": "root",
						"node_type": "Finished Good",
						"item_code": self.fg,
						"qty": 1,
						"uom": "Nos",
					},
					{
						"node_id": "chain",
						"node_type": "Sub-BOM",
						"parent_node": "root",
						"item_code": self.chain,
						"qty": 1,
						"uom": "Nos",
					},
					{
						"node_id": "clasp",
						"node_type": "Raw Material",
						"parent_node": "root",
						"item_code": self.clasp,
						"qty": 1,
						"uom": "Nos",
						"rate": 500,
					},
					{
						"node_id": "link",
						"node_type": "Sub-BOM",
						"parent_node": "chain",
						"item_code": self.link,
						"qty": 10,
						"uom": "Nos",
					},
					{
						"node_id": "gold_link",
						"node_type": "Raw Material",
						"parent_node": "link",
						"item_code": self.gold,
						"qty": 2,
						"uom": "Nos",
						"rate": 7200,
					},
					{
						"node_id": "op_link",
						"node_type": "Operation",
						"parent_node": "link",
						"operation": self.op_link,
						"workstation": self.ws,
						"time_in_mins": 15,
						"operating_cost": 100,
					},
				],
			}
		).insert()

		graph = get_enriched_graph(doc.name)
		nodes_by_id = {n["node_id"]: n for n in graph["nodes"]}
		# Cumulative required qty: 2 necklaces * 1 chain * 10 links * 2 gold = 40
		self.assertEqual(nodes_by_id["link"]["required_qty"], 20.0)
		self.assertEqual(nodes_by_id["gold_link"]["required_qty"], 40.0)
		self.assertEqual(nodes_by_id["gold_link"]["total_amount"], 288000.0)
		self.assertEqual(nodes_by_id["gold_link"]["rate_basis"], "Configured Rate")

		val = validate_design(doc.name)
		self.assertTrue(val["valid"])
		self.assertEqual(val["status"], "Validated")

		gen = generate_boms(doc.name)
		self.assertEqual(gen["status"], "Generated")
		self.assertEqual(len(gen["boms"]), 3)

		doc.reload()
		boms_by_node = {n.node_id: n.generated_bom for n in doc.nodes}
		link_bom = frappe.get_doc("BOM", boms_by_node["link"])
		chain_bom = frappe.get_doc("BOM", boms_by_node["chain"])
		fg_bom = frappe.get_doc("BOM", boms_by_node["root"])

		self.assertEqual(link_bom.item, self.link)
		self.assertEqual(len(link_bom.operations), 1)
		self.assertEqual(chain_bom.items[0].bom_no, link_bom.name)
		self.assertEqual(fg_bom.items[0].bom_no, chain_bom.name)

		# Re-generating updates existing Draft BOMs rather than duplicating
		gen2 = generate_boms(doc.name)
		boms_after = {b["node_id"]: b["bom"] for b in gen2["boms"]}
		self.assertEqual(boms_after["root"], fg_bom.name)
		self.assertEqual(boms_after["chain"], chain_bom.name)
		self.assertEqual(boms_after["link"], link_bom.name)

	def test_stock_metrics_and_shortage_blocking(self):
		self.assertEqual(_compute_stock_metrics(10, 50, 15, 100)["stock_status"], "Sufficient")
		partial = _compute_stock_metrics(10, 12, 5, 100)
		self.assertEqual(partial["net_available_stock"], 7.0)
		self.assertEqual(partial["shortage_qty"], 3.0)
		self.assertEqual(partial["stock_status"], "Partial Availability")
		self.assertEqual(_compute_stock_metrics(10, 5, 5, 100)["stock_status"], "Shortage")

		doc = frappe.get_doc(
			{
				"doctype": "Visual BOM Builder",
				"finished_good": self.fg,
				"company": self.company,
				"allow_shortage_override": 0,
				"nodes": [
					{"node_id": "root", "node_type": "Finished Good", "item_code": self.fg, "qty": 1, "uom": "Nos"},
					{"node_id": "rm1", "node_type": "Raw Material", "parent_node": "root", "item_code": self.clasp, "qty": 5, "uom": "Nos"},
				],
			}
		).insert()
		self.assertRaises(frappe.ValidationError, generate_boms, doc.name)

	def test_operation_parent_propagates_to_bom_item_and_palette_catalog(self):
		catalog = get_palette_catalog("_TEST_VBB_")
		self.assertTrue(any(i["item_code"] == self.gold for i in catalog["items"]))
		self.assertTrue(any(o["name"] == self.op_link for o in catalog["operations"]))

		doc = frappe.get_doc(
			{
				"doctype": "Visual BOM Builder",
				"finished_good": self.fg,
				"company": self.company,
				"allow_shortage_override": 1,
				"nodes": [
					{"node_id": "root", "node_type": "Finished Good", "item_code": self.fg, "qty": 1, "uom": "Nos"},
					{
						"node_id": "op1",
						"node_type": "Operation",
						"parent_node": "root",
						"operation": self.op_link,
						"workstation": self.ws,
						"time_in_mins": 10,
					},
					{
						"node_id": "op2",
						"node_type": "Operation",
						"parent_node": "op1",
						"operation": self.op_link,
						"workstation": self.ws,
						"time_in_mins": 5,
					},
					{
						"node_id": "rm1",
						"node_type": "Raw Material",
						"parent_node": "op2",
						"item_code": self.gold,
						"qty": 3,
						"uom": "Nos",
					},
				],
			}
		).insert()

		gen = generate_boms(doc.name)
		fg_bom = frappe.get_doc("BOM", gen["generated_bom"])
		self.assertEqual(len(fg_bom.operations), 2)
		self.assertEqual(len(fg_bom.items), 1)
		self.assertEqual(fg_bom.items[0].item_code, self.gold)
		self.assertEqual(fg_bom.items[0].operation, self.op_link)
