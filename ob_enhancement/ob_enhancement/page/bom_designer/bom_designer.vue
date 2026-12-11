<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, provide, reactive, ref, watch } from "vue";
import {
	Alert,
	Avatar,
	Badge,
	Button,
	Dialog,
	Divider,
	Dropdown,
	FormControl,
	FormLabel,
	ItemListRow,
	Progress,
	Select,
	Switch,
	TabButtons,
	TextInput,
	Tooltip,
} from "frappe-ui";
import { List, ListCell, ListHeader, ListHeaderCell, ListRow, ListRows } from "frappe-ui/list";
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
const cad_resolved_parts = ref([]);
const dirty = ref(false);
const saving = ref(false);
const gen_progress = ref(null);

const top_strip_open = ref(true);
const bottom_open = ref(false);
const bottom_tab = ref("materials");
const bottom_height = ref(210);
const bottom_maximized = ref(false);
const mat_filter = ref("all");
const mat_search = ref("");

const last_validation = ref(null);
const version_history = ref([]);
const session_history = ref([]);

const left_open = ref(false);
const right_open = ref(true);
const viewport_width = ref(typeof window !== "undefined" ? window.innerWidth : 1280);
const is_mobile = computed(() => viewport_width.value < 1024);
const insp_tab = ref("details");
const manual_price_enabled = ref(false);

const import_design_open = ref(false);
const import_design_url = ref("");
const import_replace_tree = ref(true);
const importing_design = ref(false);

const missing_items_open = ref(false);
const missing_items_loading = ref(false);
const missing_items_saving = ref(false);
const missing_items_group = ref("");
const missing_items_uom = ref("Nos");
const missing_items_rows = ref([]);
const updating_cost = ref(false);

const wo_dialog_open = ref(false);
const wo_creating = ref(false);
const wo_draft = reactive({
	bom_no: "",
	item: "",
	template_item: "",
	has_variants: false,
	track_semi_finished_goods: false,
	qty: 1,
	use_multi_level_bom: true,
	company: "",
	project: "",
	source_warehouse: "",
	fg_warehouse: "",
});

function toggle_left_panel() {
	left_open.value = !left_open.value;
	if (left_open.value && is_mobile.value) right_open.value = false;
}

function toggle_right_panel() {
	right_open.value = !right_open.value;
	if (right_open.value && is_mobile.value) left_open.value = false;
}

function on_window_resize() {
	if (typeof window !== "undefined") viewport_width.value = window.innerWidth;
}

const settings_open = ref(false);
const default_submit_boms = ref(false);
const settings_sections = reactive({
	costing: true,
	production: false,
	generation: false,
	currency: false,
});
const settings_draft = reactive({
	rm_cost_as_per: "Valuation Rate",
	buying_price_list: "",
	price_list_currency: "",
	plc_conversion_rate: 1,
	warehouse: "",
	target_warehouse: "",
	quantity: 1,
	set_rate_of_sub_assembly_item_based_on_bom: true,
	set_rate_based_on_warehouse: false,
	transfer_material_against: "Work Order",
	backflush_based_on: "",
	inspection_required: false,
	quality_inspection_template: "",
	allow_alternative_item: false,
	is_phantom_bom: false,
	is_active: true,
	is_default: true,
	track_semi_finished_goods: false,
	process_loss_percentage: 0,
	fg_based_operating_cost: false,
	operating_cost_per_bom_quantity: 0,
	routing: "",
	project: "",
	allow_shortage_override: false,
	submit_on_generate: false,
	notes: "",
	currency: "",
	conversion_rate: 1,
	show_in_website: false,
	website_image: "",
	show_items: false,
	show_operations: false,
	web_long_description: "",
});

// Undo / Redo snapshot stack
const MAX_HISTORY = 40;
const undo_stack = ref([]);
const redo_stack = ref([]);
let last_stable_snapshot = null;
let last_coalesce_key = "";
let last_coalesce_ts = 0;

const can_undo = computed(() => undo_stack.value.length > 0);
const can_redo = computed(() => redo_stack.value.length > 0);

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

const NODE_META = {
	"Finished Good": { icon: "lucide-package", tile: "bg-surface-gray-9 text-white", badge: "gray", label: "Finished Good" },
	"Sub-BOM": { icon: "lucide-layers", tile: "bg-surface-violet-2 text-ink-violet-7", badge: "violet", label: "Sub-Assembly" },
	Operation: { icon: "lucide-cog", tile: "bg-surface-blue-2 text-ink-blue-7", badge: "blue", label: "Operation" },
	"Raw Material": { icon: "lucide-box", tile: "bg-surface-gray-2 text-ink-gray-7", badge: "gray", label: "Material" },
	"Co-Product": { icon: "lucide-git-fork", tile: "bg-surface-teal-2 text-ink-teal-7", badge: "green", label: "Co-Product" },
	"By-Product": { icon: "lucide-recycle", tile: "bg-surface-amber-2 text-ink-amber-7", badge: "amber", label: "By-Product" },
	Scrap: { icon: "lucide-trash-2", tile: "bg-surface-red-2 text-ink-red-7", badge: "red", label: "Scrap" },
	"Additional Finished Good": { icon: "lucide-sparkles", tile: "bg-surface-green-2 text-ink-green-7", badge: "green", label: "Additional Finished Good" },
};

const open_sections = reactive({
	basics: true,
	operations: true,
	unlinked_mats: true,
	outputs: true,
	prod_rules: false,
	sourcing: false,
	op_main: true,
	op_where: true,
	op_cost: true,
	op_sfg: true,
	op_flags: false,
	op_mats: true,
	mat_price: true,
	mat_stock: true,
	mat_flags: false,
	mat_price: true,
	mat_stock: true,
	sec_output: true,
	sec_value: true,
	cad: false,
});

function toggle_section(key) {
	open_sections[key] = !open_sections[key];
}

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
const selected_palette_key = ref(null);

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
	by_product: { node_type: "By-Product", theme: "amber" },
	scrap: { node_type: "Scrap", theme: "red" },
	additional_fg: { node_type: "Additional Finished Good", theme: "green" },
};
const is_leaf_type = (t) => ["Raw Material", ...SECONDARY_TYPES].includes(t);
const is_secondary_type = (t) => SECONDARY_TYPES.includes(t);
const SECONDARY_TAB_OPTIONS = [
	{ value: "Co-Product", label: __("Co-Product") },
	{ value: "By-Product", label: __("By-Product") },
	{ value: "Scrap", label: __("Scrap") },
	{ value: "Additional Finished Good", label: __("Extra FG") },
];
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

