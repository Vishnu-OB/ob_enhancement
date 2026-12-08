<script setup>
import { computed, inject } from "vue";
import { Avatar, Badge, Button, Dropdown } from "frappe-ui";

const props = defineProps({
	id: { type: String, required: true },
	hideChildren: { type: Boolean, default: false },
	horizontalChildren: { type: Boolean, default: false },
});

const chart = inject("bom_chart");
const node = computed(() => chart.nodes_by_id.value[props.id]);
const open = computed(() => chart.expanded.has(props.id));
const children = computed(() => (open.value ? chart.children_map.value[props.id] || [] : []));
const SECONDARY_TYPES = ["Co-Product", "By-Product", "Scrap", "Additional Finished Good"];

const op_children = computed(() =>
	children.value
		.filter((c) => c.node_type === "Operation")
		.sort((a, b) => (Number(a.sequence_id) || 0) - (Number(b.sequence_id) || 0)),
);
const other_children = computed(() => children.value.filter((c) => c.node_type !== "Operation"));

const has_ops_group = computed(() => op_children.value.length >= 1);
const ops_open = computed(() => chart.ops_expanded.has(props.id));

// Collect non-op descendants only while an operation is collapsed so expanded operations own their children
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

const child_count = computed(() => (chart.children_map.value[props.id] || []).length);
const columns_view = computed(() => chart.layout.value === "columns");
const horizontal = computed(() => props.horizontalChildren || columns_view.value);
const is_selected = computed(() => chart.selected_id.value === props.id);
const is_drop_target = computed(() => chart.hover_drop_id.value === props.id);

const node_menu_options = computed(() => {
	const secondary_items = SECONDARY_TYPES.map((t) => ({
		label: window.__(`Add ${t}`),
		icon: "lucide-plus",
		onClick: () => chart.add_child(node.value, t),
	}));
	const items = [
		{ label: window.__("Add Raw Material"), icon: "lucide-plus", onClick: () => chart.add_child(node.value, "Raw Material") },
	];
	if (node.value?.node_type !== "Operation" && !has_ops_group.value) {
		items.push({ label: window.__("Add Operation"), icon: "lucide-plus", onClick: () => chart.add_child(node.value, "Operation") });
	}
	items.push(
		{ label: window.__("Add Sub-BOM"), icon: "lucide-plus", onClick: () => chart.add_child(node.value, "Sub-BOM") },
		...secondary_items,
	);
	return items;
});

const op_menu_options = computed(() => [
	{ label: window.__("Add Raw Material"), icon: "lucide-plus", onClick: () => add_from_op_menu("Raw Material") },
	{ label: window.__("Add Sub-BOM"), icon: "lucide-plus", onClick: () => add_from_op_menu("Sub-BOM") },
	{ label: window.__("Add Operation"), icon: "lucide-plus", onClick: () => add_from_op_menu("Operation") },
	...SECONDARY_TYPES.map((t) => ({
		label: window.__(`Add ${t}`),
		icon: "lucide-plus",
		onClick: () => add_from_op_menu(t),
	})),
]);

const type_badge_theme = computed(() => {
	switch (node.value?.node_type) {
		case "Finished Good":
		case "Sub-BOM":
			return "blue";
		case "Operation":
			return "orange";
		case "Co-Product":
		case "By-Product":
		case "Additional Finished Good":
			return "green";
		case "Scrap":
			return "red";
		default:
			return "gray";
	}
});

const is_leaf_node = computed(() =>
	["Raw Material", ...SECONDARY_TYPES].includes(node.value?.node_type),
);

const status_dot_class = computed(() => {
	if (node.value?.stock_status === "Sufficient") return "bg-green-600";
	if (node.value?.stock_status === "Partial Availability") return "bg-amber-500";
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
	return `${node.value.qty || 0} ${node.value.uom || ""}`.trim();
});

