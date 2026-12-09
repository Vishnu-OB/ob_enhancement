<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, provide, reactive, ref, watch } from "vue";
import { Avatar, Badge, Button, Checkbox, Divider, Dropdown, FormControl, FormLabel, ItemListRow, Select, TabButtons, TextInput, Tooltip } from "frappe-ui";
import ChartCanvas from "./components/ChartCanvas.vue";
import BomTreeNode from "./components/BomTreeNode.vue";
import LinkField from "./components/LinkField.vue";
import CadViewer from "./components/CadViewer.vue";

const props = defineProps({
	route: { type: Array, default: () => [] },
	query: { type: Object, default: () => ({}) },
});

const emit = defineEmits(["title", "actions"]);

const frappe = window.frappe;
const __ = window.__;
const API = "ob_enhancement.ob_enhancement.doctype.bom_builder.bom_builder";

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
const layout = ref("columns");
const cad_view_mode = ref("tree");
const dirty = ref(false);
const gen_progress = ref(null);
const bottom_open = ref(false);
const bottom_tab = ref("materials");
const top_strip_open = ref(false);
const last_validation = ref(null);
const version_history = ref([]);
const is_locked = computed(() => ["Generating", "Generated", "Archived"].includes(builder.value?.status));
const STATUS_THEMES = {
	Draft: "orange",
	Validated: "blue",
	Approved: "teal",
	Generating: "amber",
	Generated: "green",
	Failed: "red",
	Archived: "gray",
};
const revision_changes = computed(() =>
	(builder.value?.change_log || "")
		.split("\n")
		.map((s) => s.trim())
		.filter(Boolean),
);

const palette_category = ref("raw_material");
const sub_bom_filter = ref("boms");
const palette_search = ref("");
const catalog = reactive({ items: [], boms: [], operations: [], routings: [] });
const drawer_tab = ref("details");
const left_open = ref(false);
const right_open = ref(false);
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
	{ value: "columns", label: __("Left to right"), icon: "lucide-columns-3" },
	{ value: "tree", label: __("Top to bottom"), icon: "lucide-network" },
];

const CAD_MODES = [
	{ value: "tree", label: __("Tree"), icon: "lucide-network" },
	{ value: "split", label: __("3D"), icon: "lucide-columns-2" },
	{ value: "3d", label: __("Full 3D"), icon: "lucide-maximize-2" },
];

const SECONDARY_TYPES = ["Co-Product", "By-Product", "Scrap", "Additional Finished Good"];
const SECONDARY_PALETTE_META = {
	co_product: { node_type: "Co-Product", theme: "green" },
	by_product: { node_type: "By-Product", theme: "green" },
	scrap: { node_type: "Scrap", theme: "red" },
	additional_fg: { node_type: "Additional Finished Good", theme: "green" },
};
const is_leaf_type = (t) => ["Raw Material", ...SECONDARY_TYPES].includes(t);
const is_secondary_type = (t) => SECONDARY_TYPES.includes(t);
const SECONDARY_TYPE_OPTIONS = SECONDARY_TYPES.map((t) => ({ label: __(t), value: t }));
const NODE_BADGE_THEMES = {
	"Finished Good": "gray",
	"Sub-BOM": "violet",
	Operation: "blue",
	"Raw Material": "gray",
	"Co-Product": "green",
	"By-Product": "amber",
	Scrap: "red",
	"Additional Finished Good": "green",
};

const CATEGORIES = [
	{ value: "raw_material", label: __("Raw Materials") },
	{ value: "routing", label: __("Routings") },
	{ value: "operation", label: __("Operations") },
	{ value: "sub_bom", label: __("Sub-BOM") },
	{ value: "co_product", label: __("Co-Product") },
	{ value: "by_product", label: __("By-Product") },
	{ value: "scrap", label: __("Scrap") },
	{ value: "additional_fg", label: __("Additional FG") },
];

const RM_COST_OPTIONS = [
	{ value: "Valuation Rate", label: __("Valuation Rate") },
	{ value: "Last Purchase Rate", label: __("Last Purchase Rate") },
	{ value: "Price List", label: __("Price List") },
];

const TRANSFER_AGAINST_OPTIONS = [
	{ value: "Work Order", label: __("Work Order") },
	{ value: "Job Card", label: __("Job Card") },
];

const BACKFLUSH_OPTIONS = [
	{ value: "", label: __("Default") },
	{ value: "BOM", label: __("BOM") },
	{ value: "Material Transferred for Manufacture", label: __("Material Transferred for Manufacture") },
];

const VALUATION_TYPE_OPTIONS = [
	{ value: "Valuation Rate", label: __("Valuation Rate") },
	{ value: "% of Component Cost", label: __("% of Component Cost") },
	{ value: "Manual", label: __("Manual") },
];

const DRAWER_TABS = [
	{ value: "details", label: __("Details") },
	{ value: "summary", label: __("Materials") },
	{ value: "cost_config", label: __("Cost Config") },
	{ value: "changes", label: __("Revisions") },
];

const SUB_BOM_TABS = computed(() => [
	{ value: "boms", label: `${__("BOMs")} (${catalog.boms.length})` },
	{ value: "items", label: `${__("All Items")} (${catalog.items.length})` },
]);

