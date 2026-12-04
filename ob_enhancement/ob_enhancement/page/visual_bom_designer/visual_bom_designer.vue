<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, provide, reactive, ref, watch } from "vue";
import { Avatar, Badge, Button, Dropdown, FormControl, FormLabel, ItemListRow, Select, TabButtons, TextInput } from "frappe-ui";
import ChartCanvas from "../../../../../hrms/hrms/hr/page/organizational_chart/components/ChartCanvas.vue";
import BomTreeNode from "./components/BomTreeNode.vue";
import LinkField from "./components/LinkField.vue";

const props = defineProps({
	route: { type: Array, default: () => [] },
	query: { type: Object, default: () => ({}) },
});

const emit = defineEmits(["title", "actions"]);

const frappe = window.frappe;
const __ = window.__;
const API = "ob_enhancement.ob_enhancement.doctype.visual_bom_builder.visual_bom_builder";

const canvas = ref(null);
const root_el = ref(null);
const builders = ref([]);
const builder_name = ref(null);
const builder = ref(null);
const nodes = ref([]);
const consolidated = ref([]);
const selected_id = ref(null);
const expanded = reactive(new Set());
const ops_expanded = reactive(new Set());
const layout = ref("tree");
const dirty = ref(false);

const palette_category = ref("raw_material");
const sub_bom_filter = ref("boms");
const palette_search = ref("");
const catalog = reactive({ items: [], boms: [], operations: [] });
const drawer_tab = ref("details");
const left_open = ref(true);
const right_open = ref(true);
const selected_palette_key = ref(null);

// Pointer-based drag state (works reliably across Shadow DOM & ChartCanvas)
const drag_state = reactive({
	active: false,
	payload: null,
	label: "",
	x: 0,
	y: 0,
	startX: 0,
	startY: 0,
	moved: false,
});
const hover_drop_id = ref(null);
let node_seq = 1;

const LAYOUTS = [
	{ value: "tree", label: __("Top to bottom"), icon: "lucide-network" },
	{ value: "columns", label: __("Left to right"), icon: "lucide-columns-3" },
];

const CATEGORIES = [
	{ value: "raw_material", label: __("Raw Materials") },
	{ value: "operation", label: __("Operations") },
	{ value: "sub_bom", label: __("Sub-BOM") },
	{ value: "by_product", label: __("By-Product") },
	{ value: "scrap", label: __("Scrap") },
];

const DRAWER_TABS = [
	{ value: "details", label: __("Node Details") },
	{ value: "summary", label: __("Materials") },
];

const SUB_BOM_TABS = computed(() => [
	{ value: "boms", label: `${__("BOMs")} (${catalog.boms.length})` },
	{ value: "items", label: `${__("All Items")} (${catalog.items.length})` },
]);

const palette_entries = computed(() => {
	if (palette_category.value === "operation") {
		return catalog.operations.map((op) => ({
			key: `op:${op.name}`,
			title: op.name,
			subtitle: op.workstation || __("No Workstation"),
			badge: __("Operation"),
			badge_theme: "orange",
			payload: { kind: "catalog", node_type: "Operation", operation: op.name, workstation: op.workstation || "", node_label: op.name, label: op.name },
		}));
	}
	if (palette_category.value === "sub_bom") {
		const blank = {
			key: "blank_sub_bom",
			title: `+ ${__("Blank Sub-BOM")}`,
			subtitle: __("Drag or click to nest a Sub-BOM"),
			badge: __("Sub-BOM"),
			badge_theme: "blue",
			payload: { kind: "catalog", node_type: "Sub-BOM", node_label: "New Sub-BOM", label: "New Sub-BOM" },
		};
		const list = sub_bom_filter.value === "boms"
			? catalog.boms.map((b) => ({
				key: `bom:${b.name}`,
				title: b.item_name || b.item,
				subtitle: b.name,
				badge: b.uom || __("BOM"),
				badge_theme: "blue",
				payload: { kind: "catalog", node_type: "Sub-BOM", item_code: b.item, item_name: b.item_name || b.item, uom: b.uom || "", node_label: b.item_name || b.item, label: b.name },
			}))
			: catalog.items.map((it) => ({
				key: `sub_item:${it.item_code}`,
				title: it.item_name || it.item_code,
				subtitle: it.item_code,
				badge: it.default_bom ? `${it.stock_uom} · BOM` : (it.stock_uom || __("Item")),
				badge_theme: "blue",
				payload: { kind: "catalog", node_type: "Sub-BOM", item_code: it.item_code, item_name: it.item_name || it.item_code, uom: it.stock_uom || "", unit_price: it.last_purchase_rate || 0, node_label: it.item_name || it.item_code, label: it.item_name || it.item_code },
			}));
		return [blank, ...list];
	}
	if (palette_category.value === "by_product" || palette_category.value === "scrap") {
		const node_type = palette_category.value === "by_product" ? "By-Product" : "Scrap";
		const theme = palette_category.value === "by_product" ? "green" : "red";
		return catalog.items.map((it) => ({
			key: `${palette_category.value}:${it.item_code}`,
			title: it.item_name || it.item_code,
			subtitle: it.item_code,
			badge: it.stock_uom || node_type,
			badge_theme: theme,
			payload: { kind: "catalog", node_type, item_code: it.item_code, item_name: it.item_name || it.item_code, uom: it.stock_uom || "", unit_price: it.last_purchase_rate || 0, node_label: it.item_name || it.item_code, label: it.item_name || it.item_code },
		}));
	}
	return raw_material_items.value.map((it) => ({
		key: `raw_material:${it.item_code}`,
		title: it.item_name || it.item_code,
		subtitle: it.item_code,
		badge: it.stock_uom || __("Item"),
		badge_theme: "gray",
		payload: { kind: "catalog", node_type: "Raw Material", item_code: it.item_code, item_name: it.item_name || it.item_code, uom: it.stock_uom || "", unit_price: it.last_purchase_rate || 0, node_label: it.item_name || it.item_code, label: it.item_name || it.item_code },
	}));
});

