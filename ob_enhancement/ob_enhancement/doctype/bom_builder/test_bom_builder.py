# Copyright (c) 2026, vishnu and contributors
# For license information, please see license.txt

import unittest

from unittest.mock import patch

import frappe

from ob_enhancement.ob_enhancement.doctype.bom_builder.bom_builder import (
	_compute_stock_metrics,
	approve_design,
	create_missing_items,
	create_revision,
	generate_boms,
	get_enriched_graph,
	get_item_stock_details,
	get_palette_catalog,
	get_routing_operations,
	import_design_file,
	import_from_bom,
	run_bom_generation_job,
	save_builder_nodes,
	suggest_missing_items,
	update_cad_settings,
	update_generated_bom_cost,
	validate_design,
)


def _ensure_workstation_type(name, hour_rate=120):
	if not frappe.db.exists("Workstation Type", name):
		frappe.get_doc(
			{"doctype": "Workstation Type", "workstation_type": name, "hour_rate": hour_rate}
		).insert(ignore_permissions=True)
	return name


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


class TestBOMBuilder(unittest.TestCase):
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
				"doctype": "BOM Builder",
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

		# Two-node cycle (sub_a -> sub_b -> sub_a) should also fail
		doc.reload()
		doc.nodes.extend(
			[
				frappe.get_doc(
					{
						"doctype": "BOM Node",
						"node_id": "sub_a",
						"node_type": "Sub-BOM",
						"parent_node": "sub_b",
						"item_code": self.chain,
						"qty": 1,
						"uom": "Nos",
					}
				),
				frappe.get_doc(
					{
						"doctype": "BOM Node",
						"node_id": "sub_b",
						"node_type": "Sub-BOM",
						"parent_node": "sub_a",
						"item_code": self.link,
						"qty": 1,
						"uom": "Nos",
					}
				),
			]
		)
		self.assertRaises(frappe.ValidationError, doc.save)

	def test_rejects_item_circularity_in_nested_sub_bom(self):
		doc = frappe.get_doc(
			{
				"doctype": "BOM Builder",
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
				"doctype": "BOM Builder",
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

		approve_design(doc.name)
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

		# Locked after generation: edits and direct re-generation must fail until a revision is created
		self.assertRaises(frappe.ValidationError, generate_boms, doc.name)
		self.assertRaises(frappe.ValidationError, save_builder_nodes, doc.name, [])

	def test_stock_metrics_and_shortage_blocking(self):
		self.assertEqual(_compute_stock_metrics(10, 50, 15, 100)["stock_status"], "Sufficient")
		partial = _compute_stock_metrics(10, 12, 5, 100)
		self.assertEqual(partial["net_available_stock"], 7.0)
		self.assertEqual(partial["shortage_qty"], 3.0)
		self.assertEqual(partial["stock_status"], "Partial Availability")
		self.assertEqual(_compute_stock_metrics(10, 5, 5, 100)["stock_status"], "Shortage")

		doc = frappe.get_doc(
			{
				"doctype": "BOM Builder",
				"finished_good": self.fg,
				"company": self.company,
				"allow_shortage_override": 0,
				"nodes": [
					{"node_id": "root", "node_type": "Finished Good", "item_code": self.fg, "qty": 1, "uom": "Nos"},
					{"node_id": "rm1", "node_type": "Raw Material", "parent_node": "root", "item_code": self.clasp, "qty": 5, "uom": "Nos"},
				],
			}
		).insert()
		validate_design(doc.name)
		approve_design(doc.name)
		self.assertRaises(frappe.ValidationError, generate_boms, doc.name)

	def test_operation_parent_propagates_to_bom_item_and_palette_catalog(self):
		catalog = get_palette_catalog("_TEST_VBB_")
		self.assertTrue(any(i["item_code"] == self.gold for i in catalog["items"]))
		self.assertTrue(any(o["name"] == self.op_link for o in catalog["operations"]))

		doc = frappe.get_doc(
			{
				"doctype": "BOM Builder",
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

		approve_design(doc.name)
		gen = generate_boms(doc.name)
		fg_bom = frappe.get_doc("BOM", gen["generated_bom"])
		self.assertEqual(len(fg_bom.operations), 2)
		self.assertEqual(len(fg_bom.items), 1)
		self.assertEqual(fg_bom.items[0].item_code, self.gold)
		self.assertEqual(fg_bom.items[0].operation, self.op_link)

	def test_bom_cost_configuration_respects_rm_cost_as_per(self):
		# Give item a different last_purchase_rate vs valuation_rate to prove Valuation Rate is respected
		val_item = _ensure_item("_TEST_VBB_VAL_RM", "Val RM", "Nos", valuation_rate=400)
		frappe.db.set_value("Item", val_item, {"last_purchase_rate": 999, "image": "/files/val_rm.png"})

		doc = frappe.get_doc(
			{
				"doctype": "BOM Builder",
				"finished_good": self.fg,
				"company": self.company,
				"rm_cost_as_per": "Valuation Rate",
				"allow_shortage_override": 1,
				"nodes": [
					{"node_id": "root", "node_type": "Finished Good", "item_code": self.fg, "qty": 1, "uom": "Nos"},
					{"node_id": "rm1", "node_type": "Raw Material", "parent_node": "root", "item_code": val_item, "qty": 2, "uom": "Nos"},
				],
			}
		).insert()

		graph = get_enriched_graph(doc.name)
		rm_node = next(n for n in graph["nodes"] if n["node_id"] == "rm1")
		self.assertEqual(rm_node["unit_price"], 400.0)
		self.assertEqual(rm_node["rate_basis"], "Valuation Rate")
		self.assertEqual(rm_node["image"], "/files/val_rm.png")
		self.assertEqual(get_item_stock_details(val_item, company=self.company)["image"], "/files/val_rm.png")
		cat_item = next(i for i in get_palette_catalog("_TEST_VBB_VAL_RM")["items"] if i["item_code"] == val_item)
		self.assertEqual(cat_item["image"], "/files/val_rm.png")

		# Switch to Price List via save_builder_nodes and verify generated BOM inherits Cost Configuration
		pl_name = "_TEST_VBB_BUY_PL"
		comp_curr = frappe.get_cached_value("Company", self.company, "default_currency")
		if not frappe.db.exists("Price List", pl_name):
			frappe.get_doc(
				{"doctype": "Price List", "price_list_name": pl_name, "buying": 1, "currency": comp_curr}
			).insert(ignore_permissions=True)
		frappe.get_doc(
			{
				"doctype": "Item Price",
				"item_code": val_item,
				"price_list": pl_name,
				"price_list_rate": 550,
				"currency": comp_curr,
				"buying": 1,
			}
		).insert(ignore_permissions=True)

		updated = save_builder_nodes(
			doc.name,
			[
				{"node_id": "root", "node_type": "Finished Good", "item_code": self.fg, "qty": 1, "uom": "Nos"},
				{"node_id": "rm1", "node_type": "Raw Material", "parent_node": "root", "item_code": val_item, "qty": 2, "uom": "Nos"},
			],
			{"rm_cost_as_per": "Price List", "buying_price_list": pl_name},
		)
		rm_updated = next(n for n in updated["nodes"] if n["node_id"] == "rm1")
		self.assertEqual(rm_updated["unit_price"], 550.0)
		self.assertEqual(rm_updated["rate_basis"], "Price List")

		approve_design(doc.name)
		gen = generate_boms(doc.name)
		bom_doc = frappe.get_doc("BOM", gen["generated_bom"])
		self.assertEqual(bom_doc.rm_cost_as_per, "Price List")
		self.assertEqual(bom_doc.buying_price_list, pl_name)

	def test_operation_sequence_workstation_type_and_secondary_items(self):
		ws_type = _ensure_workstation_type("_TEST_VBB_WSTYPE", hour_rate=150)
		coprod = _ensure_item("_TEST_VBB_COPROD", "Co Product", "Nos", valuation_rate=120)
		scrap = _ensure_item("_TEST_VBB_SCRAP", "Scrap Item", "Nos", valuation_rate=10)
		add_fg = _ensure_item("_TEST_VBB_ADDFG", "Add FG", "Nos", valuation_rate=200)

		doc = frappe.get_doc(
			{
				"doctype": "BOM Builder",
				"finished_good": self.fg,
				"company": self.company,
				"allow_shortage_override": 1,
				"nodes": [
					{"node_id": "root", "node_type": "Finished Good", "item_code": self.fg, "qty": 1, "uom": "Nos"},
					{
						"node_id": "op_b",
						"node_type": "Operation",
						"parent_node": "root",
						"operation": self.op_link,
						"sequence_id": 2,
						"workstation_type": ws_type,
						"hour_rate": 150,
						"time_in_mins": 30,
					},
					{
						"node_id": "op_a",
						"node_type": "Operation",
						"parent_node": "root",
						"operation": self.op_link,
						"sequence_id": 1,
						"workstation": self.ws,
						"hour_rate": 100,
						"time_in_mins": 60,
					},
					{"node_id": "rm1", "node_type": "Raw Material", "parent_node": "root", "item_code": self.gold, "qty": 1, "uom": "Nos"},
					{
						"node_id": "sec_co",
						"node_type": "Co-Product",
						"parent_node": "root",
						"item_code": coprod,
						"qty": 1,
						"uom": "Nos",
						"valuation_type": "% of Component Cost",
						"cost_allocation_per": 15,
					},
					{
						"node_id": "sec_sc",
						"node_type": "Scrap",
						"parent_node": "root",
						"item_code": scrap,
						"qty": 20,
						"uom": "Nos",
						"valuation_type": "Manual",
						"rate": 25,
						"process_loss_per": 5,
					},
					{
						"node_id": "sec_afg",
						"node_type": "Additional Finished Good",
						"parent_node": "root",
						"item_code": add_fg,
						"qty": 1,
						"uom": "Nos",
						"valuation_type": "Valuation Rate",
					},
				],
			}
		).insert()

		approve_design(doc.name)
		gen = generate_boms(doc.name)
		bom_doc = frappe.get_doc("BOM", gen["generated_bom"])
		self.assertEqual([op.sequence_id for op in bom_doc.operations], [1, 2])
		self.assertEqual(bom_doc.operations[1].workstation_type, ws_type)
		self.assertEqual(len(bom_doc.secondary_items), 3)
		sec_by_type = {s.secondary_item_type: s for s in bom_doc.secondary_items}
		self.assertEqual(sec_by_type["Co-Product"].valuation_type, "% of Component Cost")
		self.assertEqual(sec_by_type["Co-Product"].cost_allocation_per, 15.0)
		self.assertEqual(sec_by_type["Scrap"].valuation_type, "Manual")
		self.assertEqual(sec_by_type["Scrap"].process_loss_per, 5.0)
		self.assertEqual(sec_by_type["Additional Finished Good"].valuation_type, "Valuation Rate")

	def test_approval_gate_and_design_locking(self):
		doc = frappe.get_doc(
			{
				"doctype": "BOM Builder",
				"finished_good": self.fg,
				"company": self.company,
				"allow_shortage_override": 1,
				"nodes": [
					{"node_id": "root", "node_type": "Finished Good", "item_code": self.fg, "qty": 1, "uom": "Nos"},
					{"node_id": "rm1", "node_type": "Raw Material", "parent_node": "root", "item_code": self.gold, "qty": 1, "uom": "Nos"},
				],
			}
		).insert()

		# Must be Approved before generating
		self.assertRaises(frappe.ValidationError, generate_boms, doc.name)
		validate_design(doc.name)
		self.assertRaises(frappe.ValidationError, generate_boms, doc.name)

		# Non-manager user cannot approve
		with patch("frappe.get_roles", return_value=["Manufacturing User"]), patch.dict(
			frappe.session, {"user": "test_user@example.com"}
		):
			with patch("frappe.has_permission", return_value=True):
				self.assertRaises(frappe.PermissionError, approve_design, doc.name)

		approved = approve_design(doc.name)
		self.assertEqual(approved["builder"]["status"], "Approved")
		self.assertEqual(approved["builder"]["approved_by"], frappe.session.user)

		gen = generate_boms(doc.name)
		self.assertEqual(gen["status"], "Generated")

		# Design is locked once Generated
		doc.reload()
		doc.title = "Tampered After Lock"
		self.assertRaises(frappe.ValidationError, doc.save)
		self.assertRaises(frappe.ValidationError, save_builder_nodes, doc.name, [n.as_dict() for n in doc.nodes])

	def test_revisions_diff_incremental_regen_and_old_bom_deactivation(self):
		doc = frappe.get_doc(
			{
				"doctype": "BOM Builder",
				"finished_good": self.fg,
				"company": self.company,
				"allow_shortage_override": 1,
				"nodes": [
					{"node_id": "root", "node_type": "Finished Good", "item_code": self.fg, "qty": 1, "uom": "Nos"},
					{"node_id": "chain", "node_type": "Sub-BOM", "parent_node": "root", "item_code": self.chain, "qty": 1, "uom": "Nos"},
					{"node_id": "gold_sub", "node_type": "Raw Material", "parent_node": "chain", "item_code": self.gold, "qty": 2, "uom": "Nos"},
					{"node_id": "clasp", "node_type": "Raw Material", "parent_node": "root", "item_code": self.clasp, "qty": 1, "uom": "Nos"},
				],
			}
		).insert()

		approve_design(doc.name)
		gen1 = generate_boms(doc.name, submit_boms=1)
		rev1_boms = {b["node_id"]: b["bom"] for b in gen1["boms"]}
		self.assertEqual(frappe.db.get_value("BOM", rev1_boms["chain"], "is_active"), 1)
		self.assertEqual(frappe.db.get_value("BOM", rev1_boms["root"], "is_active"), 1)

		# Create Rev 2 -> Rev 1 is archived, Rev 2 is Draft with version=2
		rev2_graph = create_revision(doc.name)
		rev2_name = rev2_graph["builder"]["name"]
		self.assertEqual(rev2_graph["builder"]["version"], 2)
		self.assertEqual(rev2_graph["builder"]["previous_revision"], doc.name)
		self.assertEqual(frappe.db.get_value("BOM Builder", doc.name, "status"), "Archived")

		# Change only top-level clasp quantity (leave chain Sub-BOM untouched)
		updated_nodes = rev2_graph["nodes"]
		for n in updated_nodes:
			if n["node_id"] == "clasp":
				n["qty"] = 3
		saved_rev2 = save_builder_nodes(rev2_name, updated_nodes)
		self.assertIn("Qty 1 -> 3", saved_rev2["builder"]["change_log"])

		approve_design(rev2_name)
		gen2 = generate_boms(rev2_name, submit_boms=1)
		by_node = {b["node_id"]: b for b in gen2["boms"]}

		# Untouched Sub-BOM chain is reused without creating a duplicate BOM
		self.assertEqual(by_node["chain"]["action"], "reused")
		self.assertEqual(by_node["chain"]["bom"], rev1_boms["chain"])
		self.assertEqual(frappe.db.get_value("BOM", rev1_boms["chain"], "is_active"), 1)

		# Changed Finished Good creates a new submitted BOM and deactivates Rev 1 BOM
		self.assertEqual(by_node["root"]["action"], "created")
		self.assertNotEqual(by_node["root"]["bom"], rev1_boms["root"])
		self.assertEqual(frappe.db.get_value("BOM", rev1_boms["root"], "is_active"), 0)
		self.assertEqual(frappe.db.get_value("BOM", rev1_boms["root"], "is_default"), 0)
		self.assertEqual(frappe.db.get_value("BOM", by_node["root"]["bom"], "is_active"), 1)

	def test_background_enqueue_and_failed_status_recovery(self):
		doc = frappe.get_doc(
			{
				"doctype": "BOM Builder",
				"finished_good": self.fg,
				"company": self.company,
				"allow_shortage_override": 1,
				"nodes": [
					{"node_id": "root", "node_type": "Finished Good", "item_code": self.fg, "qty": 1, "uom": "Nos"},
					{"node_id": "rm1", "node_type": "Raw Material", "parent_node": "root", "item_code": self.gold, "qty": 1, "uom": "Nos"},
				],
			}
		).insert()
		approve_design(doc.name)

		# Simulate real non-test enqueue dispatch to verify background job queuing arguments
		with patch.dict(frappe.flags, {"in_test": False}), patch("frappe.enqueue") as mock_enqueue:
			queued = generate_boms(doc.name, submit_boms=0, run_async=1)
			self.assertTrue(queued["queued"])
			self.assertEqual(queued["status"], "Generating")
			mock_enqueue.assert_called_once()
			kwargs = mock_enqueue.call_args.kwargs
			self.assertEqual(kwargs["queue"], "default")
			self.assertTrue(kwargs["at_front"])
			self.assertTrue(kwargs["enqueue_after_commit"])

		# Simulate BOM creation failure inside worker -> must land cleanly in Failed with clear message
		with patch(
			"ob_enhancement.ob_enhancement.doctype.bom_builder.bom_builder._upsert_bom_for_node",
			side_effect=frappe.ValidationError("Missing BOM rate for Gold 22K"),
		):
			failed = run_bom_generation_job(doc.name, submit_boms=0)
			self.assertEqual(failed["status"], "Failed")
			self.assertIn("Missing BOM rate for Gold 22K", failed["error"])

		doc.reload()
		self.assertEqual(doc.status, "Failed")
		self.assertIn("Missing BOM rate for Gold 22K", doc.generation_error)

		# Retrying generation from Failed (already Approved) succeeds and clears generation_error
		recovered = generate_boms(doc.name, submit_boms=0, run_async=0)
		self.assertEqual(recovered["status"], "Generated")
		doc.reload()
		self.assertEqual(doc.status, "Generated")
		self.assertFalse(doc.generation_error)

	def test_bom_flags_routing_import_and_import_from_existing_bom(self):
		# Create a real Routing with BOM Operation
		routing_name = "_TEST_VBB_ROUTING"
		if not frappe.db.exists("Routing", routing_name):
			frappe.get_doc(
				{
					"doctype": "Routing",
					"routing_name": routing_name,
					"operations": [
						{
							"sequence_id": 1,
							"operation": self.op_link,
							"workstation": self.ws,
							"time_in_mins": 20,
							"hour_rate": 100,
						}
					],
				}
			).insert(ignore_permissions=True)

		ops = get_routing_operations(routing_name)
		self.assertEqual(len(ops), 1)
		self.assertEqual(ops[0]["operation"], self.op_link)

		# Create a non-stock Phantom Sub-BOM item
		phantom_item = "_TEST_VBB_PHANTOM_KIT"
		if not frappe.db.exists("Item", phantom_item):
			item_group = frappe.db.get_value("Item Group", {"is_group": 0}, "name") or "All Item Groups"
			frappe.get_doc(
				{
					"doctype": "Item",
					"item_code": phantom_item,
					"item_name": "Phantom Kit",
					"item_group": item_group,
					"stock_uom": "Nos",
					"is_stock_item": 0,
				}
			).insert(ignore_permissions=True)

		doc = frappe.get_doc(
			{
				"doctype": "BOM Builder",
				"finished_good": self.fg,
				"company": self.company,
				"allow_shortage_override": 1,
				"routing": routing_name,
				"allow_alternative_item": 1,
				"transfer_material_against": "Job Card",
				"backflush_based_on": "Material Transferred for Manufacture",
				"fg_based_operating_cost": 1,
				"operating_cost_per_bom_quantity": 250,
				"show_in_website": 1,
				"nodes": [
					{"node_id": "root", "node_type": "Finished Good", "item_code": self.fg, "qty": 1, "uom": "Nos"},
					{
						"node_id": "op1",
						"node_type": "Operation",
						"parent_node": "root",
						"operation": self.op_link,
						"sequence_id": 1,
						"workstation": self.ws,
						"time_in_mins": 20,
					},
					{
						"node_id": "sub_ph",
						"node_type": "Sub-BOM",
						"parent_node": "op1",
						"item_code": phantom_item,
						"qty": 1,
						"uom": "Nos",
						"is_phantom_bom": 1,
						"allow_alternative_item": 1,
					},
					{
						"node_id": "rm_ph",
						"node_type": "Raw Material",
						"parent_node": "sub_ph",
						"item_code": self.gold,
						"qty": 2,
						"uom": "Nos",
						"sourced_by_supplier": 1,
					},
				],
			}
		).insert()

		approve_design(doc.name)
		gen = generate_boms(doc.name, submit_boms=1)
		self.assertEqual(gen["status"], "Generated")

		by_node = {b["node_id"]: b["bom"] for b in gen["boms"]}
		ph_bom = frappe.get_doc("BOM", by_node["sub_ph"])
		fg_bom = frappe.get_doc("BOM", by_node["root"])

		self.assertEqual(ph_bom.is_phantom_bom, 1)
		self.assertEqual(ph_bom.items[0].sourced_by_supplier, 1)
		self.assertEqual(fg_bom.routing, routing_name)
		self.assertEqual(fg_bom.allow_alternative_item, 1)
		self.assertEqual(fg_bom.transfer_material_against, "Job Card")
		self.assertEqual(fg_bom.backflush_based_on, "Material Transferred for Manufacture")
		self.assertEqual(fg_bom.fg_based_operating_cost, 1)
		self.assertEqual(fg_bom.show_in_website, 1)
		self.assertEqual(fg_bom.items[0].is_phantom_item, 1)
		self.assertEqual(fg_bom.items[0].allow_alternative_item, 1)

		# Import existing multi-level BOM into a fresh BOM Builder
		imported_doc = frappe.get_doc(
			{"doctype": "BOM Builder", "finished_good": self.fg, "company": self.company}
		).insert()
		imp = import_from_bom(imported_doc.name, fg_bom.name)
		self.assertEqual(imp["builder"]["routing"], routing_name)
		self.assertEqual(imp["builder"]["transfer_material_against"], "Job Card")
		node_types = [n["node_type"] for n in imp["nodes"]]
		self.assertIn("Finished Good", node_types)
		self.assertIn("Operation", node_types)
		self.assertIn("Sub-BOM", node_types)
		self.assertIn("Raw Material", node_types)
		sub_node = next(n for n in imp["nodes"] if n["node_type"] == "Sub-BOM")
		self.assertEqual(sub_node["generated_bom"], ph_bom.name)
		self.assertTrue(sub_node["last_generated_hash"])

	def test_cad_file_and_mapping_persistence(self):
		doc = frappe.get_doc(
			{
				"doctype": "BOM Builder",
				"finished_good": self.fg,
				"company": self.company,
				"nodes": [
					{"node_id": "root", "node_type": "Finished Good", "item_code": self.fg, "qty": 1, "uom": "Nos"},
					{"node_id": "rm1", "node_type": "Raw Material", "parent_node": "root", "item_code": self.gold, "qty": 2, "uom": "Nos"},
				],
			}
		).insert()

		res = update_cad_settings(doc.name, cad_file="/files/flip_box.obj", cad_mapping_json={"Tray": "rm1"})
		self.assertEqual(res["cad_file"], "/files/flip_box.obj")
		graph = get_enriched_graph(doc.name)
		self.assertEqual(graph["builder"]["cad_file"], "/files/flip_box.obj")
		self.assertIn("rm1", graph["builder"]["cad_mapping_json"])

	def test_multi_operation_linkage_warehouses_and_flags(self):
		op2 = _ensure_operation("_TEST_VBB_POLISHING")
		wh_src = frappe.db.get_value("Warehouse", {"company": self.company, "is_group": 0}, "name")
		wh_tgt = (
			frappe.db.get_value("Warehouse", {"company": self.company, "is_group": 0, "name": ["!=", wh_src]}, "name")
			or wh_src
		)
		doc = frappe.get_doc(
			{
				"doctype": "BOM Builder",
				"finished_good": self.fg,
				"company": self.company,
				"warehouse": wh_src,
				"target_warehouse": wh_tgt,
				"process_loss_percentage": 5,
				"allow_shortage_override": 1,
				"nodes": [
					{"node_id": "root", "node_type": "Finished Good", "item_code": self.fg, "qty": 2, "uom": "Nos"},
					{
						"node_id": "op1",
						"node_type": "Operation",
						"parent_node": "root",
						"operation": self.op_link,
						"sequence_id": 1,
						"workstation": self.ws,
						"time_in_mins": 15,
						"fixed_time": 1,
						"set_cost_based_on_bom_qty": 1,
						"batch_size": 2,
					},
					{
						"node_id": "op2",
						"node_type": "Operation",
						"parent_node": "root",
						"operation": op2,
						"sequence_id": 2,
						"workstation": self.ws,
						"time_in_mins": 10,
					},
					{
						"node_id": "sub1",
						"node_type": "Sub-BOM",
						"parent_node": "op1",
						"item_code": self.chain,
						"qty": 1,
						"uom": "Nos",
						"warehouse": wh_src,
						"target_warehouse": wh_tgt,
					},
					{
						"node_id": "rm_sub",
						"node_type": "Raw Material",
						"parent_node": "sub1",
						"item_code": self.gold,
						"qty": 2,
						"uom": "Nos",
					},
					{
						"node_id": "rm_ref",
						"node_type": "Raw Material",
						"parent_node": "op2",
						"item_code": self.clasp,
						"qty": 1,
						"uom": "Nos",
						"include_item_in_manufacturing": 0,
						"description": "Inspector jig reference",
					},
					{
						"node_id": "rm_excl",
						"node_type": "Raw Material",
						"parent_node": "root",
						"node_label": "CAD Jig Ignored",
						"exclude_from_bom": 1,
					},
				],
			}
		).insert()

		val = validate_design(doc.name)
		self.assertTrue(val["valid"])
		approve_design(doc.name)
		gen = generate_boms(doc.name, submit_boms=0)
		by_node = {b["node_id"]: b["bom"] for b in gen["boms"]}
		self.assertNotIn("rm_excl", by_node)

		fg_bom = frappe.get_doc("BOM", by_node["root"])
		self.assertEqual(fg_bom.default_source_warehouse, wh_src)
		self.assertEqual(fg_bom.default_target_warehouse, wh_tgt)
		self.assertEqual(fg_bom.process_loss_percentage, 5)
		self.assertEqual(len(fg_bom.operations), 2)
		self.assertEqual(fg_bom.operations[0].fixed_time, 1)

		item_by_code = {r.item_code: r for r in fg_bom.items}
		self.assertEqual(item_by_code[self.chain].operation, self.op_link)
		self.assertEqual(item_by_code[self.chain].operation_row_id, 1)
		self.assertEqual(item_by_code[self.clasp].operation, op2)
		self.assertEqual(item_by_code[self.clasp].operation_row_id, 2)
		self.assertEqual(item_by_code[self.clasp].include_item_in_manufacturing, 0)
		self.assertNotIn("CAD Jig Ignored", [r.item_name for r in fg_bom.items])

		cost_res = update_generated_bom_cost(doc.name)
		self.assertIn(by_node["root"], cost_res["updated"])

	def test_track_semi_finished_goods_per_operation(self):
		op2 = _ensure_operation("_TEST_VBB_FINAL_ASSY")
		wh = frappe.db.get_value("Warehouse", {"company": self.company, "is_group": 0}, "name")
		doc = frappe.get_doc(
			{
				"doctype": "BOM Builder",
				"finished_good": self.fg,
				"company": self.company,
				"warehouse": wh,
				"track_semi_finished_goods": 1,
				"allow_shortage_override": 1,
				"nodes": [
					{"node_id": "root", "node_type": "Finished Good", "item_code": self.fg, "qty": 1, "uom": "Nos"},
					{
						"node_id": "op1",
						"node_type": "Operation",
						"parent_node": "root",
						"operation": self.op_link,
						"sequence_id": 1,
						"workstation": self.ws,
						"time_in_mins": 10,
						"finished_good": self.chain,
						"finished_good_qty": 1,
						"source_warehouse": wh,
						"wip_warehouse": wh,
						"fg_warehouse": wh,
					},
					{
						"node_id": "op2",
						"node_type": "Operation",
						"parent_node": "root",
						"operation": op2,
						"sequence_id": 2,
						"workstation": self.ws,
						"time_in_mins": 5,
						"finished_good": self.fg,
						"finished_good_qty": 1,
						"is_final_finished_good": 1,
						"source_warehouse": wh,
						"wip_warehouse": wh,
						"fg_warehouse": wh,
					},
					{"node_id": "rm1", "node_type": "Raw Material", "parent_node": "op1", "item_code": self.gold, "qty": 1, "uom": "Nos"},
					{"node_id": "rm2", "node_type": "Raw Material", "parent_node": "op2", "item_code": self.clasp, "qty": 1, "uom": "Nos"},
				],
			}
		).insert()

		approve_design(doc.name)
		gen = generate_boms(doc.name, submit_boms=0)
		fg_bom = frappe.get_doc("BOM", gen["generated_bom"])
		self.assertEqual(fg_bom.track_semi_finished_goods, 1)
		self.assertEqual(fg_bom.operations[0].finished_good, self.chain)
		self.assertEqual(fg_bom.operations[1].is_final_finished_good, 1)
		self.assertEqual(fg_bom.items[0].operation_row_id, 1)
		self.assertEqual(fg_bom.items[1].operation_row_id, 2)

	def test_csv_import_suggest_and_create_missing_items(self):
		doc = frappe.get_doc(
			{"doctype": "BOM Builder", "finished_good": self.fg, "company": self.company}
		).insert()
		csv_content = "\n".join(
			[
				"Level,Part Number,Part Name,Quantity,Description",
				f"1,{self.fg},Gold Necklace,1,Root item",
				f"2,{self.gold},Gold 22K,2,Existing gold",
				"2,_TEST_VBB_NEW_TAG,Brand New Tag,3,Unmapped tag",
			]
		)
		fdoc = frappe.get_doc(
			{
				"doctype": "File",
				"file_name": "_test_vbb_bom.csv",
				"content": csv_content,
				"is_private": 1,
			}
		).insert(ignore_permissions=True)

		imported = import_design_file(doc.name, file_url=fdoc.file_url, replace_existing=1)
		labels = {n["node_label"]: n for n in imported["nodes"]}
		self.assertIn("Gold 22K", labels)
		self.assertIn("Brand New Tag", labels)
		self.assertEqual(labels["Gold 22K"]["item_code"], self.gold)
		self.assertEqual(labels["Brand New Tag"]["item_code"], "")

		suggestions = suggest_missing_items(doc.name)
		self.assertEqual(len(suggestions), 1)
		self.assertEqual(suggestions[0]["node_label"], "Brand New Tag")

		# Unknown Item Code with create_new=0 should throw instead of failing silently
		self.assertRaises(
			frappe.ValidationError,
			create_missing_items,
			doc.name,
			mappings=[{"node_id": suggestions[0]["node_id"], "item_code": "_TEST_DOES_NOT_EXIST", "create_new": 0}],
		)

		created = create_missing_items(
			doc.name,
			mappings=[
				{
					"node_id": suggestions[0]["node_id"],
					"item_code": "_TEST_VBB_NEW_TAG",
					"item_name": "Brand New Tag",
					"create_new": 1,
				}
			],
			stock_uom="Nos",
		)
		self.assertIn("_TEST_VBB_NEW_TAG", created["created_items"])
		self.assertTrue(frappe.db.exists("Item", "_TEST_VBB_NEW_TAG"))
		self.assertEqual(suggest_missing_items(doc.name), [])
