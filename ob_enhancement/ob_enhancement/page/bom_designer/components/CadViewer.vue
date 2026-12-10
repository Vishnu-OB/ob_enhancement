<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from "vue";
import { Badge, Button, Dialog, Divider, Dropdown, FormLabel, ItemListRow, Select, Switch, TabButtons, TextInput, Tooltip } from "frappe-ui";

const props = defineProps({
	builder: { type: Object, default: null },
	nodes: { type: Array, default: () => [] },
	nodesById: { type: Object, default: () => ({}) },
	childrenMap: { type: Object, default: () => ({}) },
	selectedId: { type: String, default: null },
	viewMode: { type: String, default: "split" },
	isLocked: { type: Boolean, default: false },
});

const emit = defineEmits(["select-node", "update:viewMode", "cad-updated", "parts-resolved"]);

const frappe = window.frappe;
const __ = window.__;
const API = "ob_enhancement.ob_enhancement.doctype.bom_builder.bom_builder";

const viewport_el = ref(null);
const loading = ref(false);
const load_error = ref("");
const parts = ref([]);

const parts_tree_open = ref(false);
const part_search = ref("");
const card_open = ref(typeof window === "undefined" ? true : window.innerWidth >= 768);
const viewport_w = ref(typeof window === "undefined" ? 1280 : window.innerWidth);
const is_mobile = computed(() => viewport_w.value < 768);
const mobile_controls_open = ref(false);

function on_win_resize() {
	if (typeof window !== "undefined") viewport_w.value = window.innerWidth;
}

const explode = ref(30);
const lid_deg = ref(112);
const has_lid = ref(false);
const fade_others = ref(true);
const shade_mode = ref("shaded");
const active_view = ref("iso");
const section_cut = ref(false);
const show_labels = ref(false);
const show_dims = ref(true);
const hidden_parts = reactive(new Set());

let viewer = null;
let viewer_el = null;
let loaded_url = "";
let load_seq = 0;

const VIEW_MODES = [
	{ value: "tree", label: __("Tree"), icon: "lucide-network" },
	{ value: "split", label: __("3D"), icon: "lucide-columns-2" },
	{ value: "3d", label: __("Full 3D"), icon: "lucide-maximize-2" },
];

const UNLINKED = "__unlinked__";
const CAD_STOPWORDS = new Set([
	"part", "mesh", "solid", "body", "obj", "stp", "step", "glb", "stl",
	"outer", "inner", "top", "bottom", "base", "main", "side",
	"left", "right", "front", "rear", "back", "upper", "lower",
	"pull", "tab", "assy", "assembly", "group",
]);
const AUTO_TYPE_RANK = {
	"Raw Material": 4,
	"Sub-BOM": 3,
	"Co-Product": 2,
	"Additional Finished Good": 2,
};

const link_dialog_open = ref(false);
const link_target_part = ref("");
const link_target_node = ref("");
const link_saving = ref(false);

const manual_mapping = computed(() => {
	try {
		return props.builder?.cad_mapping_json ? JSON.parse(props.builder.cad_mapping_json) : {};
	} catch (_) {
		return {};
	}
});

const has_manual_links = computed(() => Object.keys(manual_mapping.value).length > 0);

const file_display_name = computed(() => {
	const url = props.builder?.cad_file || "";
	return url ? decodeURIComponent(url.split("/").pop() || url) : "";
});

function singularize(tok) {
	return tok.length > 3 && tok.endsWith("s") && !tok.endsWith("ss") ? tok.slice(0, -1) : tok;
}

function tokenize(str) {
	return String(str || "")
		.toLowerCase()
		.replace(/[^a-z0-9]+/g, " ")
		.trim()
		.split(/\s+/)
		.filter((t) => t.length >= 2)
		.map(singularize);
}

function norm_alnum(str) {
	return String(str || "").toLowerCase().replace(/[^a-z0-9]/g, "");
}

function token_match_weight(pt, n_set) {
	if (n_set.has(pt)) return 1;
	if (pt.length >= 4) {
		for (const nt of n_set) {
			if (nt.length >= 4 && (nt.startsWith(pt) || pt.startsWith(nt))) return 0.85;
		}
	}
	return 0;
}

const auto_index = computed(() => {
	const cands = props.nodes.filter((n) => AUTO_TYPE_RANK[n.node_type]);
	const df = new Map();
	const token_sets = new Map();
	for (const n of cands) {
		const ts = new Set(tokenize([n.item_code, n.item_name, n.node_label].filter(Boolean).join(" ")));
		token_sets.set(n.node_id, ts);
		for (const t of ts) df.set(t, (df.get(t) || 0) + 1);
	}
	return { cands, df, token_sets };
});