const nodes_by_id = computed(() => {
	const map = {};
	for (const n of nodes.value) map[n.node_id] = n;
	return map;
});

const children_map = computed(() => {
	const map = {};
	for (const n of nodes.value) {
		if (n.parent_node) {
			(map[n.parent_node] = map[n.parent_node] || []).push(n);
		}
	}
	return map;
});

const root_node = computed(() => nodes.value.find((n) => n.node_type === "Finished Good") || null);
const selected_node = computed(() => nodes_by_id.value[selected_id.value] || null);

const valid_parents_for_selected = computed(() => {
	const node = selected_node.value;
	if (!node) return [];
	const descendants = new Set([node.node_id]);
	let added = true;
	while (added) {
		added = false;
		for (const n of nodes.value) {
			if (descendants.has(n.parent_node) && !descendants.has(n.node_id)) {
				descendants.add(n.node_id);
				added = true;
			}
		}
	}
	return nodes.value.filter((n) => {
		if (descendants.has(n.node_id)) return false;
		return n.node_type === "Finished Good" || n.node_type === "Sub-BOM" || n.node_type === "Operation";
	});
});

const valid_parent_options = computed(() =>
	valid_parents_for_selected.value.map((p) => ({
		label: `${p.node_label || p.node_id} (${p.node_type})`,
		value: p.node_id,
	})),
);

const is_selected_leaf = computed(() =>
	["Raw Material", "By-Product", "Scrap"].includes(selected_node.value?.node_type),
);

const builder_options = computed(() =>
	builders.value.map((b) => ({
		label: `${b.title || b.finished_good} (${b.name})`,
		value: b.name,
	})),
);

function format_curr(val) {
	return window.format_currency ? window.format_currency(val || 0, builder.value?.currency) : `${val || 0}`;
}

async function load_builders() {
	builders.value = await frappe.db.get_list("Visual BOM Builder", {
		fields: ["name", "title", "finished_good", "status"],
		order_by: "modified desc",
		limit: 50,
	});
}

const raw_material_items = computed(() => catalog.items.filter((it) => !it.default_bom));

async function load_catalog() {
	const res = await frappe.xcall(`${API}.get_palette_catalog`, { search: palette_search.value });
	catalog.items = res?.items || [];
	catalog.boms = res?.boms || [];
	catalog.operations = res?.operations || [];
}

async function load_builder(name) {
	if (!name) return;
	const switched = builder_name.value !== name;
	builder_name.value = name;
	const res = await frappe.xcall(`${API}.get_enriched_graph`, { builder_name: name });
	if (!res) return;
	builder.value = res.builder;
	nodes.value = res.nodes || [];
	consolidated.value = res.consolidated_materials || [];
	node_seq = nodes.value.length + 1;
	dirty.value = false;
	expanded.clear();
	ops_expanded.clear();
	for (const n of nodes.value) {
		if (!n.is_collapsed) expanded.add(n.node_id);
	}
	if (switched || !selected_id.value || !nodes_by_id.value[selected_id.value]) {
		selected_id.value = root_node.value?.node_id || null;
	}
	await nextTick();
	canvas.value?.show_top();
}

async function on_select_builder(name) {
	if (!name || name === builder_name.value) return;
	await load_builder(name);
	frappe.set_route("visual-bom-designer", name);
}

const all_expanded = computed(() => {
	const parents = nodes.value.filter((n) => (children_map.value[n.node_id] || []).length > 0);
	return parents.length > 0 && parents.every((n) => expanded.has(n.node_id));
});

async function toggle_expand_all() {
	if (all_expanded.value) {
		expanded.clear();
		ops_expanded.clear();
		for (const n of nodes.value) {
			n.is_collapsed = n.node_type === "Finished Good" ? 0 : 1;
		}
		if (root_node.value) expanded.add(root_node.value.node_id);
	} else {
		for (const n of nodes.value) {
			n.is_collapsed = 0;
			expanded.add(n.node_id);
			ops_expanded.add(n.node_id);
		}
	}
	await nextTick();
	canvas.value?.show_top();
}

function toggle_ops_group(id) {
	if (ops_expanded.has(id)) ops_expanded.delete(id);
	else ops_expanded.add(id);
}