const palette_entries = computed(() => {
	if (palette_category.value === "routing") {
		return catalog.routings.map((r) => ({
			key: `routing:${r.name}`,
			title: r.routing_name || r.name,
			subtitle: r.name,
			badge: __("Routing"),
			badge_theme: "blue",
			payload: { kind: "routing", node_type: "Operation", routing: r.name, node_label: r.name, label: r.name },
		}));
	}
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
				image: b.image || "",
				badge: b.uom || __("BOM"),
				badge_theme: "blue",
				payload: { kind: "catalog", node_type: "Sub-BOM", item_code: b.item, item_name: b.item_name || b.item, image: b.image || "", uom: b.uom || "", node_label: b.item_name || b.item, label: b.name },
			}))
			: catalog.items.map((it) => ({
				key: `sub_item:${it.item_code}`,
				title: it.item_name || it.item_code,
				subtitle: it.item_code,
				image: it.image || "",
				badge: it.default_bom ? `${it.stock_uom} · BOM` : (it.stock_uom || __("Item")),
				badge_theme: "blue",
				payload: { kind: "catalog", node_type: "Sub-BOM", item_code: it.item_code, item_name: it.item_name || it.item_code, image: it.image || "", uom: it.stock_uom || "", node_label: it.item_name || it.item_code, label: it.item_name || it.item_code },
			}));
		return [blank, ...list];
	}
	const sec_meta = SECONDARY_PALETTE_META[palette_category.value];
	if (sec_meta) {
		return catalog.items.map((it) => ({
			key: `${palette_category.value}:${it.item_code}`,
			title: it.item_name || it.item_code,
			subtitle: it.item_code,
			image: it.image || "",
			badge: it.stock_uom || sec_meta.node_type,
			badge_theme: sec_meta.theme,
			payload: { kind: "catalog", node_type: sec_meta.node_type, item_code: it.item_code, item_name: it.item_name || it.item_code, image: it.image || "", uom: it.stock_uom || "", node_label: it.item_name || it.item_code, label: it.item_name || it.item_code },
		}));
	}
	return raw_material_items.value.map((it) => ({
		key: `raw_material:${it.item_code}`,
		title: it.item_name || it.item_code,
		subtitle: it.item_code,
		image: it.image || "",
		badge: it.stock_uom || __("Item"),
		badge_theme: "gray",
		payload: { kind: "catalog", node_type: "Raw Material", item_code: it.item_code, item_name: it.item_name || it.item_code, image: it.image || "", uom: it.stock_uom || "", node_label: it.item_name || it.item_code, label: it.item_name || it.item_code },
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

const WORKFLOW_STEPS = [
	{ key: "Draft", label: __("Draft") },
	{ key: "Validated", label: __("Validated") },
	{ key: "Approved", label: __("Approved") },
	{ key: "Generated", label: __("Generated") },
];

function workflow_step_state(step_key) {
	const st = builder.value?.status || "Draft";
	const order = ["Draft", "Validated", "Approved", "Generated"];
	const cur = st === "Generating" || st === "Failed" ? 2 : Math.max(0, order.indexOf(st));
	const idx = order.indexOf(step_key);
	if (idx < cur) return "done";
	if (idx === cur) return "now";
	return "todo";
}

function on_step_click(step_key) {
	if (is_locked.value) return;
	if (step_key === "Validated" && builder.value?.status === "Draft") validate_design();
	else if (step_key === "Approved" && builder.value?.status === "Validated") approve_design();
	else if (step_key === "Generated" && (builder.value?.status === "Approved" || builder.value?.status === "Failed")) generate_boms(false);
}

const top_kpis = computed(() => {
	const ops = nodes.value.filter((n) => n.node_type === "Operation");
	const mins = Math.round(ops.reduce((s, o) => s + (Number(o.time_in_mins) || 0), 0));
	const hrs = Math.floor(mins / 60);
	const rem = mins % 60;
	const duration = hrs ? (rem ? `${hrs}h ${rem}m` : `${hrs}h`) : `${mins}m`;
	const short_cnt = consolidated.value.filter((m) => m.shortage_qty > 0 && m.is_stock_item !== 0).length;
	const sec_labels = [
		...new Set(
			nodes.value
				.filter((n) => is_secondary_type(n.node_type))
				.map((n) => (n.node_type === "Scrap" ? __("scrap") : n.node_label || n.item_name || n.node_type)),
		),
	].slice(0, 2);
	return {
		op_count: ops.length,
		duration,
		mat_count: consolidated.value.length,
		short_cnt,
		recovered_hint: sec_labels.join(" + "),
	};
});

const material_used_in = computed(() => {
	const map = {};
	for (const n of nodes.value) {
		if (n.node_type !== "Raw Material" || !n.item_code) continue;
		const p = nodes_by_id.value[n.parent_node];
		const label = p ? (p.node_label || p.item_name || p.operation || p.item_code || p.node_id) : __("Design");
		const entry = (map[n.item_code] = map[n.item_code] || { labels: [], node_ids: [] });
		if (!entry.labels.includes(label)) entry.labels.push(label);
		entry.node_ids.push(n.node_id);
	}
	return map;
});

const cost_breakdown = computed(() => {
	const bqty = Number(builder.value?.quantity) || 1;
	const rows = [];
	const rollup = (container) => {
		let mats = 0;
		let ops = 0;
		let rec = 0;
		const queue = [...(children_map.value[container.node_id] || [])];
		while (queue.length) {
			const c = queue.shift();
			if (c.node_type === "Operation") {
				ops += Number(c.operating_cost) || 0;
				queue.push(...(children_map.value[c.node_id] || []));
			} else if (c.node_type === "Raw Material") {
				mats += Number(c.total_amount) || (Number(c.qty) || 0) * (Number(c.unit_price ?? c.rate) || 0);
			} else if (c.node_type === "Sub-BOM") {
				mats += rollup(c).total_cost;
			} else if (is_secondary_type(c.node_type)) {
				rec += Number(c.total_amount) || (Number(c.qty) || 0) * (Number(c.unit_price ?? c.rate) || 0);
			}
		}
		if (container.node_type === "Finished Good" && builder.value?.fg_based_operating_cost && ops === 0) {
			ops = (Number(builder.value?.operating_cost_per_bom_quantity) || 0) * (Number(container.qty) || bqty);
		}
		const total = Math.max(0, mats + ops - rec);
		const qty = Number(container.qty) || 1;
		const row = {
			node_id: container.node_id,
			name: container.item_name || container.node_label || container.item_code || container.node_id,
			materials_cost: Number(mats.toFixed(2)),
			operating_cost: Number(ops.toFixed(2)),
			recovered_cost: Number(rec.toFixed(2)),
			total_cost: Number(total.toFixed(2)),
			unit_cost: Number((total / qty).toFixed(2)),
		};
		rows.push(row);
		return row;
	};
	const root_row = root_node.value ? rollup(root_node.value) : { materials_cost: 0, operating_cost: 0, recovered_cost: 0, total_cost: 0, unit_cost: 0 };
	return { summary: root_row, rows };
});

const bottom_checks = computed(() => {
	const items = [];
	if (last_validation.value) {
		for (const msg of last_validation.value.errors || []) items.push({ level: "error", message: msg, node_id: null });
		for (const msg of last_validation.value.warnings || []) items.push({ level: "warn", message: msg, node_id: null });
	}
	for (const n of nodes.value) {
		if (n.node_type !== "Operation" && !n.item_code) {
			items.push({ level: "error", message: __("{0}: Missing Item Code", [n.node_label || n.node_id]), node_id: n.node_id });
		}
		if (n.node_type !== "Operation" && (Number(n.qty) || 0) <= 0) {
			items.push({ level: "error", message: __("{0}: Quantity must be greater than 0", [n.node_label || n.node_id]), node_id: n.node_id });
		}
		if (n.node_type === "Operation" && !n.operation) {
			items.push({ level: "error", message: __("{0}: Operation not selected", [n.node_label || n.node_id]), node_id: n.node_id });
		}
	}
	for (const m of consolidated.value) {
		if (m.shortage_qty > 0 && m.is_stock_item !== 0) {
			items.push({
				level: "warn",
				message: __("{0}: Short by {1} {2} in {3}", [m.item_code, m.shortage_qty, m.stock_uom || "", m.warehouse || __("Warehouse")]),
				node_id: material_used_in.value[m.item_code]?.node_ids?.[0] || null,
			});
		}
	}
	return items;
});

const BOTTOM_TABS = computed(() => [
	{ value: "materials", label: `${__("Materials")} (${consolidated.value.length})`, icon: "lucide-boxes" },
	{ value: "cost", label: __("Cost breakdown"), icon: "lucide-pie-chart" },
	{ value: "checks", label: `${__("Checks")} (${bottom_checks.value.length})`, icon: "lucide-list-checks" },
	{ value: "history", label: __("History"), icon: "lucide-history" },
]);

const BOTTOM_EXPORT_ITEMS = computed(() => [
	{ label: __("Export Materials (Excel / CSV)"), icon: "lucide-file-spreadsheet", onClick: () => export_materials_excel() },
	{ label: __("Create Material Request (Shortages)"), icon: "lucide-shopping-cart", onClick: () => create_material_request() },
]);

function jump_to_node(node_id) {
	if (!node_id || !nodes_by_id.value[node_id]) return;
	let cur = nodes_by_id.value[node_id];
	while (cur?.parent_node && nodes_by_id.value[cur.parent_node]) {
		const p = nodes_by_id.value[cur.parent_node];
		expanded.add(p.node_id);
		p.is_collapsed = 0;
		if (p.node_type === "Operation") ops_expanded.add(p.parent_node);
		cur = p;
	}
	select_node(node_id);
	nextTick(() => canvas.value?.reveal?.(node_id));
}

function export_materials_excel() {
	if (!consolidated.value.length) return;
	const rows = [
		["Item", "Item Code", "Used in", "Needed", "UOM", "In Stock", "Short", "Rate", "Amount", "Status"],
		...consolidated.value.map((m) => [
			m.item_name || m.item_code,
			m.item_code,
			(material_used_in.value[m.item_code]?.labels || []).join(", "),
			m.required_qty,
			m.stock_uom || "",
			m.net_available_stock,
			m.shortage_qty,
			m.unit_price,
			m.total_amount,
			m.stock_status,
		]),
	];
	frappe.tools?.downloadify?.(rows, null, `${builder_name.value || "bom"}_materials`);
}

function create_material_request(single_mat = null) {
	const items_src = single_mat
		? [single_mat]
		: consolidated.value.filter((m) => m.shortage_qty > 0 && m.is_stock_item !== 0);
	const items = (items_src.length ? items_src : consolidated.value.filter((m) => m.is_stock_item !== 0)).map((m) => ({
		item_code: m.item_code,
		qty: m.shortage_qty > 0 ? m.shortage_qty : m.required_qty,
		warehouse: m.warehouse || builder.value?.warehouse || "",
	}));
	if (!items.length) {
		frappe.show_alert({ message: __("No stock materials available to request."), indicator: "orange" });
		return;
	}
	frappe.new_doc("Material Request", { material_request_type: "Purchase", company: builder.value?.company || "", items });
}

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

const is_selected_leaf = computed(() => is_leaf_type(selected_node.value?.node_type));

const builder_options = computed(() =>
	builders.value.map((b) => ({
		label: `${b.title || b.finished_good} · Rev ${b.version || 1} (${b.name})`,
		value: b.name,
	})),
);

function format_curr(val) {
	return window.format_currency ? window.format_currency(val || 0, builder.value?.currency) : `${val || 0}`;
}

async function load_builders() {
	builders.value = await frappe.db.get_list("BOM Builder", {
		fields: ["name", "title", "finished_good", "status", "version"],
		order_by: "modified desc",
		limit: 50,
	});
}

const raw_material_items = computed(() => catalog.items.filter((it) => !it.default_bom));

async function load_catalog() {
	const routing_filters = palette_search.value ? { name: ["like", `%${palette_search.value}%`] } : {};
	const [res, routings] = await Promise.all([
		frappe.xcall(`${API}.get_palette_catalog`, { search: palette_search.value }),
		frappe.db.get_list("Routing", {
			fields: ["name", "routing_name"],
			filters: routing_filters,
			order_by: "modified desc",
			limit: 100,
		}),
	]);
	catalog.items = res?.items || [];
	catalog.boms = res?.boms || [];
	catalog.operations = res?.operations || [];
	catalog.routings = routings || [];
}

async function load_version_history(name) {
	if (!name) return;
	try {
		const vers = await frappe.db.get_list("Version", {
			filters: { ref_doctype: "BOM Builder", docname: name },
			fields: ["owner", "creation", "data"],
			order_by: "creation desc",
			limit: 20,
		});
		version_history.value = (vers || []).map((v) => {
			let summary = __("Updated design");
			try {
				const d = JSON.parse(v.data || "{}");
				const changed = (d.changed || []).map((c) => c[0]).slice(0, 4);
				if (changed.length) summary = `${__("Updated")}: ${changed.join(", ")}`;
				else if ((d.added || []).length || (d.removed || []).length) summary = __("Updated BOM structure");
			} catch (_) {}
			return { who: v.owner, when: frappe.datetime?.str_to_user?.(v.creation) || v.creation, what: summary };
		});
	} catch (_) {
		version_history.value = [];
	}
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
	if (switched) last_validation.value = null;
	expanded.clear();
	ops_expanded.clear();
	for (const n of nodes.value) {
		if (!n.is_collapsed) expanded.add(n.node_id);
	}
	if (switched || !selected_id.value || !nodes_by_id.value[selected_id.value]) {
		selected_id.value = root_node.value?.node_id || null;
	}
	if (switched) cad_view_mode.value = builder.value?.cad_file ? "split" : "tree";
	load_version_history(name);
	await nextTick();
	layout.value === "columns" ? canvas.value?.show_left?.() : canvas.value?.show_top?.();
}

function on_cad_updated(res) {
	if (!builder.value || !res) return;
	builder.value.cad_file = res.cad_file || "";
	builder.value.cad_mapping_json = res.cad_mapping_json || "";
}

async function on_select_builder(name) {
	if (!name || name === builder_name.value) return;
	await load_builder(name);
	frappe.set_route("bom-designer", name);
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
	layout.value === "columns" ? canvas.value?.show_left?.() : canvas.value?.show_top?.();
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
	if (!is_locked.value) dirty.value = true;
}

async function refresh_node_rate_and_stock(node) {
	if (!node || node.node_type === "Operation" || !node.item_code) return;
	const b = builder.value || {};
	const res = await frappe.xcall(`${API}.get_item_stock_details`, {
		item_code: node.item_code,
		qty: node.required_qty || node.qty || 1,
		warehouse: node.warehouse || b.warehouse || "",
		company: b.company || "",
		rate: node.rate || 0,
		buying_price_list: b.buying_price_list || "",
		currency: b.currency || "",
		rm_cost_as_per: b.rm_cost_as_per || "Valuation Rate",
		conversion_rate: b.conversion_rate || 1,
		plc_conversion_rate: b.plc_conversion_rate || 1,
		set_rate_of_sub_assembly_item_based_on_bom: b.set_rate_of_sub_assembly_item_based_on_bom ?? 1,
		node_type: node.node_type,
		uom: node.uom || "",
		valuation_type: node.valuation_type || "Valuation Rate",
		cost_allocation_per: node.cost_allocation_per || 0,
		generated_bom: node.generated_bom || "",
	});
	if (res) Object.assign(node, res);
}

async function toggle_details(node) {
	node.is_expanded_details = node.is_expanded_details ? 0 : 1;
	if (node.is_expanded_details) {
		await refresh_node_rate_and_stock(node);
	}
}

function select_node(id) {
	selected_id.value = id;
	drawer_tab.value = "details";
	right_open.value = true;
}

function add_child(parent, node_type, preset = {}) {
	if (is_locked.value) return;
	const id = `n_${Date.now().toString(36)}_${node_seq++}`;
	const new_node = {
		node_id: id,
		node_type,
		node_label: preset.node_label || `New ${node_type}`,
		parent_node: parent.node_id,
		item_code: preset.item_code || "",
		item_name: preset.item_name || "",
		image: preset.image || "",
		qty: node_type === "Operation" ? 0 : 1,
		uom: preset.uom || "",
		warehouse: parent.warehouse || builder.value?.warehouse || "",
		rate: Number(preset.rate || 0),
		unit_price: Number(preset.rate || 0),
		rate_basis: Number(preset.rate || 0) > 0 ? "Configured Rate" : "Not Set",
		valuation_type: "Valuation Rate",
		cost_allocation_per: 0,
		process_loss_per: 0,
		operation: preset.operation || "",
		sequence_id: Number(preset.sequence_id || 0),
		workstation_type: preset.workstation_type || "",
		workstation: preset.workstation || "",
		hour_rate: Number(preset.hour_rate || 0),
		time_in_mins: 0,
		operating_cost: 0,
		is_collapsed: 0,
		is_expanded_details: 0,
		stock_status: "Sufficient",
	};
	if (parent.node_type !== "Operation") expanded.add(parent.node_id);
	if (node_type === "Operation") ops_expanded.add(id);
	parent.is_collapsed = 0;
	nodes.value.push(new_node);
	selected_id.value = id;
	drawer_tab.value = "details";
	dirty.value = true;
	if (new_node.item_code && new_node.node_type !== "Operation") {
		refresh_node_rate_and_stock(nodes_by_id.value[id]);
	} else if (new_node.node_type === "Operation" && new_node.workstation) {
		on_workstation_change(nodes_by_id.value[id]);
	}
}

function delete_node(node) {
	if (is_locked.value) return;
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
	if (is_locked.value) return;
	const target = selected_node.value || root_node.value;
	if (!target) return;
	if (payload.kind === "routing") {
		const container = target.node_type === "Operation" ? nodes_by_id.value[target.parent_node] : target;
		if (container && !is_leaf_type(container.node_type)) import_routing_operations(container, payload.routing);
		return;
	}
	if (is_leaf_type(target.node_type)) return;
	add_child(target, payload.node_type, payload);
}

function can_accept_drop(target, payload) {
	if (!payload || !target || is_leaf_type(target.node_type)) return false;
	if (payload.kind === "routing") {
		return target.node_type === "Finished Good" || target.node_type === "Sub-BOM";
	}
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
	if (is_locked.value || event.button !== 0) return;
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

	if (payload.kind === "routing") {
		import_routing_operations(target, payload.routing);
	} else if (payload.kind === "catalog") {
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
	const r = await frappe.db.get_value("Item", node.item_code, ["item_name", "stock_uom"]);
	const msg = r?.message;
	if (msg) {
		node.item_name = msg.item_name;
		if (!node.uom && msg.stock_uom) node.uom = msg.stock_uom;
		node.node_label = msg.item_name || node.item_code;
	} else {
		node.node_label = node.item_code;
	}
	node.rate = 0;
	dirty.value = true;
	await refresh_node_rate_and_stock(node);
}

function recalc_op_cost(node) {
	node.operating_cost = Number(
		(((Number(node.hour_rate || 0) * Number(node.time_in_mins || 0)) / 60) || 0).toFixed(2),
	);
}

async function apply_hour_rate(node, base_hour_rate) {
	const conv = Number(builder.value?.conversion_rate) || 1;
	node.hour_rate = Number(((Number(base_hour_rate || 0)) / conv).toFixed(2));
	recalc_op_cost(node);
}

async function on_workstation_change(node) {
	if (!node.workstation) return;
	const r = await frappe.db.get_value("Workstation", node.workstation, ["hour_rate", "workstation_type"]);
	const msg = r?.message;
	if (msg) {
		if (msg.workstation_type && !node.workstation_type) node.workstation_type = msg.workstation_type;
		await apply_hour_rate(node, msg.hour_rate);
	}
	dirty.value = true;
}

async function on_workstation_type_change(node) {
	if (!node.workstation_type) return;
	node.workstation = "";
	const r = await frappe.db.get_value("Workstation Type", node.workstation_type, ["hour_rate"]);
	if (r?.message) await apply_hour_rate(node, r.message.hour_rate);
	dirty.value = true;
}

async function on_operation_change(node) {
	if (!node.operation) return;
	node.node_label = node.operation;
	const r = await frappe.db.get_value("Operation", node.operation, ["workstation"]);
	if (r?.message?.workstation && !node.workstation) {
		node.workstation = r.message.workstation;
		await on_workstation_change(node);
	}
	dirty.value = true;
}

async function on_currency_change() {
	const b = builder.value;
	if (!b?.currency || !b?.company) return;
	const comp = await frappe.db.get_value("Company", b.company, ["default_currency"]);
	const comp_curr = comp?.message?.default_currency;
	if (comp_curr && b.currency === comp_curr) {
		b.conversion_rate = 1;
	} else if (comp_curr) {
		const rate = await frappe.xcall("erpnext.setup.utils.get_exchange_rate", {
			from_currency: b.currency,
			to_currency: comp_curr,
			args: "for_buying",
		});
		if (rate) b.conversion_rate = rate;
	}
	dirty.value = true;
}

function on_rm_cost_change() {
	const b = builder.value;
	if (!b) return;
	if (b.rm_cost_as_per !== "Price List") {
		b.plc_conversion_rate = 1;
	}
	dirty.value = true;
}

async function on_price_list_change() {
	const b = builder.value;
	if (!b?.buying_price_list) return;
	const pl = await frappe.db.get_value("Price List", b.buying_price_list, ["currency"]);
	b.price_list_currency = pl?.message?.currency || "";
	if (b.price_list_currency && b.company) {
		const comp = await frappe.db.get_value("Company", b.company, ["default_currency"]);
		const comp_curr = comp?.message?.default_currency;
		if (b.price_list_currency === comp_curr) {
			b.plc_conversion_rate = 1;
		} else if (b.price_list_currency === b.currency) {
			b.plc_conversion_rate = b.conversion_rate || 1;
		} else if (comp_curr) {
			const rate = await frappe.xcall("erpnext.setup.utils.get_exchange_rate", {
				from_currency: b.price_list_currency,
				to_currency: comp_curr,
				args: "for_buying",
			});
			if (rate) b.plc_conversion_rate = rate;
		}
	}
	dirty.value = true;
}

async function save_design() {
	if (!builder_name.value || is_locked.value) return;
	const b = builder.value || {};
	const builder_fields = {
		warehouse: b.warehouse || "",
		quantity: Number(b.quantity) || 1,
		currency: b.currency || "",
		conversion_rate: Number(b.conversion_rate) || 1,
		rm_cost_as_per: b.rm_cost_as_per || "Valuation Rate",
		buying_price_list: b.buying_price_list || "",
		price_list_currency: b.price_list_currency || "",
		plc_conversion_rate: Number(b.plc_conversion_rate) || 1,
		set_rate_of_sub_assembly_item_based_on_bom: b.set_rate_of_sub_assembly_item_based_on_bom ? 1 : 0,
		routing: b.routing || "",
		project: b.project || "",
		is_phantom_bom: b.is_phantom_bom ? 1 : 0,
		allow_alternative_item: b.allow_alternative_item ? 1 : 0,
		transfer_material_against: b.transfer_material_against || "Work Order",
		backflush_based_on: b.backflush_based_on || "",
		fg_based_operating_cost: b.fg_based_operating_cost ? 1 : 0,
		operating_cost_per_bom_quantity: Number(b.operating_cost_per_bom_quantity) || 0,
		inspection_required: b.inspection_required ? 1 : 0,
		quality_inspection_template: b.quality_inspection_template || "",
		show_in_website: b.show_in_website ? 1 : 0,
		cad_file: b.cad_file || "",
		cad_mapping_json: b.cad_mapping_json || "",
	};
	const res = await frappe.xcall(`${API}.save_builder_nodes`, {
		builder_name: builder_name.value,
		nodes: JSON.stringify(nodes.value),
		builder_fields: JSON.stringify(builder_fields),
	});
	if (res) {
		builder.value = res.builder;
		nodes.value = res.nodes || [];
		consolidated.value = res.consolidated_materials || [];
		dirty.value = false;
		load_version_history(builder_name.value);
		frappe.show_alert({ message: __("Design saved"), indicator: "green" });
	}
}

async function validate_design() {
	if (!builder_name.value || is_locked.value) return;
	if (dirty.value) await save_design();
	const res = await frappe.xcall(`${API}.validate_design`, { builder_name: builder_name.value });
	if (!res) return;
	last_validation.value = res;
	if (res.errors?.length) {
		bottom_tab.value = "checks";
		bottom_open.value = true;
		frappe.msgprint({ title: __("Validation Errors"), indicator: "red", message: res.errors.join("<br>") });
	} else if (res.warnings?.length) {
		bottom_tab.value = "checks";
		bottom_open.value = true;
		frappe.msgprint({ title: __("Validated with Stock Warnings"), indicator: "orange", message: res.warnings.join("<br>") });
	} else {
		frappe.show_alert({ message: __("Design validated successfully"), indicator: "green" });
	}
	await load_builder(builder_name.value);
}

async function approve_design() {
	if (!builder_name.value || is_locked.value) return;
	if (dirty.value) await save_design();
	const res = await frappe.xcall(`${API}.approve_design`, { builder_name: builder_name.value });
	if (res?.builder) {
		builder.value = res.builder;
		nodes.value = res.nodes || [];
		consolidated.value = res.consolidated_materials || [];
		frappe.show_alert({ message: __("Design approved"), indicator: "green" });
		await load_builders();
	}
}

async function create_revision() {
	if (!builder_name.value) return;
	const res = await frappe.xcall(`${API}.create_revision`, { builder_name: builder_name.value });
	if (res?.builder?.name) {
		await load_builders();
		await on_select_builder(res.builder.name);
		frappe.show_alert({ message: __("Created Revision {0}", [res.builder.version || ""]), indicator: "blue" });
	}
}

function show_generated_summary(res, submit = false) {
	const list = (res.boms || [])
		.map((b) => {
			const tag = b.action === "reused" ? ` (${__("reused")})` : "";
			return `<li><b>${frappe.utils.escape_html(b.item_code)}</b>: <a href="/app/bom/${encodeURIComponent(b.bom)}">${frappe.utils.escape_html(b.bom)}</a>${tag}</li>`;
		})
		.join("");
	frappe.msgprint({
		title: submit ? __("BOMs Generated & Submitted") : __("BOMs Generated"),
		indicator: "green",
		message: `<ul>${list}</ul>`,
	});
}

function generate_boms(submit = false) {
	if (!builder_name.value || is_locked.value) return;
	const msg = submit
		? __("Generate and SUBMIT standard ERPNext BOM documents in the background? Old superseded BOMs will be deactivated.")
		: __("Generate standard ERPNext BOM documents in the background? Unchanged BOMs will be reused.");
	frappe.confirm(msg, async () => {
		if (dirty.value) await save_design();
		const res = await frappe.xcall(`${API}.generate_boms`, {
			builder_name: builder_name.value,
			submit_boms: submit ? 1 : 0,
			run_async: 1,
		});
		if (!res) return;
		if (res.queued) {
			gen_progress.value = { progress: 0, total: nodes.value.filter((n) => n.node_type === "Finished Good" || n.node_type === "Sub-BOM").length, current_item: "" };
			frappe.show_alert({ message: __("BOM generation started in background"), indicator: "blue" });
			await Promise.all([load_builder(builder_name.value), load_builders()]);
		} else if (res.status === "Failed") {
			await load_builder(builder_name.value);
			frappe.msgprint({ title: __("BOM Generation Failed"), indicator: "red", message: frappe.utils.escape_html(res.error || __("Unknown error")) });
		} else {
			show_generated_summary(res, submit);
			await Promise.all([load_builder(builder_name.value), load_catalog(), load_builders()]);
		}
	});
}

async function on_generation_event(evt) {
	if (!evt || evt.builder_name !== builder_name.value) return;
	if (evt.status === "Generating") {
		gen_progress.value = { progress: evt.progress, total: evt.total, current_item: evt.current_item };
		return;
	}
	gen_progress.value = null;
	if (evt.status === "Generated") {
		show_generated_summary(evt);
		await Promise.all([load_builder(builder_name.value), load_catalog(), load_builders()]);
	} else if (evt.status === "Failed") {
		await Promise.all([load_builder(builder_name.value), load_builders()]);
		frappe.msgprint({
			title: __("BOM Generation Failed"),
			indicator: "red",
			message: frappe.utils.escape_html(evt.error || __("Background generation failed")),
		});
	}
}

async function import_routing_operations(container_node, explicit_routing = null) {
	if (!container_node || is_locked.value) return;
	const routing = explicit_routing || (container_node.node_type === "Finished Good" ? builder.value?.routing : container_node.routing);
	if (!routing) {
		frappe.msgprint(__("Select a Routing first."));
		return;
	}
	const ops = await frappe.xcall(`${API}.get_routing_operations`, { routing });
	if (!ops?.length) {
		frappe.msgprint(__("No operations found in Routing {0}.", [routing]));
		return;
	}
	if (container_node.node_type === "Finished Good") builder.value.routing = routing;
	else if (container_node.node_type === "Sub-BOM") container_node.routing = routing;
	expanded.add(container_node.node_id);
	ops_expanded.add(container_node.node_id);
	container_node.is_collapsed = 0;
	ops.forEach((op, idx) => {
		add_child(container_node, "Operation", {
			node_label: op.operation,
			operation: op.operation,
			sequence_id: op.sequence_id || idx + 1,
			workstation_type: op.workstation_type || "",
			workstation: op.workstation || "",
			hour_rate: Number(op.hour_rate || 0),
			time_in_mins: Number(op.time_in_mins || 0),
			operating_cost: Number(op.operating_cost || 0),
		});
		const created = nodes.value[nodes.value.length - 1];
		if (created) {
			created.time_in_mins = Number(op.time_in_mins || 0);
			created.operating_cost = Number(op.operating_cost || 0);
		}
	});
	selected_id.value = container_node.node_id;
	dirty.value = true;
	frappe.show_alert({ message: __("Imported {0} operation(s) from {1}", [ops.length, routing]), indicator: "green" });
}

function open_add_routing_dialog(container_node) {
	if (!container_node || is_locked.value) return;
	const d = new frappe.ui.Dialog({
		title: __("Add Routing Operations"),
		fields: [
			{
				fieldtype: "Link",
				fieldname: "routing",
				label: __("Routing"),
				options: "Routing",
				reqd: 1,
				default: container_node.node_type === "Finished Good" ? builder.value?.routing : container_node.routing,
			},
		],
		primary_action_label: __("Add Operations"),
		primary_action: async (vals) => {
			d.hide();
			await import_routing_operations(container_node, vals.routing);
		},
	});
	d.show();
}

function open_import_bom_dialog() {
	if (!builder_name.value || is_locked.value) return;
	const d = new frappe.ui.Dialog({
		title: __("Import Existing BOM"),
		fields: [
			{
				fieldtype: "Link",
				fieldname: "bom_no",
				label: __("Source BOM"),
				options: "BOM",
				reqd: 1,
				get_query: () => ({ filters: { docstatus: ["<", 2] } }),
			},
		],
		primary_action_label: __("Import"),
		primary_action: async (vals) => {
			const res = await frappe.xcall(`${API}.import_from_bom`, {
				builder_name: builder_name.value,
				bom_no: vals.bom_no,
			});
			if (res?.builder) {
				d.hide();
				builder.value = res.builder;
				nodes.value = res.nodes || [];
				consolidated.value = res.consolidated_materials || [];
				dirty.value = false;
				expanded.clear();
				ops_expanded.clear();
				for (const n of nodes.value) {
					if (n.node_type !== "Operation" && !n.is_collapsed) expanded.add(n.node_id);
				}
				selected_id.value = root_node.value?.node_id || null;
				frappe.show_alert({ message: __("Imported BOM {0}", [vals.bom_no]), indicator: "green" });
				await load_builders();
			}
		},
	});
	d.show();
}

function open_new_dialog() {
	const d = new frappe.ui.Dialog({
		title: __("New BOM Design"),
		fields: [
			{ fieldtype: "Data", fieldname: "title", label: __("Design Title") },
			{ fieldtype: "Link", fieldname: "finished_good", label: __("Finished Good"), options: "Item", reqd: 1 },
			{ fieldtype: "Link", fieldname: "company", label: __("Company"), options: "Company", reqd: 1, default: frappe.defaults.get_user_default("Company") },
			{ fieldtype: "Float", fieldname: "quantity", label: __("Production Quantity"), reqd: 1, default: 1 },
			{ fieldtype: "Link", fieldname: "warehouse", label: __("Default Warehouse"), options: "Warehouse" },
			{
				fieldtype: "Link",
				fieldname: "source_bom",
				label: __("Import From Existing BOM (Optional)"),
				options: "BOM",
				get_query: () => ({ filters: { docstatus: ["<", 2] } }),
			},
		],
		primary_action_label: __("Create"),
		primary_action: async (vals) => {
			const { source_bom, ...doc_vals } = vals;
			const doc = await frappe.xcall("frappe.client.insert", {
				doc: { doctype: "BOM Builder", ...doc_vals },
			});
			if (doc?.name) {
				if (source_bom) {
					await frappe.xcall(`${API}.import_from_bom`, { builder_name: doc.name, bom_no: source_bom });
				}
				d.hide();
				await load_builders();
				await load_builder(doc.name);
				frappe.set_route("bom-designer", doc.name);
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
	builder,
	selected_id,
	hover_drop_id,
	is_locked,
	toggle_expand,
	toggle_ops_group,
	toggle_details,
	select_node,
	add_child,
	open_add_routing_dialog,
	import_routing_operations,
	delete_node,
	start_pointer_drag,
	format_curr,
});

function on_window_focus() {
	load_catalog();
	load_builders();
}

onMounted(async () => {
	emit("title", __("BOM Designer"));
	window.addEventListener("focus", on_window_focus);
	frappe.realtime?.on("bom_builder_generation", on_generation_event);
	await Promise.all([load_builders(), load_catalog()]);
	if (props.route?.[1]) {
		await load_builder(props.route[1]);
	} else if (builders.value.length) {
		await load_builder(builders.value[0].name);
	}
});

const ACTION_ITEMS = computed(() => {
	const items = [
		{ label: __("New Design"), icon: "lucide-plus", onClick: () => open_new_dialog() },
		{ label: __("Refresh"), icon: "lucide-refresh-cw", onClick: () => load_builder(builder_name.value) },
	];
	if (!is_locked.value) {
		items.push({ label: __("Import from BOM"), icon: "lucide-download", onClick: () => open_import_bom_dialog() });
		items.push({ label: __("Validate"), icon: "lucide-check-circle", onClick: () => validate_design() });
		items.push({ label: __("Approve"), icon: "lucide-shield-check", onClick: () => approve_design() });
	}
	if (builder.value?.status === "Approved" || builder.value?.status === "Failed") {
		items.push({ label: __("Generate & Submit BOMs"), icon: "lucide-check-square", onClick: () => generate_boms(true) });
	}
	if (builder.value?.status === "Generated") {
		items.push({ label: __("New Revision"), icon: "lucide-git-branch", onClick: () => create_revision() });
	}
	return items;
});

onBeforeUnmount(() => {
	window.removeEventListener("focus", on_window_focus);
	window.removeEventListener("pointermove", on_pointer_move);
	window.removeEventListener("pointerup", on_pointer_up);
	frappe.realtime?.off("bom_builder_generation", on_generation_event);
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
					:theme="STATUS_THEMES[builder.status] || 'orange'"
					size="sm"
					:label="builder.status"
				/>
				<Badge v-if="builder" theme="gray" size="sm" :label="`Rev ${builder.version || 1}`" />
				<Badge v-if="is_locked" theme="gray" size="sm" :label="__('Locked')" />
				<span v-if="builder?.status === 'Generating' && gen_progress" class="text-xs text-ink-gray-6">
					{{ __("Generating") }} {{ gen_progress.progress }}/{{ gen_progress.total }}
					<span v-if="gen_progress.current_item">· {{ gen_progress.current_item }}</span>
				</span>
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
				<Button
					v-if="builder"
					:label="cad_view_mode === 'tree' ? __('3D View') : __('Hide 3D')"
					icon-left="lucide-box"
					:variant="cad_view_mode === 'tree' ? 'ghost' : 'subtle'"
					size="sm"
					@click="cad_view_mode = cad_view_mode === 'tree' ? 'split' : 'tree'"
				/>
				<Button
					v-if="builder"
					:label="top_strip_open ? __('Hide Summary') : __('Show Summary')"
					:icon-left="top_strip_open ? 'lucide-chevron-up' : 'lucide-chevron-down'"
					variant="ghost"
					size="sm"
					@click="top_strip_open = !top_strip_open"
				/>
				<Dropdown :options="ACTION_ITEMS">
					<Button :label="__('Actions')" icon-right="lucide-chevron-down" size="sm" />
				</Dropdown>
				<Button v-if="!is_locked" :label="__('Save')" size="sm" @click="save_design" />
				<Button v-if="builder?.status === 'Draft'" :label="__('Validate')" variant="solid" size="sm" @click="validate_design" />
				<Button v-else-if="builder?.status === 'Validated'" :label="__('Approve')" variant="solid" theme="blue" size="sm" @click="approve_design" />
				<template v-else-if="builder?.status === 'Approved' || builder?.status === 'Failed'">
					<Button :label="__('Generate BOMs')" variant="solid" size="sm" @click="generate_boms(false)" />
					<Button :label="__('Generate & Submit')" variant="subtle" size="sm" @click="generate_boms(true)" />
				</template>
				<Button v-else-if="builder?.status === 'Generated'" :label="__('New Revision')" variant="solid" size="sm" icon-left="lucide-git-branch" @click="create_revision" />
				<Button v-else-if="builder?.status === 'Generating'" :label="__('Refresh Status')" size="sm" icon-left="lucide-refresh-cw" @click="load_builder(builder_name)" />
			</div>
		</div>

		<!-- Failed Generation Banner -->
		<div
			v-if="builder?.status === 'Failed'"
			class="flex items-center justify-between gap-2 border-b border-outline-red-3 bg-surface-red-2 px-3 py-1.5 text-xs text-ink-red-7"
		>
			<div class="min-w-0 truncate">
				<span class="font-semibold">{{ __("Generation Failed") }}:</span>
				{{ builder.generation_error || __("Check Error Log for details.") }}
			</div>
			<Button :label="__('Retry')" size="sm" theme="red" variant="subtle" @click="generate_boms(false)" />
		</div>

		<!-- Collapsible Workflow Stepper + 5 KPI Strip -->
		<div
			v-if="builder && top_strip_open"
			class="flex shrink-0 flex-wrap items-center gap-3 border-b border-outline-gray-2 px-3 py-2"
			style="background-color: #ffffff; opacity: 1;"
		>
			<div class="flex items-center gap-1 pr-2">
				<template v-for="(s, idx) in WORKFLOW_STEPS" :key="s.key">
					<button
						type="button"
						class="flex items-center gap-1.5 rounded-full px-2 py-1 text-xs transition"
						:class="
							workflow_step_state(s.key) === 'now'
								? 'bg-surface-gray-2 font-semibold text-ink-gray-9'
								: workflow_step_state(s.key) === 'done'
									? 'text-ink-gray-8 hover:bg-surface-gray-1'
									: 'text-ink-gray-5 hover:bg-surface-gray-1'
						"
						@click="on_step_click(s.key)"
					>
						<Badge
							:theme="workflow_step_state(s.key) === 'done' ? 'green' : 'gray'"
							:variant="workflow_step_state(s.key) === 'now' ? 'solid' : 'subtle'"
							size="sm"
							:label="workflow_step_state(s.key) === 'done' ? '✓' : String(idx + 1)"
						/>
						<span>{{ s.label }}</span>
					</button>
					<span v-if="idx < WORKFLOW_STEPS.length - 1" class="h-px w-4 bg-outline-gray-3" />
				</template>
			</div>

			<Divider orientation="vertical" class="!h-8" />

			<div class="grid flex-1 grid-cols-2 gap-2 sm:grid-cols-5">
				<button
					type="button"
					class="rounded-5 border border-outline-gray-2 px-3 py-1.5 text-left hover:bg-surface-gray-1"
					style="background-color: #ffffff; opacity: 1;"
					@click="bottom_tab = 'cost'; bottom_open = true"
				>
					<div class="flex items-center gap-1 text-[11px] text-ink-gray-5">
						<Button icon="lucide-tag" variant="ghost" size="sm" class="!pointer-events-none !size-3.5 !p-0 text-ink-gray-5" />
						<span class="truncate">{{ root_node?.uom ? __("Cost per {0}", [root_node.uom]) : __("Cost per unit") }}</span>
					</div>
					<div class="truncate text-sm font-semibold text-ink-gray-9">{{ format_curr(cost_breakdown.summary.unit_cost) }}</div>
				</button>

				<button
					type="button"
					class="rounded-5 border border-outline-gray-2 px-3 py-1.5 text-left hover:bg-surface-gray-1"
					style="background-color: #ffffff; opacity: 1;"
					@click="bottom_tab = 'cost'; bottom_open = true"
				>
					<div class="flex items-center gap-1 text-[11px] text-ink-gray-5">
						<Button icon="lucide-layers" variant="ghost" size="sm" class="!pointer-events-none !size-3.5 !p-0 text-ink-gray-5" />
						<span class="truncate">{{ __("Batch of {0} {1}", [builder.quantity || 1, root_node?.uom || ""]) }}</span>
					</div>
					<div class="truncate text-sm font-semibold text-ink-gray-9">{{ format_curr(cost_breakdown.summary.total_cost) }}</div>
				</button>

				<button
					type="button"
					class="rounded-5 border border-outline-gray-2 px-3 py-1.5 text-left hover:bg-surface-gray-1"
					style="background-color: #ffffff; opacity: 1;"
					@click="bottom_tab = 'materials'; bottom_open = true"
				>
					<div class="flex items-center gap-1 text-[11px] text-ink-gray-5">
						<Button icon="lucide-boxes" variant="ghost" size="sm" class="!pointer-events-none !size-3.5 !p-0 text-ink-gray-5" />
						<span class="truncate">{{ __("Materials") }}</span>
					</div>
					<div class="truncate text-sm font-semibold text-ink-gray-9">
						{{ top_kpis.mat_count }}
						<span v-if="top_kpis.short_cnt" class="ms-1 text-xs font-medium text-red-600">{{ top_kpis.short_cnt }} {{ __("short") }}</span>
					</div>
				</button>

				<div class="rounded-5 border border-outline-gray-2 px-3 py-1.5" style="background-color: #ffffff; opacity: 1;">
					<div class="flex items-center gap-1 text-[11px] text-ink-gray-5">
						<Button icon="lucide-cog" variant="ghost" size="sm" class="!pointer-events-none !size-3.5 !p-0 text-ink-gray-5" />
						<span class="truncate">{{ __("Operations") }}</span>
					</div>
					<div class="truncate text-sm font-semibold text-ink-gray-9">
						{{ top_kpis.op_count }}
						<span class="ms-1 text-xs font-normal text-ink-gray-5">{{ top_kpis.duration }}</span>
					</div>
				</div>

				<button
					type="button"
					class="rounded-5 border border-outline-gray-2 px-3 py-1.5 text-left hover:bg-surface-gray-1"
					style="background-color: #ffffff; opacity: 1;"
					@click="bottom_tab = 'cost'; bottom_open = true"
				>
					<div class="flex items-center gap-1 text-[11px] text-ink-gray-5">
						<Button icon="lucide-recycle" variant="ghost" size="sm" class="!pointer-events-none !size-3.5 !p-0 text-ink-gray-5" />
						<span class="truncate">{{ __("Recovered") }}</span>
					</div>
					<div class="truncate text-sm font-semibold text-ink-gray-9">
						{{ format_curr(cost_breakdown.summary.recovered_cost) }}
						<span v-if="top_kpis.recovered_hint" class="ms-1 text-xs font-normal text-ink-gray-5">{{ top_kpis.recovered_hint }}</span>
					</div>
				</button>
			</div>

			<Button
				icon="lucide-chevron-up"
				variant="ghost"
				size="sm"
				:title="__('Collapse summary')"
				@click="top_strip_open = false"
			/>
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
						<span class="text-[10px] text-ink-gray-5">
							{{ is_locked ? __("Design locked — create a revision to edit") : __("Drag onto any node, or click to add") }}
						</span>
						<Button
							v-if="!is_locked"
							:label="palette_category === 'routing' ? __('+ New Routing') : palette_category === 'operation' ? __('+ New Operation') : __('+ New Item')"
							size="sm"
							@click="open_quick_create(palette_category === 'routing' ? 'Routing' : palette_category === 'operation' ? 'Operation' : 'Item')"
						/>
					</div>
				</div>

				<div class="flex-1 space-y-1 overflow-y-auto p-2">
					<TabButtons
						v-if="palette_category === 'sub_bom'"
						v-model="sub_bom_filter"
						:options="SUB_BOM_TABS"
						:fluid="true"
						class="mb-1.5"
					/>
					<ItemListRow
						v-for="entry in palette_entries"
						:key="entry.key"
						size="lg"
						:selected="selected_palette_key === entry.key"
						class="select-none border border-outline-gray-2 hover:bg-surface-gray-1"
						:class="is_locked ? 'cursor-default opacity-75' : 'cursor-grab'"
						@pointerdown="start_pointer_drag(entry.payload, $event)"
						@click="select_catalog_item(entry.key, entry.payload)"
					>
						<template #prefix>
							<Avatar :key="entry.image || ''" :image="entry.image || undefined" :label="entry.title" size="sm" />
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

			<!-- Center: ChartCanvas + Split 3D CAD Workspace -->
			<div class="relative flex min-w-0 flex-1">
				<div v-show="cad_view_mode !== '3d'" class="relative min-w-0 flex-1">
					<ChartCanvas
						v-if="root_node"
						ref="canvas"
						@deselect="selected_id = null"
					>
						<template #panel>
							<div class="flex flex-wrap items-center gap-2" @pointerdown.stop>
								<Select
									:modelValue="builder_name || ''"
									:options="builder_options"
									:placeholder="__('Find a BOM Builder...')"
									class="w-64"
									@update:modelValue="(v) => v && on_select_builder(v)"
								/>
								<TabButtons v-if="builder" v-model="cad_view_mode" :options="CAD_MODES" />
							</div>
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
								<TabButtons v-model="layout" :options="LAYOUTS" />
							</Tooltip>
						</template>
					</ChartCanvas>

					<div v-else class="flex h-full flex-col items-center justify-center gap-3 text-sm text-ink-gray-5">
						<div>{{ __("Select an existing BOM Builder or create a new design.") }}</div>
						<Button :label="__('Create BOM Design')" variant="solid" @click="open_new_dialog" />
					</div>
				</div>

				<CadViewer
					v-if="cad_view_mode !== 'tree' && builder"
					:builder="builder"
					:nodes="nodes"
					:nodes-by-id="nodes_by_id"
					:children-map="children_map"
					:selected-id="selected_id"
					v-model:view-mode="cad_view_mode"
					:is-locked="is_locked"
					@select-node="jump_to_node"
					@cad-updated="on_cad_updated"
				/>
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
					<TabButtons v-model="drawer_tab" :options="DRAWER_TABS" :fluid="true" />
				</div>

				<div class="flex-1 overflow-y-auto p-3">
					<template v-if="drawer_tab === 'details'">
						<div v-if="!selected_node" class="text-xs text-ink-gray-5">
							{{ __("Select a node on the chart to edit its details.") }}
						</div>
						<div v-else class="space-y-3 text-xs">
							<div class="flex items-center justify-between gap-2 border-b border-outline-gray-1 pb-2">
								<span class="truncate font-semibold text-ink-gray-9">
									{{ selected_node.node_label || selected_node.item_name || selected_node.item_code || selected_node.operation }}
								</span>
								<Badge
									:theme="NODE_BADGE_THEMES[selected_node.node_type] || 'gray'"
									size="sm"
									:label="selected_node.node_type"
								/>
							</div>

							<div class="flex flex-wrap gap-1 border-b border-outline-gray-1 pb-2">
								<template v-if="!is_locked">
									<Button
										v-if="!is_selected_leaf"
										:label="__('+ Sub-BOM')"
										size="sm"
										@click="add_child(selected_node, 'Sub-BOM')"
									/>
									<Button
										v-if="!is_selected_leaf && selected_node.node_type !== 'Operation'"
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
									<template v-if="!is_selected_leaf">
										<Button
											v-for="secType in SECONDARY_TYPES"
											:key="secType"
											:label="__(`+ ${secType === 'Additional Finished Good' ? 'Add. FG' : secType}`)"
											size="sm"
											@click="add_child(selected_node, secType)"
										/>
									</template>
								</template>
								<Button
									:label="selected_node.is_expanded_details ? __('Hide Stock') : __('Show Stock')"
									size="sm"
									@click="toggle_details(selected_node)"
								/>
								<Button
									v-if="!is_locked && selected_node.node_type !== 'Finished Good'"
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

							<div v-if="is_secondary_type(selected_node.node_type)" class="space-y-1">
								<FormLabel :label="__('Secondary Item Type')" />
								<Select
									:modelValue="selected_node.node_type"
									:options="SECONDARY_TYPE_OPTIONS"
									:disabled="is_locked"
									@update:modelValue="(v) => { selected_node.node_type = v; dirty = true; }"
								/>
							</div>

							<FormControl
								type="text"
								:label="__('Node Name')"
								v-model="selected_node.node_label"
								:disabled="is_locked"
								@update:modelValue="dirty = true"
							/>

							<FormControl
								v-if="selected_node.node_type !== 'Finished Good'"
								type="select"
								:label="__('Parent Node')"
								v-model="selected_node.parent_node"
								:options="valid_parent_options"
								:disabled="is_locked"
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
											:disabled="is_locked"
											@update:modelValue="on_operation_change(selected_node)"
										/>
									</div>
									<Button
										v-if="!is_locked"
										:label="__('+ New')"
										size="sm"
										@click="open_quick_create('Operation', (doc) => { selected_node.operation = doc.name; if (doc.workstation) selected_node.workstation = doc.workstation; on_operation_change(selected_node); })"
									/>
								</div>
								<div class="grid grid-cols-2 gap-2">
									<FormControl
										type="number"
										:label="__('Sequence ID')"
										v-model="selected_node.sequence_id"
										:disabled="is_locked"
										@update:modelValue="dirty = true"
									/>
									<FormControl
										type="number"
										:label="__('Time (mins)')"
										v-model="selected_node.time_in_mins"
										:disabled="is_locked"
										@update:modelValue="() => { recalc_op_cost(selected_node); dirty = true; }"
									/>
								</div>
								<LinkField
									v-model="selected_node.workstation_type"
									doctype="Workstation Type"
									:label="__('Workstation Type')"
									:disabled="is_locked"
									@update:modelValue="on_workstation_type_change(selected_node)"
								/>
								<LinkField
									v-model="selected_node.workstation"
									doctype="Workstation"
									:label="__('Workstation')"
									:disabled="is_locked"
									:filters="selected_node.workstation_type ? { workstation_type: selected_node.workstation_type } : null"
									@update:modelValue="on_workstation_change(selected_node)"
								/>
								<div class="grid grid-cols-2 gap-2">
									<FormControl
										type="number"
										:label="`${__('Hour Rate')} (${builder?.currency || 'Currency'})`"
										v-model="selected_node.hour_rate"
										:disabled="is_locked"
										@update:modelValue="() => { recalc_op_cost(selected_node); dirty = true; }"
									/>
									<FormControl
										type="number"
										:label="`${__('Op. Cost')} (${builder?.currency || 'Currency'})`"
										v-model="selected_node.operating_cost"
										:disabled="is_locked"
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
											:disabled="is_locked"
											@update:modelValue="on_item_change(selected_node)"
										/>
									</div>
									<Button
										v-if="!is_locked"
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
										:disabled="is_locked"
										@update:modelValue="dirty = true"
									/>
									<LinkField
										v-model="selected_node.uom"
										doctype="UOM"
										:label="__('UOM')"
										:required="true"
										:disabled="is_locked"
										@update:modelValue="() => { dirty = true; refresh_node_rate_and_stock(selected_node); }"
									/>
								</div>
								<LinkField
									v-model="selected_node.warehouse"
									doctype="Warehouse"
									:label="__('Warehouse')"
									:disabled="is_locked"
									@update:modelValue="() => { dirty = true; refresh_node_rate_and_stock(selected_node); }"
								/>
								<template v-if="is_secondary_type(selected_node.node_type)">
									<div class="space-y-1">
										<FormLabel :label="__('Valuation Type')" />
										<Select
											:modelValue="selected_node.valuation_type || 'Valuation Rate'"
											:options="VALUATION_TYPE_OPTIONS"
											:disabled="is_locked"
											@update:modelValue="(v) => { selected_node.valuation_type = v; if (v !== 'Manual') selected_node.rate = 0; dirty = true; refresh_node_rate_and_stock(selected_node); }"
										/>
									</div>
									<div class="grid grid-cols-2 gap-2">
										<FormControl
											v-if="selected_node.valuation_type === '% of Component Cost'"
											type="number"
											:label="__('Cost Allocation %')"
											v-model="selected_node.cost_allocation_per"
											:disabled="is_locked"
											@update:modelValue="dirty = true"
										/>
										<FormControl
											v-else-if="selected_node.valuation_type === 'Manual'"
											type="number"
											:label="`${__('Cost')} (${builder?.currency || 'Currency'})`"
											v-model="selected_node.rate"
											:disabled="is_locked"
											@update:modelValue="(v) => { selected_node.rate = Number(v) || 0; selected_node.unit_price = selected_node.rate; selected_node.rate_basis = 'Manual'; dirty = true; }"
										/>
										<div v-else class="space-y-1">
											<FormLabel :label="`${__('Valuation Rate')} (${builder?.currency || 'Currency'})`" />
											<div class="rounded border border-outline-gray-2 bg-surface-gray-1 px-2 py-1.5 text-xs font-medium text-ink-gray-8">
												{{ format_curr(selected_node.unit_price) }}
											</div>
										</div>
										<FormControl
											type="number"
											:label="__('Process Loss %')"
											v-model="selected_node.process_loss_per"
											:disabled="is_locked"
											@update:modelValue="dirty = true"
										/>
									</div>
									<div v-if="selected_node.rate_basis" class="text-[10px] text-ink-gray-5">
										{{ __("Source") }}: {{ selected_node.rate_basis }}
									</div>
								</template>
								<div v-else>
									<FormControl
										type="number"
										:label="`${__('Unit Price')} (${builder?.currency || 'Currency'})`"
										:modelValue="selected_node.rate > 0 ? selected_node.rate : (selected_node.unit_price || 0)"
										:disabled="is_locked"
										@update:modelValue="(v) => { selected_node.rate = Number(v) || 0; dirty = true; }"
									/>
									<div v-if="selected_node.rate_basis" class="mt-1 text-[10px] text-ink-gray-5">
										{{ __("Source") }}: {{ selected_node.rate_basis }}
									</div>
								</div>

								<!-- Item Line Options (Raw Material / Sub-BOM) -->
								<div v-if="selected_node.node_type === 'Raw Material' || selected_node.node_type === 'Sub-BOM'" class="space-y-1.5 border-t border-outline-gray-1 pt-2">
									<Checkbox
										:modelValue="Boolean(selected_node.allow_alternative_item)"
										:label="__('Allow Alternative Item')"
										:disabled="is_locked"
										@update:modelValue="(v) => { selected_node.allow_alternative_item = v ? 1 : 0; dirty = true; }"
									/>
									<Checkbox
										:modelValue="Boolean(selected_node.sourced_by_supplier)"
										:label="__('Sourced by Supplier')"
										:disabled="is_locked"
										@update:modelValue="(v) => { selected_node.sourced_by_supplier = v ? 1 : 0; dirty = true; }"
									/>
									<Checkbox
										v-if="selected_node.node_type === 'Sub-BOM'"
										:modelValue="Boolean(selected_node.do_not_explode)"
										:label="__('Do Not Explode')"
										:disabled="is_locked"
										@update:modelValue="(v) => { selected_node.do_not_explode = v ? 1 : 0; dirty = true; }"
									/>
									<Checkbox
										v-if="selected_node.node_type === 'Sub-BOM'"
										:modelValue="Boolean(selected_node.is_phantom_bom)"
										:label="__('Is Phantom BOM')"
										:disabled="is_locked"
										@update:modelValue="(v) => { selected_node.is_phantom_bom = v ? 1 : 0; dirty = true; }"
									/>
								</div>

								<!-- Routing & Per-Sub-BOM Settings -->
								<div v-if="selected_node.node_type === 'Finished Good' || selected_node.node_type === 'Sub-BOM'" class="space-y-2 border-t border-outline-gray-1 pt-2">
									<div class="flex items-end gap-1.5">
										<div class="min-w-0 flex-1">
											<LinkField
												v-if="selected_node.node_type === 'Finished Good'"
												v-model="builder.routing"
												doctype="Routing"
												:label="__('Routing Template')"
												:disabled="is_locked"
												@update:modelValue="dirty = true"
											/>
											<LinkField
												v-else
												v-model="selected_node.routing"
												doctype="Routing"
												:label="__('Routing Template')"
												:disabled="is_locked"
												@update:modelValue="dirty = true"
											/>
										</div>
										<Button
											v-if="!is_locked"
											:label="__('Import Ops')"
											size="sm"
											@click="import_routing_operations(selected_node)"
										/>
									</div>
									<template v-if="selected_node.node_type === 'Sub-BOM'">
										<div class="space-y-1">
											<FormLabel :label="__('Transfer Material Against')" />
											<Select
												:modelValue="selected_node.transfer_material_against || 'Work Order'"
												:options="TRANSFER_AGAINST_OPTIONS"
												:disabled="is_locked"
												@update:modelValue="(v) => { selected_node.transfer_material_against = v; dirty = true; }"
											/>
										</div>
										<Checkbox
											:modelValue="Boolean(selected_node.inspection_required)"
											:label="__('Quality Inspection Required')"
											:disabled="is_locked"
											@update:modelValue="(v) => { selected_node.inspection_required = v ? 1 : 0; dirty = true; }"
										/>
										<LinkField
											v-if="selected_node.inspection_required"
											v-model="selected_node.quality_inspection_template"
											doctype="Quality Inspection Template"
											:label="__('QI Template')"
											:disabled="is_locked"
											@update:modelValue="dirty = true"
										/>
									</template>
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

					<template v-else-if="drawer_tab === 'summary'">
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

					<template v-else-if="drawer_tab === 'cost_config'">
						<div v-if="!builder" class="text-xs text-ink-gray-5">
							{{ __("Load a BOM Builder design to edit BOM cost configuration.") }}
						</div>
						<div v-else class="space-y-3 text-xs">
							<div class="space-y-1">
								<FormLabel :label="__('Rate Of Materials Based On')" />
								<Select
									:modelValue="builder.rm_cost_as_per || 'Valuation Rate'"
									:options="RM_COST_OPTIONS"
									:disabled="is_locked"
									@update:modelValue="(v) => { builder.rm_cost_as_per = v; on_rm_cost_change(); }"
								/>
							</div>
							<template v-if="builder.rm_cost_as_per === 'Price List'">
								<LinkField
									v-model="builder.buying_price_list"
									doctype="Price List"
									:label="__('Buying Price List')"
									:filters="{ buying: 1 }"
									:disabled="is_locked"
									@update:modelValue="on_price_list_change"
								/>
								<div class="grid grid-cols-2 gap-2">
									<FormControl
										type="text"
										:label="__('Price List Currency')"
										:modelValue="builder.price_list_currency || ''"
										:disabled="true"
									/>
									<FormControl
										type="number"
										:label="__('PL Exchange Rate')"
										v-model="builder.plc_conversion_rate"
										:disabled="is_locked"
										@update:modelValue="dirty = true"
									/>
								</div>
							</template>
							<div class="grid grid-cols-2 gap-2">
								<LinkField
									v-model="builder.currency"
									doctype="Currency"
									:label="__('Currency')"
									:disabled="is_locked"
									@update:modelValue="on_currency_change"
								/>
								<FormControl
									type="number"
									:label="__('Conversion Rate')"
									v-model="builder.conversion_rate"
									:disabled="is_locked"
									@update:modelValue="dirty = true"
								/>
							</div>
							<Checkbox
								v-model="builder.set_rate_of_sub_assembly_item_based_on_bom"
								:label="__('Set rate of sub-assembly item based on BOM')"
								:disabled="is_locked"
								@update:modelValue="dirty = true"
							/>
							<LinkField
								v-model="builder.warehouse"
								doctype="Warehouse"
								:label="__('Default Warehouse')"
								:disabled="is_locked"
								@update:modelValue="dirty = true"
							/>
							<FormControl
								type="number"
								:label="__('Production Quantity')"
								v-model="builder.quantity"
								:disabled="is_locked"
								@update:modelValue="dirty = true"
							/>

							<!-- Top-Level ERPNext BOM Settings -->
							<div class="space-y-2 border-t border-outline-gray-1 pt-2">
								<FormLabel :label="__('ERPNext BOM Settings')" />
								<div class="flex items-end gap-1.5">
									<div class="min-w-0 flex-1">
										<LinkField
											v-model="builder.routing"
											doctype="Routing"
											:label="__('Routing')"
											:disabled="is_locked"
											@update:modelValue="dirty = true"
										/>
									</div>
									<Button
										v-if="!is_locked && root_node"
										:label="__('Import Ops')"
										size="sm"
										@click="import_routing_operations(root_node)"
									/>
								</div>
								<LinkField
									v-model="builder.project"
									doctype="Project"
									:label="__('Project')"
									:disabled="is_locked"
									@update:modelValue="dirty = true"
								/>
								<div class="space-y-1">
									<FormLabel :label="__('Transfer Material Against')" />
									<Select
										:modelValue="builder.transfer_material_against || 'Work Order'"
										:options="TRANSFER_AGAINST_OPTIONS"
										:disabled="is_locked"
										@update:modelValue="(v) => { builder.transfer_material_against = v; dirty = true; }"
									/>
								</div>
								<div class="space-y-1">
									<FormLabel :label="__('Backflush Based On')" />
									<Select
										:modelValue="builder.backflush_based_on || ''"
										:options="BACKFLUSH_OPTIONS"
										:disabled="is_locked"
										@update:modelValue="(v) => { builder.backflush_based_on = v; dirty = true; }"
									/>
								</div>
								<Checkbox
									v-model="builder.is_phantom_bom"
									:label="__('Is Phantom BOM')"
									:disabled="is_locked"
									@update:modelValue="dirty = true"
								/>
								<Checkbox
									v-model="builder.allow_alternative_item"
									:label="__('Allow Alternative Item')"
									:disabled="is_locked"
									@update:modelValue="dirty = true"
								/>
								<Checkbox
									v-model="builder.fg_based_operating_cost"
									:label="__('FG Based Operating Cost')"
									:disabled="is_locked"
									@update:modelValue="dirty = true"
								/>
								<FormControl
									v-if="builder.fg_based_operating_cost"
									type="number"
									:label="__('Operating Cost Per BOM Qty')"
									v-model="builder.operating_cost_per_bom_quantity"
									:disabled="is_locked"
									@update:modelValue="dirty = true"
								/>
								<Checkbox
									v-model="builder.inspection_required"
									:label="__('Quality Inspection Required')"
									:disabled="is_locked"
									@update:modelValue="dirty = true"
								/>
								<LinkField
									v-if="builder.inspection_required"
									v-model="builder.quality_inspection_template"
									doctype="Quality Inspection Template"
									:label="__('Quality Inspection Template')"
									:disabled="is_locked"
									@update:modelValue="dirty = true"
								/>
								<Checkbox
									v-model="builder.show_in_website"
									:label="__('Show in Website')"
									:disabled="is_locked"
									@update:modelValue="dirty = true"
								/>
							</div>

							<Button
								v-if="!is_locked"
								:label="__('Apply & Recalculate Costs')"
								variant="solid"
								class="w-full"
								@click="save_design"
							/>
						</div>
					</template>

					<template v-else-if="drawer_tab === 'changes'">
						<div v-if="!builder" class="text-xs text-ink-gray-5">
							{{ __("Load a BOM Builder design to inspect revisions and approvals.") }}
						</div>
						<div v-else class="space-y-3 text-xs">
							<div class="space-y-1.5 rounded-lg border border-outline-gray-2 p-2.5">
								<div class="flex items-center justify-between">
									<span class="text-ink-gray-5">{{ __("Revision") }}</span>
									<Badge theme="gray" size="sm" :label="`Rev ${builder.version || 1}`" />
								</div>
								<div v-if="builder.previous_revision" class="flex items-center justify-between">
									<span class="text-ink-gray-5">{{ __("Previous Revision") }}</span>
									<Button
										:label="builder.previous_revision"
										variant="ghost"
										size="sm"
										@click="on_select_builder(builder.previous_revision)"
									/>
								</div>
								<div v-if="builder.approved_by" class="flex items-center justify-between">
									<span class="text-ink-gray-5">{{ __("Approved By") }}</span>
									<span class="font-medium text-ink-gray-8">{{ builder.approved_by }}</span>
								</div>
								<div v-if="builder.approved_on" class="flex items-center justify-between">
									<span class="text-ink-gray-5">{{ __("Approved On") }}</span>
									<span class="text-ink-gray-7">{{ builder.approved_on }}</span>
								</div>
							</div>

							<div v-if="builder.status === 'Generated'" class="pt-1">
								<Button
									:label="__('Create New Revision (Rev ' + ((builder.version || 1) + 1) + ')')"
									variant="solid"
									icon-left="lucide-git-branch"
									class="w-full"
									@click="create_revision"
								/>
							</div>

							<div class="space-y-1.5">
								<FormLabel :label="__('What Changed From Previous Revision')" />
								<div v-if="!revision_changes.length" class="text-ink-gray-5">
									{{ builder.previous_revision ? __("No differences detected yet.") : __("Initial revision (Rev 1).") }}
								</div>
								<ul v-else class="space-y-1">
									<li
										v-for="(line, idx) in revision_changes"
										:key="idx"
										class="rounded border border-outline-gray-2 bg-surface-gray-1 px-2 py-1.5 font-mono text-[11px] text-ink-gray-8"
									>
										{{ line }}
									</li>
								</ul>
							</div>
						</div>
					</template>
				</div>
			</div>
		</div>

		<!-- Bottom Collapsible Drawer (Materials / Cost breakdown / Checks / History) -->
		<div
			v-if="builder"
			class="flex shrink-0 flex-col border-t border-outline-gray-2 bg-surface-white transition-all"
			:class="bottom_open ? 'h-56' : 'h-10'"
			style="background-color: #ffffff; opacity: 1;"
		>
			<div class="flex h-10 shrink-0 items-center gap-2 border-b border-outline-gray-1 px-3">
				<div @click="bottom_open = true">
					<TabButtons v-model="bottom_tab" :options="BOTTOM_TABS" />
				</div>
				<div class="flex-1" />
				<div class="flex items-center">
					<Button
						:label="__('Export Excel')"
						variant="ghost"
						size="sm"
						icon-left="lucide-file-spreadsheet"
						:disabled="!consolidated.length"
						@click="export_materials_excel"
					/>
					<Dropdown :options="BOTTOM_EXPORT_ITEMS">
						<Button variant="ghost" size="sm" icon="lucide-chevron-down" />
					</Dropdown>
				</div>
				<Button
					variant="ghost"
					size="sm"
					:icon="bottom_open ? 'lucide-chevron-down' : 'lucide-chevron-up'"
					:title="bottom_open ? __('Minimize') : __('Expand')"
					@click="bottom_open = !bottom_open"
				/>
			</div>

			<div v-if="bottom_open" class="min-h-0 flex-1 overflow-auto text-xs">
				<!-- Materials Table -->
				<template v-if="bottom_tab === 'materials'">
					<div v-if="!consolidated.length" class="p-4 text-ink-gray-5">{{ __("No raw materials in this design yet.") }}</div>
					<table v-else class="w-full border-collapse">
						<thead class="sticky top-0 bg-surface-gray-1 text-left text-ink-gray-6" style="background-color: #f8f8f8;">
							<tr>
								<th class="border-b border-outline-gray-2 px-3 py-1.5 font-medium">{{ __("Item") }}</th>
								<th class="border-b border-outline-gray-2 px-3 py-1.5 font-medium">{{ __("Used in") }}</th>
								<th class="border-b border-outline-gray-2 px-3 py-1.5 text-right font-medium">{{ __("Needed") }}</th>
								<th class="border-b border-outline-gray-2 px-3 py-1.5 text-right font-medium">{{ __("In stock") }}</th>
								<th class="border-b border-outline-gray-2 px-3 py-1.5 text-right font-medium">{{ __("Short") }}</th>
								<th class="border-b border-outline-gray-2 px-3 py-1.5 text-right font-medium">{{ __("Rate") }}</th>
								<th class="border-b border-outline-gray-2 px-3 py-1.5 text-right font-medium">{{ __("Amount") }}</th>
								<th class="border-b border-outline-gray-2 px-3 py-1.5 font-medium">{{ __("Status") }}</th>
								<th class="border-b border-outline-gray-2 px-3 py-1.5 text-right font-medium" />
							</tr>
						</thead>
						<tbody>
							<tr
								v-for="m in consolidated"
								:key="`${m.item_code}-${m.warehouse}`"
								class="cursor-pointer border-b border-outline-gray-1 hover:bg-surface-gray-1"
								@click="material_used_in[m.item_code]?.node_ids?.[0] && jump_to_node(material_used_in[m.item_code].node_ids[0])"
							>
								<td class="px-3 py-1.5">
									<div class="font-medium text-ink-gray-9">{{ m.item_name || m.item_code }}</div>
									<div class="text-[11px] text-ink-gray-5">{{ m.item_code }}</div>
								</td>
								<td class="max-w-[220px] truncate px-3 py-1.5 text-ink-gray-7">
									{{ (material_used_in[m.item_code]?.labels || []).join(", ") || m.warehouse || "—" }}
								</td>
								<td class="px-3 py-1.5 text-right">{{ m.required_qty }} {{ m.stock_uom }}</td>
								<td class="px-3 py-1.5 text-right">{{ m.is_stock_item === 0 ? "—" : m.net_available_stock }}</td>
								<td class="px-3 py-1.5 text-right" :class="m.shortage_qty > 0 ? 'font-medium text-red-600' : 'text-ink-gray-6'">
									{{ m.is_stock_item === 0 ? "—" : (m.shortage_qty > 0 ? `${m.shortage_qty} ${m.stock_uom || ""}` : 0) }}
								</td>
								<td class="px-3 py-1.5 text-right">{{ format_curr(m.unit_price) }}</td>
								<td class="px-3 py-1.5 text-right font-medium">{{ format_curr(m.total_amount) }}</td>
								<td class="px-3 py-1.5">
									<Badge
										:theme="m.stock_status === 'Sufficient' ? 'green' : m.stock_status === 'Partial Availability' ? 'amber' : 'red'"
										size="sm"
										:label="m.stock_status === 'Shortage' ? __('Short') : m.stock_status === 'Sufficient' ? __('In Stock') : m.stock_status"
									/>
								</td>
								<td class="px-3 py-1.5 text-right" @click.stop>
									<Button
										v-if="m.shortage_qty > 0 && m.is_stock_item !== 0"
										size="sm"
										variant="ghost"
										:label="__('Request')"
										icon-left="lucide-shopping-cart"
										@click="create_material_request(m)"
									/>
								</td>
							</tr>
						</tbody>
					</table>
				</template>

				<!-- Cost Breakdown -->
				<template v-else-if="bottom_tab === 'cost'">
					<div class="grid h-full grid-cols-1 gap-4 p-3 sm:grid-cols-3">
						<div class="space-y-2 border-r border-outline-gray-1 pr-3">
							<div class="flex justify-between"><span>{{ __("Materials") }}</span><b>{{ format_curr(cost_breakdown.summary.materials_cost) }}</b></div>
							<div class="flex justify-between"><span>{{ __("Operations") }}</span><b>{{ format_curr(cost_breakdown.summary.operating_cost) }}</b></div>
							<div class="flex justify-between text-green-700"><span>{{ __("Recovered") }}</span><b>-{{ format_curr(cost_breakdown.summary.recovered_cost) }}</b></div>
							<Divider />
							<div class="flex justify-between font-semibold text-ink-gray-9">
								<span>{{ __("Batch Total") }}</span><span>{{ format_curr(cost_breakdown.summary.total_cost) }}</span>
							</div>
							<div class="flex justify-between text-ink-gray-7">
								<span>{{ __("Cost per unit") }}</span><b>{{ format_curr(cost_breakdown.summary.unit_cost) }}</b>
							</div>
						</div>
						<div class="overflow-auto sm:col-span-2">
							<table class="w-full border-collapse">
								<thead class="sticky top-0 bg-surface-gray-1 text-left text-ink-gray-6" style="background-color: #f8f8f8;">
									<tr>
										<th class="border-b border-outline-gray-2 px-2 py-1 font-medium">{{ __("Assembly") }}</th>
										<th class="border-b border-outline-gray-2 px-2 py-1 text-right font-medium">{{ __("Materials") }}</th>
										<th class="border-b border-outline-gray-2 px-2 py-1 text-right font-medium">{{ __("Operations") }}</th>
										<th class="border-b border-outline-gray-2 px-2 py-1 text-right font-medium">{{ __("Total") }}</th>
										<th class="border-b border-outline-gray-2 px-2 py-1 text-right font-medium">{{ __("/ Unit") }}</th>
									</tr>
								</thead>
								<tbody>
									<tr
										v-for="row in cost_breakdown.rows"
										:key="row.node_id"
										class="cursor-pointer border-b border-outline-gray-1 hover:bg-surface-gray-1"
										@click="jump_to_node(row.node_id)"
									>
										<td class="px-2 py-1 font-medium text-ink-gray-9">{{ row.name }}</td>
										<td class="px-2 py-1 text-right">{{ format_curr(row.materials_cost) }}</td>
										<td class="px-2 py-1 text-right">{{ format_curr(row.operating_cost) }}</td>
										<td class="px-2 py-1 text-right font-medium">{{ format_curr(row.total_cost) }}</td>
										<td class="px-2 py-1 text-right">{{ format_curr(row.unit_cost) }}</td>
									</tr>
								</tbody>
							</table>
						</div>
					</div>
				</template>

				<!-- Checks -->
				<template v-else-if="bottom_tab === 'checks'">
					<div class="flex items-center justify-between border-b border-outline-gray-1 px-3 py-1.5">
						<span class="text-ink-gray-6">{{ __("Live validation & stock readiness") }}</span>
						<div class="flex items-center gap-1.5">
							<Button v-if="!is_locked" size="sm" variant="subtle" :label="__('Run Validate')" icon-left="lucide-check-circle" @click="validate_design" />
							<Button v-if="builder.status === 'Validated'" size="sm" variant="solid" theme="blue" :label="__('Approve')" @click="approve_design" />
						</div>
					</div>
					<div v-if="!bottom_checks.length" class="p-4 text-green-700">
						{{ __("All checks pass. No missing fields or stock shortages.") }}
					</div>
					<div v-else class="divide-y divide-outline-gray-1">
						<div v-for="(chk, idx) in bottom_checks" :key="idx" class="flex items-center justify-between gap-3 px-3 py-1.5">
							<div class="flex items-center gap-2">
								<Badge :theme="chk.level === 'error' ? 'red' : 'amber'" size="sm" :label="chk.level === 'error' ? __('Error') : __('Warning')" />
								<span class="text-ink-gray-9">{{ chk.message }}</span>
							</div>
							<Button v-if="chk.node_id" size="sm" variant="ghost" :label="__('Go to card')" @click="jump_to_node(chk.node_id)" />
						</div>
					</div>
				</template>

				<!-- History -->
				<template v-else-if="bottom_tab === 'history'">
					<div class="space-y-2 p-3">
						<div class="flex flex-wrap items-center justify-between gap-2">
							<div class="flex flex-wrap items-center gap-2">
								<Badge theme="gray" size="sm" :label="`Rev ${builder.version || 1}`" />
								<span v-if="builder.previous_revision">
									{{ __("From") }}:
									<Button :label="builder.previous_revision" variant="ghost" size="sm" @click="on_select_builder(builder.previous_revision)" />
								</span>
								<span v-if="builder.approved_by">{{ __("Approved by") }} {{ builder.approved_by }}</span>
							</div>
							<Button v-if="builder.status === 'Generated'" size="sm" variant="subtle" icon-left="lucide-git-branch" :label="__('New Revision')" @click="create_revision" />
						</div>
						<div v-if="revision_changes.length" class="space-y-1">
							<div v-for="(line, i) in revision_changes" :key="`rc-${i}`" class="rounded bg-surface-gray-1 px-2 py-1 font-mono text-[11px] text-ink-gray-8">
								{{ line }}
							</div>
						</div>
						<div v-if="version_history.length" class="divide-y divide-outline-gray-1 rounded-lg border border-outline-gray-2">
							<div v-for="(vh, i) in version_history" :key="`vh-${i}`" class="flex items-center justify-between gap-2 px-2.5 py-1.5">
								<span class="text-ink-gray-9">{{ vh.what }}</span>
								<span class="text-[11px] text-ink-gray-5">{{ vh.who }} · {{ vh.when }}</span>
							</div>
						</div>
						<div v-else-if="!revision_changes.length" class="text-ink-gray-5">{{ __("No saved version history yet.") }}</div>
					</div>
				</template>
			</div>
		</div>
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