function auto_match_node(part_name) {
	let target = String(part_name || "");
	if (
		parts.value.length === 1 &&
		/^(part|mesh|solid)(?:[_\s-]?\d+)?$/i.test(target.trim()) &&
		file_display_name.value
	) {
		target = file_display_name.value.replace(/\.[^.]+$/, "");
	}
	const p_norm = norm_alnum(target);
	const p_tokens = new Set(tokenize(target));
	if (!p_tokens.size) return { node: null, score: 0 };
	const core = [...p_tokens].filter((t) => !CAD_STOPWORDS.has(t));
	const p_core = core.length ? core : [...p_tokens];

	const { cands, df, token_sets } = auto_index.value;
	let best = null;
	let best_score = 0;
	let best_rank = -1;

	for (const n of cands) {
		const n_tokens = token_sets.get(n.node_id);
		if (!n_tokens?.size) continue;
		const code_norm = norm_alnum(n.item_code);
		const name_norm = norm_alnum(n.item_name || n.node_label);
		let score = 0;
		if (p_norm && (p_norm === code_norm || p_norm === name_norm)) {
			score = 100;
		} else {
			const code_tokens = tokenize(n.item_code);
			if (code_tokens.length && code_norm.length >= 3 && code_tokens.every((ct) => p_tokens.has(ct))) {
				score = 95;
			} else {
				const matched = [];
				for (const pt of p_core) {
					const m = token_match_weight(pt, n_tokens);
					if (m > 0) matched.push([pt, m]);
				}
				if (matched.length) {
					const hit_sum = matched.reduce((s, [, m]) => s + m, 0);
					const denom = Math.max(1, Math.min(p_core.length, n_tokens.size));
					const cov = Math.min(1, hit_sum / denom);
					const rare_bonus =
						matched.reduce((s, [pt]) => s + 1 / Math.max(1, df.get(pt) || 1), 0) / matched.length;
					score = Math.min(94, Math.round(cov * 80 + rare_bonus * 12));
					// Prevent a single ambiguous shared token (e.g. product prefix) from auto-linking
					if (matched.length === 1 && p_core.length > 1 && (df.get(matched[0][0]) || 1) > 1) {
						score = Math.min(score, 44);
					}
				}
			}
		}
		const rank = AUTO_TYPE_RANK[n.node_type] || 0;
		if (score > best_score || (score === best_score && rank > best_rank)) {
			best_score = score;
			best = n;
			best_rank = rank;
		}
	}
	return best_score >= 45 ? { node: best, score: best_score } : { node: null, score: 0 };
}

const resolved_parts = computed(() => {
	const map = manual_mapping.value;
	return parts.value.map((p) => {
		const explicit_id = map[p.name];
		if (explicit_id === UNLINKED) {
			return { ...p, linked_node: null, score: 0, is_manual: true };
		}
		const explicit_node = explicit_id ? props.nodesById[explicit_id] : null;
		if (explicit_node) {
			return { ...p, linked_node: explicit_node, score: 100, is_manual: true };
		}
		const auto = auto_match_node(p.name);
		return { ...p, linked_node: auto.node, score: auto.score, is_manual: false };
	});
});

const matched_count = computed(() => resolved_parts.value.filter((p) => Boolean(p.linked_node)).length);

const linkable_nodes = computed(() =>
	props.nodes
		.filter((n) => n.node_type !== "Finished Good")
		.map((n) => ({
			label: `${n.node_label || n.item_name || n.operation || n.item_code || n.node_id} (${n.node_type})`,
			value: n.node_id,
		})),
);

const filtered_parts = computed(() => {
	const q = part_search.value.trim().toLowerCase();
	if (!q) return resolved_parts.value;
	return resolved_parts.value.filter(
		(p) =>
			p.name.toLowerCase().includes(q) ||
			(p.linked_node?.item_code || "").toLowerCase().includes(q) ||
			(p.linked_node?.node_label || "").toLowerCase().includes(q),
	);
});

// Expand selected node to its target highlight scope (operations inherit nested materials/sub-BOMs or shared parent materials)
const active_scope_node_ids = computed(() => {
	const sid = props.selectedId;
	const selected = sid ? props.nodesById[sid] : null;
	if (!selected || selected.node_type === "Finished Good") return new Set();

	const ids = new Set([sid]);
	const stack = [sid];
	while (stack.length) {
		const cur = stack.pop();
		for (const c of props.childrenMap[cur] || []) {
			ids.add(c.node_id);
			stack.push(c.node_id);
		}
	}

	// If clicking a Routing operation row that has no direct children, highlight its parent assembly's shared materials & outputs
	if (selected.node_type === "Operation" && !(props.childrenMap[sid] || []).length && selected.parent_node) {
		ids.add(selected.parent_node);
		for (const sib of props.childrenMap[selected.parent_node] || []) {
			if (sib.node_type !== "Operation") ids.add(sib.node_id);
		}
	}
	return ids;
});

const active_scope_item_codes = computed(() => {
	const codes = new Set();
	for (const nid of active_scope_node_ids.value) {
		const code = props.nodesById[nid]?.item_code;
		if (code) codes.add(code);
	}
	return codes;
});

const highlighted_part_ids = computed(() => {
	const nids = active_scope_node_ids.value;
	if (!nids.size) return new Set();
	const codes = active_scope_item_codes.value;
	const hit = new Set();
	for (const p of resolved_parts.value) {
		if (!p.linked_node) continue;
		if (nids.has(p.linked_node.node_id) || (p.linked_node.item_code && codes.has(p.linked_node.item_code))) {
			hit.add(p.id);
		}
	}
	return hit;
});