function toggle_expand(id) {
	const n = nodes_by_id.value[id];
	if (expanded.has(id)) {
		expanded.delete(id);
		if (n) n.is_collapsed = 1;
	} else {
		expanded.add(id);
		if (n) n.is_collapsed = 0;
	}
	dirty.value = true;
}

async function toggle_details(node) {
	node.is_expanded_details = node.is_expanded_details ? 0 : 1;
	if (node.is_expanded_details && node.node_type !== "Operation" && node.item_code) {
		const res = await frappe.xcall(`${API}.get_item_stock_details`, {
			item_code: node.item_code,
			qty: node.required_qty || node.qty || 1,
			warehouse: node.warehouse || builder.value?.warehouse || "",
			company: builder.value?.company || "",
			rate: node.rate || 0,
			buying_price_list: builder.value?.buying_price_list || "",
			currency: builder.value?.currency || "",
			rm_cost_as_per: builder.value?.rm_cost_as_per || "Valuation Rate",
		});
		if (res) Object.assign(node, res);
	}
}

function select_node(id) {
	selected_id.value = id;
	drawer_tab.value = "details";
	right_open.value = true;
}

function add_child(parent, node_type, preset = {}) {
	const id = `n_${Date.now().toString(36)}_${node_seq++}`;
	const new_node = {
		node_id: id,
		node_type,
		node_label: preset.node_label || `New ${node_type}`,
		parent_node: parent.node_id,
		item_code: preset.item_code || "",
		item_name: preset.item_name || "",
		qty: node_type === "Operation" ? 0 : 1,
		uom: preset.uom || "",
		warehouse: parent.warehouse || builder.value?.warehouse || "",
		rate: Number(preset.rate || 0),
		unit_price: Number(preset.unit_price || 0),
		rate_basis: Number(preset.rate || 0) > 0 ? "Configured Rate" : (Number(preset.unit_price || 0) > 0 ? "Last Purchase Rate" : "Not Set"),
		operation: preset.operation || "",
		workstation: preset.workstation || "",
		time_in_mins: 0,
		operating_cost: 0,
		is_collapsed: 0,
		is_expanded_details: 0,
		stock_status: "Sufficient",
	};
	expanded.add(parent.node_id);
	if (node_type === "Operation") ops_expanded.add(id);
	parent.is_collapsed = 0;
	nodes.value.push(new_node);
	selected_id.value = id;
	drawer_tab.value = "details";
	dirty.value = true;
}

function delete_node(node) {
	const to_remove = new Set([node.node_id]);
	let added = true;
	while (added) {
		added = false;
		for (const n of nodes.value) {
			if (to_remove.has(n.parent_node) && !to_remove.has(n.node_id)) {
				to_remove.add(n.node_id);
				added = true;
			}
		}
	}
	const run = () => {
		nodes.value = nodes.value.filter((n) => !to_remove.has(n.node_id));
		if (to_remove.has(selected_id.value)) {
			selected_id.value = root_node.value?.node_id || null;
		}
		dirty.value = true;
	};
	if (to_remove.size > 1) {
		frappe.confirm(
			__("Delete {0} and its {1} child node(s)?", [node.node_label || node.node_id, to_remove.size - 1]),
			run,
		);
	} else {
		run();
	}
}

function select_catalog_item(key, payload) {
	selected_palette_key.value = key;
	const target = selected_node.value || root_node.value;
	if (!target || ["Raw Material", "By-Product", "Scrap"].includes(target.node_type)) return;
	add_child(target, payload.node_type, payload);
}

function insert_operation_above(node) {
	if (!node || !node.parent_node) return;
	const id = `n_${Date.now().toString(36)}_${node_seq++}`;
	const op_node = {
		node_id: id,
		node_type: "Operation",
		node_label: "New Operation",
		parent_node: node.parent_node,
		item_code: "",
		item_name: "",
		qty: 0,
		uom: "",
		warehouse: node.warehouse || builder.value?.warehouse || "",
		rate: 0,
		operation: "",
		workstation: "",
		time_in_mins: 0,
		operating_cost: 0,
		is_collapsed: 0,
		is_expanded_details: 0,
		stock_status: "Sufficient",
	};
	node.parent_node = id;
	expanded.add(id);
	nodes.value.push(op_node);
	selected_id.value = id;
	drawer_tab.value = "details";
	right_open.value = true;
	dirty.value = true;
}

function can_accept_drop(target, payload) {
	if (!payload || !target || ["Raw Material", "By-Product", "Scrap"].includes(target.node_type)) return false;
	if (payload.kind === "catalog") {
		return true;
	}
	if (payload.kind === "move_node") {
		if (payload.node_id === target.node_id) return false;
		const moving = nodes_by_id.value[payload.node_id];
		if (!moving) return false;
		return true;
	}
	return false;
}

function find_card_under_point(x, y) {
	const rootNode = root_el.value?.getRootNode?.();
	const el = rootNode?.elementFromPoint ? rootNode.elementFromPoint(x, y) : document.elementFromPoint(x, y);
	const card = el?.closest?.("[data-card-id]");
	if (!card) return null;
	return {
		id: card.getAttribute("data-card-id"),
		is_op_group: card.hasAttribute("data-op-group"),
	};
}

