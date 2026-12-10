<script setup>
import { computed, inject } from "vue";
import { Avatar, Badge, Button, Divider, Dropdown, ItemListRow } from "frappe-ui";

const props = defineProps({
	id: { type: String, required: true },
	hideChildren: { type: Boolean, default: false },
	horizontalChildren: { type: Boolean, default: false },
	opIndex: { type: Number, default: 0 },
});

const __ = window.__;
const chart = inject("bom_chart");
const node = computed(() => chart.nodes_by_id.value[props.id]);
const open = computed(() => chart.expanded.has(props.id));
const raw_children = computed(() => chart.children_map.value[props.id] || []);
const children = computed(() => (open.value ? raw_children.value : []));
const SECONDARY_TYPES = ["Co-Product", "By-Product", "Scrap", "Additional Finished Good"];

const op_children = computed(() =>
	children.value
		.filter((c) => c.node_type === "Operation")
		.sort((a, b) => (Number(a.sequence_id) || 0) - (Number(b.sequence_id) || 0)),
);
const other_children = computed(() => children.value.filter((c) => c.node_type !== "Operation"));

const container_routing = computed(() => {
	if (!node.value) return "";
	if (node.value.node_type === "Finished Good") return chart.builder?.value?.routing || "";
	if (node.value.node_type === "Sub-BOM") return node.value.routing || "";
	return "";
});

// Group leaf operations into a clean compact Operations card (from routing, or multiple/shared leaf ops); ops with children render as containers
const routing_ops = computed(() => {
	const leaf_ops = op_children.value.filter((op) => !(chart.children_map.value[op.node_id] || []).length);
	if (!leaf_ops.length) return [];
	if (container_routing.value || leaf_ops.length >= 2 || direct_materials.value.length > 0) return leaf_ops;
	return [];
});

function routing_op_menu(op) {
	return [
		{ label: __("Add Raw Material"), icon: "lucide-plus", onClick: () => chart.add_child(op, "Raw Material") },
		{ label: __("Add Sub-BOM"), icon: "lucide-plus", onClick: () => chart.add_child(op, "Sub-BOM") },
	];
}

const container_ops = computed(() => {
	const routed = new Set(routing_ops.value.map((o) => o.node_id));
	return op_children.value.filter((op) => !routed.has(op.node_id));
});

const direct_outputs = computed(() =>
	raw_children.value.filter((c) => SECONDARY_TYPES.includes(c.node_type)),
);
const direct_sub_boms = computed(() =>
	other_children.value.filter((c) => c.node_type === "Sub-BOM"),
);
const direct_materials = computed(() =>
	other_children.value.filter((c) => c.node_type === "Raw Material"),
);
const loose_in_shared_box = computed(() => op_children.value.length > 0 && direct_materials.value.length > 0);

const has_ops_group = computed(() => op_children.value.length >= 1);
const ops_open = computed(() => chart.ops_expanded.has(props.id));
const columns_view = computed(() => chart.layout.value === "columns");
const horizontal = computed(() => props.horizontalChildren || columns_view.value);

const horiz_branches = computed(() => {
	if (props.hideChildren || !open.value) return [];
	const list = [];
	container_ops.value.forEach((op, idx) => {
		list.push({ kind: "node", key: op.node_id, node: op, opIndex: idx + 1 });
	});
	if (routing_ops.value.length || (container_routing.value && !container_ops.value.length)) {
		list.push({ kind: "routing", key: `__route__${props.id}` });
	}
	direct_sub_boms.value.forEach((sub) => {
		list.push({ kind: "node", key: sub.node_id, node: sub });
	});
	if (loose_in_shared_box.value) {
		list.push({ kind: "shared_mats", key: `__shared__${props.id}` });
	} else {
		direct_materials.value.forEach((mat) => {
			list.push({ kind: "node", key: mat.node_id, node: mat });
		});
	}
	return list;
});

const op_descendants = computed(() => {
	const out = [];
	for (const op of op_children.value) {
		if (ops_open.value && chart.expanded.has(op.node_id)) continue;
		for (const c of chart.children_map.value[op.node_id] || []) {
			if (c.node_type !== "Operation") out.push(c);
		}
	}
	return out;
});

const display_slots = computed(() => {
	if (props.hideChildren) return [];
	if (!has_ops_group.value) {
		return children.value.map((c) => ({ kind: "node", key: c.node_id, node: c }));
	}
	const slots = [{ kind: "ops_group", key: `__ops__${props.id}` }];
	for (const c of other_children.value) {
		slots.push({ kind: "node", key: c.node_id, node: c });
	}
	return slots;
});