const active_parts_summary = computed(() => {
	const selected = props.selectedId ? props.nodesById[props.selectedId] : null;
	const is_whole = !selected || selected.node_type === "Finished Good";
	const list = is_whole
		? resolved_parts.value
		: resolved_parts.value.filter((p) => highlighted_part_ids.value.has(p.id));
	return {
		is_whole,
		title: is_whole ? __("Whole design") : selected.node_label || selected.item_name || selected.operation || selected.item_code,
		node_type: selected?.node_type || "",
		parts: list,
		size_text: list.length === 1 ? list[0].raw_size : `${list.length} ${__("parts selected")}`,
	};
});

const unlinked_bom_nodes = computed(() => {
	const linked_ids = new Set(resolved_parts.value.map((p) => p.linked_node?.node_id).filter(Boolean));
	const linked_codes = new Set(resolved_parts.value.map((p) => p.linked_node?.item_code).filter(Boolean));
	return props.nodes.filter(
		(n) => n.node_type === "Raw Material" && !linked_ids.has(n.node_id) && (!n.item_code || !linked_codes.has(n.item_code)),
	);
});

let persist_queue = Promise.resolve();

function persist_cad(cad_file = undefined, mapping = undefined) {
	if (!props.builder?.name) return Promise.resolve();
	const run = async () => {
		const res = await frappe.xcall(`${API}.update_cad_settings`, {
			builder_name: props.builder.name,
			cad_file,
			cad_mapping_json: mapping !== undefined ? JSON.stringify(mapping) : undefined,
		});
		if (res) emit("cad-updated", res);
		return res;
	};
	const next = persist_queue.then(run, run);
	persist_queue = next.catch(() => {});
	return next;
}

function open_cad_uploader() {
	if (!props.builder?.name || props.isLocked) return;
	new frappe.ui.FileUploader({
		doctype: "BOM Builder",
		docname: props.builder.name,
		folder: "Home",
		allow_multiple: false,
		restrictions: {
			allowed_file_types: [".obj", ".stl", ".glb", ".step", ".stp"],
		},
		on_success: async (file_doc) => {
			if (!file_doc?.file_url) return;
			await persist_cad(file_doc.file_url, undefined);
			if (props.viewMode === "tree") emit("update:viewMode", "split");
			frappe.show_alert({ message: __("Uploaded 3D model {0}", [file_doc.file_name || ""]), indicator: "green" });
		},
	});
}

async function clear_cad_file() {
	if (!props.builder?.name || props.isLocked) return;
	await persist_cad("", {});
	destroy_viewer();
	parts.value = [];
}

const link_dialog_options = computed(() => [
	{ label: __("Auto-match (automatic)"), value: "" },
	{ label: __("Unlinked (do not auto-link)"), value: UNLINKED },
	...linkable_nodes.value,
]);

async function link_part_to_node(part_name, node_id) {
	if (props.isLocked) return;
	const next = { ...manual_mapping.value };
	if (node_id) next[part_name] = node_id;
	else delete next[part_name];
	await persist_cad(undefined, next);
}

async function reset_auto_links() {
	if (props.isLocked || !has_manual_links.value) return;
	await persist_cad(undefined, {});
	frappe.show_alert({ message: __("Reset 3D part links to auto-match"), indicator: "green" });
}

function prompt_link_part(part) {
	if (props.isLocked) return;
	link_target_part.value = part.name;
	const manual_id = manual_mapping.value[part.name];
	link_target_node.value = manual_id !== undefined ? manual_id : part.linked_node?.node_id || "";
	link_dialog_open.value = true;
}

async function save_link_dialog() {
	if (!link_target_part.value || props.isLocked) return;
	link_saving.value = true;
	try {
		await link_part_to_node(link_target_part.value, link_target_node.value || "");
		link_dialog_open.value = false;
	} finally {
		link_saving.value = false;
	}
}

function toggle_part_visibility(part_id) {
	if (hidden_parts.has(part_id)) hidden_parts.delete(part_id);
	else hidden_parts.add(part_id);
}

function select_part_row(part) {
	if (part.linked_node?.node_id) {
		emit("select-node", part.linked_node.node_id);
	} else {
		prompt_link_part(part);
	}
}

function destroy_viewer() {
	load_seq++;
	viewer?.destroy();
	viewer = null;
	viewer_el = null;
	loaded_url = "";
}

function sync_viewer() {
	if (!viewer) return;
	viewer.update({
		highlight_names: highlighted_part_ids.value,
		hidden_names: hidden_parts,
		explode: explode.value / 100,
		lid_deg: lid_deg.value,
		fade: fade_others.value,
		mode: shade_mode.value,
		section: section_cut.value,
		labels: show_labels.value,
		dims: show_dims.value,
	});
}