function resolve_drop_target(hit, payload) {
	if (!hit?.id) return null;
	const base = nodes_by_id.value[hit.id];
	if (!base) return null;
	if (!hit.is_op_group) return base;
	const dragged_type =
		payload?.kind === "catalog"
			? payload.node_type
			: nodes_by_id.value[payload?.node_id]?.node_type;
	if (dragged_type === "Operation") return base;
	return (children_map.value[hit.id] || []).find((c) => c.node_type === "Operation") || base;
}

function start_pointer_drag(payload, event) {
	if (event.button !== 0) return;
	drag_state.active = true;
	drag_state.payload = payload;
	drag_state.label = payload.label || payload.node_label || "";
	drag_state.startX = event.clientX;
	drag_state.startY = event.clientY;
	drag_state.x = event.clientX;
	drag_state.y = event.clientY;
	drag_state.moved = false;
	window.addEventListener("pointermove", on_pointer_move);
	window.addEventListener("pointerup", on_pointer_up);
}

function on_pointer_move(event) {
	if (!drag_state.active) return;
	const dist = Math.hypot(event.clientX - drag_state.startX, event.clientY - drag_state.startY);
	if (dist > 6) drag_state.moved = true;
	drag_state.x = event.clientX;
	drag_state.y = event.clientY;
	if (!drag_state.moved) return;

	const hit = find_card_under_point(event.clientX, event.clientY);
	const target = resolve_drop_target(hit, drag_state.payload);
	hover_drop_id.value = target && can_accept_drop(target, drag_state.payload) ? hit.id : null;
}

function on_pointer_up(event) {
	window.removeEventListener("pointermove", on_pointer_move);
	window.removeEventListener("pointerup", on_pointer_up);
	const payload = drag_state.payload;
	const moved = drag_state.moved;
	drag_state.active = false;
	drag_state.payload = null;
	hover_drop_id.value = null;

	if (!moved || !payload) return;
	const hit = find_card_under_point(event.clientX, event.clientY);
	const target = resolve_drop_target(hit, payload);
	if (!target || !can_accept_drop(target, payload)) return;

	if (payload.kind === "catalog") {
		add_child(target, payload.node_type, payload);
	} else if (payload.kind === "move_node") {
		const moving = nodes_by_id.value[payload.node_id];
		if (moving) {
			moving.parent_node = target.node_id;
			expanded.add(target.node_id);
			target.is_collapsed = 0;
			dirty.value = true;
		}
	}
}

function open_quick_create(doctype, on_created) {
	frappe.ui.form.make_quick_entry(doctype, (doc) => {
		load_catalog();
		if (on_created) on_created(doc);
		frappe.show_alert({ message: __("{0} {1} created", [doctype, doc.name]), indicator: "green" });
	});
}

async function on_item_change(node) {
	if (!node.item_code) return;
	const r = await frappe.db.get_value("Item", node.item_code, ["item_name", "stock_uom", "last_purchase_rate"]);
	const msg = r?.message;
	if (msg) {
		node.item_name = msg.item_name;
		if (!node.uom && msg.stock_uom) node.uom = msg.stock_uom;
		node.node_label = msg.item_name || node.item_code;
		node.rate = 0;
		node.unit_price = Number(msg.last_purchase_rate || 0);
		node.rate_basis = node.unit_price > 0 ? "Last Purchase Rate" : "Not Set";
	} else {
		node.node_label = node.item_code;
	}
	dirty.value = true;
}

async function on_operation_change(node) {
	if (!node.operation) return;
	node.node_label = node.operation;
	if (!node.workstation) {
		const r = await frappe.db.get_value("Operation", node.operation, ["workstation"]);
		if (r?.message?.workstation) node.workstation = r.message.workstation;
	}
	dirty.value = true;
}

async function save_design() {
	if (!builder_name.value) return;
	const res = await frappe.xcall(`${API}.save_builder_nodes`, {
		builder_name: builder_name.value,
		nodes: JSON.stringify(nodes.value),
	});
	if (res) {
		builder.value = res.builder;
		nodes.value = res.nodes || [];
		consolidated.value = res.consolidated_materials || [];
		dirty.value = false;
		frappe.show_alert({ message: __("Design saved"), indicator: "green" });
	}
}

async function validate_design() {
	if (!builder_name.value) return;
	if (dirty.value) await save_design();
	const res = await frappe.xcall(`${API}.validate_design`, { builder_name: builder_name.value });
	if (!res) return;
	if (res.errors?.length) {
		frappe.msgprint({ title: __("Validation Errors"), indicator: "red", message: res.errors.join("<br>") });
	} else if (res.warnings?.length) {
		frappe.msgprint({ title: __("Validated with Stock Warnings"), indicator: "orange", message: res.warnings.join("<br>") });
	} else {
		frappe.show_alert({ message: __("Design validated successfully"), indicator: "green" });
	}
	await load_builder(builder_name.value);
}

