import unittest
from types import SimpleNamespace
from unittest.mock import patch

import frappe

from ob_enhancement.bom_tree import (
	ITEM_NODE_PREFIX,
	OPS_GROUP_PREFIX,
	_resolve_stock,
	_resolve_unit_price,
	add_bom_item,
	add_bom_operation,
	create_bom,
	create_sub_bom,
	get_children,
	perform_bom_action,
)


class TestBomTree(unittest.TestCase):
	def test_resolve_stock_prefers_source_warehouse_and_falls_back_to_aggregate(self):
		stock_map = {
			("GOLD", "Stores - OB"): {"available_stock": 40.0, "reserved_stock": 10.0, "valuation_rate": 7000.0},
			("GOLD", None): {"available_stock": 100.0, "reserved_stock": 30.0, "valuation_rate": 7000.0},
		}
		wh_stock = _resolve_stock(stock_map, "GOLD", "Stores - OB")
		self.assertEqual(wh_stock["available_stock"], 40.0)
		self.assertEqual(wh_stock["reserved_stock"], 10.0)

		agg_stock = _resolve_stock(stock_map, "GOLD", None)
		self.assertEqual(agg_stock["available_stock"], 100.0)
		self.assertEqual(agg_stock["reserved_stock"], 30.0)

		missing = _resolve_stock(stock_map, "SILVER", None)
		self.assertEqual(missing["available_stock"], 0.0)
		self.assertEqual(missing["reserved_stock"], 0.0)

	def test_resolve_unit_price_fallback_order(self):
		self.assertEqual(
			_resolve_unit_price({"item_code": "GOLD", "rate": 7000}, {"GOLD": 6500}, {"valuation_rate": 6000}, {"valuation_rate": 6200}),
			7000.0,
		)
		self.assertEqual(
			_resolve_unit_price({"item_code": "GOLD", "rate": 0}, {"GOLD": 6500}, {"valuation_rate": 6000}, {"valuation_rate": 6200}),
			6500.0,
		)
		self.assertEqual(
			_resolve_unit_price({"item_code": "GOLD", "rate": 0}, {}, {"valuation_rate": 6000}, {"valuation_rate": 6200}),
			6200.0,
		)
		self.assertEqual(
			_resolve_unit_price({"item_code": "GOLD", "rate": 0}, {}, {"valuation_rate": 6000}, {}),
			6000.0,
		)

	def test_get_children_returns_materials_details_and_operations(self):
		fake_bom = SimpleNamespace(
			name="BOM-NECKLACE-001",
			company="Test Co",
			currency="INR",
			quantity=1,
			buying_price_list="Standard Buying",
			with_operations=1,
			items=[
				frappe._dict(
					{
						"name": "bi-1",
						"item_code": "Gold",
						"item_name": "Gold 22K",
						"qty": 20,
						"uom": "g",
						"stock_qty": 20,
						"stock_uom": "g",
						"rate": 7000,
						"bom_no": "",
						"source_warehouse": "",
						"operation": "Casting",
					}
				)
			],
			operations=[
				frappe._dict({"name": "op-1", "operation": "Casting", "workstation": "Furnace", "time_in_mins": 30, "operating_cost": 500, "sequence_id": 1, "idx": 1}),
				frappe._dict({"name": "op-2", "operation": "Polishing", "workstation": "Bench", "time_in_mins": 15, "operating_cost": 200, "sequence_id": 2, "idx": 2}),
			],
		)

		with patch("ob_enhancement.bom_tree.frappe.msgprint") as mock_msgprint:
			self.assertEqual(get_children(doctype="BOM", parent="BOM", is_root=True), [])
			mock_msgprint.assert_not_called()

		with (
			patch("ob_enhancement.bom_tree.frappe.get_cached_doc", return_value=fake_bom),
			patch("ob_enhancement.bom_tree.frappe.has_permission"),
			patch("ob_enhancement.bom_tree.frappe.get_all", side_effect=[
				[frappe._dict({"name": "Gold", "item_name": "Gold 22K", "stock_uom": "g", "valuation_rate": 7000})],
				["Stores - TC"],
				[frappe._dict({"item_code": "Gold", "warehouse": "Stores - TC", "actual_qty": 100, "reserved_qty": 10, "reserved_qty_for_production": 20, "reserved_qty_for_sub_contract": 0, "reserved_qty_for_production_plan": 0, "reserved_stock": 15, "valuation_rate": 7000})],
				[],
			]),
			patch("ob_enhancement.bom_tree.fmt_money", return_value="₹ 7,000.00"),
		):
			top_nodes = get_children(doctype="BOM", parent="BOM-NECKLACE-001")
			self.assertEqual(len(top_nodes), 2)
			self.assertEqual(top_nodes[0]["item_code"], "Gold")
			self.assertEqual(top_nodes[0]["available_stock"], 100.0)
			self.assertEqual(top_nodes[0]["reserved_stock"], 30.0)
			self.assertEqual(top_nodes[0]["unit_price"], 7000.0)
			self.assertEqual(len(top_nodes[0]["preloaded_children"]), 5)
			self.assertEqual(top_nodes[1]["value"], f"{OPS_GROUP_PREFIX}BOM-NECKLACE-001")
			self.assertEqual([o["operation"] for o in top_nodes[1]["preloaded_children"]], ["Casting", "Polishing"])

			ops_nodes = get_children(doctype="BOM", parent=f"{OPS_GROUP_PREFIX}BOM-NECKLACE-001")
			self.assertEqual([o["operation"] for o in ops_nodes], ["Casting", "Polishing"])

		with patch("ob_enhancement.bom_tree.frappe.msgprint") as mock_msgprint:
			self.assertEqual(get_children(doctype="BOM", parent="BOM", is_root=True), [])
			mock_msgprint.assert_not_called()

		with (
			patch("ob_enhancement.bom_tree.frappe.get_cached_doc", return_value=fake_bom),
			patch("ob_enhancement.bom_tree.frappe.has_permission"),
			patch("ob_enhancement.bom_tree._get_items_map", return_value={"Gold": {"stock_uom": "g", "valuation_rate": 7000}}),
			patch("ob_enhancement.bom_tree._get_stock_map", return_value={("Gold", None): {"available_stock": 100.0, "reserved_stock": 30.0, "valuation_rate": 7000.0}}),
			patch("ob_enhancement.bom_tree._get_item_prices_map", return_value={}),
			patch("ob_enhancement.bom_tree.fmt_money", return_value="₹ 7,000.00"),
		):
			detail_nodes = get_children(doctype="BOM", parent=f"{ITEM_NODE_PREFIX}BOM-NECKLACE-001::bi-1")
			labels = [d["detail_label"] for d in detail_nodes]
			self.assertEqual(labels, ["Required Qty", "Unit Price", "Available Stock", "Reserved Stock", "Operation"])

	def test_create_sub_bom_links_draft_parent(self):
		parent_row = frappe._dict({"name": "bi-1", "item_code": "Semi-Finished Ring", "bom_no": ""})
		parent_doc = SimpleNamespace(
			name="BOM-PARENT-001",
			docstatus=0,
			company="Test Co",
			currency="INR",
			buying_price_list="Standard Buying",
			rm_cost_as_per="Price List",
			items=[parent_row],
			save=lambda: None,
		)
		created_sub_bom = SimpleNamespace(name="BOM-SEMI-001", insert=lambda: None, submit=lambda: None)

		with (
			patch("ob_enhancement.bom_tree.frappe.get_doc", side_effect=[parent_doc, created_sub_bom]),
			patch("ob_enhancement.bom_tree.frappe.has_permission"),
			patch("ob_enhancement.bom_tree.frappe.get_cached_value", return_value="Gram"),
		):
			res = create_sub_bom(
				parent_bom="BOM-PARENT-001",
				bom_item_name="bi-1",
				items=[{"item_code": "Gold", "qty": 5}],
				quantity=1,
				submit_bom=1,
			)
			self.assertEqual(res, {"sub_bom": "BOM-SEMI-001", "linked": True})
			self.assertEqual(parent_row.bom_no, "BOM-SEMI-001")

	def test_add_bom_item_appends_to_draft_bom(self):
		appended = []
		bom_doc = SimpleNamespace(
			name="BOM-DRAFT-001",
			docstatus=0,
			append=lambda table, row: appended.append((table, row)),
			save=lambda: None,
		)
		with (
			patch("ob_enhancement.bom_tree.frappe.get_doc", return_value=bom_doc),
			patch("ob_enhancement.bom_tree.frappe.has_permission"),
			patch("ob_enhancement.bom_tree.frappe.get_cached_value", return_value="Nos"),
		):
			res = add_bom_item(bom_name="BOM-DRAFT-001", item_code="Stones", qty=3)
			self.assertEqual(res, "BOM-DRAFT-001")
			self.assertEqual(appended[0][0], "items")
			self.assertEqual(appended[0][1]["item_code"], "Stones")
			self.assertEqual(appended[0][1]["qty"], 3.0)

	def test_create_bom_and_add_operation(self):
		inserted_docs = []

		def fake_get_doc(arg):
			doc = SimpleNamespace(
				name="BOM-FG-001",
				insert=lambda: inserted_docs.append(arg),
				submit=lambda: None,
			)
			return doc

		with (
			patch("ob_enhancement.bom_tree.frappe.get_doc", side_effect=fake_get_doc),
			patch("ob_enhancement.bom_tree.frappe.has_permission"),
			patch("ob_enhancement.bom_tree.frappe.get_cached_value", return_value="Gram"),
		):
			name = create_bom(
				item="Gold Necklace",
				company="Test Co",
				items=[{"item_code": "Gold", "qty": 20}],
				with_operations=1,
				operations=[{"operation": "Casting", "workstation": "Furnace", "time_in_mins": 30}],
			)
			self.assertEqual(name, "BOM-FG-001")
			self.assertEqual(inserted_docs[0]["with_operations"], 1)
			self.assertEqual(inserted_docs[0]["operations"][0]["operation"], "Casting")

		appended_ops = []
		draft_bom = SimpleNamespace(
			name="BOM-FG-001",
			docstatus=0,
			with_operations=0,
			append=lambda table, row: appended_ops.append((table, row)),
			save=lambda: None,
		)
		with (
			patch("ob_enhancement.bom_tree.frappe.get_doc", return_value=draft_bom),
			patch("ob_enhancement.bom_tree.frappe.has_permission"),
		):
			add_bom_operation(bom_name="BOM-FG-001", operation="Polishing", time_in_mins=15)
			self.assertEqual(draft_bom.with_operations, 1)
			self.assertEqual(appended_ops[0][0], "operations")
			self.assertEqual(appended_ops[0][1]["operation"], "Polishing")

	def test_perform_bom_action_amend_and_update_cost(self):
		called = []
		bom_doc = SimpleNamespace(
			name="BOM-FG-001",
			submit=lambda: called.append("submit"),
			cancel=lambda: called.append("cancel"),
			update_cost=lambda **kw: called.append(("update_cost", kw)),
		)
		copied = SimpleNamespace(name="BOM-FG-002", amended_from=None, insert=lambda: called.append("insert_copy"))

		with (
			patch("ob_enhancement.bom_tree.frappe.get_doc", return_value=bom_doc),
			patch("ob_enhancement.bom_tree.frappe.copy_doc", return_value=copied),
			patch("ob_enhancement.bom_tree.frappe.has_permission"),
		):
			res_cost = perform_bom_action("BOM-FG-001", "update_cost")
			self.assertEqual(res_cost["bom"], "BOM-FG-001")
			self.assertEqual(called[0][0], "update_cost")

			res_amend = perform_bom_action("BOM-FG-001", "amend")
			self.assertEqual(res_amend["bom"], "BOM-FG-002")
			self.assertEqual(copied.amended_from, "BOM-FG-001")