async function load_cad_file(url) {
	const el = viewport_el.value;
	if (!url || !el) {
		destroy_viewer();
		parts.value = [];
		load_error.value = "";
		return;
	}
	if (viewer && viewer_el === el && loaded_url === url) return;

	const seq = ++load_seq;
	viewer?.destroy();
	viewer = null;
	viewer_el = null;
	loaded_url = "";
	parts.value = [];
	load_error.value = "";
	loading.value = true;

	try {
		await frappe.require("bom_designer_3d.bundle.js");
		if (seq !== load_seq || viewport_el.value !== el) return;
		if (!window.ob_enhancement?.cad_3d?.mount) {
			throw new Error(__("3D Viewer bundle failed to initialize."));
		}
		const inst = await window.ob_enhancement.cad_3d.mount(el, {
			file_url: url,
			filename: file_display_name.value || url,
			on_pick: (picked_part_id) => {
				if (!picked_part_id) return;
				const match = resolved_parts.value.find((p) => p.id === picked_part_id);
				if (match?.linked_node?.node_id) emit("select-node", match.linked_node.node_id);
				else if (match) prompt_link_part(match);
			},
		});
		if (seq !== load_seq || viewport_el.value !== el) {
			inst.destroy();
			return;
		}
		viewer = inst;
		viewer_el = el;
		loaded_url = url;
		parts.value = inst.parts || [];
		has_lid.value = Boolean(inst.has_lid);
		if (inst.has_lid && typeof inst.initial_lid_deg === "number") {
			lid_deg.value = Math.round(inst.initial_lid_deg);
		}
		sync_viewer();
	} catch (err) {
		if (seq === load_seq) {
			load_error.value = err?.message || __("Could not load 3D model file");
		}
	} finally {
		if (seq === load_seq) loading.value = false;
	}
}

function set_view(preset) {
	active_view.value = preset;
	viewer?.go_to(preset);
}

function reset_view() {
	active_view.value = "iso";
	viewer?.reset();
}

function take_screenshot() {
	viewer?.screenshot(`${props.builder?.name || "bom"}_3d.png`);
}

const mobile_tools_menu = computed(() => [
	{
		group: __("Camera View"),
		options: [
			{ label: __("ISO View"), icon: active_view.value === "iso" ? "lucide-check" : "lucide-compass", onClick: () => set_view("iso") },
			{ label: __("Front View"), icon: active_view.value === "front" ? "lucide-check" : "lucide-compass", onClick: () => set_view("front") },
			{ label: __("Top View"), icon: active_view.value === "top" ? "lucide-check" : "lucide-compass", onClick: () => set_view("top") },
			{ label: __("Right View"), icon: active_view.value === "right" ? "lucide-check" : "lucide-compass", onClick: () => set_view("right") },
		],
	},
	{
		group: __("Display Style"),
		options: [
			{ label: __("Shaded"), icon: shade_mode.value === "shaded" ? "lucide-check" : "lucide-box", onClick: () => (shade_mode.value = "shaded") },
			{ label: __("X-Ray"), icon: shade_mode.value === "xray" ? "lucide-check" : "lucide-scan-eye", onClick: () => (shade_mode.value = "xray") },
			{ label: __("Wireframe"), icon: shade_mode.value === "wire" ? "lucide-check" : "lucide-grid-3x3", onClick: () => (shade_mode.value = "wire") },
		],
	},
	{
		group: __("Tools"),
		options: [
			{ label: section_cut.value ? __("Disable Section Cut") : __("Section Cut"), icon: section_cut.value ? "lucide-check" : "lucide-square-split-horizontal", onClick: () => (section_cut.value = !section_cut.value) },
			{ label: show_labels.value ? __("Hide Part Labels") : __("Part Labels"), icon: show_labels.value ? "lucide-check" : "lucide-tag", onClick: () => (show_labels.value = !show_labels.value) },
			{ label: show_dims.value ? __("Hide Bounding Box") : __("Bounding Box"), icon: show_dims.value ? "lucide-check" : "lucide-ruler", onClick: () => (show_dims.value = !show_dims.value) },
			{ label: __("Save Image"), icon: "lucide-camera", onClick: take_screenshot },
		],
	},
]);

watch(
	[() => props.builder?.cad_file, viewport_el],
	([url]) => nextTick(() => load_cad_file(url)),
	{ immediate: true },
);

watch(
	() => props.viewMode,
	(m) => {
		if (m === "3d" && !is_mobile.value) parts_tree_open.value = true;
		else if (is_mobile.value) parts_tree_open.value = false;
	},
);

watch(
	resolved_parts,
	(val) => emit("parts-resolved", val),
	{ immediate: true },
);

watch(
	[highlighted_part_ids, () => hidden_parts.size, explode, lid_deg, fade_others, shade_mode, section_cut, show_labels, show_dims],
	() => sync_viewer(),
);

onMounted(() => {
	on_win_resize();
	window.addEventListener("resize", on_win_resize);
	if (is_mobile.value) {
		card_open.value = false;
		parts_tree_open.value = false;
	} else if (props.viewMode === "3d") {
		parts_tree_open.value = true;
	}
});

onBeforeUnmount(() => {
	window.removeEventListener("resize", on_win_resize);
	destroy_viewer();
});
</script>