function generate_boms(submit = false) {
	if (!builder_name.value) return;
	const msg = submit
		? __("Generate and SUBMIT standard ERPNext BOM documents from this visual hierarchy?")
		: __("Generate or update standard ERPNext BOM documents from this visual hierarchy?");
	frappe.confirm(msg, async () => {
		if (dirty.value) await save_design();
		const res = await frappe.xcall(`${API}.generate_boms`, {
			builder_name: builder_name.value,
			submit_boms: submit ? 1 : 0,
		});
		if (res) {
			const list = (res.boms || [])
				.map((b) => `<li><b>${frappe.utils.escape_html(b.item_code)}</b>: <a href="/app/bom/${encodeURIComponent(b.bom)}">${frappe.utils.escape_html(b.bom)}</a></li>`)
				.join("");
			frappe.msgprint({
				title: submit ? __("BOMs Generated & Submitted") : __("BOMs Generated"),
				indicator: "green",
				message: `<ul>${list}</ul>`,
			});
			await Promise.all([load_builder(builder_name.value), load_catalog()]);
		}
	});
}

function open_new_dialog() {
	const d = new frappe.ui.Dialog({
		title: __("New Visual BOM Design"),
		fields: [
			{ fieldtype: "Data", fieldname: "title", label: __("Design Title") },
			{ fieldtype: "Link", fieldname: "finished_good", label: __("Finished Good"), options: "Item", reqd: 1 },
			{ fieldtype: "Link", fieldname: "company", label: __("Company"), options: "Company", reqd: 1, default: frappe.defaults.get_user_default("Company") },
			{ fieldtype: "Float", fieldname: "quantity", label: __("Production Quantity"), reqd: 1, default: 1 },
			{ fieldtype: "Link", fieldname: "warehouse", label: __("Default Warehouse"), options: "Warehouse" },
		],
		primary_action_label: __("Create"),
		primary_action: async (vals) => {
			const doc = await frappe.xcall("frappe.client.insert", {
				doc: { doctype: "Visual BOM Builder", ...vals },
			});
			if (doc?.name) {
				d.hide();
				await load_builders();
				await load_builder(doc.name);
				frappe.set_route("visual-bom-designer", doc.name);
			}
		},
	});
	d.show();
}

let search_timer = null;
watch(palette_search, () => {
	clearTimeout(search_timer);
	search_timer = setTimeout(load_catalog, 220);
});

watch(
	() => props.route,
	(r) => {
		if (r?.[1] && r[1] !== builder_name.value) load_builder(r[1]);
	},
);

provide("bom_chart", {
	nodes_by_id,
	children_map,
	expanded,
	ops_expanded,
	layout,
	selected_id,
	hover_drop_id,
	toggle_expand,
	toggle_ops_group,
	toggle_details,
	select_node,
	add_child,
	insert_operation_above,
	delete_node,
	start_pointer_drag,
	format_curr,
});

function on_window_focus() {
	load_catalog();
	load_builders();
}

onMounted(async () => {
	emit("title", __("Visual BOM Designer"));
	window.addEventListener("focus", on_window_focus);
	await Promise.all([load_builders(), load_catalog()]);
	if (props.route?.[1]) {
		await load_builder(props.route[1]);
	} else if (builders.value.length) {
		await load_builder(builders.value[0].name);
	}
});

const ACTION_ITEMS = computed(() => [
	{
		label: __("New Design"),
		icon: "lucide-plus",
		onClick: () => open_new_dialog(),
	},
	{
		label: __("Refresh Stock"),
		icon: "lucide-refresh-cw",
		onClick: () => load_builder(builder_name.value),
	},
	{
		label: __("Validate"),
		icon: "lucide-check-circle",
		onClick: () => validate_design(),
	},
	{
		label: __("Generate & Submit BOMs"),
		icon: "lucide-check-square",
		onClick: () => generate_boms(true),
	},
]);

onBeforeUnmount(() => {
	window.removeEventListener("focus", on_window_focus);
	window.removeEventListener("pointermove", on_pointer_move);
	window.removeEventListener("pointerup", on_pointer_up);
});
</script>