function connector(index, total = display_slots.value.length) {
	const last = total - 1;
	if (!last) return "start-1/2 top-0 h-8 border-s";
	if (index === 0) return "start-1/2 end-0 top-0 h-8 rounded-ss-[12px] border-s border-t";
	if (index === last) {
		return "start-0 end-[calc(50%_-_1px)] top-0 h-8 rounded-se-[12px] border-e border-t";
	}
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
	<div v-if="node" :class="horizontal ? 'flex items-start' : 'flex flex-col items-center'">
		<div class="relative shrink-0">
			<div class="flex items-start gap-2">
				<!-- HRMS EmployeeCard-style Node with native badge -->
				<button
					type="button"
					:data-node="id"
					:data-card-id="id"
					class="flex w-52 items-center gap-2.5 rounded-5 px-3 py-2.5 text-start shadow-sm transition-colors"
					:class="[
						is_selected ? 'bg-surface-gray-2' : 'bg-surface-elevation-1 hover:bg-surface-gray-1',
						is_drop_target ? 'ring-2 ring-green-600' : '',
					]"
					:aria-pressed="is_selected"
					@click.stop="chart.select_node(id)"
					@pointerdown.stop="!chart.is_locked?.value && node.node_type !== 'Finished Good' && chart.start_pointer_drag({ kind: 'move_node', node_id: id, label: title }, $event)"
				>
					<span class="relative flex shrink-0">
						<Avatar :key="node.image || ''" :image="node.image || undefined" :label="title" size="lg" />
						<span
							v-if="node.node_type !== 'Operation'"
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

				<!-- Expandable Stock / Operation Details Branch (toggled via Show Stock in right drawer) -->
				<div
					v-if="node.is_expanded_details"
					class="w-52 shrink-0 rounded-5 border border-outline-gray-3 p-2.5 text-[11px] shadow-md"
					style="background-color: #ffffff; opacity: 1;"
					@pointerdown.stop
					@click.stop
				>
					<template v-if="node.node_type === 'Operation'">
						<div class="flex justify-between py-0.5"><span class="text-ink-gray-5">{{ __("Operation") }}</span><span class="font-medium">{{ node.operation || "-" }}</span></div>
						<div class="flex justify-between py-0.5"><span class="text-ink-gray-5">{{ __("Seq. ID") }}</span><span class="font-medium">{{ node.sequence_id || "-" }}</span></div>
						<div class="flex justify-between py-0.5"><span class="text-ink-gray-5">{{ __("WS Type") }}</span><span class="font-medium">{{ node.workstation_type || "-" }}</span></div>
						<div class="flex justify-between py-0.5"><span class="text-ink-gray-5">{{ __("Workstation") }}</span><span class="font-medium">{{ node.workstation || "-" }}</span></div>
						<div class="flex justify-between py-0.5"><span class="text-ink-gray-5">{{ __("Hour Rate") }}</span><span class="font-medium">{{ chart.format_curr(node.hour_rate) }}</span></div>
						<div class="flex justify-between py-0.5"><span class="text-ink-gray-5">{{ __("Time") }}</span><span class="font-medium">{{ node.time_in_mins || 0 }} mins</span></div>
						<div class="flex justify-between py-0.5"><span class="text-ink-gray-5">{{ __("Op. Cost") }}</span><span class="font-medium">{{ chart.format_curr(node.operating_cost) }}</span></div>
					</template>
					<template v-else>
						<div class="flex justify-between py-0.5"><span class="text-ink-gray-5">{{ __("Req. Qty") }}</span><span class="font-medium">{{ node.required_qty || 0 }} {{ node.uom || "" }}</span></div>
						<div class="flex justify-between py-0.5"><span class="text-ink-gray-5">{{ __("Unit Price") }}</span><span class="font-medium">{{ chart.format_curr(node.unit_price) }}</span></div>
						<div class="flex justify-between py-0.5"><span class="text-ink-gray-5">{{ __("Total") }}</span><span class="font-medium">{{ chart.format_curr(node.total_amount) }}</span></div>
						<div class="flex justify-between py-0.5"><span class="text-ink-gray-5">{{ __("Available") }}</span><span class="font-medium">{{ node.available_stock || 0 }} {{ node.stock_uom || "" }}</span></div>
						<div class="flex justify-between py-0.5"><span class="text-ink-gray-5">{{ __("Reserved") }}</span><span class="font-medium">{{ node.reserved_stock || 0 }} {{ node.stock_uom || "" }}</span></div>
						<div class="flex justify-between py-0.5"><span class="text-ink-gray-5">{{ __("Net Avail.") }}</span><span class="font-medium">{{ node.net_available_stock || 0 }} {{ node.stock_uom || "" }}</span></div>
						<div class="flex justify-between py-0.5"><span class="text-ink-gray-5">{{ __("Warehouse") }}</span><span class="font-medium truncate max-w-[105px]">{{ node.effective_warehouse || __("All") }}</span></div>
						<div class="mt-1 flex items-center justify-between border-t border-outline-gray-1 pt-1">
							<span class="text-ink-gray-5">{{ __("Status") }}</span>
							<Badge
								:theme="node.stock_status === 'Sufficient' ? 'green' : node.stock_status === 'Partial Availability' ? 'orange' : 'red'"
								size="sm"
								:label="node.stock_status || 'Shortage'"
							/>
						</div>
					</template>
				</div>
			</div>

			<!-- Bottom-Center Controls: frappe-ui Dropdown + expand/collapse Button -->
			<div
				v-if="(!is_leaf_node && !chart.is_locked?.value) || (child_count && !hideChildren)"
				class="z-10 flex items-center gap-1"
				:class="horizontal ? 'absolute start-full top-1/2 -ms-3 -translate-y-1/2 flex-col' : 'absolute left-1/2 top-full -mt-2 -translate-x-1/2'"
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
					:icon-right="open ? (horizontal ? 'lucide-chevron-left' : 'lucide-chevron-up') : (horizontal ? 'lucide-chevron-right' : 'lucide-chevron-down')"
					@click="chart.toggle_expand(id)"
				/>
			</div>
		</div>

		<!-- Columns / Per-Operation Horizontal Children -->
		<div v-if="horizontal && display_slots.length" class="relative flex flex-col gap-6 ps-16">
			<span class="pointer-events-none absolute start-0 top-7 w-8 border-t border-outline-gray-3" />
			<div v-for="(slot, index) in display_slots" :key="slot.key" class="relative">
				<span v-if="index > 0" class="pointer-events-none absolute -start-8 border-s border-outline-gray-3" :class="spine_above(index)" />
				<span v-if="index < display_slots.length - 1" class="pointer-events-none absolute -start-8 bottom-0 top-7 border-s border-outline-gray-3" />
				<span v-if="index > 0 && index === display_slots.length - 1" class="pointer-events-none absolute -start-8 top-4 h-3 w-8 rounded-es-[12px] border-b border-s border-outline-gray-3" />
				<span v-else class="pointer-events-none absolute -start-8 top-7 w-8 border-t border-outline-gray-3" />

				<div v-if="slot.kind === 'ops_group'" class="flex items-start">
					<div class="relative shrink-0">
						<button
							type="button"
							:data-card-id="id"
							data-op-group="1"
							class="flex size-12 shrink-0 flex-col items-center justify-center rounded-full border border-outline-gray-2 bg-surface-elevation-1 text-ink-gray-8 shadow-sm hover:bg-surface-gray-1"
							:class="is_drop_target ? 'ring-2 ring-green-600' : ''"
							:title="__('Click to expand / collapse operations')"
							@pointerdown.stop
							@click.stop="chart.toggle_ops_group(id)"
						>
							<span class="text-[10px] font-bold leading-none">OP</span>
							<span class="text-[9px] text-ink-gray-5">{{ op_children.length }}</span>
						</button>
						<div v-if="!chart.is_locked?.value" class="absolute -bottom-2.5 left-1/2 z-20 -translate-x-1/2" @pointerdown.stop @click.stop>
							<Dropdown :options="op_menu_options">
								<Button
									icon="lucide-plus"
									variant="outline"
									size="sm"
									class="!size-5 !rounded-full !p-0 shadow-sm"
									style="background-color: #ffffff; opacity: 1;"
									:title="__('Add child to operations')"
								/>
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
							<BomTreeNode :id="op.node_id" :horizontal-children="true" />
						</div>
					</div>
				</div>
				<BomTreeNode v-else :id="slot.node.node_id" />
			</div>
		</div>

		<!-- Tree (Top-to-Bottom) Children -->
		<div v-else-if="display_slots.length" class="relative flex items-start pt-8">
			<span class="pointer-events-none absolute start-1/2 top-0 h-8 border-s border-outline-gray-3" />
			<div v-for="(slot, index) in display_slots" :key="slot.key" class="relative px-2.5 pt-8">
				<span class="pointer-events-none absolute border-outline-gray-3" :class="connector(index)" />
				<span v-if="index > 0 && index < display_slots.length - 1" class="pointer-events-none absolute start-1/2 top-0 h-8 border-s border-outline-gray-3" />

				<!-- Single (OP) Circle branching vertically to all operations (matching sketch) -->
				<div v-if="slot.kind === 'ops_group'" class="flex flex-col items-center">
					<div class="flex items-start">
						<div class="relative shrink-0">
							<button
								type="button"
								:data-card-id="id"
								data-op-group="1"
								class="flex size-12 shrink-0 flex-col items-center justify-center rounded-full border border-outline-gray-2 bg-surface-elevation-1 text-ink-gray-8 shadow-sm hover:bg-surface-gray-1"
								:class="is_drop_target ? 'ring-2 ring-green-600' : ''"
								:title="__('Click to expand / collapse operations')"
								@pointerdown.stop
								@click.stop="chart.toggle_ops_group(id)"
							>
								<span class="text-[10px] font-bold leading-none">OP</span>
								<span class="text-[9px] text-ink-gray-5">{{ op_children.length }}</span>
							</button>
							<div class="absolute -bottom-2.5 left-1/2 z-20 -translate-x-1/2" @pointerdown.stop @click.stop>
								<Dropdown :options="op_menu_options">
									<Button
										icon="lucide-plus"
										variant="outline"
										size="sm"
										class="!size-5 !rounded-full !p-0 shadow-sm"
										style="background-color: #ffffff; opacity: 1;"
										:title="__('Add child to operations')"
									/>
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
								<BomTreeNode :id="op.node_id" :horizontal-children="true" />
							</div>
						</div>
					</div>

					<!-- Any Sub-BOM / Raw Material nested under those operations -->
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