<template>
	<aside
		class="flex min-h-0 min-w-0 flex-col self-stretch overflow-hidden border-outline-gray-2"
		:class="viewMode === '3d' ? 'flex-1 w-full' : 'h-[52%] min-h-[240px] w-full border-t md:h-auto md:w-[42%] md:min-w-[360px] md:border-s md:border-t-0'"
		style="background-color: #ffffff; opacity: 1;"
	>
		<!-- 3D Pane Header (frappe-ui only) -->
		<div class="flex shrink-0 flex-wrap items-center gap-1.5 border-b border-outline-gray-2 px-2.5 py-2 sm:flex-nowrap sm:gap-2 sm:px-3" style="background-color: #ffffff; opacity: 1;">
			<Button icon="lucide-box" variant="subtle" size="sm" class="!pointer-events-none !size-7 !p-0" />
			<div class="min-w-0 flex-1">
				<div class="truncate text-xs font-semibold text-ink-gray-9">{{ __("3D Model") }}</div>
				<div class="truncate text-[11px] text-ink-gray-5">
					<template v-if="builder?.cad_file">
						{{ file_display_name }}
						<span v-if="parts.length">· {{ matched_count }}/{{ parts.length }} {{ __("matched") }}</span>
					</template>
					<template v-else>{{ __("Upload .step, .glb, .stl, or .obj model") }}</template>
				</div>
			</div>

			<Tooltip :text="__('Parts List')">
				<Button
					icon="lucide-list-tree"
					:variant="parts_tree_open ? 'solid' : 'ghost'"
					size="sm"
					@click="parts_tree_open = !parts_tree_open"
				/>
			</Tooltip>
			<TabButtons :modelValue="viewMode" :options="VIEW_MODES" @update:modelValue="(v) => emit('update:viewMode', v)" />
			<Tooltip :text="builder?.cad_file ? __('Replace 3D File') : __('Upload 3D File')">
				<Button icon="lucide-upload" variant="ghost" size="sm" :disabled="isLocked" @click="open_cad_uploader" />
			</Tooltip>
			<Tooltip v-if="builder?.cad_file && !isLocked" :text="__('Remove 3D File')">
				<Button icon="lucide-trash-2" variant="ghost" size="sm" theme="red" @click="clear_cad_file" />
			</Tooltip>
			<Button icon="lucide-x" variant="ghost" size="sm" :title="__('Close 3D')" @click="emit('update:viewMode', 'tree')" />
		</div>

		<!-- Body: Parts Drawer + 3D Viewport -->
		<div class="relative flex min-h-0 flex-1">
			<!-- Left Parts Tree Drawer -->
			<div
				v-if="parts_tree_open"
				class="absolute inset-y-0 start-0 z-20 flex w-64 max-w-[85vw] shrink-0 flex-col border-e border-outline-gray-2 shadow-lg md:static md:z-auto md:shadow-none"
				style="background-color: #ffffff; opacity: 1;"
			>
				<div class="space-y-1.5 border-b border-outline-gray-1 p-2">
					<div class="flex items-center justify-between text-xs font-semibold text-ink-gray-9">
						<span>{{ __("Parts in Model") }} ({{ parts.length }})</span>
						<div class="flex items-center gap-0.5">
							<Tooltip v-if="has_manual_links && !isLocked" :text="__('Reset manual links to auto-match')">
								<Button size="sm" variant="ghost" icon="lucide-wand-sparkles" class="!size-5 !p-0" @click="reset_auto_links" />
							</Tooltip>
							<Button size="sm" variant="ghost" icon="lucide-x" class="!size-5 !p-0" @click="parts_tree_open = false" />
						</div>
					</div>
					<TextInput v-model="part_search" type="search" size="sm" :placeholder="__('Find part...')" />
				</div>

				<div class="flex-1 space-y-0.5 overflow-y-auto p-1.5">
					<div v-if="!filtered_parts.length" class="p-3 text-center text-[11px] text-ink-gray-5">
						{{ parts.length ? __("No matching parts") : __("No mesh parts loaded") }}
					</div>
					<div
						v-for="p in filtered_parts"
						:key="p.id"
						class="rounded-4 transition-colors"
						:class="highlighted_part_ids.has(p.id) ? 'bg-surface-gray-2' : 'hover:bg-surface-gray-1'"
					>
						<ItemListRow size="sm" @click="select_part_row(p)">
							<template #prefix>
								<span class="size-3 shrink-0 rounded border border-outline-gray-3" :style="{ backgroundColor: p.color }" />
							</template>
							<template #label>
								<div class="truncate text-[11px] font-medium text-ink-gray-9" :class="hidden_parts.has(p.id) ? 'line-through opacity-50' : ''">
									{{ p.name }}
								</div>
								<div class="truncate text-[10px] text-ink-gray-5">
									{{ p.linked_node ? (p.linked_node.item_code || p.linked_node.node_label) : __("Unlinked") }}
								</div>
							</template>
							<template #suffix>
								<div class="flex items-center gap-0.5" @click.stop>
									<Tooltip v-if="p.linked_node" :text="p.is_manual ? __('Manual link') : __('Auto-linked ({0}%)', [p.score])">
										<Badge :theme="p.is_manual ? 'blue' : p.score >= 85 ? 'green' : 'amber'" size="sm" :label="p.is_manual ? __('Manual') : `${p.score}%`" />
									</Tooltip>
									<Button
										icon="lucide-link"
										variant="ghost"
										size="sm"
										class="!size-5 !p-0"
										:disabled="isLocked"
										:title="__('Link to BOM Node')"
										@click="prompt_link_part(p)"
									/>
									<Button
										:icon="hidden_parts.has(p.id) ? 'lucide-eye-off' : 'lucide-eye'"
										variant="ghost"
										size="sm"
										class="!size-5 !p-0"
										:title="hidden_parts.has(p.id) ? __('Show') : __('Hide')"
										@click="toggle_part_visibility(p.id)"
									/>
								</div>
							</template>
						</ItemListRow>
					</div>
				</div>

				<div v-if="unlinked_bom_nodes.length" class="max-h-32 overflow-y-auto border-t border-outline-gray-1 p-2 text-[11px]">
					<div class="mb-1 font-semibold text-ink-gray-7">{{ __("Unlinked BOM Materials") }} ({{ unlinked_bom_nodes.length }})</div>
					<div
						v-for="u in unlinked_bom_nodes"
						:key="u.node_id"
						class="cursor-pointer truncate py-0.5 text-ink-gray-6 hover:text-ink-gray-9 hover:underline"
						@click="emit('select-node', u.node_id)"
					>
						{{ u.node_label || u.item_name || u.item_code }}
					</div>
				</div>
			</div>

			<!-- 3D Viewport Area -->
			<div class="relative flex min-h-0 flex-1 flex-col overflow-hidden" style="background-color: #f8f8f8; opacity: 1;">
				<!-- Empty State / Prompt User to Upload -->
				<div v-if="!builder?.cad_file" class="grid h-full place-items-center p-6 text-center">
					<div class="max-w-xs space-y-3 rounded-5 border border-outline-gray-2 p-5 shadow-sm" style="background-color: #ffffff; opacity: 1;">
						<Button icon="lucide-box" variant="subtle" size="lg" class="!pointer-events-none !mx-auto" />
						<div class="text-sm font-semibold text-ink-gray-9">{{ __("No 3D Model Uploaded") }}</div>
						<div class="text-xs text-ink-gray-5">
							{{ __("Upload your .step, .stp, .glb, .stl, or .obj assembly file. Clicking BOM operations or parts will highlight matching pieces in 3D.") }}
						</div>
						<Button :label="__('Upload 3D Model')" variant="solid" icon-left="lucide-upload" :disabled="isLocked" @click="open_cad_uploader" />
					</div>
				</div>

				<!-- Active WebGL 3D Scene (ERPNext ModelViewer + Three.js) -->
				<template v-else>
					<!-- Mobile Selection Strip (in-flow above 3D canvas so zero card covers the model) -->
					<div
						class="shrink-0 border-b border-outline-gray-1 px-2.5 py-1.5 md:hidden"
						style="background-color: #ffffff; opacity: 1;"
					>
						<div class="flex cursor-pointer items-center gap-1.5" @click="card_open = !card_open">
							<span v-if="!active_parts_summary.is_whole && active_parts_summary.parts.length" class="size-2 shrink-0 rounded-full bg-blue-600" />
							<span class="min-w-0 flex-1 truncate text-xs font-semibold text-ink-gray-9">{{ active_parts_summary.title }}</span>
							<span class="shrink-0 text-[11px] text-ink-gray-5">{{ active_parts_summary.parts.length }} {{ __("parts") }}</span>
							<Button :icon="card_open ? 'lucide-chevron-up' : 'lucide-chevron-down'" variant="ghost" size="sm" class="!size-5 !p-0" />
						</div>
						<div v-if="card_open" class="mt-1.5 space-y-1 border-t border-outline-gray-1 pt-1.5 text-[11px]">
							<div class="flex items-center justify-between text-ink-gray-6">
								<span>{{ active_parts_summary.node_type || __("Model") }}</span>
								<span class="font-medium text-ink-gray-9">{{ active_parts_summary.size_text }}</span>
							</div>
							<div v-if="active_parts_summary.parts.length" class="flex flex-wrap gap-1">
								<Badge v-for="ap in active_parts_summary.parts.slice(0, 4)" :key="ap.id" theme="blue" variant="subtle" size="sm" :label="ap.name" />
							</div>
						</div>
					</div>

					<div class="relative min-h-0 flex-1 overflow-hidden">
						<div
							ref="viewport_el"
							class="absolute inset-0 h-full w-full cursor-grab active:cursor-grabbing"
							style="width: 100%; height: 100%;"
						/>

						<div
							v-if="loading"
							class="absolute inset-0 z-20 grid place-items-center text-xs text-ink-gray-6"
							style="background-color: rgba(248, 248, 248, 0.88);"
						>
							{{ __("Loading 3D model...") }}
						</div>

						<div v-else-if="load_error" class="absolute inset-0 z-20 grid place-items-center p-6 text-center">
							<div class="max-w-xs space-y-2 rounded-5 border border-outline-gray-2 p-4 shadow-sm" style="background-color: #ffffff; opacity: 1;">
								<div class="text-xs font-semibold text-red-600">{{ load_error }}</div>
								<Button :label="__('Upload Another File')" size="sm" @click="open_cad_uploader" />
							</div>
						</div>

						<!-- Desktop Floating Top-Left Selection Info Overlay Card -->
						<div
							class="absolute start-3 top-3 z-10 hidden w-64 max-w-[calc(100%-64px)] rounded-5 border border-outline-gray-2 shadow-md md:block"
							style="background-color: #ffffff; opacity: 1;"
						>
							<div class="flex cursor-pointer items-center gap-2 px-3 py-2" @click="card_open = !card_open">
								<span v-if="!active_parts_summary.is_whole && active_parts_summary.parts.length" class="size-2 shrink-0 rounded-full bg-blue-600" />
								<span class="min-w-0 flex-1 truncate text-xs font-semibold text-ink-gray-9">{{ active_parts_summary.title }}</span>
								<span class="shrink-0 text-[11px] text-ink-gray-5">{{ active_parts_summary.parts.length }} {{ __("parts") }}</span>
								<Button :icon="card_open ? 'lucide-chevron-down' : 'lucide-chevron-right'" variant="ghost" size="sm" class="!size-5 !p-0" />
							</div>
							<template v-if="card_open">
								<Divider />
								<div class="space-y-1.5 px-3 py-2 text-[11px]">
									<div v-if="active_parts_summary.node_type" class="flex justify-between">
										<span class="text-ink-gray-5">{{ __("Selected Node") }}</span>
										<Badge theme="gray" size="sm" :label="active_parts_summary.node_type" />
									</div>
									<div class="flex justify-between">
										<span class="text-ink-gray-5">{{ __("Matched 3D Parts") }}</span>
										<span class="font-medium text-ink-gray-9">{{ active_parts_summary.size_text }}</span>
									</div>
									<div v-if="active_parts_summary.parts.length" class="flex flex-wrap gap-1 pt-1">
										<Badge
											v-for="ap in active_parts_summary.parts.slice(0, 4)"
											:key="ap.id"
											theme="blue"
											variant="subtle"
											size="sm"
											:label="ap.name"
										/>
									</div>
									<div v-else class="text-ink-gray-5">
										{{ __("No 3D mesh parts linked to this selection yet. Open Parts List to link a part.") }}
									</div>
								</div>
							</template>
						</div>

						<!-- Mobile Compact Top-Right Tool Menu (leaves 3D model unobstructed) -->
						<div
							class="absolute end-2 top-2 z-10 flex items-center gap-1 rounded-4 border border-outline-gray-2 p-0.5 shadow-sm md:hidden"
							style="background-color: #ffffff; opacity: 1;"
						>
							<Button icon="lucide-rotate-ccw" variant="ghost" size="sm" class="!size-7 !p-0" :title="__('Reset View')" @click="reset_view" />
							<Dropdown :options="mobile_tools_menu" align="end">
								<Button icon="lucide-sliders-horizontal" variant="ghost" size="sm" class="!size-7 !p-0" :title="__('3D View Controls')" />
							</Dropdown>
						</div>

						<!-- Desktop Right View & Tool Rail -->
						<div class="absolute end-3 top-3 z-10 hidden flex-col gap-1.5 md:flex">
							<div class="flex flex-col rounded-4 border border-outline-gray-2 p-1 shadow-sm" style="background-color: #ffffff; opacity: 1;">
								<Button
									v-for="v in [
										{ id: 'iso', label: 'ISO' },
										{ id: 'front', label: 'F' },
										{ id: 'top', label: 'T' },
										{ id: 'right', label: 'R' },
									]"
									:key="v.id"
									:label="v.label"
									:variant="active_view === v.id ? 'solid' : 'ghost'"
									size="sm"
									class="!size-7 !p-0 text-[10px]"
									@click="set_view(v.id)"
								/>
							</div>

							<div class="flex flex-col rounded-4 border border-outline-gray-2 p-1 shadow-sm" style="background-color: #ffffff; opacity: 1;">
								<Tooltip :text="__('Shaded')">
									<Button icon="lucide-box" :variant="shade_mode === 'shaded' ? 'solid' : 'ghost'" size="sm" class="!size-7 !p-0" @click="shade_mode = 'shaded'" />
								</Tooltip>
								<Tooltip :text="__('X-Ray')">
									<Button icon="lucide-scan-eye" :variant="shade_mode === 'xray' ? 'solid' : 'ghost'" size="sm" class="!size-7 !p-0" @click="shade_mode = 'xray'" />
								</Tooltip>
								<Tooltip :text="__('Wireframe')">
									<Button icon="lucide-grid-3x3" :variant="shade_mode === 'wire' ? 'solid' : 'ghost'" size="sm" class="!size-7 !p-0" @click="shade_mode = 'wire'" />
								</Tooltip>
							</div>

							<div class="flex flex-col rounded-4 border border-outline-gray-2 p-1 shadow-sm" style="background-color: #ffffff; opacity: 1;">
								<Tooltip :text="__('Section Cut')">
									<Button icon="lucide-square-split-horizontal" :variant="section_cut ? 'solid' : 'ghost'" size="sm" class="!size-7 !p-0" @click="section_cut = !section_cut" />
								</Tooltip>
								<Tooltip :text="__('Part Labels')">
									<Button icon="lucide-tag" :variant="show_labels ? 'solid' : 'ghost'" size="sm" class="!size-7 !p-0" @click="show_labels = !show_labels" />
								</Tooltip>
								<Tooltip :text="__('Bounding Box')">
									<Button icon="lucide-ruler" :variant="show_dims ? 'solid' : 'ghost'" size="sm" class="!size-7 !p-0" @click="show_dims = !show_dims" />
								</Tooltip>
							</div>

							<div class="flex flex-col rounded-4 border border-outline-gray-2 p-1 shadow-sm" style="background-color: #ffffff; opacity: 1;">
								<Tooltip :text="__('Save Image')">
									<Button icon="lucide-camera" variant="ghost" size="sm" class="!size-7 !p-0" @click="take_screenshot" />
								</Tooltip>
								<Tooltip :text="__('Reset View')">
									<Button icon="lucide-rotate-ccw" variant="ghost" size="sm" class="!size-7 !p-0" @click="reset_view" />
								</Tooltip>
							</div>
						</div>

						<!-- Desktop Bottom Explode, Lid & Fade Bar -->
						<div
							class="absolute bottom-3 start-3 z-10 hidden max-w-[calc(100%-64px)] flex-wrap items-center gap-3 rounded-4 border border-outline-gray-2 px-3 py-1.5 text-xs shadow-sm md:flex"
							style="background-color: #ffffff; opacity: 1;"
						>
							<label class="flex items-center gap-2 text-ink-gray-7">
								<span class="text-[11px] font-medium">{{ __("Explode") }}</span>
								<input v-model.number="explode" type="range" min="0" max="100" class="w-24 accent-ink-gray-9" />
								<span class="w-8 text-[11px] text-ink-gray-5">{{ explode }}%</span>
							</label>
							<template v-if="has_lid">
								<Divider orientation="vertical" class="!h-4" />
								<label class="flex items-center gap-2 text-ink-gray-7">
									<span class="text-[11px] font-medium">{{ __("Lid") }}</span>
									<input v-model.number="lid_deg" type="range" min="0" max="135" class="w-20 accent-ink-gray-9" />
									<span class="w-8 text-[11px] text-ink-gray-5">{{ lid_deg }}°</span>
								</label>
							</template>
							<Divider orientation="vertical" class="!h-4" />
							<Switch v-model="fade_others" :label="__('Fade others')" />
						</div>
					</div>

					<!-- Mobile In-Flow Footer Controls (never covers the 3D model) -->
					<div
						class="shrink-0 border-t border-outline-gray-1 px-2.5 py-1.5 text-xs md:hidden"
						style="background-color: #ffffff; opacity: 1;"
					>
						<div class="flex items-center justify-between gap-2">
							<Button
								size="sm"
								variant="ghost"
								icon-left="lucide-sliders"
								:label="has_lid ? `${__('Explode')} ${explode}% · ${__('Lid')} ${lid_deg}°` : `${__('Explode')} ${explode}%`"
								@click="mobile_controls_open = !mobile_controls_open"
							/>
							<Switch v-model="fade_others" :label="__('Fade')" />
						</div>
						<div v-if="mobile_controls_open" class="mt-2 flex flex-wrap items-center gap-3 border-t border-outline-gray-1 pt-2">
							<label class="flex flex-1 items-center gap-2 text-ink-gray-7">
								<span class="text-[11px] font-medium">{{ __("Explode") }}</span>
								<input v-model.number="explode" type="range" min="0" max="100" class="min-w-[80px] flex-1 accent-ink-gray-9" />
								<span class="w-8 text-end text-[11px] text-ink-gray-5">{{ explode }}%</span>
							</label>
							<label v-if="has_lid" class="flex flex-1 items-center gap-2 text-ink-gray-7">
								<span class="text-[11px] font-medium">{{ __("Lid") }}</span>
								<input v-model.number="lid_deg" type="range" min="0" max="135" class="min-w-[80px] flex-1 accent-ink-gray-9" />
								<span class="w-8 text-end text-[11px] text-ink-gray-5">{{ lid_deg }}°</span>
							</label>
						</div>
					</div>
				</template>
			</div>
		</div>

		<Dialog
			v-model="link_dialog_open"
			:options="{ title: __('Link 3D Part: {0}', [link_target_part]), size: 'sm' }"
		>
			<template #body-content>
				<div class="space-y-1.5">
					<FormLabel :label="__('BOM Node')" />
					<Select v-model="link_target_node" :options="link_dialog_options" />
				</div>
			</template>
			<template #actions>
				<div class="flex justify-end gap-2">
					<Button :label="__('Cancel')" variant="subtle" @click="link_dialog_open = false" />
					<Button :label="__('Save Link')" variant="solid" :loading="link_saving" @click="save_link_dialog" />
				</div>
			</template>
		</Dialog>
	</aside>
</template>
