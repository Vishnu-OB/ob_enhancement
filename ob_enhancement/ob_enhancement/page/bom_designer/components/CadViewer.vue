<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from "vue";
import { Badge, Button, Divider, ItemListRow, Switch, TabButtons, TextInput, Tooltip } from "frappe-ui";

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
const card_open = ref(true);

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

const manual_mapping = computed(() => {
	try {
		return props.builder?.cad_mapping_json ? JSON.parse(props.builder.cad_mapping_json) : {};
	} catch (_) {
		return {};
	}
});

const file_display_name = computed(() => {
	const url = props.builder?.cad_file || "";
	return url ? decodeURIComponent(url.split("/").pop() || url) : "";
});

function tokenize(str) {
	return String(str || "")
		.toLowerCase()
		.replace(/[^a-z0-9]+/g, " ")
		.trim()
		.split(/\s+/)
		.filter((t) => t.length >= 2);
}

function auto_match_node(part_name) {
	const p_low = String(part_name || "").toLowerCase();
	const p_tokens = new Set(tokenize(part_name));
	if (!p_tokens.size) return { node: null, score: 0 };

	let best = null;
	let best_score = 0;
	for (const n of props.nodes) {
		if (n.node_type === "Finished Good") continue;
		const code = String(n.item_code || "").toLowerCase();
		if (code && (p_low.includes(code) || code.includes(p_low))) {
			return { node: n, score: 98 };
		}
		const n_tokens = tokenize([n.item_code, n.item_name, n.node_label, n.operation].filter(Boolean).join(" "));
		if (!n_tokens.length) continue;
		let hits = 0;
		for (const t of n_tokens) {
			if (p_tokens.has(t)) hits++;
		}
		if (!hits) continue;
		const score = Math.min(95, Math.round((hits / Math.max(1, Math.min(p_tokens.size, n_tokens.length))) * 88));
		if (score > best_score) {
			best_score = score;
			best = n;
		}
	}
	return best_score >= 45 ? { node: best, score: best_score } : { node: null, score: 0 };
}

const resolved_parts = computed(() => {
	const map = manual_mapping.value;
	return parts.value.map((p) => {
		const explicit_id = map[p.name];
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

async function persist_cad(cad_file = undefined, mapping = undefined) {
	if (!props.builder?.name) return;
	const res = await frappe.xcall(`${API}.update_cad_settings`, {
		builder_name: props.builder.name,
		cad_file,
		cad_mapping_json: mapping !== undefined ? JSON.stringify(mapping) : undefined,
	});
	if (res) emit("cad-updated", res);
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

async function link_part_to_node(part_name, node_id) {
	if (props.isLocked) return;
	const next = { ...manual_mapping.value };
	if (node_id) next[part_name] = node_id;
	else delete next[part_name];
	await persist_cad(undefined, next);
}

function prompt_link_part(part) {
	if (props.isLocked) return;
	const d = new frappe.ui.Dialog({
		title: __("Link 3D Part: {0}", [part.name]),
		fields: [
			{
				fieldtype: "Select",
				fieldname: "node_id",
				label: __("BOM Node"),
				options: [{ label: __("(Auto / Unlinked)"), value: "" }, ...linkable_nodes.value],
				default: manual_mapping.value[part.name] || part.linked_node?.node_id || "",
			},
		],
		primary_action_label: __("Save Link"),
		primary_action: async (vals) => {
			d.hide();
			await link_part_to_node(part.name, vals.node_id || "");
		},
	});
	d.show();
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

watch(
	[() => props.builder?.cad_file, viewport_el],
	([url]) => nextTick(() => load_cad_file(url)),
	{ immediate: true },
);

watch(
	() => props.viewMode,
	(m) => {
		if (m === "3d") parts_tree_open.value = true;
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
	if (props.viewMode === "3d") parts_tree_open.value = true;
});

onBeforeUnmount(() => destroy_viewer());
</script>

<template>
	<aside
		class="flex min-w-0 flex-col self-stretch border-s border-outline-gray-2"
		:class="viewMode === '3d' ? 'w-full' : 'w-[42%] min-w-[360px]'"
		style="background-color: #ffffff; opacity: 1;"
	>
		<!-- 3D Pane Header (frappe-ui only) -->
		<div class="flex shrink-0 items-center gap-2 border-b border-outline-gray-2 px-3 py-2" style="background-color: #ffffff; opacity: 1;">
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
				class="flex w-64 shrink-0 flex-col border-e border-outline-gray-2"
				style="background-color: #ffffff; opacity: 1;"
			>
				<div class="space-y-1.5 border-b border-outline-gray-1 p-2">
					<div class="flex items-center justify-between text-xs font-semibold text-ink-gray-9">
						<span>{{ __("Parts in Model") }} ({{ parts.length }})</span>
						<Button size="sm" variant="ghost" icon="lucide-x" class="!size-5 !p-0" @click="parts_tree_open = false" />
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
									<Badge v-if="p.linked_node" :theme="p.score >= 90 ? 'green' : 'amber'" size="sm" :label="`${p.score}%`" />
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
			<div class="relative min-h-0 flex-1 overflow-hidden" style="background-color: #f8f8f8; opacity: 1;">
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

					<!-- Floating Top-Left Selection Info Overlay Card -->
					<div
						class="absolute start-3 top-3 z-10 w-64 max-w-[calc(100%-64px)] rounded-5 border border-outline-gray-2 shadow-md"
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

					<!-- Right View & Tool Rail -->
					<div class="absolute end-3 top-3 z-10 flex flex-col gap-1.5">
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

					<!-- Bottom Explode, Lid & Fade Bar -->
					<div
						class="absolute bottom-3 start-3 z-10 flex max-w-[calc(100%-64px)] flex-wrap items-center gap-3 rounded-4 border border-outline-gray-2 px-3 py-1.5 text-xs shadow-sm"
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
				</template>
			</div>
		</div>
	</aside>
</template>