const routing_totals = computed(() => {
	let mins = 0;
	let cost = 0;
	for (const op of routing_ops.value) {
		mins += Number(op.time_in_mins) || 0;
		cost += Number(op.operating_cost) || 0;
	}
	return { mins, cost };
});

const child_count = computed(() => raw_children.value.length);
const visible_child_count = computed(() => {
	const count = Math.max(0, child_count.value - direct_outputs.value.length);
	return count || (container_routing.value ? 1 : 0);
});
const is_selected = computed(() => chart.selected_id.value === props.id);
const is_drop_target = computed(() => chart.hover_drop_id.value === props.id);

const node_menu_options = computed(() => {
	const secondary_items = SECONDARY_TYPES.map((t) => ({
		label: __(`Add ${t}`),
		icon: "lucide-plus",
		onClick: () => chart.add_child(node.value, t),
	}));
	const items = [
		{ label: __("Add Raw Material"), icon: "lucide-plus", onClick: () => chart.add_child(node.value, "Raw Material") },
	];
	if (node.value?.node_type !== "Operation") {
		items.push({ label: __("Add Operation"), icon: "lucide-plus", onClick: () => chart.add_child(node.value, "Operation") });
		items.push({ label: __("Add Routing"), icon: "lucide-git-branch", onClick: () => chart.open_add_routing_dialog(node.value) });
	}
	items.push(
		{ label: __("Add Sub-BOM"), icon: "lucide-plus", onClick: () => chart.add_child(node.value, "Sub-BOM") },
		...secondary_items,
	);
	return items;
});

const op_container_menu_options = computed(() => [
	{ label: __("Add Raw Material"), icon: "lucide-plus", onClick: () => chart.add_child(node.value, "Raw Material") },
	{ label: __("Add Sub-BOM"), icon: "lucide-plus", onClick: () => chart.add_child(node.value, "Sub-BOM") },
	...SECONDARY_TYPES.map((t) => ({
		label: __(`Add ${t}`),
		icon: "lucide-plus",
		onClick: () => chart.add_child(node.value, t),
	})),
]);

const op_menu_options = computed(() => [
	{ label: __("Add Raw Material"), icon: "lucide-plus", onClick: () => add_from_op_menu("Raw Material") },
	{ label: __("Add Sub-BOM"), icon: "lucide-plus", onClick: () => add_from_op_menu("Sub-BOM") },
	{ label: __("Add Operation"), icon: "lucide-plus", onClick: () => add_from_op_menu("Operation") },
	...SECONDARY_TYPES.map((t) => ({
		label: __(`Add ${t}`),
		icon: "lucide-plus",
		onClick: () => add_from_op_menu(t),
	})),
]);

function badge_theme_for(type) {
	switch (type) {
		case "Finished Good":
			return "gray";
		case "Sub-BOM":
			return "violet";
		case "Operation":
			return "blue";
		case "Co-Product":
		case "Additional Finished Good":
			return "green";
		case "By-Product":
			return "amber";
		case "Scrap":
			return "red";
		default:
			return "gray";
	}
}

function icon_for(type, is_srv = false) {
	switch (type) {
		case "Finished Good":
			return "lucide-package";
		case "Sub-BOM":
			return "lucide-layers";
		case "Co-Product":
			return "lucide-git-fork";
		case "By-Product":
			return "lucide-recycle";
		case "Scrap":
			return "lucide-trash-2";
		case "Additional Finished Good":
			return "lucide-sparkles";
		default:
			return is_srv ? "lucide-wrench" : "lucide-box";
	}
}

const type_badge_theme = computed(() => badge_theme_for(node.value?.node_type));
const is_leaf_node = computed(() => ["Raw Material", ...SECONDARY_TYPES].includes(node.value?.node_type));
const is_service = computed(() => node.value?.node_type === "Raw Material" && node.value?.is_stock_item === 0);

const status_dot_class = computed(() => {
	if (!node.value || node.value.node_type === "Finished Good" || node.value.node_type === "Operation" || is_service.value) {
		return "";
	}
	if (node.value.stock_status === "Sufficient") return "bg-green-600";
	if (node.value.stock_status === "Partial Availability") return "bg-amber-500";
	return "bg-red-600";
});

const title = computed(
	() =>
		node.value?.node_label ||
		node.value?.item_name ||
		node.value?.item_code ||
		node.value?.operation ||
		node.value?.node_id,
);