const SUB_TRANSFER_OPTIONS = [
	{ value: "", label: __("Same as design") },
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
			badge_theme: "blue",
			payload: { kind: "catalog", node_type: "Operation", operation: op.name, workstation: op.workstation || "", node_label: op.name, label: op.name },
		}));
	}
	if (palette_category.value === "sub_bom") {
		const blank = {
			key: "blank_sub_bom",
			title: `+ ${__("Blank Sub-BOM")}`,
			subtitle: __("Drag or click to nest a Sub-BOM"),
			badge: __("Sub-BOM"),
			badge_theme: "violet",
			payload: { kind: "catalog", node_type: "Sub-BOM", node_label: "New Sub-BOM", label: "New Sub-BOM" },
		};
		const list =
			sub_bom_filter.value === "boms"
				? catalog.boms.map((b) => ({
						key: `bom:${b.name}`,
						title: b.item_name || b.item,
						subtitle: b.name,
						image: b.image || "",
						badge: b.uom || __("BOM"),
						badge_theme: "violet",
						payload: { kind: "catalog", node_type: "Sub-BOM", item_code: b.item, item_name: b.item_name || b.item, image: b.image || "", uom: b.uom || "", node_label: b.item_name || b.item, label: b.name },
					}))
				: catalog.items.map((it) => ({
						key: `sub_item:${it.item_code}`,
						title: it.item_name || it.item_code,
						subtitle: it.item_code,
						image: it.image || "",
						badge: it.default_bom ? `${it.stock_uom} · BOM` : it.stock_uom || __("Item"),
						badge_theme: "violet",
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
const selected_children = computed(() => (selected_node.value ? children_map.value[selected_node.value.node_id] || [] : []));
const selected_operations = computed(() =>
	selected_children.value
		.filter((c) => c.node_type === "Operation")
		.sort((a, b) => (Number(a.sequence_id) || 0) - (Number(b.sequence_id) || 0)),
);
const selected_unlinked_materials = computed(() =>
	selected_children.value.filter((c) => c.node_type === "Raw Material" || c.node_type === "Sub-BOM"),
);
const selected_outputs = computed(() => selected_children.value.filter((c) => is_secondary_type(c.node_type)));

const selected_subtitle = computed(() => {
	const n = selected_node.value;
	if (!n) return "";
	if (n.node_type === "Operation") {
		const p = nodes_by_id.value[n.parent_node];
		const pname = p ? p.node_label || p.item_name || p.item_code || p.node_id : __("Design");
		return n.sequence_id ? __("Operation {0} in {1}", [n.sequence_id, pname]) : __("Operation in {0}", [pname]);
	}
	if (is_secondary_type(n.node_type)) {
		const p = nodes_by_id.value[n.parent_node];
		const pname = p ? p.node_label || p.item_name || p.item_code || p.node_id : __("Design");
		return __("Output of {0}", [pname]);
	}
	return n.item_code || __("No item selected");
});

const insp_tabs_for_node = computed(() => {
	const t = selected_node.value?.node_type;
	if (t === "Sub-BOM") {
		return [
			{ value: "details", label: __("Details") },
			{ value: "stock", label: __("Stock") },
			{ value: "cost", label: __("Cost") },
		];
	}
	if (t === "Raw Material") {
		return [
			{ value: "details", label: __("Details") },
			{ value: "stock", label: __("Stock") },
			{ value: "where_used", label: __("Where used") },
		];
	}
	return [];
});

const cad_file_display_name = computed(() => {
	const url = builder.value?.cad_file || "";
	return url ? decodeURIComponent(url.split("/").pop() || url) : "";
});

const cad_parts_for_selected = computed(() => {
	const n = selected_node.value;
	if (!n || n.node_type === "Operation") return [];
	if (cad_resolved_parts.value.length) {
		if (n.node_type === "Finished Good") return cad_resolved_parts.value;
		return cad_resolved_parts.value.filter(
			(p) =>
				p.linked_node &&
				nodes_by_id.value[p.linked_node.node_id] &&
				(p.linked_node.node_id === n.node_id || (n.item_code && p.linked_node.item_code === n.item_code)),
		);
	}
	try {
		const map = builder.value?.cad_mapping_json ? JSON.parse(builder.value.cad_mapping_json) : {};
		return Object.entries(map)
			.filter(([, nid]) => nid && nid !== "__unlinked__" && (n.node_type === "Finished Good" || nid === n.node_id))
			.map(([name]) => ({ id: name, name, score: 100 }));
	} catch (_) {
		return [];
	}
});

// Undo / Redo Snapshot Helpers
const EDITABLE_BUILDER_KEYS = [
	"warehouse",
	"target_warehouse",
	"quantity",
	"currency",
	"conversion_rate",
	"rm_cost_as_per",
	"buying_price_list",
	"price_list_currency",
	"plc_conversion_rate",
	"set_rate_of_sub_assembly_item_based_on_bom",
	"set_rate_based_on_warehouse",
	"routing",
	"project",
	"is_phantom_bom",
	"is_active",
	"is_default",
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
	"allow_shortage_override",
	"notes",
];

function take_snapshot() {
	const b = builder.value || {};
	const cfg = {};
	for (const k of EDITABLE_BUILDER_KEYS) cfg[k] = b[k];
	return {
		nodes: JSON.parse(JSON.stringify(nodes.value || [])),
		builder_cfg: JSON.parse(JSON.stringify(cfg)),
		selected_id: selected_id.value,
	};
}

function add_session_log(what, badge = null, theme = "gray") {
	const now = new Date();
	const hh = String(now.getHours()).padStart(2, "0");
	const mm = String(now.getMinutes()).padStart(2, "0");
	session_history.value.unshift({
		when: `${__("Today")} ${hh}:${mm}`,
		who: frappe?.session?.user_fullname || frappe?.session?.user || __("You"),
		what,
		badge,
		theme,
	});
	if (session_history.value.length > 30) session_history.value.pop();
}

function commit_history(label) {
	if (!last_stable_snapshot) {
		last_stable_snapshot = take_snapshot();
		return;
	}
	undo_stack.value.push({ label, snapshot: last_stable_snapshot });
	if (undo_stack.value.length > MAX_HISTORY) undo_stack.value.shift();
	redo_stack.value = [];
	last_stable_snapshot = take_snapshot();
	last_coalesce_key = "";
	last_coalesce_ts = 0;
	if (label) add_session_log(label);
}

function mark_field_edit(coalesce_key, label) {
	dirty.value = true;
	const now = Date.now();
	if (last_coalesce_key === coalesce_key && now - last_coalesce_ts < 1200) {
		last_stable_snapshot = take_snapshot();
		last_coalesce_ts = now;
		return;
	}
	if (last_stable_snapshot) {
		undo_stack.value.push({ label, snapshot: last_stable_snapshot });
		if (undo_stack.value.length > MAX_HISTORY) undo_stack.value.shift();
		redo_stack.value = [];
	}
	last_stable_snapshot = take_snapshot();
	last_coalesce_key = coalesce_key;
	last_coalesce_ts = now;
	if (label) add_session_log(label);
}

function restore_snapshot(snap) {
	if (!snap) return;
	nodes.value = JSON.parse(JSON.stringify(snap.nodes || []));
	if (builder.value && snap.builder_cfg) {
		Object.assign(builder.value, JSON.parse(JSON.stringify(snap.builder_cfg)));
	}
	if (snap.selected_id && nodes_by_id.value[snap.selected_id]) {
		selected_id.value = snap.selected_id;
	} else {
		selected_id.value = root_node.value?.node_id || null;
	}
	for (const n of nodes.value) {
		if (!n.is_collapsed) expanded.add(n.node_id);
	}
	dirty.value = true;
	last_stable_snapshot = take_snapshot();
	last_coalesce_key = "";
}

function undo() {
	if (!can_undo.value || is_locked.value) return;
	const entry = undo_stack.value.pop();
	redo_stack.value.push({ label: entry.label, snapshot: take_snapshot() });
	restore_snapshot(entry.snapshot);
	add_session_log(__("Undid: {0}", [entry.label || __("change")]));
	frappe.show_alert({ message: __("Undone: {0}", [entry.label || __("last edit")]), indicator: "blue" });
}

function redo() {
	if (!can_redo.value || is_locked.value) return;
	const entry = redo_stack.value.pop();
	undo_stack.value.push({ label: entry.label, snapshot: take_snapshot() });
	restore_snapshot(entry.snapshot);
	add_session_log(__("Redid: {0}", [entry.label || __("change")]));
	frappe.show_alert({ message: __("Redone: {0}", [entry.label || __("edit")]), indicator: "blue" });
}

function set_node_prop(node, prop, value, label) {
	if (!node || is_locked.value) return;
	node[prop] = value;
	dirty.value = true;
	commit_history(label || __("Updated {0}", [node.node_label || node.node_id]));
}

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
	else if (step_key === "Generated" && (builder.value?.status === "Approved" || builder.value?.status === "Failed")) {
		generate_boms(default_submit_boms.value);
	}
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
		const label = p ? p.node_label || p.item_name || p.operation || p.item_code || p.node_id : __("Design");
		const entry = (map[n.item_code] = map[n.item_code] || { labels: [], node_ids: [] });
		if (!entry.labels.includes(label)) entry.labels.push(label);
		entry.node_ids.push(n.node_id);
	}
	return map;
});

function compute_container_cost(container) {
	const bqty = Number(builder.value?.quantity) || 1;
	const rows = [];
	const rollup = (node) => {
		let mats = 0;
		let ops = 0;
		let rec = 0;
		const queue = [...(children_map.value[node.node_id] || [])];
		while (queue.length) {
			const c = queue.shift();
			if (c.exclude_from_bom) continue;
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
		if (node.node_type === "Finished Good" && builder.value?.fg_based_operating_cost && ops === 0) {
			ops = (Number(builder.value?.operating_cost_per_bom_quantity) || 0) * (Number(node.qty) || bqty);
		}
		const total = Math.max(0, mats + ops - rec);
		const qty = Number(node.qty) || 1;
		const loss_pct = Math.min(
			99.9,
			Math.max(0, Number((node.node_type === "Finished Good" ? builder.value?.process_loss_percentage : node.process_loss_percentage) || 0)),
		);
		const net_qty = Math.max(0.0001, qty * (1 - loss_pct / 100));
		const row = {
			node_id: node.node_id,
			node_type: node.node_type,
			qty,
			uom: node.uom || "",
			name: node.item_name || node.node_label || node.item_code || node.node_id,
			materials_cost: Number(mats.toFixed(2)),
			operating_cost: Number(ops.toFixed(2)),
			recovered_cost: Number(rec.toFixed(2)),
			total_cost: Number(total.toFixed(2)),
			unit_cost: Number((total / net_qty).toFixed(2)),
		};
		rows.push(row);
		return row;
	};
	const summary = container ? rollup(container) : { materials_cost: 0, operating_cost: 0, recovered_cost: 0, total_cost: 0, unit_cost: 0 };
	return { summary, rows };
}

const cost_breakdown = computed(() => {
	const res = compute_container_cost(root_node.value);
	const base = Math.max(res.summary.total_cost, 0.01);
	return {
		summary: res.summary,
		rows: res.rows.map((r) => ({
			...r,
			share_pct: Math.min(100, Math.round((r.total_cost / base) * 100)),
		})),
	};
});

const cost_bar_shares = computed(() => {
	const s = cost_breakdown.value.summary;
	const gross = Math.max(0.01, (s.materials_cost || 0) + (s.operating_cost || 0));
	return {
		mat_pct: Math.round(((s.materials_cost || 0) / gross) * 100),
		op_pct: Math.round(((s.operating_cost || 0) / gross) * 100),
	};
});

const selected_sub_cost = computed(() => {
	if (selected_node.value?.node_type !== "Sub-BOM") return null;
	return compute_container_cost(selected_node.value);
});

const where_used_nodes = computed(() => {
	const n = selected_node.value;
	if (!n?.item_code) return [];
	return nodes.value
		.filter((row) => row.item_code === n.item_code && row.node_type !== "Finished Good")
		.map((row) => {
			const p = nodes_by_id.value[row.parent_node];
			return {
				node_id: row.node_id,
				node_type: row.node_type,
				qty: row.qty,
				uom: row.uom || "",
				amount: (Number(row.qty) || 0) * (Number(row.unit_price ?? row.rate) || 0),
				parent_label: p ? p.node_label || p.item_name || p.operation || p.node_id : __("Design"),
			};
		});
});

const bottom_checks = computed(() => {
	const items = [];
	if (last_validation.value) {
		for (const msg of last_validation.value.errors || []) items.push({ level: "error", message: msg, node_id: null });
		for (const msg of last_validation.value.warnings || []) items.push({ level: "warn", message: msg, node_id: null });
	}
	for (const n of nodes.value) {
		if (n.exclude_from_bom) continue;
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

const bottom_error_count = computed(() => bottom_checks.value.filter((c) => c.level === "error").length);

const open_bottom_drawer = () => {
	bottom_open.value = true;
};

const BOTTOM_TABS = computed(() =>
	[
		{ value: "materials", label: __("Materials"), iconLeft: "lucide-boxes" },
		{ value: "cost", label: __("Cost breakdown"), iconLeft: "lucide-pie-chart" },
		{ value: "checks", label: __("Checks"), iconLeft: "lucide-list-checks" },
		{ value: "history", label: __("History"), iconLeft: "lucide-history" },
	].map((tab) => ({ ...tab, onClick: open_bottom_drawer })),
);

const MAT_FILTER_OPTIONS = computed(() => [
	{ value: "all", label: `${__("All")} (${consolidated.value.length})` },
	{ value: "short", label: `${__("Short")} (${top_kpis.value.short_cnt})` },
	{ value: "ok", label: `${__("In Stock")} (${Math.max(0, consolidated.value.length - top_kpis.value.short_cnt)})` },
]);

const filtered_consolidated = computed(() => {
	const q = mat_search.value.trim().toLowerCase();
	return consolidated.value.filter((m) => {
		if (mat_filter.value === "short" && !(m.shortage_qty > 0 && m.is_stock_item !== 0)) return false;
		if (mat_filter.value === "ok" && m.shortage_qty > 0 && m.is_stock_item !== 0) return false;
		if (!q) return true;
		const used = (material_used_in.value[m.item_code]?.labels || []).join(" ").toLowerCase();
		return (
			(m.item_code || "").toLowerCase().includes(q) ||
			(m.item_name || "").toLowerCase().includes(q) ||
			used.includes(q)
		);
	});
});

function list_col_width(values, header_label = "", min_px = 80) {
	const max_len = Math.max(
		String(header_label || "").length,
		...values.map((v) => String(v ?? "").length),
	);
	return `${Math.max(min_px, max_len * 8 + 16)}px`;
}

const materials_list_columns = computed(() => {
	const rows = filtered_consolidated.value;
	return [
		"minmax(180px,1.5fr)",
		"minmax(130px,1.2fr)",
		list_col_width(rows.map((m) => `${m.required_qty} ${m.stock_uom || ""}`), __("Needed"), 84),
		list_col_width(rows.map((m) => (m.is_stock_item === 0 ? "—" : m.net_available_stock)), __("In stock"), 76),
		list_col_width(rows.map((m) => (m.shortage_qty > 0 && m.is_stock_item !== 0 ? `${m.shortage_qty} ${m.stock_uom || ""}` : 0)), __("Short"), 80),
		list_col_width(rows.map((m) => format_curr(m.unit_price)), __("Rate"), 88),
		list_col_width(rows.map((m) => format_curr(m.total_amount)), __("Amount"), 96),
		"5.5rem",
		"5.5rem",
	];
});

const cost_list_columns = computed(() => {
	const rows = cost_breakdown.value.rows;
	return [
		"minmax(180px,1.4fr)",
		list_col_width(rows.map((r) => `${r.qty} ${r.uom || ""}`), __("Qty"), 72),
		list_col_width(rows.map((r) => format_curr(r.materials_cost)), __("Materials"), 92),
		list_col_width(rows.map((r) => format_curr(r.operating_cost)), __("Operations"), 92),
		list_col_width(rows.map((r) => (r.recovered_cost ? `-${format_curr(r.recovered_cost)}` : "—")), __("Recovered"), 92),
		list_col_width(rows.map((r) => format_curr(r.total_cost)), __("Total"), 96),
		list_col_width(rows.map((r) => format_curr(r.unit_cost)), __("Per unit"), 92),
		"6.5rem",
	];
});

const consolidated_total_amount = computed(() =>
	filtered_consolidated.value.reduce((s, m) => s + (Number(m.total_amount) || 0), 0),
);

const combined_history_rows = computed(() => {
	const rows = [...session_history.value];
	const b = builder.value;
	if (b) {
		if (b.status === "Generated" && b.generated_bom) {
			rows.push({
				when: frappe.datetime?.str_to_user?.(b.modified) || __("Current"),
				who: b.modified_by || b.owner || __("System"),
				what: __("Generated {0}", [b.generated_bom]),
				badge: __("Generated"),
				theme: "green",
			});
		}
		if (b.approved_by) {
			rows.push({
				when: frappe.datetime?.str_to_user?.(b.approved_on) || __("Approved"),
				who: b.approved_by,
				what: __("Ready for BOM generation"),
				badge: __("Approved"),
				theme: "blue",
			});
		}
		if (["Validated", "Approved", "Generated"].includes(b.status)) {
			rows.push({
				when: frappe.datetime?.str_to_user?.(b.modified) || __("Recent"),
				who: b.modified_by || b.owner || __("Administrator"),
				what: top_kpis.value.short_cnt
					? __("No errors, {0} stock warnings", [top_kpis.value.short_cnt])
					: __("No errors or stock warnings"),
				badge: __("Validated"),
				theme: "green",
			});
		}
	}
	for (const vh of version_history.value) {
		rows.push({ when: vh.when, who: vh.who, what: vh.what, badge: null, theme: "gray" });
	}
	if (b && !rows.length) {
		rows.push({
			when: frappe.datetime?.str_to_user?.(b.creation) || __("Initial"),
			who: b.owner || __("Administrator"),
			what: __("Created Rev {0} with {1} cards", [b.version || 1, nodes.value.length]),
			badge: b.status || __("Draft"),
			theme: STATUS_THEMES[b.status] || "gray",
		});
	}
	return rows.map((r, i) => ({ ...r, id: `h_${i}` }));
});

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

async function create_work_order(target_node = null) {
	const b = builder.value;
	const bom_no = target_node?.generated_bom || b?.generated_bom;
	if (!bom_no) {
		frappe.show_alert({ message: __("Generate a BOM first before creating a Work Order."), indicator: "orange" });
		return;
	}
	const r = await frappe.db.get_value("BOM", bom_no, [
		"docstatus",
		"item",
		"quantity",
		"company",
		"project",
		"is_phantom_bom",
		"has_variants",
		"track_semi_finished_goods",
		"default_source_warehouse",
		"default_target_warehouse",
	]);
	const bom_info = r?.message;
	if (!bom_info) {
		frappe.show_alert({ message: __("BOM {0} was not found.", [bom_no]), indicator: "red" });
		return;
	}
	if (Number(bom_info.is_phantom_bom)) {
		frappe.msgprint({
			title: __("Phantom BOM"),
			indicator: "orange",
			message: __("Phantom BOM {0} cannot be used directly to create a Work Order.", [bom_no]),
		});
		return;
	}
	if (Number(bom_info.docstatus) !== 1) {
		frappe.msgprint({
			title: __("BOM Not Submitted"),
			indicator: "orange",
			message: __("Work Orders require a submitted BOM. Submit {0} (or use Generate & Submit) first.", [bom_no]),
			primary_action: {
				label: __("Open BOM"),
				action: () => window.open(`/app/bom/${encodeURIComponent(bom_no)}`, "_blank"),
			},
		});
		return;
	}
	const track_sfg = Boolean(Number(bom_info.track_semi_finished_goods));
	Object.assign(wo_draft, {
		bom_no,
		template_item: bom_info.item || target_node?.item_code || b?.finished_good || "",
		item: Number(bom_info.has_variants) ? "" : (bom_info.item || target_node?.item_code || b?.finished_good || ""),
		has_variants: Boolean(Number(bom_info.has_variants)),
		track_semi_finished_goods: track_sfg,
		qty: Number(target_node?.qty ?? bom_info.quantity ?? b?.quantity) || 1,
		use_multi_level_bom: !track_sfg,
		company: bom_info.company || b?.company || "",
		project: target_node?.project || bom_info.project || b?.project || "",
		source_warehouse: target_node?.warehouse || bom_info.default_source_warehouse || b?.warehouse || "",
		fg_warehouse: target_node?.target_warehouse || bom_info.default_target_warehouse || b?.target_warehouse || b?.warehouse || "",
	});
	wo_dialog_open.value = true;
}

let pending_wo_route = null;
let pending_wo_timer = null;

function flush_wo_route() {
	if (pending_wo_timer) {
		clearTimeout(pending_wo_timer);
		pending_wo_timer = null;
	}
	if (pending_wo_route) {
		const route = pending_wo_route;
		pending_wo_route = null;
		frappe.route_options = null;
		frappe.set_route(...route);
	}
}

function on_wo_dialog_after_leave() {
	flush_wo_route();
}

async function submit_create_work_order() {
	if (wo_creating.value) return;
	if (!wo_draft.item) {
		frappe.show_alert({ message: __("Select a Variant Item first."), indicator: "orange" });
		return;
	}
	if (!(Number(wo_draft.qty) > 0)) {
		frappe.show_alert({ message: __("Qty To Manufacture must be greater than 0."), indicator: "orange" });
		return;
	}
	wo_creating.value = true;
	try {
		const res = await frappe.xcall("erpnext.manufacturing.doctype.work_order.work_order.make_work_order", {
			bom_no: wo_draft.bom_no,
			item: wo_draft.item,
			qty: Number(wo_draft.qty) || 1,
			...(wo_draft.company ? { company: wo_draft.company } : {}),
			...(wo_draft.project ? { project: wo_draft.project } : {}),
			use_multi_level_bom: wo_draft.track_semi_finished_goods ? false : Boolean(wo_draft.use_multi_level_bom),
		});
		if (res) {
			const doc = frappe.model.sync(res)[0];
			if (!doc.source_warehouse && wo_draft.source_warehouse) doc.source_warehouse = wo_draft.source_warehouse;
			if (!doc.fg_warehouse && wo_draft.fg_warehouse) doc.fg_warehouse = wo_draft.fg_warehouse;
			wo_creating.value = false;
			pending_wo_route = ["Form", doc.doctype, doc.name];
			wo_dialog_open.value = false;
			pending_wo_timer = setTimeout(flush_wo_route, 180);
		}
	} finally {
		wo_creating.value = false;
	}
}

function open_bom_explorer(bom_no = null) {
	const bom = bom_no || builder.value?.generated_bom;
	if (!bom) return;
	frappe.route_options = { bom };
	frappe.set_route("Tree", "BOM");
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

const builder_options = computed(() =>
	builders.value.map((b) => ({
		label: `${b.title || b.finished_good} · Rev ${b.version || 1} (${b.name})`,
		value: b.name,
	})),
);

function format_curr(val) {
	return window.format_currency ? window.format_currency(val || 0, builder.value?.currency) : `${val || 0}`;
}

function per_box_text(node) {
	const bqty = Number(builder.value?.quantity) || 1;
	const qty = Number(node?.qty) || 0;
	const per = Number((qty / bqty).toFixed(4));
	const unit_label = root_node.value?.uom || __("unit");
	return `${per} ${node?.uom || ""} ${__("per")} ${unit_label}`.trim();
}

function get_node_amount(node) {
	if (!node) return 0;
	if (node.node_type === "Operation") return Number(node.operating_cost) || 0;
	return (Number(node.qty) || 0) * (Number(node.unit_price ?? (node.rate > 0 ? node.rate : 0)) || 0);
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

async function refresh_builder_state(name = builder_name.value) {
	if (!name) return;
	const res = await frappe.xcall(`${API}.get_enriched_graph`, { builder_name: name });
	if (!res) return;
	builder.value = res.builder;
	nodes.value = res.nodes || [];
	consolidated.value = res.consolidated_materials || [];
	node_seq = nodes.value.length + 1;
	dirty.value = false;
	for (const n of nodes.value) {
		if (!n.is_collapsed) expanded.add(n.node_id);
	}
	if (!selected_id.value || !nodes_by_id.value[selected_id.value]) {
		selected_id.value = root_node.value?.node_id || null;
	}
	manual_price_enabled.value = Number(selected_node.value?.rate) > 0;
	last_stable_snapshot = take_snapshot();
	load_version_history(name);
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
	if (switched) {
		last_validation.value = null;
		undo_stack.value = [];
		redo_stack.value = [];
		session_history.value = [];
		cad_resolved_parts.value = [];
	}
	expanded.clear();
	ops_expanded.clear();
	for (const n of nodes.value) {
		if (!n.is_collapsed) expanded.add(n.node_id);
	}
	if (switched || !selected_id.value || !nodes_by_id.value[selected_id.value]) {
		selected_id.value = root_node.value?.node_id || null;
	}
	if (switched) cad_view_mode.value = builder.value?.cad_file ? "split" : "tree";
	manual_price_enabled.value = Number(selected_node.value?.rate) > 0;
	last_stable_snapshot = take_snapshot();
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
	if (!is_locked.value) dirty.value = true;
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
	insp_tab.value = "details";
	right_open.value = true;
	if (is_mobile.value) left_open.value = false;
	const node = nodes_by_id.value[id];
	manual_price_enabled.value = Number(node?.rate) > 0;
	if (node?.node_type === "Raw Material" && node.item_code && !node.rate_basis) {
		refresh_node_rate_and_stock(node);
	}
}

const selected_op_container = computed(() => {
	let cur = selected_node.value;
	if (!cur || cur.node_type !== "Operation") return null;
	cur = nodes_by_id.value[cur.parent_node];
	while (cur) {
		if (cur.node_type === "Finished Good" || cur.node_type === "Sub-BOM") return cur;
		cur = nodes_by_id.value[cur.parent_node];
	}
	return null;
});

const selected_op_tracks_sfg = computed(() => {
	const c = selected_op_container.value;
	if (!c) return Boolean(builder.value?.track_semi_finished_goods);
	return Boolean(c.node_type === "Finished Good" ? builder.value?.track_semi_finished_goods : c.track_semi_finished_goods);
});

function add_child(parent, node_type, preset = {}) {
	if (is_locked.value) return;
	const id = `n_${Date.now().toString(36)}_${node_seq++}_${Math.random().toString(36).slice(2, 5)}`;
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
		time_in_mins: Number(preset.time_in_mins || 0),
		operating_cost: Number(preset.operating_cost || 0),
		include_item_in_manufacturing: 1,
		is_phantom_item: 0,
		exclude_from_bom: 0,
		is_active: 1,
		is_default: 1,
		fixed_time: 0,
		batch_size: 1,
		finished_good_qty: 1,
		process_loss_percentage: 0,
		is_collapsed: 0,
		is_expanded_details: 0,
		stock_status: "Sufficient",
	};
	if (parent.node_type !== "Operation") expanded.add(parent.node_id);
	if (node_type === "Operation") {
		ops_expanded.add(parent.node_id);
		ops_expanded.add(id);
	}
	parent.is_collapsed = 0;
	nodes.value.push(new_node);
	selected_id.value = id;
	insp_tab.value = "details";
	manual_price_enabled.value = Number(new_node.rate) > 0;
	dirty.value = true;
	if (!preset.skip_history) {
		commit_history(__("Added {0}", [new_node.node_label]));
	}
	if (new_node.item_code && new_node.node_type !== "Operation") {
		refresh_node_rate_and_stock(nodes_by_id.value[id]);
	} else if (new_node.node_type === "Operation" && new_node.workstation) {
		on_workstation_change(nodes_by_id.value[id]);
	}
}

function duplicate_node(node) {
	if (!node || node.node_type === "Finished Good" || is_locked.value) return;
	const clones = [];
	const id_map = {};
	const collect = (cur, parent_id, is_root_clone) => {
		const new_id = `n_${Date.now().toString(36)}_${node_seq++}`;
		id_map[cur.node_id] = new_id;
		const copy = JSON.parse(JSON.stringify(cur));
		copy.node_id = new_id;
		copy.parent_node = parent_id;
		copy.generated_bom = "";
		copy.last_generated_hash = "";
		if (is_root_clone) {
			copy.node_label = `${cur.node_label || cur.item_name || cur.operation || cur.node_id} (${__("Copy")})`;
		}
		clones.push(copy);
		if (cur.node_type === "Operation") ops_expanded.add(new_id);
		if (!cur.is_collapsed) expanded.add(new_id);
		for (const c of children_map.value[cur.node_id] || []) {
			collect(c, new_id, false);
		}
	};
	collect(node, node.parent_node, true);
	nodes.value.push(...clones);
	selected_id.value = clones[0].node_id;
	dirty.value = true;
	commit_history(__("Duplicated {0}", [node.node_label || node.node_id]));
}

function delete_node(node) {
	if (!node || node.node_type === "Finished Good" || is_locked.value) return;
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
		commit_history(__("Removed {0}", [node.node_label || node.node_id]));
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

function is_descendant_node(ancestor_id, candidate_id) {
	if (!ancestor_id || !candidate_id) return false;
	let cur = nodes_by_id.value[candidate_id];
	const seen = new Set();
	while (cur?.parent_node && !seen.has(cur.node_id)) {
		if (cur.parent_node === ancestor_id) return true;
		seen.add(cur.node_id);
		cur = nodes_by_id.value[cur.parent_node];
	}
	return false;
}

function can_accept_drop(target, payload) {
	if (!payload || !target || is_leaf_type(target.node_type)) return false;
	if (payload.kind === "routing") {
		return target.node_type === "Finished Good" || target.node_type === "Sub-BOM";
	}
	if (payload.kind === "catalog") return true;
	if (payload.kind === "move_node") {
		if (payload.node_id === target.node_id) return false;
		if (is_descendant_node(payload.node_id, target.node_id)) return false;
		return Boolean(nodes_by_id.value[payload.node_id]);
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
			commit_history(__("Moved {0}", [moving.node_label || moving.node_id]));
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
	manual_price_enabled.value = false;
	dirty.value = true;
	commit_history(__("Selected item {0}", [node.item_code]));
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
	commit_history(__("Assigned workstation {0}", [node.workstation]));
}

async function on_workstation_type_change(node) {
	if (!node.workstation_type) return;
	node.workstation = "";
	const r = await frappe.db.get_value("Workstation Type", node.workstation_type, ["hour_rate"]);
	if (r?.message) await apply_hour_rate(node, r.message.hour_rate);
	dirty.value = true;
	commit_history(__("Changed workstation type to {0}", [node.workstation_type]));
}

async function on_operation_change(node) {
	if (!node.operation) return;
	node.node_label = node.operation;
	const r = await frappe.db.get_value("Operation", node.operation, ["workstation"]);
	if (r?.message?.workstation && !node.workstation) {
		node.workstation = r.message.workstation;
		await on_workstation_change(node);
	} else {
		commit_history(__("Selected operation {0}", [node.operation]));
	}
	dirty.value = true;
}

function on_manual_price_toggle(node, enabled) {
	manual_price_enabled.value = enabled;
	if (!node) return;
	if (!enabled) {
		node.rate = 0;
		dirty.value = true;
		commit_history(__("Reset {0} to valuation rate", [node.node_label || node.item_code]));
		refresh_node_rate_and_stock(node);
	} else {
		node.rate = Number(node.rate || node.unit_price || 0);
		dirty.value = true;
		commit_history(__("Enabled manual price for {0}", [node.node_label || node.item_code]));
	}
}

// Design Settings Dialog helpers
function open_settings_dialog() {
	const b = builder.value;
	if (!b) return;
	Object.assign(settings_draft, {
		rm_cost_as_per: b.rm_cost_as_per || "Valuation Rate",
		buying_price_list: b.buying_price_list || "",
		price_list_currency: b.price_list_currency || "",
		plc_conversion_rate: Number(b.plc_conversion_rate) || 1,
		warehouse: b.warehouse || "",
		target_warehouse: b.target_warehouse || "",
		quantity: Number(b.quantity) || 1,
		set_rate_of_sub_assembly_item_based_on_bom: Boolean(
			b.set_rate_of_sub_assembly_item_based_on_bom ?? 1,
		),
		set_rate_based_on_warehouse: Boolean(b.set_rate_based_on_warehouse),
		transfer_material_against: b.transfer_material_against || "Work Order",
		backflush_based_on: b.backflush_based_on || "",
		inspection_required: Boolean(b.inspection_required),
		quality_inspection_template: b.quality_inspection_template || "",
		allow_alternative_item: Boolean(b.allow_alternative_item),
		is_phantom_bom: Boolean(b.is_phantom_bom),
		is_active: b.is_active === undefined || b.is_active === null ? true : Boolean(b.is_active),
		is_default: b.is_default === undefined || b.is_default === null ? true : Boolean(b.is_default),
		track_semi_finished_goods: Boolean(b.track_semi_finished_goods),
		process_loss_percentage: Number(b.process_loss_percentage) || 0,
		fg_based_operating_cost: Boolean(b.fg_based_operating_cost),
		operating_cost_per_bom_quantity: Number(b.operating_cost_per_bom_quantity) || 0,
		routing: b.routing || "",
		project: b.project || "",
		allow_shortage_override: Boolean(b.allow_shortage_override),
		submit_on_generate: Boolean(default_submit_boms.value),
		notes: b.notes || "",
		currency: b.currency || "",
		conversion_rate: Number(b.conversion_rate) || 1,
		show_in_website: Boolean(b.show_in_website),
		website_image: b.website_image || "",
		show_items: Boolean(b.show_items),
		show_operations: Boolean(b.show_operations),
		web_long_description: b.web_long_description || "",
	});
	settings_open.value = true;
}

async function on_settings_currency_change() {
	const comp_name = builder.value?.company;
	if (!settings_draft.currency || !comp_name) return;
	const comp = await frappe.db.get_value("Company", comp_name, ["default_currency"]);
	const comp_curr = comp?.message?.default_currency;
	if (comp_curr && settings_draft.currency === comp_curr) {
		settings_draft.conversion_rate = 1;
	} else if (comp_curr) {
		const rate = await frappe.xcall("erpnext.setup.utils.get_exchange_rate", {
			from_currency: settings_draft.currency,
			to_currency: comp_curr,
			args: "for_buying",
		});
		if (rate) settings_draft.conversion_rate = rate;
	}
}

async function on_settings_price_list_change() {
	if (!settings_draft.buying_price_list) return;
	const pl = await frappe.db.get_value("Price List", settings_draft.buying_price_list, ["currency"]);
	settings_draft.price_list_currency = pl?.message?.currency || "";
	const comp_name = builder.value?.company;
	if (settings_draft.price_list_currency && comp_name) {
		const comp = await frappe.db.get_value("Company", comp_name, ["default_currency"]);
		const comp_curr = comp?.message?.default_currency;
		if (settings_draft.price_list_currency === comp_curr) {
			settings_draft.plc_conversion_rate = 1;
		} else if (settings_draft.price_list_currency === settings_draft.currency) {
			settings_draft.plc_conversion_rate = settings_draft.conversion_rate || 1;
		} else if (comp_curr) {
			const rate = await frappe.xcall("erpnext.setup.utils.get_exchange_rate", {
				from_currency: settings_draft.price_list_currency,
				to_currency: comp_curr,
				args: "for_buying",
			});
			if (rate) settings_draft.plc_conversion_rate = rate;
		}
	}
}

async function reset_settings_defaults() {
	const comp_name = builder.value?.company;
	let comp_curr = settings_draft.currency || "INR";
	if (comp_name) {
		const comp = await frappe.db.get_value("Company", comp_name, ["default_currency"]);
		if (comp?.message?.default_currency) comp_curr = comp.message.default_currency;
	}
	Object.assign(settings_draft, {
		rm_cost_as_per: "Valuation Rate",
		buying_price_list: "",
		price_list_currency: "",
		plc_conversion_rate: 1,
		set_rate_of_sub_assembly_item_based_on_bom: true,
		transfer_material_against: "Work Order",
		backflush_based_on: "",
		inspection_required: false,
		quality_inspection_template: "",
		allow_alternative_item: false,
		is_phantom_bom: false,
		is_active: true,
		is_default: true,
		track_semi_finished_goods: false,
		set_rate_based_on_warehouse: false,
		process_loss_percentage: 0,
		fg_based_operating_cost: false,
		operating_cost_per_bom_quantity: 0,
		allow_shortage_override: false,
		submit_on_generate: false,
		currency: comp_curr,
		conversion_rate: 1,
		show_in_website: false,
		website_image: "",
		show_items: false,
		show_operations: false,
		web_long_description: "",
	});
}

function upload_frappe_file(allow_types, on_uploaded) {
	new frappe.ui.FileUploader({
		doctype: "BOM Builder",
		docname: builder_name.value,
		restrictions: { allowed_file_types: allow_types },
		on_success: (file_doc) => {
			if (file_doc?.file_url) on_uploaded(file_doc.file_url);
		},
	});
}

async function apply_design_settings() {
	if (!builder.value || is_locked.value) {
		settings_open.value = false;
		return;
	}
	const b = builder.value;
	Object.assign(b, {
		rm_cost_as_per: settings_draft.rm_cost_as_per || "Valuation Rate",
		buying_price_list: settings_draft.buying_price_list || "",
		price_list_currency: settings_draft.price_list_currency || "",
		plc_conversion_rate: Number(settings_draft.plc_conversion_rate) || 1,
		warehouse: settings_draft.warehouse || "",
		target_warehouse: settings_draft.target_warehouse || "",
		quantity: Number(settings_draft.quantity) || 1,
		set_rate_of_sub_assembly_item_based_on_bom: settings_draft.set_rate_of_sub_assembly_item_based_on_bom ? 1 : 0,
		set_rate_based_on_warehouse: settings_draft.set_rate_based_on_warehouse ? 1 : 0,
		transfer_material_against: settings_draft.transfer_material_against || "Work Order",
		backflush_based_on: settings_draft.backflush_based_on || "",
		inspection_required: settings_draft.inspection_required ? 1 : 0,
		quality_inspection_template: settings_draft.quality_inspection_template || "",
		allow_alternative_item: settings_draft.allow_alternative_item ? 1 : 0,
		is_phantom_bom: settings_draft.is_phantom_bom ? 1 : 0,
		is_active: settings_draft.is_active ? 1 : 0,
		is_default: settings_draft.is_default ? 1 : 0,
		track_semi_finished_goods: settings_draft.track_semi_finished_goods ? 1 : 0,
		process_loss_percentage: Number(settings_draft.process_loss_percentage) || 0,
		fg_based_operating_cost: settings_draft.fg_based_operating_cost ? 1 : 0,
		operating_cost_per_bom_quantity: Number(settings_draft.operating_cost_per_bom_quantity) || 0,
		routing: settings_draft.routing || "",
		project: settings_draft.project || "",
		allow_shortage_override: settings_draft.allow_shortage_override ? 1 : 0,
		notes: settings_draft.notes || "",
		currency: settings_draft.currency || "",
		conversion_rate: Number(settings_draft.conversion_rate) || 1,
		show_in_website: settings_draft.show_in_website ? 1 : 0,
		website_image: settings_draft.website_image || "",
		show_items: settings_draft.show_items ? 1 : 0,
		show_operations: settings_draft.show_operations ? 1 : 0,
		web_long_description: settings_draft.web_long_description || "",
	});
	if (root_node.value) {
		root_node.value.qty = b.quantity;
		if (b.warehouse) root_node.value.warehouse = b.warehouse;
		root_node.value.target_warehouse = b.target_warehouse || "";
		root_node.value.process_loss_percentage = Number(b.process_loss_percentage) || 0;
		root_node.value.track_semi_finished_goods = b.track_semi_finished_goods ? 1 : 0;
	}
	default_submit_boms.value = Boolean(settings_draft.submit_on_generate);
	settings_open.value = false;
	dirty.value = true;
	commit_history(__("Applied Design Settings"));
	await save_design(__("Settings applied, costs recalculated"));
}

const settings_summaries = computed(() => {
	const prod_parts = [settings_draft.transfer_material_against || "Work Order"];
	if (settings_draft.inspection_required) prod_parts.push(__("QI"));
	if (settings_draft.allow_alternative_item) prod_parts.push(__("Alt items"));
	if (settings_draft.is_phantom_bom) prod_parts.push(__("Phantom"));

	const gen_parts = [settings_draft.allow_shortage_override ? __("Allow shortage") : __("Strict stock")];
	if (settings_draft.submit_on_generate) gen_parts.push(__("Auto-submit"));

	return {
		costing: `${settings_draft.rm_cost_as_per} · ${settings_draft.quantity || 1} ${root_node.value?.uom || ""}`.trim(),
		production: prod_parts.join(" · "),
		generation: gen_parts.join(" · "),
		currency: `${settings_draft.currency || "—"}${settings_draft.show_in_website ? ` · ${__("Website")}` : ""}`,
	};
});

let active_save_promise = null;

async function save_design(alert_msg = null) {
	if (!builder_name.value || is_locked.value) return;
	if (active_save_promise) return active_save_promise;

	const run = async () => {
		saving.value = true;
		let needs_followup = false;
		try {
			const started_snap = JSON.stringify(take_snapshot());
			const b = builder.value || {};
			const safe_qty = Number(b.quantity) > 0 ? Number(b.quantity) : 1;
			b.quantity = safe_qty;
			if (root_node.value) {
				root_node.value.qty = safe_qty;
				if (root_node.value.item_code) b.finished_good = root_node.value.item_code;
				if (b.warehouse) root_node.value.warehouse = b.warehouse;
			}

			const clean_nodes = (nodes.value || []).map((n) => ({
				...n,
				parent_node: n.parent_node || "",
				item_code: n.item_code || "",
				uom: n.uom || "",
				warehouse: n.warehouse || "",
				operation: n.operation || "",
				from_routing: n.from_routing || "",
				qty: n.node_type === "Operation" ? 0 : Number(n.qty) || 0,
				rate: Number(n.rate) || 0,
				sequence_id: Number(n.sequence_id) || 0,
				hour_rate: Number(n.hour_rate) || 0,
				time_in_mins: Number(n.time_in_mins) || 0,
				operating_cost: Number(n.operating_cost) || 0,
				cost_allocation_per: Number(n.cost_allocation_per) || 0,
				process_loss_per: Number(n.process_loss_per) || 0,
				operating_cost_per_bom_quantity: Number(n.operating_cost_per_bom_quantity) || 0,
				is_collapsed: n.is_collapsed ? 1 : 0,
				is_expanded_details: n.is_expanded_details ? 1 : 0,
			}));

			const builder_fields = {
				finished_good: b.finished_good || "",
				warehouse: b.warehouse || "",
				target_warehouse: b.target_warehouse || "",
				quantity: safe_qty,
				currency: b.currency || "",
				conversion_rate: Number(b.conversion_rate) || 1,
				rm_cost_as_per: b.rm_cost_as_per || "Valuation Rate",
				buying_price_list: b.buying_price_list || "",
				price_list_currency: b.price_list_currency || "",
				plc_conversion_rate: Number(b.plc_conversion_rate) || 1,
				set_rate_of_sub_assembly_item_based_on_bom: b.set_rate_of_sub_assembly_item_based_on_bom ? 1 : 0,
				set_rate_based_on_warehouse: b.set_rate_based_on_warehouse ? 1 : 0,
				routing: b.routing || "",
				project: b.project || "",
				is_phantom_bom: b.is_phantom_bom ? 1 : 0,
				is_active: b.is_active === undefined || b.is_active === null ? 1 : (b.is_active ? 1 : 0),
				is_default: b.is_default === undefined || b.is_default === null ? 1 : (b.is_default ? 1 : 0),
				track_semi_finished_goods: b.track_semi_finished_goods ? 1 : 0,
				process_loss_percentage: Number(b.process_loss_percentage) || 0,
				allow_alternative_item: b.allow_alternative_item ? 1 : 0,
				transfer_material_against: b.transfer_material_against || "Work Order",
				backflush_based_on: b.backflush_based_on || "",
				fg_based_operating_cost: b.fg_based_operating_cost ? 1 : 0,
				operating_cost_per_bom_quantity: Number(b.operating_cost_per_bom_quantity) || 0,
				inspection_required: b.inspection_required ? 1 : 0,
				quality_inspection_template: b.quality_inspection_template || "",
				show_in_website: b.show_in_website ? 1 : 0,
				website_image: b.website_image || "",
				show_items: b.show_items ? 1 : 0,
				show_operations: b.show_operations ? 1 : 0,
				web_long_description: b.web_long_description || "",
				allow_shortage_override: b.allow_shortage_override ? 1 : 0,
				notes: b.notes || "",
				cad_file: b.cad_file || "",
				cad_mapping_json: b.cad_mapping_json || "",
			};
			const res = await frappe.xcall(`${API}.save_builder_nodes`, {
				builder_name: builder_name.value,
				nodes: JSON.stringify(clean_nodes),
				builder_fields: JSON.stringify(builder_fields),
			});
			if (res) {
				const edited_mid_flight = JSON.stringify(take_snapshot()) !== started_snap;
				if (edited_mid_flight) {
					dirty.value = true;
					needs_followup = true;
				} else {
					builder.value = res.builder;
					nodes.value = res.nodes || [];
					consolidated.value = res.consolidated_materials || [];
					dirty.value = false;
					if (res.builder?.status === "Draft") last_validation.value = null;
					last_stable_snapshot = take_snapshot();
					load_version_history(builder_name.value);
					const msg = typeof alert_msg === "string" && alert_msg ? alert_msg : __("Design saved");
					frappe.show_alert({ message: msg, indicator: "green" });
				}
			}
		} finally {
			saving.value = false;
			active_save_promise = null;
		}
		if (needs_followup) {
			return save_design(alert_msg);
		}
	};

	active_save_promise = run();
	return active_save_promise;
}

async function validate_design() {
	if (!builder_name.value || is_locked.value) return;
	if (dirty.value || active_save_promise) await save_design();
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
	await refresh_builder_state(builder_name.value);
}

async function approve_design() {
	if (!builder_name.value || is_locked.value) return;
	if (dirty.value || active_save_promise) await save_design();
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
		if (dirty.value || active_save_promise) await save_design();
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
			skip_history: true,
		});
	});
	selected_id.value = container_node.node_id;
	dirty.value = true;
	commit_history(__("Imported {0} operations from {1}", [ops.length, routing]));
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

function open_import_design_dialog() {
	if (!builder_name.value || is_locked.value) return;
	import_design_url.value = builder.value?.cad_file || "";
	import_replace_tree.value = true;
	import_design_open.value = true;
}

async function run_import_design() {
	if (!import_design_url.value || importing_design.value) return;
	importing_design.value = true;
	try {
		const res = await frappe.xcall(`${API}.import_design_file`, {
			builder_name: builder_name.value,
			file_url: import_design_url.value,
			replace_existing: import_replace_tree.value ? 1 : 0,
		});
		if (res?.builder) {
			import_design_open.value = false;
			await load_builder(builder_name.value);
			frappe.show_alert({ message: __("Design tree imported"), indicator: "green" });
			const unlinked = (nodes.value || []).some((n) => n.node_type !== "Operation" && !n.item_code && !n.exclude_from_bom);
			if (unlinked) open_missing_items_dialog();
		}
	} finally {
		importing_design.value = false;
	}
}

async function open_missing_items_dialog() {
	if (!builder_name.value || is_locked.value) return;
	if (dirty.value || active_save_promise) await save_design();
	missing_items_open.value = true;
	missing_items_loading.value = true;
	try {
		if (!missing_items_group.value) {
			const res = await frappe.db.get_single_value("Stock Settings", "item_group");
			if (res) missing_items_group.value = res;
		}
		const rows = await frappe.xcall(`${API}.suggest_missing_items`, { builder_name: builder_name.value });
		missing_items_rows.value = (rows || []).map((r) => ({
			...r,
			item_code: r.suggested_item_code || r.node_label,
			item_name: r.suggested_item_name || r.node_label,
			stock_uom: r.suggested_stock_uom || "",
			create_new: !r.suggested_item_code,
			exclude_from_bom: false,
		}));
	} finally {
		missing_items_loading.value = false;
	}
}

async function apply_missing_items() {
	if (!builder_name.value || is_locked.value || missing_items_saving.value) return;
	missing_items_saving.value = true;
	try {
		const res = await frappe.xcall(`${API}.create_missing_items`, {
			builder_name: builder_name.value,
			mappings: JSON.stringify(missing_items_rows.value),
			item_group: missing_items_group.value || null,
			stock_uom: missing_items_uom.value || "Nos",
		});
		if (res?.builder) {
			missing_items_open.value = false;
			await load_builder(builder_name.value);
			await load_catalog();
			const cnt = res.created_items?.length || 0;
			frappe.show_alert({
				message: cnt ? __("Linked nodes and created {0} new Item(s)", [cnt]) : __("Updated Item links"),
				indicator: "green",
			});
		}
	} finally {
		missing_items_saving.value = false;
	}
}

async function update_bom_cost() {
	if (!builder_name.value || updating_cost.value) return;
	updating_cost.value = true;
	try {
		const res = await frappe.xcall(`${API}.update_generated_bom_cost`, { builder_name: builder_name.value });
		await load_builder(builder_name.value);
		const cnt = res?.updated?.length || 0;
		frappe.show_alert({
			message: cnt ? __("Updated cost on {0} BOM(s)", [cnt]) : __("No active generated BOMs to update"),
			indicator: cnt ? "green" : "orange",
		});
	} finally {
		updating_cost.value = false;
	}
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
				await load_builder(builder_name.value);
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

function add_menu_for_node(node) {
	if (!node || is_leaf_type(node.node_type) || is_locked.value) return [];
	const items = [
		{
			group: __("Add under this card"),
			options: [
				{ label: __("Material"), description: __("Raw material or bought-out part"), icon: "lucide-box", onClick: () => add_child(node, "Raw Material") },
				{ label: __("Sub-Assembly"), description: __("Has its own BOM"), icon: "lucide-layers", onClick: () => add_child(node, "Sub-BOM") },
				...(node.node_type !== "Operation"
					? [
							{ label: __("Operation"), description: __("Or import from a routing"), icon: "lucide-cog", onClick: () => add_child(node, "Operation") },
							{ label: __("Import from Routing"), icon: "lucide-route", onClick: () => open_add_routing_dialog(node) },
						]
					: []),
			],
		},
		{
			group: __("Outputs besides the main item"),
			options: [
				{ label: __("Co-Product"), icon: "lucide-git-fork", onClick: () => add_child(node, "Co-Product") },
				{ label: __("By-Product"), icon: "lucide-recycle", onClick: () => add_child(node, "By-Product") },
				{ label: __("Scrap"), icon: "lucide-trash-2", onClick: () => add_child(node, "Scrap") },
				{ label: __("Additional Finished Good"), icon: "lucide-sparkles", onClick: () => add_child(node, "Additional Finished Good") },
			],
		},
	];
	return items;
}

const inspector_add_options = computed(() => add_menu_for_node(selected_node.value));

const inspector_header_menu = computed(() => {
	const n = selected_node.value;
	if (!n) return [];
	const items = [];
	if (n.item_code) {
		items.push({
			label: __("Open Item ({0})", [n.item_code]),
			icon: "lucide-external-link",
			onClick: () => window.open(`/app/item/${encodeURIComponent(n.item_code)}`, "_blank"),
		});
	}
	if (n.generated_bom) {
		items.push({
			label: __("Open BOM ({0})", [n.generated_bom]),
			icon: "lucide-file-text",
			onClick: () => window.open(`/app/bom/${encodeURIComponent(n.generated_bom)}`, "_blank"),
		});
		items.push({
			label: __("Create Work Order"),
			icon: "lucide-factory",
			onClick: () => create_work_order(n),
		});
		items.push({
			label: __("BOM Explorer"),
			icon: "lucide-network",
			onClick: () => open_bom_explorer(n.generated_bom),
		});
	}
	if (!is_locked.value && n.node_type !== "Finished Good") {
		items.push({ label: __("Duplicate"), icon: "lucide-copy", onClick: () => duplicate_node(n) });
		items.push({ label: __("Remove"), icon: "lucide-trash-2", theme: "red", onClick: () => delete_node(n) });
	}
	return items;
});

const primary_action_meta = computed(() => {
	const b = builder.value;
	const st = b?.status;
	if (st === "Draft") return { label: __("Validate"), icon: "lucide-check-circle", theme: "gray", run: () => validate_design() };
	if (st === "Validated") return { label: __("Approve"), icon: "lucide-shield-check", theme: "blue", run: () => approve_design() };
	if (st === "Approved" || st === "Failed") {
		return { label: __("Generate BOMs"), icon: "lucide-sparkles", theme: "gray", run: () => generate_boms(default_submit_boms.value) };
	}
	if (st === "Generated") return { label: __("New Revision"), icon: "lucide-git-branch", theme: "gray", run: () => create_revision() };
	if (st === "Archived") {
		if (b?.next_revision) {
			return { label: __("Open {0}", [b.next_revision]), icon: "lucide-arrow-right", theme: "gray", run: () => on_select_builder(b.next_revision) };
		}
		return { label: __("New Revision"), icon: "lucide-git-branch", theme: "gray", run: () => create_revision() };
	}
	if (st === "Generating") return { label: __("Refresh Status"), icon: "lucide-refresh-cw", theme: "gray", run: () => load_builder(builder_name.value) };
	return { label: __("Save"), icon: "lucide-save", theme: "gray", run: () => save_design() };
});

const PRIMARY_SPLIT_OPTIONS = computed(() => {
	const b = builder.value;
	const items = [];
	if (!is_locked.value) {
		items.push({ label: __("Save Design"), icon: "lucide-save", onClick: () => save_design() });
		items.push({ label: __("Validate Design"), icon: "lucide-check-circle", onClick: () => validate_design() });
		items.push({ label: __("Approve Design"), icon: "lucide-shield-check", onClick: () => approve_design() });
	}
	if (b?.status === "Approved" || b?.status === "Failed") {
		items.push({
			group: __("BOM Generation"),
			options: [
				{ label: __("Generate BOMs"), description: __("Creates draft BOMs"), icon: "lucide-sparkles", onClick: () => generate_boms(false) },
				{ label: __("Generate & Submit"), description: __("Creates & submits, deactivates old BOMs"), icon: "lucide-stamp", onClick: () => generate_boms(true) },
			],
		});
	}
	if (b?.status === "Generated" || (b?.status === "Archived" && !b?.next_revision)) {
		items.push({ label: __("Create New Revision"), icon: "lucide-git-branch", onClick: () => create_revision() });
	}
	if (b?.generated_bom) {
		items.push({
			group: __("Production & Analysis"),
			options: [
				{ label: __("Create Work Order"), icon: "lucide-factory", onClick: () => create_work_order() },
				{ label: __("BOM Explorer"), icon: "lucide-network", onClick: () => open_bom_explorer() },
			],
		});
	}
	if (b?.next_revision) {
		items.push({ label: __("Open Next Revision ({0})", [b.next_revision]), icon: "lucide-arrow-right", onClick: () => on_select_builder(b.next_revision) });
	}
	if (b?.previous_revision) {
		items.push({ label: __("Open Previous Revision ({0})", [b.previous_revision]), icon: "lucide-history", onClick: () => on_select_builder(b.previous_revision) });
	}
	return items;
});

const ACTION_ITEMS = computed(() => {
	const items = [
		{ label: __("New Design"), icon: "lucide-plus", onClick: () => open_new_dialog() },
		{ label: __("Refresh"), icon: "lucide-refresh-cw", onClick: () => load_builder(builder_name.value) },
		{
			label: top_strip_open.value ? __("Hide KPI Summary") : __("Show KPI Summary"),
			icon: "lucide-layout-list",
			onClick: () => (top_strip_open.value = !top_strip_open.value),
		},
	];
	if (!is_locked.value) {
		items.push({ label: __("Import from BOM"), icon: "lucide-download", onClick: () => open_import_bom_dialog() });
		items.push({ label: __("Import STEP / CSV Tree"), icon: "lucide-file-code-2", onClick: () => open_import_design_dialog() });
		items.push({ label: __("Map / Create Missing Items"), icon: "lucide-wand-sparkles", onClick: () => open_missing_items_dialog() });
	}
	if (builder.value?.generated_bom) {
		items.push({ label: __("Create Work Order"), icon: "lucide-factory", onClick: () => create_work_order() });
		items.push({ label: __("BOM Explorer"), icon: "lucide-network", onClick: () => open_bom_explorer() });
		items.push({ label: __("Update Generated BOM Cost"), icon: "lucide-refresh-cw", onClick: () => update_bom_cost() });
		items.push({
			label: __("Compare BOMs"),
			icon: "lucide-git-compare",
			onClick: () => window.open(`/app/bom-comparison-tool?bom1=${encodeURIComponent(builder.value.generated_bom)}`, "_blank"),
		});
	}
	if (builder_name.value) {
		items.push({
			label: __("Open as Form"),
			icon: "lucide-external-link",
			onClick: () => window.open(`/app/bom-builder/${encodeURIComponent(builder_name.value)}`, "_blank"),
		});
	}
	return items;
});

// Drag-resize bottom drawer height
let resizing_bottom = false;
let resize_start_y = 0;
let resize_start_h = 210;

function start_bottom_resize(e) {
	if (!bottom_open.value) return;
	resizing_bottom = true;
	resize_start_y = e.clientY;
	resize_start_h = bottom_height.value;
	window.addEventListener("pointermove", on_bottom_resize);
	window.addEventListener("pointerup", stop_bottom_resize);
}

function on_bottom_resize(e) {
	if (!resizing_bottom) return;
	const delta = resize_start_y - e.clientY;
	const max_h = Math.max(160, Math.min(440, (root_el.value?.clientHeight || 620) - 200));
	bottom_maximized.value = false;
	bottom_height.value = Math.min(max_h, Math.max(140, resize_start_h + delta));
}

function stop_bottom_resize() {
	resizing_bottom = false;
	window.removeEventListener("pointermove", on_bottom_resize);
	window.removeEventListener("pointerup", stop_bottom_resize);
}

function toggle_bottom_maximize() {
	if (!bottom_open.value) bottom_open.value = true;
	const max_h = Math.max(180, Math.min(360, (root_el.value?.clientHeight || 620) - 200));
	bottom_maximized.value = !bottom_maximized.value;
	bottom_height.value = bottom_maximized.value ? max_h : 210;
}

// Keyboard shortcuts for Undo / Redo / Save
function on_keydown(e) {
	if (!(e.ctrlKey || e.metaKey) || is_locked.value) return;
	const key = e.key?.toLowerCase();
	if (key === "s") {
		e.preventDefault();
		if (dirty.value || active_save_promise) save_design();
		else frappe.show_alert({ message: __("All changes already saved"), indicator: "green" });
		return;
	}
	const tag = e.target?.tagName?.toUpperCase();
	if (tag === "INPUT" || tag === "TEXTAREA" || e.target?.isContentEditable) return;
	if (key === "z" && !e.shiftKey) {
		if (can_undo.value) {
			e.preventDefault();
			undo();
		}
	} else if (key === "y" || (key === "z" && e.shiftKey)) {
		if (can_redo.value) {
			e.preventDefault();
			redo();
		}
	}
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

function get_desk_page_head() {
	const host = root_el.value?.getRootNode?.()?.host;
	const container = root_el.value?.closest?.(".page-container") || host?.closest?.(".page-container");
	return (
		container?.querySelector(".page-head") ||
		document.querySelector('#page-bom-designer .page-head, [data-page-route="bom-designer"] .page-head')
	);
}

watch(cad_view_mode, (mode) => {
	if (mode !== "tree" && viewport_width.value < 768) {
		left_open.value = false;
		right_open.value = false;
		bottom_open.value = false;
		top_strip_open.value = false;
	}
});

onMounted(async () => {
	emit("title", __("BOM Designer"));
	on_window_resize();
	if (is_mobile.value) {
		right_open.value = false;
		left_open.value = false;
		if (viewport_width.value < 768) top_strip_open.value = false;
	}
	const page_head = get_desk_page_head();
	if (page_head) {
		page_head.classList.add("hide");
		page_head.style.setProperty("display", "none", "important");
	}
	window.addEventListener("focus", on_window_focus);
	window.addEventListener("keydown", on_keydown);
	window.addEventListener("resize", on_window_resize);
	frappe.realtime?.on("bom_builder_generation", on_generation_event);
	await Promise.all([load_builders(), load_catalog()]);
	if (props.route?.[1]) {
		await load_builder(props.route[1]);
	} else if (builders.value.length) {
		await load_builder(builders.value[0].name);
	}
});

onBeforeUnmount(() => {
	const page_head = get_desk_page_head();
	if (page_head) {
		page_head.classList.remove("hide");
		page_head.style.removeProperty("display");
	}
	window.removeEventListener("focus", on_window_focus);
	window.removeEventListener("keydown", on_keydown);
	window.removeEventListener("resize", on_window_resize);
	window.removeEventListener("pointermove", on_pointer_move);
	window.removeEventListener("pointerup", on_pointer_up);
	stop_bottom_resize();
	if (pending_wo_timer) {
		clearTimeout(pending_wo_timer);
		pending_wo_timer = null;
	}
	frappe.realtime?.off("bom_builder_generation", on_generation_event);
});
</script>

<template>
	<div
		ref="root_el"
		class="relative flex h-full flex-col overflow-hidden rounded-5 border border-outline-gray-2 bg-surface-base text-ink-gray-8"
	>
		<!-- Top Header Bar -->
		<header class="flex min-h-12 shrink-0 flex-wrap items-center justify-between gap-2 border-b border-outline-gray-2 bg-surface-base px-2.5 py-1.5 sm:flex-nowrap sm:gap-3 sm:px-4 sm:py-0">
			<div class="flex min-w-0 flex-1 items-center gap-1.5 overflow-hidden sm:gap-2">
				<Button
					v-if="builder"
					icon="lucide-panel-left"
					:variant="left_open ? 'solid' : 'ghost'"
					size="sm"
					class="shrink-0 lg:hidden"
					:title="__('Toggle Palette')"
					@click="toggle_left_panel"
				/>
				<span v-if="builder" class="hidden shrink-0 text-sm font-semibold text-ink-gray-7 md:inline whitespace-nowrap">
					{{ __("BOM Designer") }}
				</span>
				<Divider v-if="builder" orientation="vertical" class="hidden !h-4 md:block" />
				<div class="flex min-w-0 items-center gap-1.5">
					<span class="truncate text-sm font-semibold text-ink-gray-9">
						{{ builder?.title || builder?.finished_good || __("BOM Designer") }}
					</span>
					<span v-if="builder?.name" class="hidden shrink-0 text-xs font-normal text-ink-gray-5 sm:inline whitespace-nowrap">
						· {{ builder.name }}
					</span>
				</div>

				<Badge v-if="builder" theme="gray" size="sm" :label="`Rev ${builder.version || 1}`" class="shrink-0">
					<template #prefix>
						<span class="lucide-git-branch size-3" aria-hidden="true" />
					</template>
				</Badge>

				<Badge
					v-if="builder"
					:theme="STATUS_THEMES[builder.status] || 'orange'"
					size="sm"
					:label="builder.status"
					class="shrink-0"
				/>

				<Badge v-if="is_locked" theme="gray" size="sm" :label="__('Locked')" class="shrink-0" />

				<Tooltip v-if="builder?.cad_file" :text="cad_file_display_name">
					<Button
						variant="subtle"
						size="sm"
						icon-left="lucide-paperclip"
						class="hidden max-w-[140px] shrink-0 xl:inline-flex"
						@click="cad_view_mode = cad_view_mode === 'tree' ? 'split' : 'tree'"
					>
						<span class="truncate">{{ cad_file_display_name }}</span>
					</Button>
				</Tooltip>

				<span v-if="builder?.status === 'Generating' && gen_progress" class="truncate text-xs text-ink-gray-6">
					{{ __("Generating") }} {{ gen_progress.progress }}/{{ gen_progress.total }}
					<span v-if="gen_progress.current_item">· {{ gen_progress.current_item }}</span>
				</span>

				<Button
					v-if="builder?.generated_bom"
					variant="ghost"
					size="sm"
					icon-right="lucide-arrow-up-right"
					:label="builder.generated_bom"
					:href="`/app/bom/${encodeURIComponent(builder.generated_bom)}`"
					class="hidden shrink-0 lg:inline-flex"
				/>
			</div>

			<div class="flex shrink-0 items-center gap-1.5">
				<Button
					v-if="dirty && !is_locked"
					variant="subtle"
					size="sm"
					icon-left="lucide-save"
					:loading="saving"
					:label="__('Save')"
					@click="save_design()"
				/>
				<Tooltip v-else-if="builder" :text="__('All changes saved')">
					<span class="hidden items-center gap-1 px-1.5 text-xs text-ink-gray-5 md:inline-flex whitespace-nowrap">
						<span class="lucide-cloud-check size-3.5 text-ink-green-6" aria-hidden="true" />
						<span>{{ __("Saved") }}</span>
					</span>
				</Tooltip>

				<Divider v-if="builder" orientation="vertical" class="mx-0.5 !h-4" />

				<Button
					v-if="builder"
					:label="viewport_width >= 640 ? __('Design Settings') : undefined"
					:icon="viewport_width < 640 ? 'lucide-sliders-horizontal' : undefined"
					:icon-left="viewport_width >= 640 ? 'lucide-sliders-horizontal' : undefined"
					variant="subtle"
					size="sm"
					:title="__('Design Settings')"
					@click="open_settings_dialog"
				/>

				<Tooltip :text="cad_view_mode === 'tree' ? __('3D View') : __('Hide 3D')">
					<Button
						v-if="builder"
						:icon="cad_view_mode === 'tree' ? 'lucide-box' : 'lucide-columns-2'"
						:variant="cad_view_mode === 'tree' ? 'ghost' : 'subtle'"
						size="sm"
						@click="cad_view_mode = cad_view_mode === 'tree' ? 'split' : 'tree'"
					/>
				</Tooltip>

				<Button
					v-if="builder"
					icon="lucide-panel-right"
					:variant="right_open ? 'solid' : 'ghost'"
					size="sm"
					class="shrink-0 lg:hidden"
					:title="__('Toggle Inspector')"
					@click="toggle_right_panel"
				/>

				<Dropdown :options="ACTION_ITEMS" align="end">
					<Button icon="lucide-ellipsis" variant="subtle" size="sm" />
				</Dropdown>

				<div v-if="builder" class="inline-flex items-center">
					<Button
						:label="primary_action_meta.label"
						:icon-left="primary_action_meta.icon"
						:theme="primary_action_meta.theme"
						variant="solid"
						size="sm"
						:class="PRIMARY_SPLIT_OPTIONS.length ? 'rounded-e-none' : ''"
						@click="primary_action_meta.run"
					/>
					<Dropdown v-if="PRIMARY_SPLIT_OPTIONS.length" :options="PRIMARY_SPLIT_OPTIONS" align="end">
						<Button
							icon="lucide-chevron-down"
							:theme="primary_action_meta.theme"
							variant="solid"
							size="sm"
							class="rounded-s-none border-s border-outline-gray-6 px-1.5"
						/>
					</Dropdown>
				</div>
			</div>
		</header>

		<!-- Failed Generation Banner -->
		<Alert
			v-if="builder?.status === 'Failed'"
			theme="red"
			:title="`${__('Generation Failed')}: ${builder.generation_error || __('Check Error Log for details.')}`"
			:primary-action="{ label: __('Retry'), onClick: () => generate_boms(false) }"
			class="rounded-none border-x-0 border-t-0"
		/>

		<!-- Workflow Stepper + 5 KPI Strip -->
		<section
			v-if="builder && top_strip_open"
			class="flex max-h-[34vh] shrink-0 flex-wrap items-center gap-2.5 overflow-y-auto border-b border-outline-gray-2 bg-surface-base px-2.5 py-2 sm:max-h-none sm:gap-3 sm:px-4 sm:py-2.5"
		>
			<div class="flex w-full items-center gap-1 overflow-x-auto pb-0.5 pr-2 lg:w-auto lg:pb-0">
				<template v-for="(s, idx) in WORKFLOW_STEPS" :key="s.key">
					<Button
						variant="ghost"
						size="sm"
						class="rounded-full"
						:class="workflow_step_state(s.key) === 'now' ? 'bg-surface-gray-2 font-semibold text-ink-gray-9' : ''"
						@click="on_step_click(s.key)"
					>
						<template #prefix>
							<Badge
								:theme="workflow_step_state(s.key) === 'done' ? 'green' : 'gray'"
								:variant="workflow_step_state(s.key) === 'now' ? 'solid' : 'subtle'"
								size="sm"
								:label="workflow_step_state(s.key) === 'done' ? '✓' : String(idx + 1)"
							/>
						</template>
						<span :class="workflow_step_state(s.key) === 'todo' ? 'text-ink-gray-5' : ''">
							{{ s.label }}
						</span>
					</Button>
					<Divider v-if="idx < WORKFLOW_STEPS.length - 1" :flex-item="true" class="!w-4 !self-center" />
				</template>
			</div>

			<Divider orientation="vertical" :flex-item="true" class="hidden lg:block" />

			<div class="grid w-full flex-1 grid-cols-2 gap-2 sm:grid-cols-3 md:grid-cols-5 lg:w-auto">
				<button
					type="button"
					class="rounded-5 border border-outline-gray-2 bg-surface-base px-3 py-1.5 text-left transition hover:bg-surface-gray-1"
					@click="bottom_tab = 'cost'; bottom_open = true"
				>
					<div class="flex items-center gap-1.5 text-2xs text-ink-gray-5">
						<span class="lucide-tag size-3.5" aria-hidden="true" />
						<span class="truncate">{{ root_node?.uom ? __("Cost per {0}", [root_node.uom]) : __("Cost per unit") }}</span>
					</div>
					<div class="mt-0.5 truncate text-base font-semibold text-ink-gray-9">
						{{ format_curr(cost_breakdown.summary.unit_cost) }}
					</div>
				</button>

				<button
					type="button"
					class="rounded-5 border border-outline-gray-2 bg-surface-base px-3 py-1.5 text-left transition hover:bg-surface-gray-1"
					@click="bottom_tab = 'cost'; bottom_open = true"
				>
					<div class="flex items-center gap-1.5 text-2xs text-ink-gray-5">
						<span class="lucide-layers size-3.5" aria-hidden="true" />
						<span class="truncate">{{ __("Batch of {0} {1}", [builder.quantity || 1, root_node?.uom || ""]) }}</span>
					</div>
					<div class="mt-0.5 truncate text-base font-semibold text-ink-gray-9">
						{{ format_curr(cost_breakdown.summary.total_cost) }}
					</div>
				</button>

				<button
					type="button"
					class="rounded-5 border border-outline-gray-2 bg-surface-base px-3 py-1.5 text-left transition hover:bg-surface-gray-1"
					@click="bottom_tab = 'materials'; bottom_open = true"
				>
					<div class="flex items-center gap-1.5 text-2xs text-ink-gray-5">
						<span class="lucide-boxes size-3.5" aria-hidden="true" />
						<span class="truncate">{{ __("Materials") }}</span>
					</div>
					<div class="mt-0.5 truncate text-base font-semibold text-ink-gray-9">
						{{ top_kpis.mat_count }}
						<span v-if="top_kpis.short_cnt" class="ms-1 text-xs font-medium text-ink-red-6">
							{{ top_kpis.short_cnt }} {{ __("short") }}
						</span>
					</div>
				</button>

				<div class="rounded-5 border border-outline-gray-2 bg-surface-base px-3 py-1.5">
					<div class="flex items-center gap-1.5 text-2xs text-ink-gray-5">
						<span class="lucide-cog size-3.5" aria-hidden="true" />
						<span class="truncate">{{ __("Operations") }}</span>
					</div>
					<div class="mt-0.5 truncate text-base font-semibold text-ink-gray-9">
						{{ top_kpis.op_count }}
						<span class="ms-1 text-xs font-normal text-ink-gray-5">{{ top_kpis.duration }}</span>
					</div>
				</div>

				<button
					type="button"
					class="rounded-5 border border-outline-gray-2 bg-surface-base px-3 py-1.5 text-left transition hover:bg-surface-gray-1"
					@click="bottom_tab = 'cost'; bottom_open = true"
				>
					<div class="flex items-center gap-1.5 text-2xs text-ink-gray-5">
						<span class="lucide-recycle size-3.5" aria-hidden="true" />
						<span class="truncate">{{ __("Recovered") }}</span>
					</div>
					<div class="mt-0.5 truncate text-base font-semibold text-ink-gray-9">
						{{ format_curr(cost_breakdown.summary.recovered_cost) }}
						<span v-if="top_kpis.recovered_hint" class="ms-1 text-xs font-normal text-ink-gray-5">
							{{ top_kpis.recovered_hint }}
						</span>
					</div>
				</button>
			</div>

			<Tooltip :text="__('Hide summary strip')">
				<Button
					icon="lucide-chevron-up"
					variant="ghost"
					size="sm"
					@click="top_strip_open = false"
				/>
			</Tooltip>
		</section>

		<!-- 3-Panel Workspace Body -->
		<div class="relative flex min-h-0 flex-1 overflow-hidden">
			<div
				v-if="(left_open || right_open) && is_mobile"
				class="absolute inset-0 z-20 bg-surface-gray-9/25 lg:hidden"
				@click="left_open = false; right_open = false"
			/>

			<!-- Left Collapsed Button -->
			<div v-if="!left_open" class="absolute start-2 top-1/2 z-10 hidden -translate-y-1/2 lg:block">
				<Button
					icon="lucide-chevrons-right"
					variant="outline"
					size="sm"
					class="!size-7 !rounded-full !p-0 bg-surface-base shadow-md"
					:title="__('Expand Left Panel')"
					@click="toggle_left_panel"
				/>
			</div>

			<!-- Left Palette -->
			<aside v-else class="absolute inset-y-0 start-0 z-30 flex min-h-0 w-[85vw] max-w-72 shrink-0 flex-col border-e border-outline-gray-2 bg-surface-base shadow-xl lg:relative lg:z-auto lg:w-64 lg:max-w-none lg:shadow-none">
				<div class="absolute -end-3.5 top-1/2 z-20 hidden -translate-y-1/2 lg:block">
					<Button
						icon="lucide-chevrons-left"
						variant="outline"
						size="sm"
						class="!size-7 !rounded-full !p-0 bg-surface-base shadow-md"
						:title="__('Collapse Left Panel')"
						@click="left_open = false"
					/>
				</div>
				<div class="flex min-h-0 flex-1 flex-col overflow-hidden">
				<div class="flex shrink-0 items-center justify-between border-b border-outline-gray-2 px-3 py-2">
					<span class="text-xs font-semibold text-ink-gray-9">{{ __("Add to design") }}</span>
					<div class="flex items-center gap-1">
						<Tooltip v-if="!is_locked" :text="__('New item / operation')">
							<Button
								icon="lucide-plus"
								variant="ghost"
								size="sm"
								@click="open_quick_create(palette_category === 'routing' ? 'Routing' : palette_category === 'operation' ? 'Operation' : 'Item')"
							/>
						</Tooltip>
						<Tooltip :text="__('Refresh Catalog')">
							<Button icon="lucide-refresh-cw" variant="ghost" size="sm" @click="load_catalog" />
						</Tooltip>
						<Button icon="lucide-x" variant="ghost" size="sm" class="lg:hidden" @click="left_open = false" />
					</div>
				</div>

				<div class="space-y-2 border-b border-outline-gray-2 p-2.5">
					<Select v-model="palette_category" :options="CATEGORIES" />
					<TextInput v-model="palette_search" type="search" :placeholder="__('Search items, BOMs, operations')" />
					<div class="text-2xs text-ink-gray-5">
						{{ is_locked ? __("Design locked — create a revision to edit") : __("Drag onto a card, or click to add under selected") }}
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
							<div class="truncate text-2xs text-ink-gray-5">{{ entry.subtitle }}</div>
						</template>
						<template #suffix>
							<Badge :theme="entry.badge_theme" size="sm" :label="entry.badge" />
						</template>
					</ItemListRow>
				</div>
				</div>
			</aside>

			<!-- Center Canvas + 3D Split -->
			<div class="relative flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden md:flex-row">
				<div v-show="cad_view_mode !== '3d'" class="relative min-h-0 min-w-0 flex-1 overflow-hidden">
					<ChartCanvas
						v-if="root_node"
						ref="canvas"
						@deselect="selected_id = null"
					>
						<template #panel>
							<div class="flex flex-wrap items-center gap-1.5 sm:gap-2" @pointerdown.stop>
								<Select
									:modelValue="builder_name || ''"
									:options="builder_options"
									:placeholder="__('Find a BOM Builder...')"
									class="w-44 sm:w-60"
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
						<Button :label="__('Create BOM Design')" variant="solid" icon-left="lucide-plus" @click="open_new_dialog" />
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
					@parts-resolved="(parts) => (cad_resolved_parts = parts || [])"
				/>
			</div>

			<!-- Right Collapsed Button -->
			<div v-if="!right_open" class="absolute end-2 top-1/2 z-10 hidden -translate-y-1/2 lg:block">
				<Button
					icon="lucide-chevrons-left"
					variant="outline"
					size="sm"
					class="!size-7 !rounded-full !p-0 bg-surface-base shadow-md"
					:title="__('Expand Inspector Panel')"
					@click="toggle_right_panel"
				/>
			</div>

			<!-- Right Inspector Panel (HTML-inspired, 100% frappe-ui) -->
			<aside v-else class="absolute inset-y-0 end-0 z-30 flex min-h-0 w-[90vw] max-w-sm shrink-0 flex-col border-s border-outline-gray-2 bg-surface-base shadow-xl lg:relative lg:z-auto lg:w-80 lg:max-w-none lg:shadow-none xl:w-[340px]">
				<div class="absolute -start-3.5 top-1/2 z-20 hidden -translate-y-1/2 lg:block">
					<Button
						icon="lucide-chevrons-right"
						variant="outline"
						size="sm"
						class="!size-7 !rounded-full !p-0 bg-surface-base shadow-md"
						:title="__('Collapse Inspector Panel')"
						@click="right_open = false"
					/>
				</div>

				<div class="flex min-h-0 flex-1 flex-col overflow-hidden">
				<div v-if="!selected_node" class="flex flex-1 flex-col items-center justify-center gap-2 p-6 text-center">
					<div class="rounded-full bg-surface-gray-2 p-3 text-ink-gray-5">
						<span class="lucide-mouse-pointer-click size-5" aria-hidden="true" />
					</div>
					<div class="text-sm font-medium text-ink-gray-8">{{ __("No card selected") }}</div>
					<div class="text-xs text-ink-gray-5">{{ __("Select any card on the canvas to inspect or edit its settings.") }}</div>
				</div>

				<template v-else>
					<!-- Inspector Header -->
					<div class="flex shrink-0 items-start gap-2.5 border-b border-outline-gray-2 px-3.5 py-3">
						<div
							class="flex size-9 shrink-0 items-center justify-center rounded-5"
							:class="NODE_META[selected_node.node_type]?.tile || 'bg-surface-gray-2 text-ink-gray-7'"
						>
							<span :class="[NODE_META[selected_node.node_type]?.icon || 'lucide-box', 'size-4']" aria-hidden="true" />
						</div>
						<div class="min-w-0 flex-1">
							<div class="truncate text-sm font-semibold text-ink-gray-9">
								{{ selected_node.node_label || selected_node.item_name || selected_node.operation || selected_node.item_code || selected_node.node_id }}
							</div>
							<div class="truncate text-xs text-ink-gray-5">{{ selected_subtitle }}</div>
							<div class="mt-1.5 flex flex-wrap items-center gap-1.5">
								<Badge
									:theme="NODE_BADGE_THEMES[selected_node.node_type] || 'gray'"
									size="sm"
									:label="NODE_META[selected_node.node_type]?.label || selected_node.node_type"
								/>
								<Badge
									v-if="selected_node.generated_bom"
									theme="green"
									size="sm"
									:label="selected_node.generated_bom"
								/>
							</div>
						</div>
						<Dropdown v-if="inspector_header_menu.length" :options="inspector_header_menu" align="end">
							<Button icon="lucide-ellipsis-vertical" variant="ghost" size="sm" />
						</Dropdown>
						<Button icon="lucide-x" variant="ghost" size="sm" class="lg:hidden" @click="right_open = false" />
					</div>

					<!-- Sub-tabs for Sub-BOM and Raw Material -->
					<div v-if="insp_tabs_for_node.length" class="shrink-0 border-b border-outline-gray-1 px-3.5 py-2">
						<TabButtons v-model="insp_tab" :options="insp_tabs_for_node" :fluid="true" />
					</div>

					<!-- Inspector Scrollable Sections -->
					<div class="min-h-0 flex-1 divide-y divide-outline-gray-1 overflow-y-auto px-3.5 py-1 text-xs">
						<!-- FINISHED GOOD -->
						<template v-if="selected_node.node_type === 'Finished Good'">
							<!-- Basics -->
							<div class="py-3">
								<button type="button" class="flex w-full items-center gap-2 text-left" @click="toggle_section('basics')">
									<span class="lucide-file-text size-3.5 text-ink-gray-6" aria-hidden="true" />
									<span class="text-xs font-semibold text-ink-gray-9">{{ __("Basics") }}</span>
									<span class="flex-1" />
									<span :class="open_sections.basics ? 'lucide-chevron-down' : 'lucide-chevron-right'" class="size-3.5 text-ink-gray-5" />
								</button>
								<div v-if="open_sections.basics" class="mt-2.5 space-y-2.5">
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
											:label="__('Batch quantity')"
											:required="true"
											:modelValue="builder?.quantity ?? selected_node.qty"
											:disabled="is_locked"
											@update:modelValue="(v) => { const q = v === '' ? '' : (Number(v) || 1); if (builder) builder.quantity = q; selected_node.qty = q; mark_field_edit('fg_qty', __('Updated batch quantity')); }"
										>
											<template #suffix>
												<span class="text-2xs text-ink-gray-5">{{ selected_node.uom || "Nos" }}</span>
											</template>
										</FormControl>
										<LinkField
											:modelValue="builder?.warehouse || selected_node.warehouse || ''"
											doctype="Warehouse"
											:label="__('Source warehouse')"
											:disabled="is_locked"
											@update:modelValue="(v) => { if (builder) builder.warehouse = v; selected_node.warehouse = v; dirty = true; commit_history(__('Changed source warehouse')); }"
										/>
									</div>
									<div class="grid grid-cols-2 gap-2">
										<LinkField
											:modelValue="builder?.target_warehouse || ''"
											doctype="Warehouse"
											:label="__('Target warehouse')"
											:disabled="is_locked"
											@update:modelValue="(v) => { if (builder) builder.target_warehouse = v; selected_node.target_warehouse = v; dirty = true; commit_history(__('Changed target warehouse')); }"
										/>
										<FormControl
											type="number"
											:label="__('Process loss %')"
											:modelValue="builder?.process_loss_percentage ?? 0"
											:disabled="is_locked"
											@update:modelValue="(v) => { if (builder) builder.process_loss_percentage = Number(v) || 0; selected_node.process_loss_percentage = Number(v) || 0; mark_field_edit('fg_loss', __('Updated process loss %')); }"
										/>
									</div>
									<div class="flex items-center justify-between rounded-4 bg-surface-gray-1 px-2.5 py-2 text-xs">
										<span class="text-ink-gray-6">{{ format_curr(cost_breakdown.summary.unit_cost) }} / {{ selected_node.uom || __("unit") }}</span>
										<span class="font-semibold text-ink-gray-9">{{ format_curr(cost_breakdown.summary.total_cost) }} {{ __("batch") }}</span>
									</div>
								</div>
							</div>

							<!-- Operations -->
							<div class="py-3">
								<button type="button" class="flex w-full items-center gap-2 text-left" @click="toggle_section('operations')">
									<span class="lucide-cog size-3.5 text-ink-gray-6" aria-hidden="true" />
									<span class="text-xs font-semibold text-ink-gray-9">{{ __("Operations") }}</span>
									<span v-if="!open_sections.operations" class="truncate text-2xs text-ink-gray-5">{{ selected_operations.length }} {{ __("ops") }}</span>
									<span class="flex-1" />
									<span :class="open_sections.operations ? 'lucide-chevron-down' : 'lucide-chevron-right'" class="size-3.5 text-ink-gray-5" />
								</button>
								<div v-if="open_sections.operations" class="mt-2.5 space-y-2">
									<div v-if="selected_operations.length" class="space-y-1">
										<ItemListRow
											v-for="op in selected_operations"
											:key="op.node_id"
											size="sm"
											class="cursor-pointer rounded-4 border border-outline-gray-1 hover:bg-surface-gray-1"
											@click="jump_to_node(op.node_id)"
										>
											<template #prefix>
												<Badge theme="blue" size="sm" :label="String(op.sequence_id || '•')" />
											</template>
											<template #label>
												<div class="truncate text-xs font-medium text-ink-gray-8">{{ op.node_label || op.operation || __("Operation") }}</div>
											</template>
											<template #suffix>
												<span class="text-2xs text-ink-gray-5">{{ op.time_in_mins || 0 }}m</span>
											</template>
										</ItemListRow>
									</div>
									<div v-else class="rounded-4 border border-dashed border-outline-gray-2 px-2.5 py-2 text-center text-2xs text-ink-gray-5">
										{{ __("No direct operations on finished good") }}
									</div>
									<div v-if="!is_locked" class="flex flex-wrap gap-1.5">
										<Button :label="__('Add operation')" icon-left="lucide-plus" variant="subtle" size="sm" @click="add_child(selected_node, 'Operation')" />
										<Button :label="__('From routing')" icon-left="lucide-route" variant="ghost" size="sm" @click="open_add_routing_dialog(selected_node)" />
									</div>
								</div>
							</div>

							<!-- Not linked to an operation -->
							<div class="py-3">
								<button type="button" class="flex w-full items-center gap-2 text-left" @click="toggle_section('unlinked_mats')">
									<span class="lucide-unlink size-3.5 text-ink-gray-6" aria-hidden="true" />
									<span class="text-xs font-semibold text-ink-gray-9">{{ __("Not linked to an operation") }}</span>
									<span v-if="!open_sections.unlinked_mats" class="truncate text-2xs text-ink-gray-5">{{ selected_unlinked_materials.length }}</span>
									<span class="flex-1" />
									<span :class="open_sections.unlinked_mats ? 'lucide-chevron-down' : 'lucide-chevron-right'" class="size-3.5 text-ink-gray-5" />
								</button>
								<div v-if="open_sections.unlinked_mats" class="mt-2.5 space-y-2">
									<div v-if="selected_unlinked_materials.length" class="space-y-1">
										<ItemListRow
											v-for="m in selected_unlinked_materials"
											:key="m.node_id"
											size="sm"
											class="cursor-pointer rounded-4 border border-outline-gray-1 hover:bg-surface-gray-1"
											@click="jump_to_node(m.node_id)"
										>
											<template #prefix>
												<span :class="[NODE_META[m.node_type]?.icon || 'lucide-box', 'size-3.5 text-ink-gray-6']" />
											</template>
											<template #label>
												<div class="truncate text-xs font-medium text-ink-gray-8">{{ m.node_label || m.item_name || m.item_code }}</div>
											</template>
											<template #suffix>
												<span class="text-2xs text-ink-gray-5">{{ m.qty }} {{ m.uom }}</span>
											</template>
										</ItemListRow>
									</div>
									<div class="text-2xs text-ink-gray-5">
										{{ __("Issued for the whole BOM. Drag one onto an operation to link it.") }}
									</div>
								</div>
							</div>

							<!-- Outputs besides the main item -->
							<div class="py-3">
								<button type="button" class="flex w-full items-center gap-2 text-left" @click="toggle_section('outputs')">
									<span class="lucide-git-fork size-3.5 text-ink-gray-6" aria-hidden="true" />
									<span class="text-xs font-semibold text-ink-gray-9">{{ __("Outputs besides the main item") }}</span>
									<span v-if="!open_sections.outputs" class="truncate text-2xs text-ink-gray-5">{{ selected_outputs.length }}</span>
									<span class="flex-1" />
									<span :class="open_sections.outputs ? 'lucide-chevron-down' : 'lucide-chevron-right'" class="size-3.5 text-ink-gray-5" />
								</button>
								<div v-if="open_sections.outputs" class="mt-2.5 space-y-2">
									<div v-if="selected_outputs.length" class="space-y-1">
										<ItemListRow
											v-for="o in selected_outputs"
											:key="o.node_id"
											size="sm"
											class="cursor-pointer rounded-4 border border-outline-gray-1 hover:bg-surface-gray-1"
											@click="jump_to_node(o.node_id)"
										>
											<template #prefix>
												<Badge :theme="NODE_BADGE_THEMES[o.node_type] || 'gray'" size="sm" :label="o.node_type === 'Additional Finished Good' ? 'FG' : o.node_type" />
											</template>
											<template #label>
												<div class="truncate text-xs font-medium text-ink-gray-8">{{ o.node_label || o.item_name || o.item_code }}</div>
											</template>
											<template #suffix>
												<span class="text-2xs text-ink-gray-5">{{ o.qty }} {{ o.uom }}</span>
											</template>
										</ItemListRow>
									</div>
									<div v-else class="text-2xs text-ink-gray-5">{{ __("No co-products, by-products, or scrap added yet.") }}</div>
								</div>
							</div>

							<!-- Production rules -->
							<div class="py-3">
								<button type="button" class="flex w-full items-center gap-2 text-left" @click="toggle_section('prod_rules')">
									<span class="lucide-sliders-horizontal size-3.5 text-ink-gray-6" aria-hidden="true" />
									<span class="text-xs font-semibold text-ink-gray-9">{{ __("Production rules") }}</span>
									<span v-if="!open_sections.prod_rules" class="truncate text-2xs text-ink-gray-5">
										{{ builder?.transfer_material_against || "Work Order" }}{{ builder?.inspection_required ? " · QI" : "" }}{{ builder?.allow_alternative_item ? " · Alt" : "" }}
									</span>
									<span class="flex-1" />
									<span :class="open_sections.prod_rules ? 'lucide-chevron-down' : 'lucide-chevron-right'" class="size-3.5 text-ink-gray-5" />
								</button>
								<div v-if="open_sections.prod_rules && builder" class="mt-2.5 space-y-2.5">
									<div class="space-y-1">
										<FormLabel :label="__('Transfer materials against')" />
										<TabButtons
											:modelValue="builder.transfer_material_against || 'Work Order'"
											:options="TRANSFER_AGAINST_OPTIONS"
											:fluid="true"
											@update:modelValue="(v) => { if (!is_locked) { builder.transfer_material_against = v; dirty = true; commit_history(__('Changed transfer against')); } }"
										/>
									</div>
									<div class="space-y-1">
										<FormLabel :label="__('Backflush based on')" />
										<Select
											:modelValue="builder.backflush_based_on || ''"
											:options="BACKFLUSH_OPTIONS"
											:disabled="is_locked"
											@update:modelValue="(v) => { builder.backflush_based_on = v; dirty = true; commit_history(__('Changed backflush rule')); }"
										/>
									</div>
									<Switch
										:modelValue="Boolean(builder.inspection_required)"
										:label="__('Quality inspection')"
										:description="builder.quality_inspection_template ? `${__('Template')}: ${builder.quality_inspection_template}` : ''"
										:disabled="is_locked"
										@update:modelValue="(v) => { builder.inspection_required = v ? 1 : 0; dirty = true; commit_history(__('Toggled quality inspection')); }"
									/>
									<LinkField
										v-if="builder.inspection_required"
										v-model="builder.quality_inspection_template"
										doctype="Quality Inspection Template"
										:label="__('QI Template')"
										:disabled="is_locked"
										@update:modelValue="() => { dirty = true; commit_history(__('Changed QI template')); }"
									/>
									<Switch
										:modelValue="Boolean(builder.allow_alternative_item)"
										:label="__('Allow alternative items')"
										:disabled="is_locked"
										@update:modelValue="(v) => { builder.allow_alternative_item = v ? 1 : 0; dirty = true; commit_history(__('Toggled alternative items')); }"
									/>
									<LinkField
										v-model="builder.project"
										doctype="Project"
										:label="__('Project')"
										:disabled="is_locked"
										@update:modelValue="() => { dirty = true; commit_history(__('Changed project')); }"
									/>
									<Switch
										:modelValue="Boolean(builder.track_semi_finished_goods)"
										:label="__('Produce item per operation')"
										:description="__('Track semi-finished goods, WIP and FG warehouses per step')"
										:disabled="is_locked"
										@update:modelValue="(v) => { builder.track_semi_finished_goods = v ? 1 : 0; dirty = true; commit_history(__('Toggled Produce item per operation')); }"
									/>
									<div class="grid grid-cols-2 gap-2 pt-0.5">
										<Switch
											:modelValue="builder.is_active === undefined || builder.is_active === null ? true : Boolean(builder.is_active)"
											:label="__('Active BOM')"
											:disabled="is_locked"
											@update:modelValue="(v) => { builder.is_active = v ? 1 : 0; dirty = true; commit_history(__('Toggled active status')); }"
										/>
										<Switch
											:modelValue="builder.is_default === undefined || builder.is_default === null ? true : Boolean(builder.is_default)"
											:label="__('Default BOM')"
											:disabled="is_locked"
											@update:modelValue="(v) => { builder.is_default = v ? 1 : 0; dirty = true; commit_history(__('Toggled default BOM')); }"
										/>
									</div>
								</div>
							</div>
						</template>

						<!-- SUB-BOM -->
						<template v-else-if="selected_node.node_type === 'Sub-BOM'">
							<template v-if="insp_tab === 'details'">
								<!-- Basics -->
								<div class="py-3">
									<button type="button" class="flex w-full items-center gap-2 text-left" @click="toggle_section('basics')">
										<span class="lucide-file-text size-3.5 text-ink-gray-6" aria-hidden="true" />
										<span class="text-xs font-semibold text-ink-gray-9">{{ __("Basics") }}</span>
										<span class="flex-1" />
										<span :class="open_sections.basics ? 'lucide-chevron-down' : 'lucide-chevron-right'" class="size-3.5 text-ink-gray-5" />
									</button>
									<div v-if="open_sections.basics" class="mt-2.5 space-y-2.5">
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
												:label="__('Quantity')"
												:required="true"
												v-model="selected_node.qty"
												:disabled="is_locked"
												@update:modelValue="mark_field_edit(`qty_${selected_node.node_id}`, __('Updated quantity'))"
											/>
											<LinkField
												v-model="selected_node.uom"
												doctype="UOM"
												:label="__('UOM')"
												:required="true"
												:disabled="is_locked"
												@update:modelValue="() => { dirty = true; commit_history(__('Changed UOM')); refresh_node_rate_and_stock(selected_node); }"
											/>
										</div>
										<div class="grid grid-cols-2 gap-2">
											<LinkField
												v-model="selected_node.warehouse"
												doctype="Warehouse"
												:label="__('Source warehouse')"
												:disabled="is_locked"
												@update:modelValue="() => { dirty = true; commit_history(__('Changed warehouse')); refresh_node_rate_and_stock(selected_node); }"
											/>
											<LinkField
												v-model="selected_node.target_warehouse"
												doctype="Warehouse"
												:label="__('Target warehouse')"
												:disabled="is_locked"
												@update:modelValue="() => { dirty = true; commit_history(__('Changed target warehouse')); }"
											/>
										</div>
										<FormControl
											type="number"
											:label="__('Process loss %')"
											v-model="selected_node.process_loss_percentage"
											:disabled="is_locked"
											@update:modelValue="mark_field_edit(`loss_${selected_node.node_id}`, __('Updated process loss %'))"
										/>
										<FormControl
											type="textarea"
											:rows="2"
											:label="__('Description')"
											v-model="selected_node.description"
											:disabled="is_locked"
											@update:modelValue="mark_field_edit(`desc_${selected_node.node_id}`, __('Updated description'))"
										/>
										<FormControl
											type="select"
											:label="__('Used in')"
											v-model="selected_node.parent_node"
											:options="valid_parent_options"
											:disabled="is_locked"
											@update:modelValue="() => { dirty = true; commit_history(__('Moved card parent')); }"
										/>
										<div class="flex items-center justify-between rounded-4 bg-surface-gray-1 px-2.5 py-2 text-xs">
											<span class="text-ink-gray-6">{{ per_box_text(selected_node) }}</span>
											<span class="font-semibold text-ink-gray-9">{{ format_curr(selected_sub_cost?.summary.unit_cost) }} {{ __("each") }}</span>
										</div>
									</div>
								</div>

								<!-- How it is made -->
								<div class="py-3">
									<button type="button" class="flex w-full items-center gap-2 text-left" @click="toggle_section('operations')">
										<span class="lucide-cog size-3.5 text-ink-gray-6" aria-hidden="true" />
										<span class="text-xs font-semibold text-ink-gray-9">{{ __("How it is made") }}</span>
										<span v-if="!open_sections.operations" class="truncate text-2xs text-ink-gray-5">
											{{ selected_node.routing || `${selected_operations.length} ${__("ops")}` }}
										</span>
										<span class="flex-1" />
										<span :class="open_sections.operations ? 'lucide-chevron-down' : 'lucide-chevron-right'" class="size-3.5 text-ink-gray-5" />
									</button>
									<div v-if="open_sections.operations" class="mt-2.5 space-y-2.5">
										<div class="flex items-end gap-1.5">
											<div class="min-w-0 flex-1">
												<LinkField
													v-model="selected_node.routing"
													doctype="Routing"
													:label="__('Routing')"
													:disabled="is_locked"
													@update:modelValue="() => { dirty = true; commit_history(__('Changed Sub-BOM routing')); }"
												/>
											</div>
											<Button
												v-if="!is_locked"
												:label="__('Import Ops')"
												size="sm"
												@click="import_routing_operations(selected_node)"
											/>
										</div>
										<div v-if="selected_operations.length" class="space-y-1">
											<ItemListRow
												v-for="op in selected_operations"
												:key="op.node_id"
												size="sm"
												class="cursor-pointer rounded-4 border border-outline-gray-1 hover:bg-surface-gray-1"
												@click="jump_to_node(op.node_id)"
											>
												<template #prefix>
													<Badge theme="blue" size="sm" :label="String(op.sequence_id || '•')" />
												</template>
												<template #label>
													<div class="truncate text-xs font-medium text-ink-gray-8">{{ op.node_label || op.operation }}</div>
												</template>
												<template #suffix>
													<span class="text-2xs text-ink-gray-5">{{ op.time_in_mins || 0 }}m</span>
												</template>
											</ItemListRow>
										</div>
										<div v-if="!is_locked" class="flex flex-wrap gap-1.5">
											<Button :label="__('Add operation')" icon-left="lucide-plus" variant="subtle" size="sm" @click="add_child(selected_node, 'Operation')" />
											<Button :label="__('From routing')" icon-left="lucide-route" variant="ghost" size="sm" @click="open_add_routing_dialog(selected_node)" />
										</div>
									</div>
								</div>

								<!-- Outputs besides main item -->
								<div v-if="selected_outputs.length" class="py-3">
									<button type="button" class="flex w-full items-center gap-2 text-left" @click="toggle_section('outputs')">
										<span class="lucide-git-fork size-3.5 text-ink-gray-6" aria-hidden="true" />
										<span class="text-xs font-semibold text-ink-gray-9">{{ __("Outputs besides the main item") }}</span>
										<span class="flex-1" />
										<span :class="open_sections.outputs ? 'lucide-chevron-down' : 'lucide-chevron-right'" class="size-3.5 text-ink-gray-5" />
									</button>
									<div v-if="open_sections.outputs" class="mt-2.5 space-y-1">
										<ItemListRow
											v-for="o in selected_outputs"
											:key="o.node_id"
											size="sm"
											class="cursor-pointer rounded-4 border border-outline-gray-1 hover:bg-surface-gray-1"
											@click="jump_to_node(o.node_id)"
										>
											<template #prefix>
												<Badge :theme="NODE_BADGE_THEMES[o.node_type] || 'gray'" size="sm" :label="o.node_type" />
											</template>
											<template #label>
												<div class="truncate text-xs font-medium text-ink-gray-8">{{ o.node_label || o.item_name || o.item_code }}</div>
											</template>
											<template #suffix>
												<span class="text-2xs text-ink-gray-5">{{ o.qty }} {{ o.uom }}</span>
											</template>
										</ItemListRow>
									</div>
								</div>

								<!-- Production rules -->
								<div class="py-3">
									<button type="button" class="flex w-full items-center gap-2 text-left" @click="toggle_section('prod_rules')">
										<span class="lucide-sliders-horizontal size-3.5 text-ink-gray-6" aria-hidden="true" />
										<span class="text-xs font-semibold text-ink-gray-9">{{ __("Production rules") }}</span>
										<span v-if="!open_sections.prod_rules" class="truncate text-2xs text-ink-gray-5">
											{{ selected_node.is_phantom_bom ? __("Phantom") : selected_node.do_not_explode ? __("Do not explode") : (selected_node.transfer_material_against || __("Same as design")) }}
										</span>
										<span class="flex-1" />
										<span :class="open_sections.prod_rules ? 'lucide-chevron-down' : 'lucide-chevron-right'" class="size-3.5 text-ink-gray-5" />
									</button>
									<div v-if="open_sections.prod_rules" class="mt-2.5 space-y-2.5">
										<Switch
											:modelValue="Boolean(selected_node.is_phantom_bom)"
											:label="__('Phantom')"
											:description="__('Skip this BOM in production, use its materials directly')"
											:disabled="is_locked"
											@update:modelValue="(v) => set_node_prop(selected_node, 'is_phantom_bom', v ? 1 : 0, __('Toggled Phantom BOM'))"
										/>
										<Switch
											:modelValue="Boolean(selected_node.do_not_explode)"
											:label="__('Do not explode')"
											:description="__('Treat as one bought-in part in the parent BOM')"
											:disabled="is_locked"
											@update:modelValue="(v) => set_node_prop(selected_node, 'do_not_explode', v ? 1 : 0, __('Toggled Do Not Explode'))"
										/>
										<Switch
											:modelValue="Boolean(selected_node.is_phantom_item)"
											:label="__('Phantom item')"
											:description="__('Explode phantom sub-assembly directly in Work Order')"
											:disabled="is_locked"
											@update:modelValue="(v) => set_node_prop(selected_node, 'is_phantom_item', v ? 1 : 0, __('Toggled Phantom item'))"
										/>
										<Switch
											:modelValue="Boolean(selected_node.track_semi_finished_goods)"
											:label="__('Produce item per operation')"
											:description="__('Track semi-finished goods on each operation')"
											:disabled="is_locked"
											@update:modelValue="(v) => set_node_prop(selected_node, 'track_semi_finished_goods', v ? 1 : 0, __('Toggled Produce item per operation'))"
										/>
										<Switch
											:modelValue="Boolean(selected_node.exclude_from_bom)"
											:label="__('Exclude from BOM')"
											:description="__('Keep in tree for reference only without generating a BOM row')"
											:disabled="is_locked"
											@update:modelValue="(v) => set_node_prop(selected_node, 'exclude_from_bom', v ? 1 : 0, __('Toggled Exclude from BOM'))"
										/>
										<div class="grid grid-cols-2 gap-2">
											<Switch
												:modelValue="selected_node.is_active === undefined || selected_node.is_active === null ? true : Boolean(selected_node.is_active)"
												:label="__('Active BOM')"
												:disabled="is_locked"
												@update:modelValue="(v) => set_node_prop(selected_node, 'is_active', v ? 1 : 0, __('Toggled Sub-BOM active'))"
											/>
											<Switch
												:modelValue="selected_node.is_default === undefined || selected_node.is_default === null ? true : Boolean(selected_node.is_default)"
												:label="__('Default BOM')"
												:disabled="is_locked"
												@update:modelValue="(v) => set_node_prop(selected_node, 'is_default', v ? 1 : 0, __('Toggled Sub-BOM default'))"
											/>
										</div>
										<Switch
											:modelValue="Boolean(selected_node.inspection_required)"
											:label="__('Quality inspection')"
											:description="selected_node.quality_inspection_template || ''"
											:disabled="is_locked"
											@update:modelValue="(v) => set_node_prop(selected_node, 'inspection_required', v ? 1 : 0, __('Toggled Quality Inspection'))"
										/>
										<LinkField
											v-if="selected_node.inspection_required"
											v-model="selected_node.quality_inspection_template"
											doctype="Quality Inspection Template"
											:label="__('QI Template')"
											:disabled="is_locked"
											@update:modelValue="() => { dirty = true; commit_history(__('Changed Sub-BOM QI template')); }"
										/>
										<div class="space-y-1">
											<FormLabel :label="__('Transfer materials against')" />
											<TabButtons
												:modelValue="selected_node.transfer_material_against || ''"
												:options="SUB_TRANSFER_OPTIONS"
												:fluid="true"
												@update:modelValue="(v) => !is_locked && set_node_prop(selected_node, 'transfer_material_against', v, __('Changed Sub-BOM transfer rule'))"
											/>
											<div v-if="!selected_node.transfer_material_against" class="flex items-center gap-1 text-2xs text-ink-blue-6">
												<span class="lucide-corner-down-right size-3" aria-hidden="true" />
												<span>{{ __("Design uses {0}", [builder?.transfer_material_against || "Work Order"]) }}</span>
											</div>
										</div>
									</div>
								</div>

								<!-- Sourcing -->
								<div class="py-3">
									<button type="button" class="flex w-full items-center gap-2 text-left" @click="toggle_section('sourcing')">
										<span class="lucide-truck size-3.5 text-ink-gray-6" aria-hidden="true" />
										<span class="text-xs font-semibold text-ink-gray-9">{{ __("Sourcing") }}</span>
										<span v-if="!open_sections.sourcing" class="truncate text-2xs text-ink-gray-5">
											{{ selected_node.sourced_by_supplier ? __("Supplier provides") : selected_node.allow_alternative_item ? __("Alternatives allowed") : __("Default") }}
										</span>
										<span class="flex-1" />
										<span :class="open_sections.sourcing ? 'lucide-chevron-down' : 'lucide-chevron-right'" class="size-3.5 text-ink-gray-5" />
									</button>
									<div v-if="open_sections.sourcing" class="mt-2.5 space-y-2.5">
										<Switch
											:modelValue="Boolean(selected_node.allow_alternative_item)"
											:label="__('Allow alternative item')"
											:disabled="is_locked"
											@update:modelValue="(v) => set_node_prop(selected_node, 'allow_alternative_item', v ? 1 : 0, __('Toggled alternative item'))"
										/>
										<Switch
											:modelValue="Boolean(selected_node.sourced_by_supplier)"
											:label="__('Supplier provides this')"
											:description="__('For subcontracting')"
											:disabled="is_locked"
											@update:modelValue="(v) => set_node_prop(selected_node, 'sourced_by_supplier', v ? 1 : 0, __('Toggled supplier provided'))"
										/>
										<Switch
											:modelValue="selected_node.include_item_in_manufacturing === undefined || selected_node.include_item_in_manufacturing === null ? true : Boolean(selected_node.include_item_in_manufacturing)"
											:label="__('Include in manufacturing')"
											:description="__('Include in Work Order material issue (uncheck for reference items)')"
											:disabled="is_locked"
											@update:modelValue="(v) => set_node_prop(selected_node, 'include_item_in_manufacturing', v ? 1 : 0, __('Toggled Include in manufacturing'))"
										/>
										<Switch
											:modelValue="Boolean(selected_node.is_phantom_item)"
											:label="__('Phantom item')"
											:disabled="is_locked"
											@update:modelValue="(v) => set_node_prop(selected_node, 'is_phantom_item', v ? 1 : 0, __('Toggled Phantom item'))"
										/>
										<Switch
											:modelValue="Boolean(selected_node.exclude_from_bom)"
											:label="__('Exclude from BOM')"
											:description="__('Keep on canvas for reference without adding to generated BOM')"
											:disabled="is_locked"
											@update:modelValue="(v) => set_node_prop(selected_node, 'exclude_from_bom', v ? 1 : 0, __('Toggled Exclude from BOM'))"
										/>
									</div>
								</div>
							</template>

							<div v-else-if="insp_tab === 'stock'" class="space-y-3 py-3">
								<div class="divide-y divide-outline-gray-1 rounded-5 border border-outline-gray-2">
									<div class="flex justify-between px-3 py-2">
										<span class="text-ink-gray-6">{{ __("Needed for this batch") }}</span>
										<b class="font-medium text-ink-gray-9">{{ selected_node.required_qty ?? selected_node.qty ?? 0 }} {{ selected_node.uom }}</b>
									</div>
									<div class="flex justify-between px-3 py-2">
										<span class="text-ink-gray-6">{{ __("In stock") }}</span>
										<b class="font-medium text-ink-gray-9">{{ selected_node.available_stock ?? 0 }} {{ selected_node.stock_uom || selected_node.uom }}</b>
									</div>
									<div class="flex justify-between px-3 py-2">
										<span class="text-ink-gray-6">{{ __("Reserved") }}</span>
										<b class="font-medium text-ink-gray-9">{{ selected_node.reserved_stock ?? 0 }} {{ selected_node.stock_uom || selected_node.uom }}</b>
									</div>
									<div class="flex justify-between px-3 py-2">
										<span class="text-ink-gray-6">{{ __("Status") }}</span>
										<Badge
											:theme="selected_node.stock_status === 'Sufficient' ? 'green' : selected_node.stock_status === 'Partial Availability' ? 'amber' : 'red'"
											size="sm"
											:label="selected_node.stock_status || __('Shortage')"
										/>
									</div>
								</div>
								<div class="flex flex-wrap gap-2">
									<Button :label="__('Refresh stock')" icon-left="lucide-refresh-cw" variant="subtle" size="sm" @click="refresh_node_rate_and_stock(selected_node)" />
									<Button
										v-if="selected_node.item_code"
										:label="__('Material Request')"
										icon-left="lucide-file-text"
										variant="ghost"
										size="sm"
										@click="create_material_request({ item_code: selected_node.item_code, required_qty: selected_node.required_qty ?? selected_node.qty, shortage_qty: Math.max(0, (selected_node.required_qty ?? selected_node.qty) - (selected_node.net_available_stock ?? 0)), warehouse: selected_node.warehouse || builder?.warehouse })"
									/>
								</div>
							</div>

							<div v-else-if="insp_tab === 'cost'" class="space-y-3 py-3">
								<div class="divide-y divide-outline-gray-1 rounded-5 border border-outline-gray-2">
									<div class="flex justify-between px-3 py-2">
										<span class="text-ink-gray-6">{{ __("Materials") }}</span>
										<b class="font-medium text-ink-gray-9">{{ format_curr(selected_sub_cost?.summary.materials_cost) }}</b>
									</div>
									<div class="flex justify-between px-3 py-2">
										<span class="text-ink-gray-6">{{ __("Operations") }}</span>
										<b class="font-medium text-ink-gray-9">{{ format_curr(selected_sub_cost?.summary.operating_cost) }}</b>
									</div>
									<div class="flex justify-between px-3 py-2">
										<span class="text-ink-green-6">{{ __("Recovered") }}</span>
										<b class="font-medium text-ink-green-7">-{{ format_curr(selected_sub_cost?.summary.recovered_cost) }}</b>
									</div>
									<div class="flex justify-between bg-surface-gray-1 px-3 py-2 font-semibold text-ink-gray-9">
										<span>{{ __("Total ({0} each)", [format_curr(selected_sub_cost?.summary.unit_cost)]) }}</span>
										<span>{{ format_curr(selected_sub_cost?.summary.total_cost) }}</span>
									</div>
								</div>
							</div>
						</template>

						<!-- OPERATION -->
						<template v-else-if="selected_node.node_type === 'Operation'">
							<div class="py-3">
								<button type="button" class="flex w-full items-center gap-2 text-left" @click="toggle_section('op_main')">
									<span class="lucide-file-text size-3.5 text-ink-gray-6" aria-hidden="true" />
									<span class="text-xs font-semibold text-ink-gray-9">{{ __("Operation") }}</span>
									<span class="flex-1" />
									<span :class="open_sections.op_main ? 'lucide-chevron-down' : 'lucide-chevron-right'" class="size-3.5 text-ink-gray-5" />
								</button>
								<div v-if="open_sections.op_main" class="mt-2.5 space-y-2.5">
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
											:label="__('Order')"
											v-model="selected_node.sequence_id"
											:disabled="is_locked"
											@update:modelValue="mark_field_edit(`seq_${selected_node.node_id}`, __('Updated operation order'))"
										/>
										<FormControl
											type="number"
											:label="__('Time')"
											v-model="selected_node.time_in_mins"
											:disabled="is_locked"
											@update:modelValue="() => { recalc_op_cost(selected_node); mark_field_edit(`mins_${selected_node.node_id}`, __('Updated operation duration')); }"
										>
											<template #suffix>
												<span class="text-2xs text-ink-gray-5">min</span>
											</template>
										</FormControl>
									</div>
									<FormControl
										type="select"
										:label="__('Parent assembly')"
										v-model="selected_node.parent_node"
										:options="valid_parent_options"
										:disabled="is_locked"
										@update:modelValue="() => { dirty = true; commit_history(__('Moved operation parent')); }"
									/>
								</div>
							</div>

							<div class="py-3">
								<button type="button" class="flex w-full items-center gap-2 text-left" @click="toggle_section('op_where')">
									<span class="lucide-map-pin size-3.5 text-ink-gray-6" aria-hidden="true" />
									<span class="text-xs font-semibold text-ink-gray-9">{{ __("Where") }}</span>
									<span class="flex-1" />
									<span :class="open_sections.op_where ? 'lucide-chevron-down' : 'lucide-chevron-right'" class="size-3.5 text-ink-gray-5" />
								</button>
								<div v-if="open_sections.op_where" class="mt-2.5 space-y-2.5">
									<LinkField
										v-model="selected_node.workstation_type"
										doctype="Workstation Type"
										:label="__('Workstation type')"
										:disabled="is_locked"
										@update:modelValue="on_workstation_type_change(selected_node)"
									/>
									<LinkField
										v-model="selected_node.workstation"
										doctype="Workstation"
										:label="__('Workstation')"
										:placeholder="__('Any machine of this type')"
										:disabled="is_locked"
										:filters="selected_node.workstation_type ? { workstation_type: selected_node.workstation_type } : null"
										@update:modelValue="on_workstation_change(selected_node)"
									/>
									<div v-if="!selected_node.workstation" class="text-2xs text-ink-gray-5">
										{{ __("Any free machine of this type can be used.") }}
									</div>
								</div>
							</div>

							<div class="py-3">
								<button type="button" class="flex w-full items-center gap-2 text-left" @click="toggle_section('op_cost')">
									<span class="lucide-indian-rupee size-3.5 text-ink-gray-6" aria-hidden="true" />
									<span class="text-xs font-semibold text-ink-gray-9">{{ __("Cost") }}</span>
									<span class="flex-1" />
									<span :class="open_sections.op_cost ? 'lucide-chevron-down' : 'lucide-chevron-right'" class="size-3.5 text-ink-gray-5" />
								</button>
								<div v-if="open_sections.op_cost" class="mt-2.5 space-y-2">
									<div class="grid grid-cols-2 gap-2">
										<FormControl
											type="number"
											:label="__('Hour rate')"
											v-model="selected_node.hour_rate"
											:disabled="is_locked"
											@update:modelValue="() => { recalc_op_cost(selected_node); mark_field_edit(`hr_${selected_node.node_id}`, __('Updated hour rate')); }"
										/>
										<FormControl
											type="number"
											:label="__('Operation cost')"
											v-model="selected_node.operating_cost"
											:disabled="is_locked"
											@update:modelValue="mark_field_edit(`oc_${selected_node.node_id}`, __('Updated operation cost'))"
										/>
									</div>
									<div class="flex items-center justify-between rounded-4 bg-surface-gray-1 px-2.5 py-2 text-2xs text-ink-gray-6">
										<span>{{ selected_node.time_in_mins || 0 }} min × {{ format_curr(selected_node.hour_rate) }}/h</span>
										<strong class="text-xs text-ink-gray-9">{{ format_curr(selected_node.operating_cost) }}</strong>
									</div>
									<Switch
										:modelValue="Boolean(selected_node.fixed_time)"
										:label="__('Fixed time')"
										:description="__('Duration stays fixed instead of scaling per unit')"
										:disabled="is_locked"
										@update:modelValue="(v) => set_node_prop(selected_node, 'fixed_time', v ? 1 : 0, __('Toggled Fixed time'))"
									/>
									<Switch
										:modelValue="Boolean(selected_node.set_cost_based_on_bom_qty)"
										:label="__('Set cost based on BOM qty')"
										:disabled="is_locked"
										@update:modelValue="(v) => set_node_prop(selected_node, 'set_cost_based_on_bom_qty', v ? 1 : 0, __('Toggled cost based on BOM qty'))"
									/>
									<FormControl
										v-if="selected_node.set_cost_based_on_bom_qty"
										type="number"
										:label="__('Batch size')"
										v-model="selected_node.batch_size"
										:disabled="is_locked"
										@update:modelValue="mark_field_edit(`bs_${selected_node.node_id}`, __('Updated operation batch size'))"
									/>
								</div>
							</div>

							<!-- Operation Execution Flags -->
							<div class="py-3">
								<button type="button" class="flex w-full items-center gap-2 text-left" @click="toggle_section('op_flags')">
									<span class="lucide-sliders-horizontal size-3.5 text-ink-gray-6" aria-hidden="true" />
									<span class="text-xs font-semibold text-ink-gray-9">{{ __("Execution options") }}</span>
									<span class="flex-1" />
									<span :class="open_sections.op_flags ? 'lucide-chevron-down' : 'lucide-chevron-right'" class="size-3.5 text-ink-gray-5" />
								</button>
								<div v-if="open_sections.op_flags" class="mt-2.5 space-y-2.5">
									<Switch
										:modelValue="Boolean(selected_node.is_subcontracted)"
										:label="__('Subcontracted operation')"
										:disabled="is_locked"
										@update:modelValue="(v) => set_node_prop(selected_node, 'is_subcontracted', v ? 1 : 0, __('Toggled Subcontracted operation'))"
									/>
									<Switch
										:modelValue="Boolean(selected_node.quality_inspection_required)"
										:label="__('Quality inspection required')"
										:disabled="is_locked"
										@update:modelValue="(v) => set_node_prop(selected_node, 'quality_inspection_required', v ? 1 : 0, __('Toggled Op Quality Inspection'))"
									/>
									<Switch
										:modelValue="Boolean(selected_node.skip_material_transfer)"
										:label="__('Skip material transfer')"
										:disabled="is_locked"
										@update:modelValue="(v) => set_node_prop(selected_node, 'skip_material_transfer', v ? 1 : 0, __('Toggled Skip material transfer'))"
									/>
									<Switch
										:modelValue="Boolean(selected_node.backflush_from_wip_warehouse)"
										:label="__('Backflush raw materials from WIP')"
										:disabled="is_locked"
										@update:modelValue="(v) => set_node_prop(selected_node, 'backflush_from_wip_warehouse', v ? 1 : 0, __('Toggled Backflush from WIP'))"
									/>
								</div>
							</div>

							<!-- Semi-Finished Output (when container enables Track SFG) -->
							<div v-if="selected_op_tracks_sfg" class="py-3">
								<button type="button" class="flex w-full items-center gap-2 text-left" @click="toggle_section('op_sfg')">
									<span class="lucide-package-check size-3.5 text-ink-gray-6" aria-hidden="true" />
									<span class="text-xs font-semibold text-ink-gray-9">{{ __("Step output (Semi-Finished)") }}</span>
									<span class="flex-1" />
									<span :class="open_sections.op_sfg ? 'lucide-chevron-down' : 'lucide-chevron-right'" class="size-3.5 text-ink-gray-5" />
								</button>
								<div v-if="open_sections.op_sfg" class="mt-2.5 space-y-2.5">
									<div class="grid grid-cols-[1fr_80px] gap-2">
										<LinkField
											v-model="selected_node.finished_good"
											doctype="Item"
											:label="__('Step Finished Good')"
											:required="true"
											:disabled="is_locked"
											@update:modelValue="() => { dirty = true; commit_history(__('Updated step finished good')); }"
										/>
										<FormControl
											type="number"
											:label="__('Qty')"
											v-model="selected_node.finished_good_qty"
											:disabled="is_locked"
											@update:modelValue="mark_field_edit(`fgq_${selected_node.node_id}`, __('Updated step output qty'))"
										/>
									</div>
									<Switch
										:modelValue="Boolean(selected_node.is_final_finished_good)"
										:label="__('Final finished good step')"
										:disabled="is_locked"
										@update:modelValue="(v) => set_node_prop(selected_node, 'is_final_finished_good', v ? 1 : 0, __('Toggled final finished good step'))"
									/>
									<LinkField
										v-model="selected_node.source_warehouse"
										doctype="Warehouse"
										:label="__('Source warehouse')"
										:disabled="is_locked"
										@update:modelValue="() => { dirty = true; commit_history(__('Updated op source warehouse')); }"
									/>
									<div class="grid grid-cols-2 gap-2">
										<LinkField
											v-model="selected_node.wip_warehouse"
											doctype="Warehouse"
											:label="__('WIP warehouse')"
											:disabled="is_locked"
											@update:modelValue="() => { dirty = true; commit_history(__('Updated op WIP warehouse')); }"
										/>
										<LinkField
											v-model="selected_node.fg_warehouse"
											doctype="Warehouse"
											:label="__('FG warehouse')"
											:disabled="is_locked"
											@update:modelValue="() => { dirty = true; commit_history(__('Updated op FG warehouse')); }"
										/>
									</div>
								</div>
							</div>

							<div class="py-3">
								<button type="button" class="flex w-full items-center gap-2 text-left" @click="toggle_section('op_mats')">
									<span class="lucide-boxes size-3.5 text-ink-gray-6" aria-hidden="true" />
									<span class="text-xs font-semibold text-ink-gray-9">{{ __("Materials used here") }}</span>
									<span v-if="!open_sections.op_mats" class="truncate text-2xs text-ink-gray-5">{{ selected_children.length }} {{ __("linked") }}</span>
									<span class="flex-1" />
									<span :class="open_sections.op_mats ? 'lucide-chevron-down' : 'lucide-chevron-right'" class="size-3.5 text-ink-gray-5" />
								</button>
								<div v-if="open_sections.op_mats" class="mt-2.5 space-y-2">
									<div v-if="selected_children.length" class="space-y-1">
										<ItemListRow
											v-for="c in selected_children"
											:key="c.node_id"
											size="sm"
											class="cursor-pointer rounded-4 border border-outline-gray-1 hover:bg-surface-gray-1"
											@click="jump_to_node(c.node_id)"
										>
											<template #prefix>
												<span :class="[NODE_META[c.node_type]?.icon || 'lucide-box', 'size-3.5 text-ink-gray-6']" />
											</template>
											<template #label>
												<div class="truncate text-xs font-medium text-ink-gray-8">{{ c.node_label || c.item_name || c.item_code }}</div>
											</template>
											<template #suffix>
												<span class="text-2xs text-ink-gray-5">{{ c.qty }} {{ c.uom }}</span>
											</template>
										</ItemListRow>
									</div>
									<div v-else class="rounded-4 border border-dashed border-outline-gray-2 px-2.5 py-2 text-center text-2xs text-ink-gray-5">
										{{ __("Drag materials here to use them in this operation") }}
									</div>
									<Button v-if="!is_locked" :label="__('Add material')" icon-left="lucide-plus" variant="subtle" size="sm" @click="add_child(selected_node, 'Raw Material')" />
								</div>
							</div>
						</template>

						<!-- RAW MATERIAL -->
						<template v-else-if="selected_node.node_type === 'Raw Material'">
							<template v-if="insp_tab === 'details'">
								<div class="py-3">
									<button type="button" class="flex w-full items-center gap-2 text-left" @click="toggle_section('basics')">
										<span class="lucide-file-text size-3.5 text-ink-gray-6" aria-hidden="true" />
										<span class="text-xs font-semibold text-ink-gray-9">{{ __("Basics") }}</span>
										<span class="flex-1" />
										<span :class="open_sections.basics ? 'lucide-chevron-down' : 'lucide-chevron-right'" class="size-3.5 text-ink-gray-5" />
									</button>
									<div v-if="open_sections.basics" class="mt-2.5 space-y-2.5">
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
												:label="__('Quantity')"
												:required="true"
												v-model="selected_node.qty"
												:disabled="is_locked"
												@update:modelValue="mark_field_edit(`qty_${selected_node.node_id}`, __('Updated material quantity'))"
											/>
											<LinkField
												v-model="selected_node.uom"
												doctype="UOM"
												:label="__('UOM')"
												:required="true"
												:disabled="is_locked"
												@update:modelValue="() => { dirty = true; commit_history(__('Changed UOM')); refresh_node_rate_and_stock(selected_node); }"
											/>
										</div>
										<LinkField
											v-model="selected_node.warehouse"
											doctype="Warehouse"
											:label="__('Warehouse')"
											:disabled="is_locked"
											@update:modelValue="() => { dirty = true; commit_history(__('Changed warehouse')); refresh_node_rate_and_stock(selected_node); }"
										/>
										<FormControl
											type="textarea"
											:rows="2"
											:label="__('Description')"
											v-model="selected_node.description"
											:disabled="is_locked"
											@update:modelValue="mark_field_edit(`desc_${selected_node.node_id}`, __('Updated material description'))"
										/>
										<div class="flex items-center justify-between rounded-4 bg-surface-gray-1 px-2.5 py-2 text-xs">
											<span class="text-ink-gray-6">{{ per_box_text(selected_node) }}</span>
											<span class="font-semibold text-ink-gray-9">{{ format_curr(get_node_amount(selected_node)) }} {{ __("total") }}</span>
										</div>
										<FormControl
											type="select"
											:label="__('Used in operation')"
											v-model="selected_node.parent_node"
											:options="valid_parent_options"
											:disabled="is_locked"
											@update:modelValue="() => { dirty = true; commit_history(__('Changed material operation link')); }"
										/>
									</div>
								</div>

								<div class="py-3">
									<button type="button" class="flex w-full items-center gap-2 text-left" @click="toggle_section('mat_price')">
										<span class="lucide-indian-rupee size-3.5 text-ink-gray-6" aria-hidden="true" />
										<span class="text-xs font-semibold text-ink-gray-9">{{ __("Price") }}</span>
										<span class="flex-1" />
										<span :class="open_sections.mat_price ? 'lucide-chevron-down' : 'lucide-chevron-right'" class="size-3.5 text-ink-gray-5" />
									</button>
									<div v-if="open_sections.mat_price" class="mt-2.5 space-y-2.5">
										<div class="flex items-center justify-between rounded-4 bg-surface-gray-1 px-2.5 py-2 text-xs">
											<span class="font-medium text-ink-gray-9">
												{{ format_curr(selected_node.rate > 0 ? selected_node.rate : (selected_node.unit_price || 0)) }} / {{ selected_node.uom || __("unit") }}
											</span>
											<Badge theme="gray" size="sm" :label="selected_node.rate_basis || builder?.rm_cost_as_per || __('Valuation Rate')" />
										</div>
										<Switch
											:modelValue="manual_price_enabled"
											:label="__('Set a manual price')"
											:description="__('Overrides the valuation rate for this design only')"
											:disabled="is_locked"
											@update:modelValue="(v) => on_manual_price_toggle(selected_node, v)"
										/>
										<FormControl
											v-if="manual_price_enabled"
											type="number"
											:label="`${__('Price per')} ${selected_node.uom || __('unit')}`"
											v-model="selected_node.rate"
											:disabled="is_locked"
											@update:modelValue="(v) => { selected_node.unit_price = Number(v) || 0; selected_node.rate_basis = 'Manual'; mark_field_edit(`rate_${selected_node.node_id}`, __('Updated manual price')); }"
										/>
									</div>
								</div>

								<div class="py-3">
									<button type="button" class="flex w-full items-center gap-2 text-left" @click="toggle_section('mat_stock')">
										<span class="lucide-warehouse size-3.5 text-ink-gray-6" aria-hidden="true" />
										<span class="text-xs font-semibold text-ink-gray-9">{{ __("Stock") }}</span>
										<span class="flex-1" />
										<span :class="open_sections.mat_stock ? 'lucide-chevron-down' : 'lucide-chevron-right'" class="size-3.5 text-ink-gray-5" />
									</button>
									<div v-if="open_sections.mat_stock" class="mt-2.5 space-y-2">
										<div class="divide-y divide-outline-gray-1 rounded-5 border border-outline-gray-2">
											<div class="flex justify-between px-3 py-1.5">
												<span class="text-ink-gray-6">{{ __("Needed for this batch") }}</span>
												<b class="font-medium text-ink-gray-9">{{ selected_node.required_qty ?? selected_node.qty ?? 0 }} {{ selected_node.uom }}</b>
											</div>
											<div class="flex justify-between px-3 py-1.5">
												<span class="text-ink-gray-6">{{ __("In stock") }}</span>
												<b class="font-medium text-ink-gray-9">{{ selected_node.available_stock ?? 0 }} {{ selected_node.stock_uom || selected_node.uom }}</b>
											</div>
											<div class="flex justify-between px-3 py-1.5">
												<span class="text-ink-gray-6">{{ __("Reserved") }}</span>
												<b class="font-medium text-ink-gray-9">{{ selected_node.reserved_stock ?? 0 }} {{ selected_node.stock_uom || selected_node.uom }}</b>
											</div>
											<div class="flex justify-between px-3 py-1.5">
												<span class="text-ink-gray-6">{{ __("Net available") }}</span>
												<Badge
													:theme="selected_node.stock_status === 'Sufficient' ? 'green' : selected_node.stock_status === 'Partial Availability' ? 'amber' : 'red'"
													size="sm"
													:label="`${selected_node.net_available_stock ?? 0} · ${selected_node.stock_status || __('Short')}`"
												/>
											</div>
										</div>
										<div class="flex flex-wrap gap-1.5">
											<Button :label="__('Refresh')" icon-left="lucide-refresh-cw" variant="subtle" size="sm" @click="refresh_node_rate_and_stock(selected_node)" />
											<Button
												v-if="selected_node.item_code"
												:label="__('Material Request')"
												icon-left="lucide-file-text"
												variant="ghost"
												size="sm"
												@click="create_material_request({ item_code: selected_node.item_code, required_qty: selected_node.required_qty ?? selected_node.qty, shortage_qty: Math.max(0, (selected_node.required_qty ?? selected_node.qty) - (selected_node.net_available_stock ?? 0)), warehouse: selected_node.warehouse || builder?.warehouse })"
											/>
										</div>
									</div>
								</div>

								<div class="py-3">
									<button type="button" class="flex w-full items-center gap-2 text-left" @click="toggle_section('sourcing')">
										<span class="lucide-truck size-3.5 text-ink-gray-6" aria-hidden="true" />
										<span class="text-xs font-semibold text-ink-gray-9">{{ __("Sourcing") }}</span>
										<span v-if="!open_sections.sourcing" class="truncate text-2xs text-ink-gray-5">
											{{ selected_node.sourced_by_supplier ? __("Supplier provides") : selected_node.allow_alternative_item ? __("Alternatives allowed") : __("Default") }}
										</span>
										<span class="flex-1" />
										<span :class="open_sections.sourcing ? 'lucide-chevron-down' : 'lucide-chevron-right'" class="size-3.5 text-ink-gray-5" />
									</button>
									<div v-if="open_sections.sourcing" class="mt-2.5 space-y-2.5">
										<Switch
											:modelValue="Boolean(selected_node.allow_alternative_item)"
											:label="__('Allow alternative item')"
											:description="__('Work Order can use a substitute')"
											:disabled="is_locked"
											@update:modelValue="(v) => set_node_prop(selected_node, 'allow_alternative_item', v ? 1 : 0, __('Toggled alternative item'))"
										/>
										<Switch
											:modelValue="Boolean(selected_node.sourced_by_supplier)"
											:label="__('Supplier provides this')"
											:description="__('For subcontracting')"
											:disabled="is_locked"
											@update:modelValue="(v) => set_node_prop(selected_node, 'sourced_by_supplier', v ? 1 : 0, __('Toggled supplier provided'))"
										/>
										<Switch
											:modelValue="selected_node.include_item_in_manufacturing === undefined || selected_node.include_item_in_manufacturing === null ? true : Boolean(selected_node.include_item_in_manufacturing)"
											:label="__('Include in manufacturing')"
											:description="__('Include in Work Order material issue (uncheck for reference items)')"
											:disabled="is_locked"
											@update:modelValue="(v) => set_node_prop(selected_node, 'include_item_in_manufacturing', v ? 1 : 0, __('Toggled Include in manufacturing'))"
										/>
										<Switch
											:modelValue="Boolean(selected_node.is_phantom_item)"
											:label="__('Phantom item')"
											:disabled="is_locked"
											@update:modelValue="(v) => set_node_prop(selected_node, 'is_phantom_item', v ? 1 : 0, __('Toggled Phantom item'))"
										/>
										<Switch
											:modelValue="Boolean(selected_node.exclude_from_bom)"
											:label="__('Exclude from BOM')"
											:description="__('Keep on canvas for reference without adding to generated BOM')"
											:disabled="is_locked"
											@update:modelValue="(v) => set_node_prop(selected_node, 'exclude_from_bom', v ? 1 : 0, __('Toggled Exclude from BOM'))"
										/>
									</div>
								</div>
							</template>

							<div v-else-if="insp_tab === 'stock'" class="space-y-3 py-3">
								<div class="divide-y divide-outline-gray-1 rounded-5 border border-outline-gray-2">
									<div class="flex justify-between px-3 py-2">
										<span class="text-ink-gray-6">{{ __("Needed for this batch") }}</span>
										<b class="font-medium text-ink-gray-9">{{ selected_node.required_qty ?? selected_node.qty ?? 0 }} {{ selected_node.uom }}</b>
									</div>
									<div class="flex justify-between px-3 py-2">
										<span class="text-ink-gray-6">{{ __("In stock") }}</span>
										<b class="font-medium text-ink-gray-9">{{ selected_node.available_stock ?? 0 }} {{ selected_node.stock_uom || selected_node.uom }}</b>
									</div>
									<div class="flex justify-between px-3 py-2">
										<span class="text-ink-gray-6">{{ __("Reserved") }}</span>
										<b class="font-medium text-ink-gray-9">{{ selected_node.reserved_stock ?? 0 }} {{ selected_node.stock_uom || selected_node.uom }}</b>
									</div>
									<div class="flex justify-between px-3 py-2">
										<span class="text-ink-gray-6">{{ __("Net available") }}</span>
										<b class="font-medium text-ink-gray-9">{{ selected_node.net_available_stock ?? 0 }} {{ selected_node.stock_uom || selected_node.uom }}</b>
									</div>
									<div class="flex justify-between px-3 py-2">
										<span class="text-ink-gray-6">{{ __("Status") }}</span>
										<Badge
											:theme="selected_node.stock_status === 'Sufficient' ? 'green' : selected_node.stock_status === 'Partial Availability' ? 'amber' : 'red'"
											size="sm"
											:label="selected_node.stock_status || __('Short')"
										/>
									</div>
								</div>
								<div class="flex gap-2">
									<Button :label="__('Refresh stock')" icon-left="lucide-refresh-cw" variant="subtle" size="sm" @click="refresh_node_rate_and_stock(selected_node)" />
									<Button
										v-if="selected_node.item_code"
										:label="__('Material Request')"
										icon-left="lucide-file-text"
										variant="ghost"
										size="sm"
										@click="create_material_request({ item_code: selected_node.item_code, required_qty: selected_node.required_qty ?? selected_node.qty, shortage_qty: Math.max(0, (selected_node.required_qty ?? selected_node.qty) - (selected_node.net_available_stock ?? 0)), warehouse: selected_node.warehouse || builder?.warehouse })"
									/>
								</div>
							</div>

							<div v-else-if="insp_tab === 'where_used'" class="space-y-2 py-3">
								<div v-if="!where_used_nodes.length" class="text-xs text-ink-gray-5">
									{{ __("Select an item to see where it is used across this design.") }}
								</div>
								<ItemListRow
									v-for="wu in where_used_nodes"
									:key="wu.node_id"
									size="sm"
									:selected="wu.node_id === selected_node.node_id"
									class="cursor-pointer rounded-4 border border-outline-gray-1 hover:bg-surface-gray-1"
									@click="jump_to_node(wu.node_id)"
								>
									<template #prefix>
										<span :class="[NODE_META[wu.node_type]?.icon || 'lucide-box', 'size-3.5 text-ink-gray-6']" />
									</template>
									<template #label>
										<div class="truncate text-xs font-medium text-ink-gray-9">{{ wu.parent_label }}</div>
										<div class="truncate text-2xs text-ink-gray-5">{{ wu.qty }} {{ wu.uom }}</div>
									</template>
									<template #suffix>
										<span class="text-xs font-medium text-ink-gray-8">{{ format_curr(wu.amount) }}</span>
									</template>
								</ItemListRow>
							</div>
						</template>

						<!-- SECONDARY OUTPUTS -->
						<template v-else>
							<div class="py-3">
								<button type="button" class="flex w-full items-center gap-2 text-left" @click="toggle_section('sec_output')">
									<span class="lucide-file-text size-3.5 text-ink-gray-6" aria-hidden="true" />
									<span class="text-xs font-semibold text-ink-gray-9">{{ __("Output") }}</span>
									<span class="flex-1" />
									<span :class="open_sections.sec_output ? 'lucide-chevron-down' : 'lucide-chevron-right'" class="size-3.5 text-ink-gray-5" />
								</button>
								<div v-if="open_sections.sec_output" class="mt-2.5 space-y-2.5">
									<div class="space-y-1">
										<FormLabel :label="__('Type')" />
										<TabButtons
											:modelValue="selected_node.node_type"
											:options="SECONDARY_TAB_OPTIONS"
											:fluid="true"
											@update:modelValue="(v) => !is_locked && set_node_prop(selected_node, 'node_type', v, __('Changed output type'))"
										/>
									</div>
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
											:label="__('Quantity')"
											:required="true"
											v-model="selected_node.qty"
											:disabled="is_locked"
											@update:modelValue="mark_field_edit(`qty_${selected_node.node_id}`, __('Updated output quantity'))"
										/>
										<LinkField
											v-model="selected_node.uom"
											doctype="UOM"
											:label="__('UOM')"
											:required="true"
											:disabled="is_locked"
											@update:modelValue="() => { dirty = true; commit_history(__('Changed UOM')); }"
										/>
									</div>
									<div class="grid grid-cols-2 gap-2">
										<FormControl
											type="number"
											:label="__('Process loss %')"
											v-model="selected_node.process_loss_per"
											:disabled="is_locked"
											@update:modelValue="mark_field_edit(`loss_${selected_node.node_id}`, __('Updated process loss'))"
										/>
										<FormControl
											type="select"
											:label="__('Output of')"
											v-model="selected_node.parent_node"
											:options="valid_parent_options"
											:disabled="is_locked"
											@update:modelValue="() => { dirty = true; commit_history(__('Changed output parent')); }"
										/>
									</div>
								</div>
							</div>

							<div class="py-3">
								<button type="button" class="flex w-full items-center gap-2 text-left" @click="toggle_section('sec_value')">
									<span class="lucide-indian-rupee size-3.5 text-ink-gray-6" aria-hidden="true" />
									<span class="text-xs font-semibold text-ink-gray-9">{{ __("Value") }}</span>
									<span class="flex-1" />
									<span :class="open_sections.sec_value ? 'lucide-chevron-down' : 'lucide-chevron-right'" class="size-3.5 text-ink-gray-5" />
								</button>
								<div v-if="open_sections.sec_value" class="mt-2.5 space-y-2.5">
									<div class="space-y-1">
										<FormLabel :label="__('Value it by')" />
										<TabButtons
											:modelValue="selected_node.valuation_type || 'Valuation Rate'"
											:options="VALUATION_TYPE_OPTIONS"
											:fluid="true"
											@update:modelValue="(v) => { if (!is_locked) { selected_node.valuation_type = v; if (v !== 'Manual') selected_node.rate = 0; dirty = true; commit_history(__('Changed valuation type')); refresh_node_rate_and_stock(selected_node); } }"
										/>
									</div>
									<FormControl
										v-if="selected_node.valuation_type === '% of Component Cost'"
										type="number"
										:label="__('Share of component cost (%)')"
										v-model="selected_node.cost_allocation_per"
										:description="__('Main item keeps {0}%', [Math.max(0, 100 - (Number(selected_node.cost_allocation_per) || 0))])"
										:disabled="is_locked"
										@update:modelValue="mark_field_edit(`alloc_${selected_node.node_id}`, __('Updated cost allocation %'))"
									/>
									<FormControl
										v-else-if="selected_node.valuation_type === 'Manual'"
										type="number"
										:label="`${__('Value per')} ${selected_node.uom || __('unit')}`"
										v-model="selected_node.rate"
										:disabled="is_locked"
										@update:modelValue="(v) => { selected_node.unit_price = Number(v) || 0; selected_node.rate_basis = 'Manual'; mark_field_edit(`rate_${selected_node.node_id}`, __('Updated manual output value')); }"
									/>
									<div v-else class="flex items-center justify-between rounded-4 bg-surface-gray-1 px-2.5 py-2 text-xs">
										<span class="text-ink-gray-6">{{ __("Value from item valuation rate") }}</span>
										<strong class="text-ink-gray-9">{{ format_curr(selected_node.unit_price) }}</strong>
									</div>
								</div>
							</div>
						</template>

						<!-- CAD PART SECTION (shared for non-operation nodes) -->
						<div v-if="selected_node.node_type !== 'Operation' && insp_tab === 'details'" class="py-3">
							<button type="button" class="flex w-full items-center gap-2 text-left" @click="toggle_section('cad')">
								<span class="lucide-box size-3.5 text-ink-gray-6" aria-hidden="true" />
								<span class="text-xs font-semibold text-ink-gray-9">{{ __("CAD part") }}</span>
								<span v-if="!open_sections.cad" class="truncate text-2xs text-ink-gray-5">
									{{ cad_parts_for_selected.length ? `${cad_parts_for_selected.length} ${__("matched")}` : (builder?.cad_file ? __("Not in drawing") : __("No 3D model")) }}
								</span>
								<span class="flex-1" />
								<span :class="open_sections.cad ? 'lucide-chevron-down' : 'lucide-chevron-right'" class="size-3.5 text-ink-gray-5" />
							</button>
							<div v-if="open_sections.cad" class="mt-2.5 space-y-2">
								<div v-if="cad_parts_for_selected.length" class="space-y-1">
									<div
										v-for="cp in cad_parts_for_selected"
										:key="cp.id"
										class="flex items-center gap-2 rounded-4 bg-surface-gray-1 px-2.5 py-1.5"
									>
										<span class="lucide-box size-3.5 text-ink-gray-5" aria-hidden="true" />
										<span class="min-w-0 flex-1 truncate font-mono text-2xs font-medium text-ink-gray-8">{{ cp.name }}</span>
										<Badge v-if="cp.score" :theme="cp.score >= 90 ? 'green' : 'amber'" size="sm" :label="`${cp.score}%`" />
									</div>
								</div>
								<div v-else class="text-2xs text-ink-gray-5">
									{{ builder?.cad_file ? __("Not matched to a 3D part yet. Open 3D View to link parts.") : __("No 3D CAD file uploaded for this design yet.") }}
								</div>
								<Button
									:label="cad_view_mode === 'tree' ? __('Show in 3D') : __('Focus 3D View')"
									icon-left="lucide-scan-eye"
									variant="subtle"
									size="sm"
									@click="cad_view_mode = 'split'"
								/>
							</div>
						</div>
					</div>

					<!-- Inspector Footer -->
					<div class="flex shrink-0 items-center gap-1.5 border-t border-outline-gray-2 bg-surface-base px-3.5 py-2.5">
						<Dropdown v-if="inspector_add_options.length" :options="inspector_add_options">
							<Button :label="__('Add')" icon-left="lucide-plus" variant="subtle" size="sm" />
						</Dropdown>
						<Button
							v-if="!is_locked && selected_node.node_type !== 'Finished Good'"
							:label="__('Duplicate')"
							icon-left="lucide-copy"
							variant="ghost"
							size="sm"
							@click="duplicate_node(selected_node)"
						/>
						<div class="flex-1" />
						<Button
							v-if="!is_locked && selected_node.node_type !== 'Finished Good'"
							:label="__('Remove')"
							icon-left="lucide-trash-2"
							variant="ghost"
							theme="red"
							size="sm"
							@click="delete_node(selected_node)"
						/>
					</div>
				</template>
				</div>
			</aside>
		</div>

		<!-- Bottom Collapsible & Resizable Drawer -->
		<section
			v-if="builder"
			class="relative z-10 flex shrink-0 flex-col border-t border-outline-gray-2 bg-surface-base"
			:style="{ height: bottom_open ? `${is_mobile && !bottom_maximized ? Math.min(bottom_height, 300) : bottom_height}px` : '40px' }"
		>
			<!-- Drag-resize handle when open -->
			<div
				v-if="bottom_open"
				class="h-1 w-full shrink-0 cursor-ns-resize transition hover:bg-surface-blue-3"
				:title="__('Drag to resize')"
				@pointerdown="start_bottom_resize"
			/>

			<div class="flex h-10 shrink-0 items-center justify-between gap-1.5 border-b border-outline-gray-1 px-2.5 sm:gap-2 sm:px-4">
				<div class="min-w-0 flex-1 overflow-x-auto" @click.capture="bottom_open = true">
					<TabButtons v-model="bottom_tab" :options="BOTTOM_TABS" variant="ghost" @update:modelValue="bottom_open = true">
						<template #suffix="{ button }">
							<Badge
								v-if="button.value === 'materials'"
								theme="gray"
								size="sm"
								:label="String(consolidated.length)"
							/>
							<Badge
								v-else-if="button.value === 'checks'"
								:theme="bottom_error_count > 0 || bottom_checks.length > 0 ? 'red' : 'green'"
								size="sm"
								:label="String(bottom_checks.length)"
							/>
						</template>
					</TabButtons>
				</div>

				<div class="flex shrink-0 items-center gap-1">
					<Tooltip :text="__('Undo (Ctrl+Z)')">
						<Button
							icon="lucide-undo-2"
							variant="ghost"
							size="sm"
							:disabled="!can_undo || is_locked"
							@click="undo"
						/>
					</Tooltip>
					<Tooltip :text="__('Redo (Ctrl+Y)')">
						<Button
							icon="lucide-redo-2"
							variant="ghost"
							size="sm"
							:disabled="!can_redo || is_locked"
							@click="redo"
						/>
					</Tooltip>
					<Divider orientation="vertical" class="mx-0.5 !h-4" />
					<div class="inline-flex items-center">
						<Button
							:label="viewport_width >= 640 ? __('Export Excel') : undefined"
							:icon="viewport_width < 640 ? 'lucide-file-spreadsheet' : undefined"
							:icon-left="viewport_width >= 640 ? 'lucide-file-spreadsheet' : undefined"
							variant="ghost"
							size="sm"
							:title="__('Export Excel')"
							:disabled="!consolidated.length"
							@click="export_materials_excel"
						/>
						<Dropdown :options="BOTTOM_EXPORT_ITEMS" align="end">
							<Button variant="ghost" size="sm" icon="lucide-chevron-down" />
						</Dropdown>
					</div>
					<Tooltip :text="bottom_maximized ? __('Restore height') : __('Expand height')">
						<Button
							variant="ghost"
							size="sm"
							:icon="bottom_maximized ? 'lucide-minimize-2' : 'lucide-maximize-2'"
							@click="toggle_bottom_maximize"
						/>
					</Tooltip>
					<Tooltip :text="bottom_open ? __('Minimize') : __('Expand')">
						<Button
							variant="ghost"
							size="sm"
							:icon="bottom_open ? 'lucide-chevron-down' : 'lucide-chevron-up'"
							@click="bottom_open = !bottom_open"
						/>
					</Tooltip>
				</div>
			</div>

			<div v-if="bottom_open" class="min-h-0 flex-1 overflow-auto text-xs">
				<!-- Materials Tab -->
				<template v-if="bottom_tab === 'materials'">
					<div class="flex flex-wrap items-center justify-between gap-2 border-b border-outline-gray-1 bg-surface-gray-1 px-3 py-1.5">
						<div class="flex flex-wrap items-center gap-2">
							<TabButtons v-model="mat_filter" :options="MAT_FILTER_OPTIONS" />
							<TextInput v-model="mat_search" type="search" size="sm" :placeholder="__('Filter materials...')" class="w-full sm:w-48" />
						</div>
						<div class="flex items-center gap-2">
							<span class="text-xs text-ink-gray-6">
								{{ __("Total") }}: <strong class="text-ink-gray-9">{{ format_curr(consolidated_total_amount) }}</strong>
							</span>
							<Button
								v-if="top_kpis.short_cnt"
								size="sm"
								variant="subtle"
								icon-left="lucide-shopping-cart"
								:label="__('Request Shortages ({0})', [top_kpis.short_cnt])"
								@click="create_material_request()"
							/>
						</div>
					</div>
					<div v-if="!filtered_consolidated.length" class="p-4 text-center text-ink-gray-5">
						{{ consolidated.length ? __("No materials match your filter.") : __("No raw materials in this design yet.") }}
					</div>
					<List
						v-else
						:columns="materials_list_columns"
						:row-height="44"
						class="list-row-px-3"
					>
						<ListHeader>
							<ListHeaderCell>{{ __("Item") }}</ListHeaderCell>
							<ListHeaderCell>{{ __("Used in") }}</ListHeaderCell>
							<ListHeaderCell class="justify-end whitespace-nowrap">{{ __("Needed") }}</ListHeaderCell>
							<ListHeaderCell class="justify-end whitespace-nowrap">{{ __("In stock") }}</ListHeaderCell>
							<ListHeaderCell class="justify-end whitespace-nowrap">{{ __("Short") }}</ListHeaderCell>
							<ListHeaderCell class="justify-end whitespace-nowrap">{{ __("Rate") }}</ListHeaderCell>
							<ListHeaderCell class="justify-end whitespace-nowrap">{{ __("Amount") }}</ListHeaderCell>
							<ListHeaderCell>{{ __("Status") }}</ListHeaderCell>
							<ListHeaderCell />
						</ListHeader>
						<ListRows
							:items="filtered_consolidated"
							:row-key="(m) => `${m.item_code}-${m.warehouse}`"
							v-slot="{ item: m, value }"
						>
							<ListRow
								:value="value"
								@click="material_used_in[m.item_code]?.node_ids?.[0] && jump_to_node(material_used_in[m.item_code].node_ids[0])"
							>
								<ListCell>
									<div class="min-w-0">
										<div class="truncate text-xs font-medium text-ink-gray-9">{{ m.item_name || m.item_code }}</div>
										<div class="truncate text-2xs text-ink-gray-5">{{ m.item_code }}</div>
									</div>
								</ListCell>
								<ListCell>
									<span class="truncate text-xs text-ink-gray-6">
										{{ (material_used_in[m.item_code]?.labels || []).join(", ") || m.warehouse || "—" }}
									</span>
								</ListCell>
								<ListCell class="justify-end whitespace-nowrap tabular-nums">{{ m.required_qty }} {{ m.stock_uom }}</ListCell>
								<ListCell class="justify-end whitespace-nowrap tabular-nums">{{ m.is_stock_item === 0 ? "—" : m.net_available_stock }}</ListCell>
								<ListCell class="justify-end whitespace-nowrap tabular-nums">
									<span :class="m.shortage_qty > 0 ? 'font-medium text-ink-red-6' : 'text-ink-gray-6'">
										{{ m.is_stock_item === 0 ? "—" : m.shortage_qty > 0 ? `${m.shortage_qty} ${m.stock_uom || ""}` : 0 }}
									</span>
								</ListCell>
								<ListCell class="justify-end whitespace-nowrap tabular-nums">{{ format_curr(m.unit_price) }}</ListCell>
								<ListCell class="justify-end whitespace-nowrap font-medium tabular-nums">{{ format_curr(m.total_amount) }}</ListCell>
								<ListCell>
									<Badge
										:theme="m.stock_status === 'Sufficient' ? 'green' : m.stock_status === 'Partial Availability' ? 'amber' : 'red'"
										size="sm"
										:label="m.stock_status === 'Shortage' ? __('Short') : m.stock_status === 'Sufficient' ? __('In Stock') : m.stock_status"
									/>
								</ListCell>
								<ListCell class="justify-end" @click.stop>
									<Button
										v-if="m.shortage_qty > 0 && m.is_stock_item !== 0"
										size="sm"
										variant="ghost"
										:label="__('Request')"
										icon-left="lucide-shopping-cart"
										@click="create_material_request(m)"
									/>
								</ListCell>
							</ListRow>
						</ListRows>
					</List>
				</template>

				<!-- Cost Breakdown Tab -->
				<template v-else-if="bottom_tab === 'cost'">
					<div class="grid min-h-full grid-cols-1 lg:h-full lg:min-h-0 lg:grid-cols-[330px_1fr] lg:overflow-hidden">
						<div class="space-y-2 border-b border-outline-gray-1 p-3.5 lg:min-h-0 lg:overflow-y-auto lg:border-b-0 lg:border-e">
							<div class="flex items-center justify-between">
								<span class="font-semibold text-ink-gray-9">{{ __("Batch of {0} {1}", [builder.quantity || 1, root_node?.uom || ""]) }}</span>
								<Badge theme="gray" size="sm" :label="`${cost_bar_shares.mat_pct}% / ${cost_bar_shares.op_pct}%`" />
							</div>
							<div class="flex h-2.5 overflow-hidden rounded-full bg-surface-gray-2">
								<div class="bg-surface-gray-8" :style="{ width: `${cost_bar_shares.mat_pct}%` }" />
								<div class="bg-surface-blue-5" :style="{ width: `${cost_bar_shares.op_pct}%` }" />
							</div>
							<div class="space-y-1 pt-1">
								<div class="flex items-center justify-between">
									<span class="flex items-center gap-2 text-ink-gray-7">
										<span class="size-2.5 rounded-1 bg-surface-gray-8" />
										{{ __("Materials") }}
									</span>
									<b class="font-medium tabular-nums text-ink-gray-9">{{ format_curr(cost_breakdown.summary.materials_cost) }}</b>
								</div>
								<div class="flex items-center justify-between">
									<span class="flex items-center gap-2 text-ink-gray-7">
										<span class="size-2.5 rounded-1 bg-surface-blue-5" />
										{{ __("Operations") }}
									</span>
									<b class="font-medium tabular-nums text-ink-gray-9">{{ format_curr(cost_breakdown.summary.operating_cost) }}</b>
								</div>
								<div class="flex items-center justify-between">
									<span class="flex items-center gap-2 text-ink-gray-7">
										<span class="size-2.5 rounded-1 bg-surface-green-5" />
										{{ __("Recovered (scrap, co-products)") }}
									</span>
									<b class="font-medium tabular-nums text-ink-green-6">-{{ format_curr(cost_breakdown.summary.recovered_cost) }}</b>
								</div>
							</div>
							<Divider :flex-item="true" />
							<div class="flex items-center justify-between font-semibold text-ink-gray-9">
								<span>{{ __("Total · per unit {0}", [format_curr(cost_breakdown.summary.unit_cost)]) }}</span>
								<span class="tabular-nums">{{ format_curr(cost_breakdown.summary.total_cost) }}</span>
							</div>
						</div>

						<div class="min-w-0 overflow-auto lg:min-h-0">
							<List
								:columns="cost_list_columns"
								:row-height="40"
								class="list-row-px-3"
							>
								<ListHeader>
									<ListHeaderCell>{{ __("Sub-assembly") }}</ListHeaderCell>
									<ListHeaderCell class="justify-end whitespace-nowrap">{{ __("Qty") }}</ListHeaderCell>
									<ListHeaderCell class="justify-end whitespace-nowrap">{{ __("Materials") }}</ListHeaderCell>
									<ListHeaderCell class="justify-end whitespace-nowrap">{{ __("Operations") }}</ListHeaderCell>
									<ListHeaderCell class="justify-end whitespace-nowrap">{{ __("Recovered") }}</ListHeaderCell>
									<ListHeaderCell class="justify-end whitespace-nowrap">{{ __("Total") }}</ListHeaderCell>
									<ListHeaderCell class="justify-end whitespace-nowrap">{{ __("Per unit") }}</ListHeaderCell>
									<ListHeaderCell>{{ __("Share") }}</ListHeaderCell>
								</ListHeader>
								<ListRows :items="cost_breakdown.rows" row-key="node_id" v-slot="{ item: row, value }">
									<ListRow :value="value" @click="jump_to_node(row.node_id)">
										<ListCell>
											<span class="truncate font-medium text-ink-gray-9">{{ row.name }}</span>
										</ListCell>
										<ListCell class="justify-end whitespace-nowrap tabular-nums">{{ row.qty }} {{ row.uom }}</ListCell>
										<ListCell class="justify-end whitespace-nowrap tabular-nums">{{ format_curr(row.materials_cost) }}</ListCell>
										<ListCell class="justify-end whitespace-nowrap tabular-nums">{{ format_curr(row.operating_cost) }}</ListCell>
										<ListCell class="justify-end whitespace-nowrap tabular-nums text-ink-green-6">
											{{ row.recovered_cost ? `-${format_curr(row.recovered_cost)}` : "—" }}
										</ListCell>
										<ListCell class="justify-end whitespace-nowrap font-semibold tabular-nums">{{ format_curr(row.total_cost) }}</ListCell>
										<ListCell class="justify-end whitespace-nowrap tabular-nums">{{ format_curr(row.unit_cost) }}</ListCell>
										<ListCell>
											<div class="flex w-full items-center gap-1.5">
												<Progress :value="row.share_pct" size="sm" class="flex-1" />
												<span class="w-7 text-right text-2xs text-ink-gray-5">{{ row.share_pct }}%</span>
											</div>
										</ListCell>
									</ListRow>
								</ListRows>
							</List>
						</div>
					</div>
				</template>

				<!-- Checks Tab -->
				<template v-else-if="bottom_tab === 'checks'">
					<Alert
						:theme="bottom_error_count ? 'red' : bottom_checks.length ? 'amber' : 'green'"
						:title="
							bottom_error_count
								? __('{0} blocking error(s) found. Fix them before approval.', [bottom_error_count])
								: bottom_checks.length
									? builder.allow_shortage_override
										? __('No structure errors. {0} stock warning(s) — generation allowed by Design Settings.', [bottom_checks.length])
										: __('No structure errors. {0} stock warning(s) — enable shortage override in Design Settings to generate anyway.', [bottom_checks.length])
									: __('Design is valid and all materials are in stock.')
						"
						class="rounded-none border-x-0 border-t-0"
					>
						<template #actions>
							<div class="flex items-center gap-1.5">
								<Button v-if="!is_locked" size="sm" variant="subtle" :label="__('Run Validate')" icon-left="lucide-check-circle" @click="validate_design" />
								<Button v-if="!is_locked && top_kpis.short_cnt" size="sm" variant="ghost" :label="__('Design Settings')" @click="open_settings_dialog" />
								<Button v-if="builder.status === 'Validated'" size="sm" variant="solid" theme="blue" :label="__('Approve')" @click="approve_design" />
							</div>
						</template>
					</Alert>

					<div v-if="bottom_checks.length" class="divide-y divide-outline-gray-1">
						<div v-for="(chk, idx) in bottom_checks" :key="idx" class="flex items-center justify-between gap-3 px-4 py-2">
							<div class="flex items-center gap-2">
								<Badge :theme="chk.level === 'error' ? 'red' : 'amber'" size="sm" :label="chk.level === 'error' ? __('Error') : __('Warning')" />
								<span class="text-ink-gray-8">{{ chk.message }}</span>
							</div>
							<Button v-if="chk.node_id" size="sm" variant="ghost" icon-right="lucide-arrow-right" :label="__('Go to card')" @click="jump_to_node(chk.node_id)" />
						</div>
					</div>
				</template>

				<!-- History Tab -->
				<template v-else-if="bottom_tab === 'history'">
					<div class="grid h-full grid-cols-1" :class="revision_changes.length || builder.previous_revision ? 'lg:grid-cols-[1fr_280px]' : ''">
						<div class="min-w-0 overflow-auto lg:min-h-0">
							<List
								:columns="['10rem', '11rem', 'minmax(0,1fr)']"
								:row-height="40"
								class="list-row-px-4"
							>
								<ListHeader>
									<ListHeaderCell>{{ __("When") }}</ListHeaderCell>
									<ListHeaderCell>{{ __("Who") }}</ListHeaderCell>
									<ListHeaderCell>{{ __("What") }}</ListHeaderCell>
								</ListHeader>
								<ListRows :items="combined_history_rows" row-key="id" v-slot="{ item: row, value }">
									<ListRow :value="value">
										<ListCell class="text-ink-gray-7">{{ row.when }}</ListCell>
										<ListCell class="truncate text-ink-gray-8">{{ row.who }}</ListCell>
										<ListCell>
											<div class="flex min-w-0 items-center gap-2">
												<Badge v-if="row.badge" :theme="row.theme || 'gray'" size="sm" :label="row.badge" />
												<span class="truncate text-ink-gray-8">{{ row.what }}</span>
											</div>
										</ListCell>
									</ListRow>
								</ListRows>
							</List>
						</div>

						<div v-if="revision_changes.length || builder.previous_revision" class="space-y-2 border-t border-outline-gray-1 p-3 lg:border-s lg:border-t-0">
							<div class="flex items-center justify-between">
								<span class="font-semibold text-ink-gray-9">{{ __("Revision Diff") }}</span>
								<Button
									v-if="builder.previous_revision"
									:label="builder.previous_revision"
									variant="ghost"
									size="sm"
									@click="on_select_builder(builder.previous_revision)"
								/>
							</div>
							<div v-if="revision_changes.length" class="space-y-1">
								<div v-for="(line, i) in revision_changes" :key="i" class="rounded-4 bg-surface-gray-1 px-2 py-1 font-mono text-2xs text-ink-gray-8">
									{{ line }}
								</div>
							</div>
							<div v-else class="text-2xs text-ink-gray-5">{{ __("No differences from previous revision yet.") }}</div>
						</div>
					</div>
				</template>
			</div>
		</section>

		<!-- Design Settings Dialog -->
		<Dialog v-model:open="settings_open" size="xl">
			<template #title>
				<div>
					<h3 class="text-xl font-semibold text-ink-gray-9">{{ __("Design Settings") }}</h3>
					<p class="mt-1 text-sm font-normal text-ink-gray-5">
						{{ __("These apply to every BOM in this design. A card can override them.") }}
					</p>
				</div>
			</template>

			<div class="divide-y divide-outline-gray-1">
				<!-- Costing -->
				<div class="py-3 first:pt-0">
					<button
						type="button"
						class="flex w-full items-center gap-2 text-left"
						@click="settings_sections.costing = !settings_sections.costing"
					>
						<span class="lucide-indian-rupee size-4 text-ink-gray-6" aria-hidden="true" />
						<span class="text-sm font-semibold text-ink-gray-9">{{ __("Costing") }}</span>
						<span v-if="!settings_sections.costing" class="text-xs text-ink-gray-5">{{ settings_summaries.costing }}</span>
						<span class="flex-1" />
						<span :class="settings_sections.costing ? 'lucide-chevron-down' : 'lucide-chevron-right'" class="size-4 text-ink-gray-5" />
					</button>
					<div v-if="settings_sections.costing" class="mt-3 space-y-3">
						<div class="space-y-1.5">
							<FormLabel :label="__('Price materials by')" />
							<TabButtons v-model="settings_draft.rm_cost_as_per" :options="RM_COST_OPTIONS" :fluid="true" />
						</div>
						<template v-if="settings_draft.rm_cost_as_per === 'Price List'">
							<LinkField
								v-model="settings_draft.buying_price_list"
								doctype="Price List"
								:label="__('Buying Price List')"
								:filters="{ buying: 1 }"
								:disabled="is_locked"
								@update:modelValue="on_settings_price_list_change"
							/>
							<div class="grid grid-cols-2 gap-3">
								<FormControl type="text" :label="__('Price List Currency')" :modelValue="settings_draft.price_list_currency" :disabled="true" />
								<FormControl type="number" :label="__('Price List Exchange Rate')" v-model="settings_draft.plc_conversion_rate" :disabled="is_locked" />
							</div>
						</template>
						<div class="grid grid-cols-1 gap-3 sm:grid-cols-3">
							<LinkField
								v-model="settings_draft.warehouse"
								doctype="Warehouse"
								:label="__('Default Source Warehouse')"
								:disabled="is_locked"
							/>
							<LinkField
								v-model="settings_draft.target_warehouse"
								doctype="Warehouse"
								:label="__('Default Target Warehouse')"
								:disabled="is_locked"
							/>
							<FormControl
								type="number"
								:label="__('Batch quantity')"
								v-model="settings_draft.quantity"
								:disabled="is_locked"
							>
								<template #suffix>
									<span class="text-xs text-ink-gray-5">{{ root_node?.uom || "Nos" }}</span>
								</template>
							</FormControl>
						</div>
						<FormControl
							type="number"
							:label="__('Process Loss %')"
							v-model="settings_draft.process_loss_percentage"
							:disabled="is_locked"
						/>
						<Switch
							v-model="settings_draft.set_rate_of_sub_assembly_item_based_on_bom"
							:label="__('Price sub-assemblies from their own BOM')"
							:description="__('Recommended. Uses the cost built in this design.')"
							:disabled="is_locked"
						/>
						<Switch
							v-model="settings_draft.set_rate_based_on_warehouse"
							:label="__('Fetch valuation rate strictly from source warehouse')"
							:disabled="is_locked"
						/>
					</div>
				</div>

				<!-- Production -->
				<div class="py-3">
					<button
						type="button"
						class="flex w-full items-center gap-2 text-left"
						@click="settings_sections.production = !settings_sections.production"
					>
						<span class="lucide-factory size-4 text-ink-gray-6" aria-hidden="true" />
						<span class="text-sm font-semibold text-ink-gray-9">{{ __("Production") }}</span>
						<span v-if="!settings_sections.production" class="text-xs text-ink-gray-5">{{ settings_summaries.production }}</span>
						<span class="flex-1" />
						<span :class="settings_sections.production ? 'lucide-chevron-down' : 'lucide-chevron-right'" class="size-4 text-ink-gray-5" />
					</button>
					<div v-if="settings_sections.production" class="mt-3 space-y-3">
						<div class="space-y-1.5">
							<FormLabel :label="__('Transfer materials against')" />
							<TabButtons v-model="settings_draft.transfer_material_against" :options="TRANSFER_AGAINST_OPTIONS" :fluid="true" />
						</div>
						<FormControl
							type="select"
							:label="__('Backflush based on')"
							v-model="settings_draft.backflush_based_on"
							:options="BACKFLUSH_OPTIONS"
							:disabled="is_locked"
						/>
						<Switch
							v-model="settings_draft.inspection_required"
							:label="__('Quality inspection on the finished good')"
							:description="__('Require quality inspection before manufacture completion')"
							:disabled="is_locked"
						/>
						<LinkField
							v-if="settings_draft.inspection_required"
							v-model="settings_draft.quality_inspection_template"
							doctype="Quality Inspection Template"
							:label="__('Quality Inspection Template')"
							:disabled="is_locked"
						/>
						<Switch
							v-model="settings_draft.allow_alternative_item"
							:label="__('Allow alternative items')"
							:description="__('Allow substitute raw materials on Work Orders')"
							:disabled="is_locked"
						/>
						<Switch
							v-model="settings_draft.is_phantom_bom"
							:label="__('Treat top-level BOM as Phantom')"
							:disabled="is_locked"
						/>
						<Switch
							v-model="settings_draft.track_semi_finished_goods"
							:label="__('Produce item per operation (Track Semi-Finished Goods)')"
							:description="__('Enables step finished goods, WIP and FG warehouses per operation')"
							:disabled="is_locked"
						/>
						<div class="grid grid-cols-1 gap-3 sm:grid-cols-2">
							<Switch
								v-model="settings_draft.is_active"
								:label="__('Is Active')"
								:disabled="is_locked"
							/>
							<Switch
								v-model="settings_draft.is_default"
								:label="__('Is Default')"
								:disabled="is_locked"
							/>
						</div>
						<Switch
							v-model="settings_draft.fg_based_operating_cost"
							:label="__('FG based operating cost')"
							:description="__('Charge a flat operating cost per unit instead of workstation hours')"
							:disabled="is_locked"
						/>
						<FormControl
							v-if="settings_draft.fg_based_operating_cost"
							type="number"
							:label="__('Operating cost per BOM quantity')"
							v-model="settings_draft.operating_cost_per_bom_quantity"
							:disabled="is_locked"
						/>
						<div class="grid grid-cols-1 gap-3 sm:grid-cols-2">
							<LinkField v-model="settings_draft.routing" doctype="Routing" :label="__('Default Routing')" :disabled="is_locked" />
							<LinkField v-model="settings_draft.project" doctype="Project" :label="__('Project')" :disabled="is_locked" />
						</div>
					</div>
				</div>

				<!-- Generation -->
				<div class="py-3">
					<button
						type="button"
						class="flex w-full items-center gap-2 text-left"
						@click="settings_sections.generation = !settings_sections.generation"
					>
						<span class="lucide-sparkles size-4 text-ink-gray-6" aria-hidden="true" />
						<span class="text-sm font-semibold text-ink-gray-9">{{ __("Generation") }}</span>
						<span v-if="!settings_sections.generation" class="text-xs text-ink-gray-5">{{ settings_summaries.generation }}</span>
						<span class="flex-1" />
						<span :class="settings_sections.generation ? 'lucide-chevron-down' : 'lucide-chevron-right'" class="size-4 text-ink-gray-5" />
					</button>
					<div v-if="settings_sections.generation" class="mt-3 space-y-3">
						<Switch
							v-model="settings_draft.allow_shortage_override"
							:label="__('Generate even when stock is short')"
							:description="__('Shortages stay as warnings instead of blocking BOM generation')"
							:disabled="is_locked"
						/>
						<Switch
							v-model="settings_draft.submit_on_generate"
							:label="__('Submit BOMs after creating them')"
							:description="__('Old BOMs are made inactive when new ones are submitted')"
							:disabled="is_locked"
						/>
						<FormControl
							type="textarea"
							:rows="2"
							:label="__('Design notes')"
							:placeholder="__('Engineering or costing notes for this revision...')"
							v-model="settings_draft.notes"
							:disabled="is_locked"
						/>
					</div>
				</div>

				<!-- Currency and website -->
				<div class="py-3 pb-0">
					<button
						type="button"
						class="flex w-full items-center gap-2 text-left"
						@click="settings_sections.currency = !settings_sections.currency"
					>
						<span class="lucide-globe size-4 text-ink-gray-6" aria-hidden="true" />
						<span class="text-sm font-semibold text-ink-gray-9">{{ __("Currency and website") }}</span>
						<span v-if="!settings_sections.currency" class="text-xs text-ink-gray-5">{{ settings_summaries.currency }}</span>
						<span class="flex-1" />
						<span :class="settings_sections.currency ? 'lucide-chevron-down' : 'lucide-chevron-right'" class="size-4 text-ink-gray-5" />
					</button>
					<div v-if="settings_sections.currency" class="mt-3 space-y-3">
						<div class="grid grid-cols-2 gap-3">
							<LinkField
								v-model="settings_draft.currency"
								doctype="Currency"
								:label="__('Currency')"
								:disabled="is_locked"
								@update:modelValue="on_settings_currency_change"
							/>
							<FormControl
								type="number"
								:label="__('Exchange rate')"
								v-model="settings_draft.conversion_rate"
								:disabled="is_locked"
							/>
						</div>
						<Switch
							v-model="settings_draft.show_in_website"
							:label="__('Show BOM on website')"
							:disabled="is_locked"
						/>
						<template v-if="settings_draft.show_in_website">
							<div class="flex flex-wrap items-end gap-2">
								<div class="min-w-0 flex-1">
									<FormControl
										type="text"
										:label="__('Website Image URL')"
										v-model="settings_draft.website_image"
										:disabled="is_locked"
									/>
								</div>
								<Button
									v-if="!is_locked"
									:label="__('Upload')"
									icon-left="lucide-upload"
									variant="subtle"
									size="sm"
									@click="upload_frappe_file(['image/*'], (url) => (settings_draft.website_image = url))"
								/>
							</div>
							<div class="grid grid-cols-1 gap-3 sm:grid-cols-2">
								<Switch v-model="settings_draft.show_items" :label="__('Show Items on Website')" :disabled="is_locked" />
								<Switch v-model="settings_draft.show_operations" :label="__('Show Operations on Website')" :disabled="is_locked" />
							</div>
							<FormControl
								type="textarea"
								:rows="3"
								:label="__('Website Specifications')"
								v-model="settings_draft.web_long_description"
								:disabled="is_locked"
							/>
						</template>
					</div>
				</div>
			</div>

			<template #actions>
				<div class="flex items-center gap-2">
					<Button v-if="!is_locked" :label="__('Reset defaults')" variant="ghost" @click="reset_settings_defaults" />
					<div class="flex-1" />
					<Button :label="__('Cancel')" variant="subtle" @click="settings_open = false" />
					<Button :label="__('Apply')" variant="solid" :loading="saving" :disabled="is_locked" @click="apply_design_settings" />
				</div>
			</template>
		</Dialog>

		<!-- Import STEP / CSV Tree Dialog (frappe-ui only) -->
		<Dialog v-model:open="import_design_open" size="md">
			<template #title>
				<h3 class="text-lg font-semibold text-ink-gray-9">{{ __("Import STEP / CSV Design Tree") }}</h3>
			</template>
			<div class="space-y-3">
				<div class="text-2xs text-ink-gray-5">
					{{ __("CSV columns supported: Level (or Item Number), Part Number, Part Name, Quantity, Description.") }}
				</div>
				<div class="flex flex-wrap items-end gap-2">
					<div class="min-w-0 flex-1">
						<FormControl
							type="text"
							:label="__('STEP (.step, .stp) or CSV File URL')"
							:placeholder="__('/files/assembly.step or /files/bom.csv')"
							v-model="import_design_url"
						/>
					</div>
					<Button
						:label="__('Upload File')"
						icon-left="lucide-upload"
						variant="subtle"
						@click="upload_frappe_file(['.step', '.stp', '.csv'], (url) => (import_design_url = url))"
					/>
				</div>
				<Switch
					v-model="import_replace_tree"
					:label="__('Replace existing component tree')"
					:description="__('Keep Finished Good root and replace child assemblies/materials from the file')"
				/>
			</div>
			<template #actions>
				<div class="flex justify-end gap-2">
					<Button :label="__('Cancel')" variant="subtle" @click="import_design_open = false" />
					<Button :label="__('Import Tree')" variant="solid" :loading="importing_design" :disabled="!import_design_url" @click="run_import_design" />
				</div>
			</template>
		</Dialog>

		<!-- Map / Create Missing Items Dialog (frappe-ui only) -->
		<Dialog v-model:open="missing_items_open" size="xl">
			<template #title>
				<div>
					<h3 class="text-lg font-semibold text-ink-gray-9">{{ __("Map or Create Missing Items") }}</h3>
					<p class="mt-0.5 text-xs text-ink-gray-5">{{ __("Link unmapped CAD/CSV nodes to existing ERPNext Items or create them in one click.") }}</p>
				</div>
			</template>
			<div class="space-y-3">
				<div class="grid grid-cols-1 gap-3 sm:grid-cols-2">
					<LinkField v-model="missing_items_group" doctype="Item Group" :label="__('Default Item Group (for new items)')" />
					<LinkField v-model="missing_items_uom" doctype="UOM" :label="__('Default Stock UOM')" />
				</div>
				<div v-if="missing_items_loading" class="py-6 text-center text-xs text-ink-gray-5">{{ __("Matching against ERPNext Items...") }}</div>
				<div v-else-if="!missing_items_rows.length" class="rounded-5 border border-outline-gray-2 p-6 text-center text-xs text-ink-gray-6">
					{{ __("Every active node already has an ERPNext Item mapped.") }}
				</div>
				<div v-else class="max-h-[52vh] divide-y divide-outline-gray-1 overflow-y-auto rounded-5 border border-outline-gray-2 pb-16">
					<div v-for="row in missing_items_rows" :key="row.node_id" class="grid grid-cols-1 gap-2 p-3 sm:grid-cols-[1.2fr_1fr_auto] sm:items-end">
						<div class="min-w-0">
							<div class="flex items-center gap-1.5">
								<span class="truncate text-xs font-semibold text-ink-gray-9">{{ row.node_label }}</span>
								<Badge theme="gray" size="sm" :label="row.node_type" />
								<Badge v-if="row.score" :theme="row.score >= 85 ? 'green' : 'amber'" size="sm" :label="`${row.score}% ${row.matched_on}`" />
							</div>
							<div v-if="row.description" class="truncate text-2xs text-ink-gray-5">{{ row.description }}</div>
						</div>
						<FormControl v-if="row.create_new" v-model="row.item_code" type="text" :label="__('New Item Code')" :disabled="row.exclude_from_bom" />
						<LinkField v-else v-model="row.item_code" doctype="Item" :label="__('Existing Item')" :disabled="row.exclude_from_bom" />
						<div class="flex flex-wrap items-center gap-3 pb-1">
							<Switch v-model="row.create_new" :label="__('Create if new')" :disabled="row.exclude_from_bom" />
							<Switch v-model="row.exclude_from_bom" :label="__('Exclude')" />
						</div>
					</div>
				</div>
			</div>
			<template #actions>
				<div class="flex justify-end gap-2">
					<Button :label="__('Cancel')" variant="subtle" @click="missing_items_open = false" />
					<Button :label="__('Apply Mappings')" variant="solid" :loading="missing_items_saving" :disabled="!missing_items_rows.length || is_locked" @click="apply_missing_items" />
				</div>
			</template>
		</Dialog>

		<!-- Create Work Order Dialog (matches ERPNext BOM -> Create -> Work Order) -->
		<Dialog v-model:open="wo_dialog_open" size="sm" @after-leave="on_wo_dialog_after_leave">
			<template #title>
				<div>
					<h3 class="text-lg font-semibold text-ink-gray-9">{{ __("Work Order") }}</h3>
					<p class="mt-0.5 text-xs text-ink-gray-5">{{ wo_draft.bom_no }}</p>
				</div>
			</template>
			<div class="space-y-3">
				<LinkField
					v-if="wo_draft.has_variants"
					v-model="wo_draft.item"
					doctype="Item"
					:filters="{ variant_of: wo_draft.template_item }"
					:label="__('Variant Item')"
					:required="true"
				/>
				<FormControl
					v-model="wo_draft.qty"
					type="number"
					:label="__('Qty To Manufacture')"
					:required="true"
				/>
				<Switch
					v-if="!wo_draft.track_semi_finished_goods"
					v-model="wo_draft.use_multi_level_bom"
					:label="__('Use Multi-Level BOM')"
					:description="__('Include materials from nested sub-assemblies in this Work Order')"
				/>
			</div>
			<template #actions>
				<div class="flex justify-end gap-2">
					<Button :label="__('Cancel')" variant="subtle" :disabled="wo_creating" @click="wo_dialog_open = false" />
					<Button :label="__('Create')" :loading-text="__('Creating...')" variant="solid" class="min-w-[92px]" :loading="wo_creating" @click="submit_create_work_order" />
				</div>
			</template>
		</Dialog>

		<!-- Drag Ghost Badge -->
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