<template>
	<div
		ref="root_el"
		class="relative flex h-[calc(100vh-110px)] min-h-[560px] flex-col overflow-hidden rounded-lg border border-outline-gray-2 bg-surface-white"
	>
		<!-- Top Toolbar -->
		<div class="flex flex-wrap items-center justify-between gap-2 border-b border-outline-gray-2 bg-surface-white px-3 py-2">
			<div class="flex flex-wrap items-center gap-2">
				<Badge
					v-if="builder"
					:theme="builder.status === 'Generated' ? 'green' : builder.status === 'Validated' ? 'blue' : 'orange'"
					size="sm"
					:label="builder.status"
				/>
				<a
					v-if="builder?.generated_bom"
					:href="`/app/bom/${encodeURIComponent(builder.generated_bom)}`"
					class="text-xs font-medium text-blue-600 hover:underline"
				>
					{{ builder.generated_bom }}
				</a>
				<span v-if="dirty" class="text-xs font-medium text-amber-600">({{ __("Unsaved") }})</span>
			</div>

			<div class="flex flex-wrap items-center gap-2">
				<Dropdown :options="ACTION_ITEMS">
					<Button :label="__('Actions')" icon-right="lucide-chevron-down" size="sm" />
				</Dropdown>
				<Button :label="__('Save')" size="sm" @click="save_design" />
				<Button :label="__('Generate BOMs')" variant="solid" size="sm" @click="generate_boms" />
			</div>
		</div>

		<!-- 3-Panel Body -->
		<div class="relative flex min-h-0 flex-1">
			<!-- Left Collapsed Button -->
			<div v-if="!left_open" class="absolute start-2 top-1/2 z-20 -translate-y-1/2">
				<Button
					icon="lucide-chevrons-right"
					variant="outline"
					size="sm"
					class="!size-7 !rounded-full !p-0 shadow-md"
					style="background-color: #ffffff; opacity: 1;"
					:title="__('Expand Left Panel')"
					@click="left_open = true"
				/>
			</div>

			<!-- Left Palette: Category Selector + Draggable Frappe ItemListRow Catalog -->
			<div v-else class="relative flex w-64 shrink-0 flex-col border-e border-outline-gray-2 bg-surface-white">
				<div class="absolute -end-3.5 top-1/2 z-20 -translate-y-1/2">
					<Button
						icon="lucide-chevrons-left"
						variant="outline"
						size="sm"
						class="!size-7 !rounded-full !p-0 shadow-md"
						style="background-color: #ffffff; opacity: 1;"
						:title="__('Collapse Left Panel')"
						@click="left_open = false"
					/>
				</div>
				<div class="flex items-center justify-between border-b border-outline-gray-2 px-2.5 py-2">
					<span class="text-xs font-semibold text-ink-gray-8">{{ __("Components") }}</span>
					<Button
						icon="lucide-refresh-cw"
						variant="ghost"
						size="sm"
						:title="__('Refresh Items, BOMs & Operations')"
						@click="load_catalog"
					/>
				</div>

				<div class="space-y-2 border-b border-outline-gray-2 p-2.5">
					<div class="space-y-1">
						<FormLabel :label="__('Category')" />
						<Select v-model="palette_category" :options="CATEGORIES" />
					</div>
					<TextInput v-model="palette_search" type="text" :placeholder="__('Search...')" />
					<div class="flex items-center justify-between gap-2">
						<span class="text-[10px] text-ink-gray-5">{{ __("Drag onto any node, or click to add") }}</span>
						<Button
							:label="palette_category === 'operation' ? __('+ New Operation') : __('+ New Item')"
							size="sm"
							@click="open_quick_create(palette_category === 'operation' ? 'Operation' : 'Item')"
						/>
					</div>
				</div>

				<div class="flex-1 space-y-1 overflow-y-auto p-2">
					<TabButtons
						v-if="palette_category === 'sub_bom'"
						v-model="sub_bom_filter"
						:buttons="SUB_BOM_TABS"
						class="mb-1.5 w-full"
					/>
					<ItemListRow
						v-for="entry in palette_entries"
						:key="entry.key"
						size="lg"
						:selected="selected_palette_key === entry.key"
						class="cursor-grab select-none border border-outline-gray-2 hover:bg-surface-gray-1"
						@pointerdown="start_pointer_drag(entry.payload, $event)"
						@click="select_catalog_item(entry.key, entry.payload)"
					>
						<template #prefix>
							<Avatar :label="entry.title" size="sm" />
						</template>
						<template #label>
							<div class="truncate text-xs font-semibold text-ink-gray-9">{{ entry.title }}</div>
							<div class="truncate text-[10px] text-ink-gray-5">{{ entry.subtitle }}</div>
						</template>
						<template #suffix>
							<Badge :theme="entry.badge_theme" size="sm" :label="entry.badge" />
						</template>
					</ItemListRow>
				</div>
			</div>

			<!-- Center: HRMS ChartCanvas Workspace -->
			<div class="relative min-w-0 flex-1">
				<ChartCanvas
					v-if="root_node"
					ref="canvas"
					@deselect="selected_id = null"
				>
					<template #panel>
						<Select
							:modelValue="builder_name || ''"
							:options="builder_options"
							:placeholder="__('Find a Visual BOM Builder...')"
							class="w-64"
							@pointerdown.stop
							@update:modelValue="(v) => v && on_select_builder(v)"
						/>
					</template>

					<BomTreeNode :id="root_node.node_id" />

					<template #actions>
						<Divider orientation="vertical" class="mx-1 !h-4" />
						<Tooltip :text="all_expanded ? __('Collapse all') : __('Expand all')">
							<Button
								variant="ghost"
								:icon="all_expanded ? 'lucide-fold-vertical' : 'lucide-unfold-vertical'"
								:label="all_expanded ? __('Collapse all') : __('Expand all')"
								@click="toggle_expand_all"
							/>
						</Tooltip>
						<Divider orientation="vertical" class="mx-1 !h-4" />
						<Tooltip :text="__('Layout')">
							<TabButtons v-model="layout" :buttons="LAYOUTS" />
						</Tooltip>
					</template>
				</ChartCanvas>

				<div v-else class="flex h-full flex-col items-center justify-center gap-3 text-sm text-ink-gray-5">
					<div>{{ __("Select an existing Visual BOM Builder or create a new design.") }}</div>
					<Button :label="__('Create Visual BOM')" variant="solid" @click="open_new_dialog" />
				</div>
			</div>

			<!-- Right Collapsed Button -->
			<div v-if="!right_open" class="absolute end-2 top-1/2 z-20 -translate-y-1/2">
				<Button
					icon="lucide-chevrons-left"
					variant="outline"
					size="sm"
					class="!size-7 !rounded-full !p-0 shadow-md"
					style="background-color: #ffffff; opacity: 1;"
					:title="__('Expand Right Panel')"
					@click="right_open = true"
				/>
			</div>

			<!-- Right Drawer: Node Details & Consolidated Materials -->
			<div v-else class="relative flex w-80 shrink-0 flex-col border-s border-outline-gray-2 bg-surface-white">
				<div class="absolute -start-3.5 top-1/2 z-20 -translate-y-1/2">
					<Button
						icon="lucide-chevrons-right"
						variant="outline"
						size="sm"
						class="!size-7 !rounded-full !p-0 shadow-md"
						style="background-color: #ffffff; opacity: 1;"
						:title="__('Collapse Right Panel')"
						@click="right_open = false"
					/>
				</div>
				<div class="border-b border-outline-gray-2 p-2">
					<TabButtons v-model="drawer_tab" :buttons="DRAWER_TABS" class="w-full" />
				</div>

				<div class="flex-1 overflow-y-auto p-3">
					<template v-if="drawer_tab === 'details'">
						<div v-if="!selected_node" class="text-xs text-ink-gray-5">
							{{ __("Select a node on the chart to edit its details.") }}
						</div>
						<div v-else class="space-y-3 text-xs">
							<div class="flex flex-wrap gap-1 border-b border-outline-gray-1 pb-2">
								<Button
									v-if="!is_selected_leaf"
									:label="__('+ Sub-BOM')"
									size="sm"
									@click="add_child(selected_node, 'Sub-BOM')"
								/>
								<Button
									v-if="!is_selected_leaf"
									:label="__('+ Operation')"
									size="sm"
									@click="add_child(selected_node, 'Operation')"
								/>
								<Button
									v-if="!is_selected_leaf"
									:label="__('+ Material')"
									size="sm"
									@click="add_child(selected_node, 'Raw Material')"
								/>
								<Button
									v-if="!is_selected_leaf"
									:label="__('+ By-Product')"
									size="sm"
									@click="add_child(selected_node, 'By-Product')"
								/>
								<Button
									v-if="!is_selected_leaf"
									:label="__('+ Scrap')"
									size="sm"
									@click="add_child(selected_node, 'Scrap')"
								/>
								<Button
									:label="selected_node.is_expanded_details ? __('Hide Stock') : __('Show Stock')"
									size="sm"
									@click="toggle_details(selected_node)"
								/>
								<Button
									v-if="selected_node.node_type !== 'Finished Good'"
									:label="__('Delete')"
									size="sm"
									theme="red"
									@click="delete_node(selected_node)"
								/>
							</div>

							<!-- Stock & Price Details Box (shown when Show Stock is active) -->
							<div
								v-if="selected_node.is_expanded_details && selected_node.node_type !== 'Operation'"
								class="space-y-1 rounded-lg border border-outline-gray-3 p-2.5 text-[11px] shadow-xs"
								style="background-color: #ffffff; opacity: 1;"
							>
								<div class="flex justify-between">
									<span class="text-ink-gray-5">{{ __("Required Quantity") }}</span>
									<span class="font-semibold text-ink-gray-9">{{ selected_node.required_qty ?? selected_node.qty ?? 0 }} {{ selected_node.uom || "" }}</span>
								</div>
								<div class="flex justify-between">
									<span class="text-ink-gray-5">{{ __("Available Stock") }}</span>
									<span class="font-semibold text-ink-gray-9">{{ selected_node.available_stock ?? 0 }} {{ selected_node.stock_uom || "" }}</span>
								</div>
								<div class="flex justify-between">
									<span class="text-ink-gray-5">{{ __("Reserved Stock") }}</span>
									<span class="font-semibold text-ink-gray-9">{{ selected_node.reserved_stock ?? 0 }} {{ selected_node.stock_uom || "" }}</span>
								</div>
								<div class="flex justify-between">
									<span class="text-ink-gray-5">{{ __("Unit Price") }}</span>
									<span class="font-semibold text-ink-gray-9">{{ format_curr(selected_node.unit_price) }}</span>
								</div>
								<div class="flex justify-between border-t border-outline-gray-2 pt-1">
									<span class="text-ink-gray-5">{{ __("Net Available") }}</span>
									<span class="font-semibold">{{ selected_node.net_available_stock ?? 0 }} {{ selected_node.stock_uom || "" }}</span>
								</div>
								<div class="flex justify-between">
									<span class="text-ink-gray-5">{{ __("Status") }}</span>
									<Badge
										:theme="selected_node.stock_status === 'Sufficient' ? 'green' : selected_node.stock_status === 'Partial Availability' ? 'orange' : 'red'"
										size="sm"
										:label="selected_node.stock_status || 'Shortage'"
									/>
								</div>
							</div>

							<FormControl
								type="text"
								:label="__('Node Name')"
								v-model="selected_node.node_label"
								@update:modelValue="dirty = true"
							/>

							<FormControl
								v-if="selected_node.node_type !== 'Finished Good'"
								type="select"
								:label="__('Parent Node')"
								v-model="selected_node.parent_node"
								:options="valid_parent_options"
								@update:modelValue="dirty = true"
							/>

							<template v-if="selected_node.node_type === 'Operation'">
								<div class="flex items-end gap-1.5">
									<div class="min-w-0 flex-1">
										<LinkField
											v-model="selected_node.operation"
											doctype="Operation"
											:label="__('Operation')"
											:required="true"
											@update:modelValue="on_operation_change(selected_node)"
										/>
									</div>
									<Button
										:label="__('+ New')"
										size="sm"
										@click="open_quick_create('Operation', (doc) => { selected_node.operation = doc.name; if (doc.workstation) selected_node.workstation = doc.workstation; on_operation_change(selected_node); })"
									/>
								</div>
								<LinkField
									v-model="selected_node.workstation"
									doctype="Workstation"
									:label="__('Workstation')"
									@update:modelValue="dirty = true"
								/>
								<div class="grid grid-cols-2 gap-2">
									<FormControl
										type="number"
										:label="__('Time (mins)')"
										v-model="selected_node.time_in_mins"
										@update:modelValue="dirty = true"
									/>
									<FormControl
										type="number"
										:label="`${__('Op. Cost')} (${builder?.currency || 'Currency'})`"
										v-model="selected_node.operating_cost"
										@update:modelValue="dirty = true"
									/>
								</div>
							</template>

							<template v-else>
								<div class="flex items-end gap-1.5">
									<div class="min-w-0 flex-1">
										<LinkField
											v-model="selected_node.item_code"
											doctype="Item"
											:label="__('Item')"
											:required="true"
											@update:modelValue="on_item_change(selected_node)"
										/>
									</div>
									<Button
										:label="__('+ New')"
										size="sm"
										@click="open_quick_create('Item', (doc) => { selected_node.item_code = doc.name; on_item_change(selected_node); })"
									/>
								</div>
								<div class="grid grid-cols-2 gap-2">
									<FormControl
										type="number"
										:label="__('Quantity') + ' *'"
										v-model="selected_node.qty"
										@update:modelValue="dirty = true"
									/>
									<LinkField
										v-model="selected_node.uom"
										doctype="UOM"
										:label="__('UOM')"
										:required="true"
										@update:modelValue="dirty = true"
									/>
								</div>
								<LinkField
									v-model="selected_node.warehouse"
									doctype="Warehouse"
									:label="__('Warehouse')"
									@update:modelValue="dirty = true"
								/>
								<div>
									<FormControl
										type="number"
										:label="`${__('Unit Price')} (${builder?.currency || 'Currency'})`"
										:modelValue="selected_node.rate > 0 ? selected_node.rate : (selected_node.unit_price || 0)"
										@update:modelValue="(v) => { selected_node.rate = Number(v) || 0; dirty = true; }"
									/>
									<div v-if="selected_node.rate_basis" class="mt-1 text-[10px] text-ink-gray-5">
										{{ __("Source") }}: {{ selected_node.rate_basis }}
									</div>
								</div>
							</template>

							<div v-if="selected_node.generated_bom" class="border-t border-outline-gray-1 pt-2">
								<span class="font-medium text-ink-gray-7">{{ __("Generated BOM") }}: </span>
								<a
									:href="`/app/bom/${encodeURIComponent(selected_node.generated_bom)}`"
									class="font-medium text-blue-600 hover:underline"
								>
									{{ selected_node.generated_bom }}
								</a>
							</div>
						</div>
					</template>

					<template v-else>
						<div v-if="!consolidated.length" class="text-xs text-ink-gray-5">
							{{ __("No raw materials in this design yet.") }}
						</div>
						<div v-else class="space-y-1">
							<ItemListRow
								v-for="m in consolidated"
								:key="`${m.item_code}-${m.warehouse}`"
								size="lg"
								class="border border-outline-gray-2"
							>
								<template #label>
									<div class="truncate text-xs font-semibold text-ink-gray-9">{{ m.item_code }}</div>
									<div class="truncate text-[10px] text-ink-gray-5">
										{{ m.warehouse }} · {{ __("Req") }}: {{ m.required_qty }} {{ m.stock_uom }} · {{ __("Net") }}: {{ m.net_available_stock }}
									</div>
								</template>
								<template #suffix>
									<Badge
										:theme="m.stock_status === 'Sufficient' ? 'green' : m.stock_status === 'Partial Availability' ? 'orange' : 'red'"
										size="sm"
										:label="m.stock_status"
									/>
								</template>
							</ItemListRow>
						</div>
					</template>
				</div>
			</div>
		</div>

		<!-- Floating Drag Ghost -->
		<Badge
			v-if="drag_state.active && drag_state.moved"
			theme="blue"
			variant="solid"
			size="md"
			:label="drag_state.label"
			class="pointer-events-none fixed z-50 shadow-lg"
			:style="{ left: `${drag_state.x + 12}px`, top: `${drag_state.y + 12}px` }"
		/>
	</div>
</template>