const subtitle = computed(() => {
	if (!node.value) return "";
	if (node.value.node_type === "Operation") {
		const seq = node.value.sequence_id ? `#${node.value.sequence_id} · ` : "";
		const target = node.value.workstation || node.value.workstation_type || "Operation";
		return `${seq}${target} · ${node.value.time_in_mins || 0}m`;
	}
	const qty_str = `${node.value.qty || 0} ${node.value.uom || ""}`.trim();
	if (node.value.node_type === "Finished Good") {
		const code = node.value.item_code || "";
		return code ? `${code} · batch ${qty_str}` : `batch ${qty_str}`;
	}
	return node.value.item_code ? `${node.value.item_code} · ${qty_str}` : qty_str;
});

const rule_chips = computed(() => {
	const n = node.value;
	if (!n) return [];
	const chips = [];
	if (n.node_type === "Finished Good") {
		const b = chart.builder?.value || {};
		if (b.routing) chips.push(b.routing);
		if (b.track_semi_finished_goods) chips.push(__("Step SFG"));
		if (b.inspection_required) chips.push(__("Quality check"));
		if (b.transfer_material_against === "Job Card") chips.push(__("Job Card"));
		if (b.is_phantom_bom) chips.push(__("Phantom"));
		if (b.allow_alternative_item) chips.push(__("Alternatives"));
		if (b.project) chips.push(b.project);
	} else if (n.node_type === "Sub-BOM") {
		if (n.exclude_from_bom) chips.push(__("Excluded"));
		if (n.routing) chips.push(n.routing);
		if (n.track_semi_finished_goods) chips.push(__("Step SFG"));
		if (n.is_phantom_bom) chips.push(__("Phantom"));
		if (n.is_phantom_item) chips.push(__("Phantom item"));
		if (n.do_not_explode) chips.push(__("Do not explode"));
		if (n.inspection_required) chips.push(__("Quality check"));
		if (n.allow_alternative_item) chips.push(__("Alternatives"));
	} else if (n.node_type === "Raw Material") {
		if (n.exclude_from_bom) chips.push(__("Excluded"));
		if (n.include_item_in_manufacturing === 0 || n.include_item_in_manufacturing === false) chips.push(__("Reference only"));
		if (n.is_phantom_item) chips.push(__("Phantom item"));
		if (n.allow_alternative_item) chips.push(__("Alternatives"));
		if (n.sourced_by_supplier) chips.push(__("Supplier provides"));
	} else if (n.node_type === "Operation") {
		if (n.fixed_time) chips.push(__("Fixed time"));
		if (n.is_subcontracted) chips.push(__("Subcontracted"));
		if (n.finished_good) chips.push(`→ ${n.finished_good}`);
	}
	return chips;
});

function format_mins(m) {
	const mins = Math.round(Number(m) || 0);
	if (mins >= 60 && mins % 60 === 0) return `${mins / 60}h`;
	return `${mins}m`;
}

function connector(index, total = display_slots.value.length) {
	const last = total - 1;
	if (!last) return "start-1/2 top-0 h-8 border-s";
	if (index === 0) return "start-1/2 end-0 top-0 h-8 rounded-ss-[12px] border-s border-t";
	if (index === last) return "start-0 end-[calc(50%_-_1px)] top-0 h-8 rounded-se-[12px] border-e border-t";
	return "inset-x-0 top-0 h-8 border-t";
}

function spine_above(index, total = display_slots.value.length) {
	return index === total - 1 ? "-top-6 h-10" : "-top-6 h-[52px]";
}

function add_from_op_menu(type) {
	chart.add_child(type === "Operation" ? node.value : op_children.value[0] || node.value, type);
}
</script>

<template>
	<!-- HORIZONTAL (LEFT TO RIGHT) TREE LAYOUT USING FRAPPE-UI COMPONENTS & SOLID OPAQUE SURFACES -->
	<template v-if="horizontal && node">
		<!-- Operation Step Container -->
		<div
			v-if="node.node_type === 'Operation'"
			class="rounded-5 border shadow-xs transition-colors"
			:class="[
				is_selected ? 'border-outline-gray-4' : 'border-outline-gray-2',
				is_drop_target ? 'ring-2 ring-green-600' : '',
			]"
			style="background-color: #ffffff; opacity: 1;"
		>
			<div
				:data-node="id"
				:data-card-id="id"
				class="flex min-w-[280px] cursor-pointer items-center gap-2.5 px-3 py-2"
				:class="is_selected ? 'rounded-t-5 bg-surface-gray-2' : ''"
				:style="is_selected ? 'background-color: #f3f3f3; opacity: 1;' : 'background-color: #ffffff; opacity: 1;'"
				@click.stop="chart.select_node(id)"
				@pointerdown.stop="!chart.is_locked?.value && chart.start_pointer_drag({ kind: 'move_node', node_id: id, label: title }, $event)"
			>
				<Badge theme="blue" variant="subtle" size="sm" :label="String(opIndex || node.sequence_id || 1)" />
				<div class="min-w-0 flex-1">
					<div class="truncate text-xs font-semibold text-ink-gray-9" :title="title">{{ title }}</div>
					<div class="truncate text-[11px] text-ink-gray-5">{{ node.workstation || node.workstation_type || __("Operation") }}</div>
				</div>
				<div class="flex shrink-0 items-center gap-2 text-[11px] text-ink-gray-5">
					<Badge v-if="node.fixed_time" theme="gray" variant="subtle" size="sm" :label="__('Fixed')" />
					<Badge v-if="node.is_subcontracted" theme="violet" variant="subtle" size="sm" :label="__('Sub')" />
					<span>{{ format_mins(node.time_in_mins) }}</span>
					<span class="font-medium text-ink-gray-8">{{ chart.format_curr(node.operating_cost || 0) }}</span>
				</div>
				<div
					v-if="!chart.is_locked?.value || raw_children.length"
					class="flex shrink-0 items-center gap-0.5"
					@pointerdown.stop
					@click.stop
				>
					<Dropdown v-if="!chart.is_locked?.value" :options="op_container_menu_options">
						<Button icon="lucide-plus" variant="ghost" size="sm" class="!size-6 !p-0" :title="__('Add child inside operation')" />
					</Dropdown>
					<Button
						v-if="raw_children.length"
						variant="ghost"
						size="sm"
						class="!size-6 !p-0"
						:icon="open ? 'lucide-chevron-up' : 'lucide-chevron-down'"
						@click="chart.toggle_expand(id)"
					/>
				</div>
			</div>

			<Divider v-if="open && (other_children.length || !chart.is_locked?.value)" />

			<!-- Children inside Operation Container (clean white frame) -->
			<div
				v-if="open && (other_children.length || !chart.is_locked?.value)"
				class="space-y-3 rounded-b-5 p-3"
				style="background-color: #ffffff; opacity: 1;"
			>
				<div v-for="child in other_children" :key="child.node_id">
					<BomTreeNode :id="child.node_id" :horizontal-children="true" />
				</div>
				<div
					v-if="!other_children.length"
					class="rounded-4 border border-dashed border-outline-gray-3 px-3 py-2 text-center text-[11px] text-ink-gray-5"
					style="background-color: #f8f8f8; opacity: 1;"
				>
					{{ __("Drop items or Sub-BOMs here") }}
				</div>
			</div>
		</div>

		<!-- Finished Good / Sub-BOM / Raw Material / Output Horizontal Branch -->
		<div v-else class="flex items-start">
			<div class="relative shrink-0">
				<div class="flex items-start gap-2">
					<!-- Solid Card -->
					<div
						:data-node="id"
						:data-card-id="id"
						class="relative w-64 cursor-pointer rounded-5 border text-start shadow-xs transition-colors"
						:class="[
							is_selected ? 'border-outline-gray-4' : 'border-outline-gray-2 hover:border-outline-gray-3',
							is_drop_target ? 'ring-2 ring-green-600' : '',
						]"
						:style="is_selected ? 'background-color: #f3f3f3; opacity: 1;' : 'background-color: #ffffff; opacity: 1;'"
						@click.stop="chart.select_node(id)"
						@pointerdown.stop="!chart.is_locked?.value && node.node_type !== 'Finished Good' && chart.start_pointer_drag({ kind: 'move_node', node_id: id, label: title }, $event)"
					>
						<!-- Compact Card Header -->
						<div class="flex items-center gap-2.5 px-3 py-2.5">
							<Avatar v-if="node.image" :key="node.image" :image="node.image" :label="title" size="md" shape="square" />
							<Button
								v-else
								:icon="icon_for(node.node_type, is_service)"
								:variant="node.node_type === 'Finished Good' ? 'solid' : 'subtle'"
								:theme="node.node_type === 'Sub-BOM' ? 'blue' : 'gray'"
								size="sm"
								class="!pointer-events-none !size-8 !shrink-0 !rounded-4"
							/>
							<div class="min-w-0 flex-1">
								<div class="flex items-center justify-between gap-2">
									<span class="truncate text-xs font-semibold text-ink-gray-9" :title="title">{{ title }}</span>
									<span
										v-if="status_dot_class"
										class="size-2 shrink-0 rounded-full"
										:class="status_dot_class"
										:title="node.stock_status"
									/>
								</div>
								<div class="truncate text-[11px] text-ink-gray-5">{{ subtitle }}</div>
							</div>
						</div>

						<!-- FG Unit Cost Row -->
						<template v-if="node.node_type === 'Finished Good' && node.total_amount">
							<Divider />
							<div class="flex items-center justify-between px-3 py-1.5 text-[11px]">
								<span class="text-ink-gray-5">{{ __("Cost per unit") }}</span>
								<span class="font-semibold text-ink-gray-9">{{ chart.format_curr((Number(node.total_amount) || 0) / Math.max(1, Number(node.qty) || 1)) }}</span>
							</div>
						</template>

						<!-- Routing & Production Rule Chips -->
						<template v-if="rule_chips.length || is_service">
							<Divider />
							<div class="flex flex-wrap gap-1 px-3 py-1.5">
								<Badge v-if="is_service" theme="violet" variant="subtle" size="sm" :label="__('Service')" />
								<Badge v-for="chip in rule_chips" :key="chip" theme="gray" variant="subtle" size="sm" :label="chip" />
							</div>
						</template>

						<!-- Secondary Outputs Nested Footer -->
						<template v-if="direct_outputs.length">
							<Divider />
							<div class="space-y-0.5 p-1.5" @pointerdown.stop>
								<div
									v-for="out in direct_outputs"
									:key="out.node_id"
									:data-node="out.node_id"
									:data-card-id="out.node_id"
									class="cursor-pointer rounded-4 transition-colors"
									:class="chart.selected_id.value === out.node_id ? 'bg-surface-gray-2' : 'hover:bg-surface-gray-1'"
									:style="chart.selected_id.value === out.node_id ? 'background-color: #f3f3f3; opacity: 1;' : ''"
									@pointerdown.stop
									@click.stop="chart.select_node(out.node_id)"
								>
									<ItemListRow size="sm">
										<template #prefix>
											<Button
												:icon="icon_for(out.node_type)"
												variant="subtle"
												:theme="badge_theme_for(out.node_type)"
												size="sm"
												class="!pointer-events-none !size-5 !p-0"
											/>
										</template>
										<template #label>
											<span class="block truncate text-[11px] font-medium text-ink-gray-8">{{ out.node_label || out.item_name || out.item_code || out.node_type }}</span>
										</template>
										<template #suffix>
											<span class="text-[10px] text-ink-gray-5">{{ out.qty || 0 }} {{ out.uom || "" }}</span>
										</template>
									</ItemListRow>
								</div>
							</div>
						</template>

						<!-- Floating Right-Edge Controls (+ and Expand/Collapse) -->
						<div
							v-if="(!is_leaf_node && !chart.is_locked?.value) || (visible_child_count > 0 && !hideChildren)"
							class="absolute start-full top-4 z-10 -ms-2.5 flex items-center gap-1"
							@pointerdown.stop
							@click.stop
						>
							<Dropdown v-if="!is_leaf_node && !chart.is_locked?.value" :options="node_menu_options">
								<Button
									icon="lucide-plus"
									variant="outline"
									size="sm"
									class="!size-6 !rounded-full !p-0 shadow-sm"
									style="background-color: #ffffff; opacity: 1;"
									:title="__('Node actions')"
								/>
							</Dropdown>
							<Button
								v-if="visible_child_count > 0 && !hideChildren"
								variant="outline"
								size="sm"
								class="!h-6 !rounded-full !px-1.5 shadow-sm"
								style="background-color: #ffffff; opacity: 1;"
								:label="!open ? String(visible_child_count) : undefined"
								:icon-right="open ? 'lucide-chevron-left' : 'lucide-chevron-right'"
								@click="chart.toggle_expand(id)"
							/>
						</div>
					</div>

					<!-- Expandable Stock / Cost Details Card beside card -->
					<div
						v-if="node.is_expanded_details"
						class="w-52 shrink-0 rounded-5 border border-outline-gray-3 p-2.5 text-[11px] shadow-md"
						style="background-color: #ffffff; opacity: 1;"
						@pointerdown.stop
						@click.stop
					>
						<div class="flex justify-between py-0.5"><span class="text-ink-gray-5">{{ __("Req. Qty") }}</span><span class="font-medium">{{ node.required_qty || 0 }} {{ node.uom || "" }}</span></div>
						<div class="flex justify-between py-0.5"><span class="text-ink-gray-5">{{ __("Unit Price") }}</span><span class="font-medium">{{ chart.format_curr(node.unit_price) }}</span></div>
						<div class="flex justify-between py-0.5"><span class="text-ink-gray-5">{{ __("Total") }}</span><span class="font-medium">{{ chart.format_curr(node.total_amount) }}</span></div>
						<div class="flex justify-between py-0.5"><span class="text-ink-gray-5">{{ __("Available") }}</span><span class="font-medium">{{ node.available_stock || 0 }} {{ node.stock_uom || "" }}</span></div>
						<div class="flex justify-between py-0.5"><span class="text-ink-gray-5">{{ __("Reserved") }}</span><span class="font-medium">{{ node.reserved_stock || 0 }} {{ node.stock_uom || "" }}</span></div>
						<div class="flex justify-between py-0.5"><span class="text-ink-gray-5">{{ __("Net Avail.") }}</span><span class="font-medium">{{ node.net_available_stock || 0 }} {{ node.stock_uom || "" }}</span></div>
						<div class="flex justify-between py-0.5"><span class="text-ink-gray-5">{{ __("Warehouse") }}</span><span class="max-w-[105px] truncate font-medium">{{ node.effective_warehouse || __("All") }}</span></div>
						<div class="mt-1 flex items-center justify-between border-t border-outline-gray-1 pt-1">
							<span class="text-ink-gray-5">{{ __("Status") }}</span>
							<Badge
								:theme="node.stock_status === 'Sufficient' ? 'green' : node.stock_status === 'Partial Availability' ? 'amber' : 'red'"
								size="sm"
								:label="node.stock_status || 'Shortage'"
							/>
						</div>
					</div>
				</div>
			</div>

			<!-- Rightward Orthogonal Tree Branches -->
			<div v-if="horiz_branches.length" class="relative flex flex-col gap-3 ps-8">
				<span class="pointer-events-none absolute start-0 top-6 w-4 border-t border-outline-gray-3" />
				<div
					v-for="(slot, idx) in horiz_branches"
					:key="slot.key"
					class="relative ps-5"
				>
					<span
						v-if="idx > 0 && idx < horiz_branches.length - 1"
						class="pointer-events-none absolute bottom-0 start-0 top-0 border-s border-outline-gray-3"
					/>
					<span
						v-else-if="idx === 0 && horiz_branches.length > 1"
						class="pointer-events-none absolute bottom-[-12px] start-0 top-6 border-s border-outline-gray-3"
					/>
					<span
						v-else-if="idx > 0 && idx === horiz_branches.length - 1"
						class="pointer-events-none absolute start-0 top-0 h-6 border-s border-outline-gray-3"
					/>
					<span class="pointer-events-none absolute start-0 top-6 w-5 border-t border-outline-gray-3" />

					<!-- Solid Routing / Operations List Card -->
					<div
						v-if="slot.kind === 'routing'"
						class="w-72 rounded-5 border border-outline-gray-2 shadow-xs"
						style="background-color: #ffffff; opacity: 1;"
						@pointerdown.stop
					>
						<div class="flex cursor-pointer items-center gap-2.5 px-3 py-2" @pointerdown.stop @click.stop="chart.select_node(id)">
							<Button icon="lucide-git-branch" variant="subtle" size="sm" class="!pointer-events-none !size-7 !shrink-0 !p-0" />
							<div class="min-w-0 flex-1">
								<div class="truncate text-xs font-semibold text-ink-gray-9">{{ container_routing || __("Operations") }}</div>
								<div class="truncate text-[10px] text-ink-gray-5">
									{{
										container_routing
											? `${routing_ops.length} ${routing_ops.length === 1 ? __("operation from routing") : __("operations from routing")}`
											: `${routing_ops.length} ${routing_ops.length === 1 ? __("operation") : __("operations")}`
									}}
								</div>
							</div>
							<div class="flex shrink-0 items-center gap-1.5 text-[11px]">
								<span class="inline-flex items-center gap-0.5 text-ink-gray-5">
									<Button icon="lucide-clock" variant="ghost" size="sm" class="!pointer-events-none !size-4 !p-0 text-ink-gray-5" />
									{{ format_mins(routing_totals.mins) }}
								</span>
								<span class="font-medium text-ink-gray-9">{{ chart.format_curr(routing_totals.cost) }}</span>
								<Button
									v-if="!chart.is_locked?.value"
									icon="lucide-plus"
									variant="ghost"
									size="sm"
									class="!size-5 !p-0"
									:title="__('Add operation')"
									@pointerdown.stop
									@click.stop="chart.add_child(node, 'Operation')"
								/>
							</div>
						</div>
						<Divider />
						<div v-if="!routing_ops.length && container_routing" class="p-2.5 text-center">
							<Button
								v-if="!chart.is_locked?.value"
								size="sm"
								variant="subtle"
								:label="__('Import Routing Operations')"
								icon-left="lucide-download"
								class="w-full"
								@pointerdown.stop
								@click.stop="chart.import_routing_operations(node, container_routing)"
							/>
							<span v-else class="text-[11px] text-ink-gray-5">{{ __("No operations in routing") }}</span>
						</div>
						<div v-else class="divide-y divide-outline-gray-1 p-1" @pointerdown.stop>
							<div
								v-for="(op, rIdx) in routing_ops"
								:key="op.node_id"
								:data-node="op.node_id"
								:data-card-id="op.node_id"
								class="cursor-pointer rounded-4 transition-colors"
								:class="chart.selected_id.value === op.node_id ? 'bg-surface-gray-2' : 'hover:bg-surface-gray-1'"
								:style="chart.selected_id.value === op.node_id ? 'background-color: #f3f3f3; opacity: 1;' : ''"
								@pointerdown.stop
								@click.stop="chart.select_node(op.node_id)"
							>
								<ItemListRow size="sm">
									<template #prefix>
										<Badge theme="blue" variant="subtle" size="sm" :label="String(rIdx + 1)" />
									</template>
									<template #label>
										<span class="block truncate text-[11px] font-medium text-ink-gray-8">{{ op.operation || op.node_label }}</span>
									</template>
									<template #suffix>
										<div class="flex items-center gap-1">
											<span class="text-[10px] text-ink-gray-5">
												{{ format_mins(op.time_in_mins) }} · {{ op.operating_cost ? chart.format_curr(op.operating_cost) : (op.workstation || __("Outsourced")) }}
											</span>
											<div v-if="!chart.is_locked?.value" @pointerdown.stop @click.stop>
												<Dropdown :options="routing_op_menu(op)">
													<Button icon="lucide-plus" variant="ghost" size="sm" class="!size-5 !p-0" :title="__('Add material / Sub-BOM to operation')" />
												</Dropdown>
											</div>
										</div>
									</template>
								</ItemListRow>
							</div>
						</div>
					</div>

					<!-- Solid Dashed "Used across all operations" Shared Materials Group -->
					<div
						v-else-if="slot.kind === 'shared_mats'"
						class="rounded-5 border border-dashed border-outline-gray-3 p-2.5"
						style="background-color: #ffffff; opacity: 1;"
					>
						<div class="mb-2 text-[11px] font-medium text-ink-gray-6">{{ __("Used across all operations") }}</div>
						<div class="space-y-2">
							<BomTreeNode v-for="mat in direct_materials" :key="mat.node_id" :id="mat.node_id" :horizontal-children="true" />
						</div>
					</div>

					<!-- Child Operation Container, Sub-BOM, or Raw Material -->
					<BomTreeNode
						v-else
						:id="slot.node.node_id"
						:horizontal-children="true"
						:op-index="slot.opIndex || 0"
					/>
				</div>
			</div>
		</div>
	</template>

	<!-- TOP-TO-BOTTOM CLASSIC TREE FALLBACK (when layout === 'tree') -->
	<div v-else-if="node" class="flex flex-col items-center">
		<div class="relative shrink-0">
			<div class="flex items-start gap-2">
				<button
					type="button"
					:data-node="id"
					:data-card-id="id"
					class="flex w-52 items-center gap-2.5 rounded-5 border border-outline-gray-2 px-3 py-2.5 text-start shadow-sm transition-colors"
					:class="[
						is_selected ? 'bg-surface-gray-2' : 'bg-surface-elevation-1 hover:bg-surface-gray-1',
						is_drop_target ? 'ring-2 ring-green-600' : '',
					]"
					:style="is_selected ? 'background-color: #f3f3f3; opacity: 1;' : 'background-color: #ffffff; opacity: 1;'"
					:aria-pressed="is_selected"
					@click.stop="chart.select_node(id)"
					@pointerdown.stop="!chart.is_locked?.value && node.node_type !== 'Finished Good' && chart.start_pointer_drag({ kind: 'move_node', node_id: id, label: title }, $event)"
				>
					<span class="relative flex shrink-0">
						<Avatar :key="node.image || ''" :image="node.image || undefined" :label="title" size="lg" />
						<span
							v-if="status_dot_class"
							class="absolute -bottom-0.5 -end-0.5 rounded-full bg-surface-base p-0.5"
							:title="node.stock_status"
						>
							<span class="block size-2 rounded-full" :class="status_dot_class" />
						</span>
					</span>
					<span class="min-w-0 flex-1">
						<Badge :theme="type_badge_theme" size="sm" :label="node.node_type" class="mb-0.5" />
						<span class="block truncate text-sm font-medium text-ink-gray-8" :title="title">{{ title }}</span>
						<span v-if="subtitle" class="block truncate text-xs text-ink-gray-5">{{ subtitle }}</span>
					</span>
				</button>
			</div>

			<div
				v-if="(!is_leaf_node && !chart.is_locked?.value) || (child_count && !hideChildren)"
				class="absolute left-1/2 top-full z-10 -mt-2 flex -translate-x-1/2 items-center gap-1"
				@pointerdown.stop
				@click.stop
			>
				<Dropdown v-if="!is_leaf_node && !chart.is_locked?.value" :options="node_menu_options">
					<Button
						icon="lucide-plus"
						variant="outline"
						size="sm"
						class="!size-6 !rounded-full !p-0 shadow-sm"
						style="background-color: #ffffff; opacity: 1;"
						:title="__('Node actions')"
					/>
				</Dropdown>
				<Button
					v-if="child_count && !hideChildren"
					variant="outline"
					size="sm"
					class="!h-6 !px-1.5 shadow-xs"
					style="background-color: #ffffff; opacity: 1;"
					:label="!open ? String(child_count) : undefined"
					:icon-right="open ? 'lucide-chevron-up' : 'lucide-chevron-down'"
					@click="chart.toggle_expand(id)"
				/>
			</div>
		</div>

		<div v-if="display_slots.length" class="relative flex items-start pt-8">
			<span class="pointer-events-none absolute start-1/2 top-0 h-8 border-s border-outline-gray-3" />
			<div v-for="(slot, index) in display_slots" :key="slot.key" class="relative px-2.5 pt-8">
				<span class="pointer-events-none absolute border-outline-gray-3" :class="connector(index)" />
				<span v-if="index > 0 && index < display_slots.length - 1" class="pointer-events-none absolute start-1/2 top-0 h-8 border-s border-outline-gray-3" />

				<div v-if="slot.kind === 'ops_group'" class="flex flex-col items-center">
					<div class="flex items-start">
						<div class="relative shrink-0">
							<button
								type="button"
								:data-card-id="id"
								data-op-group="1"
								class="flex size-12 shrink-0 flex-col items-center justify-center rounded-full border border-outline-gray-2 bg-surface-elevation-1 text-ink-gray-8 shadow-sm hover:bg-surface-gray-1"
								:class="is_drop_target ? 'ring-2 ring-green-600' : ''"
								style="background-color: #ffffff; opacity: 1;"
								@pointerdown.stop
								@click.stop="chart.toggle_ops_group(id)"
							>
								<span class="text-[10px] font-bold leading-none">OP</span>
								<span class="text-[9px] text-ink-gray-5">{{ op_children.length }}</span>
							</button>
							<div v-if="!chart.is_locked?.value" class="absolute -bottom-2.5 left-1/2 z-20 -translate-x-1/2" @pointerdown.stop @click.stop>
								<Dropdown :options="op_menu_options">
									<Button icon="lucide-plus" variant="outline" size="sm" class="!size-5 !rounded-full !p-0 shadow-sm" style="background-color: #ffffff; opacity: 1;" />
								</Dropdown>
							</div>
						</div>

						<div v-if="ops_open" class="relative flex flex-col gap-2 ps-6">
							<span class="pointer-events-none absolute start-0 top-6 w-3 border-t border-outline-gray-3" />
							<div v-for="(op, opIdx) in op_children" :key="op.node_id" class="relative">
								<span v-if="opIdx > 0" class="pointer-events-none absolute -start-3 border-s border-outline-gray-3" :class="spine_above(opIdx, op_children.length)" />
								<span v-if="opIdx < op_children.length - 1" class="pointer-events-none absolute -start-3 bottom-0 top-6 border-s border-outline-gray-3" />
								<span v-if="opIdx > 0 && opIdx === op_children.length - 1" class="pointer-events-none absolute -start-3 top-3 h-3 w-3 rounded-es-[10px] border-b border-s border-outline-gray-3" />
								<span v-else class="pointer-events-none absolute -start-3 top-6 w-3 border-t border-outline-gray-3" />
								<BomTreeNode :id="op.node_id" />
							</div>
						</div>
					</div>

					<div v-if="op_descendants.length" class="relative flex items-start pt-8">
						<span class="pointer-events-none absolute start-1/2 top-0 h-8 border-s border-outline-gray-3" />
						<div v-for="(desc, dIdx) in op_descendants" :key="desc.node_id" class="relative px-2.5 pt-8">
							<span class="pointer-events-none absolute border-outline-gray-3" :class="connector(dIdx, op_descendants.length)" />
							<span v-if="dIdx > 0 && dIdx < op_descendants.length - 1" class="pointer-events-none absolute start-1/2 top-0 h-8 border-s border-outline-gray-3" />
							<BomTreeNode :id="desc.node_id" />
						</div>
					</div>
				</div>
				<BomTreeNode v-else :id="slot.node.node_id" />
			</div>
		</div>
	</div>
</template>
