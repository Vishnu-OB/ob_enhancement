<template>
	<div ref="root_ref" class="relative space-y-1.5">
		<FormLabel v-if="label" :label="label" :required="required" />
		<div class="relative flex items-center">
			<TextInput
				:modelValue="is_open ? search_text : model || ''"
				type="text"
				class="w-full"
				:disabled="disabled"
				:placeholder="placeholder || `Search ${doctype}`"
				@focus="open_dropdown"
				@update:modelValue="on_input"
				@keydown.esc="is_open = false"
			/>
			<div class="absolute end-1" @pointerdown.stop @click.stop="toggle_dropdown">
				<Button
					:icon="is_open ? 'lucide-chevron-up' : 'lucide-chevron-down'"
					variant="ghost"
					size="sm"
					:disabled="disabled"
				/>
			</div>
		</div>

		<div
			v-if="is_open"
			class="absolute start-0 end-0 top-full z-50 mt-1 max-h-48 overflow-y-auto rounded-lg border border-outline-gray-3 p-1 shadow-lg"
			style="background-color: #ffffff; opacity: 1;"
			@pointerdown.stop
		>
			<div v-if="loading" class="px-2.5 py-2 text-xs text-ink-gray-5">
				{{ __("Loading...") }}
			</div>
			<div v-else-if="!options.length" class="px-2.5 py-2 text-xs text-ink-gray-5">
				{{ __("No results") }}
			</div>
			<ItemListRow
				v-for="opt in options"
				:key="opt.value"
				as="button"
				type="button"
				size="sm"
				:selected="opt.value === model"
				class="w-full text-left hover:bg-surface-gray-1"
				@mousedown.prevent="select_option(opt)"
			>
				<template #label>
					<div class="truncate text-xs">{{ opt.label }}</div>
					<div v-if="opt.description" class="truncate text-[10px] text-ink-gray-5">{{ opt.description }}</div>
				</template>
			</ItemListRow>
		</div>
	</div>
</template>

<script setup>
import { onBeforeUnmount, onMounted, ref, watch } from "vue";
import { Button, FormLabel, ItemListRow, TextInput } from "frappe-ui";

const props = defineProps({
	doctype: { type: String, required: true },
	label: { type: String, default: "" },
	required: { type: Boolean, default: false },
	disabled: { type: Boolean, default: false },
	placeholder: { type: String, default: "" },
	filters: { type: Object, default: null },
});

const model = defineModel({ type: String, default: "" });
const root_ref = ref(null);
const is_open = ref(false);
const search_text = ref("");
const options = ref([]);
const loading = ref(false);
let timer = null;

async function fetch_options(txt = "") {
	if (!props.doctype) return;
	loading.value = true;
	try {
		const args = {
			doctype: props.doctype,
			txt: txt || "",
		};
		if (props.filters && Object.keys(props.filters).length) {
			args.filters = JSON.stringify(props.filters);
		}
		const rows = await window.frappe.xcall("frappe.desk.search.search_link", args);
		options.value = (rows || []).map((r) => ({
			label: r.label || r.value,
			value: r.value,
			description: r.description || "",
		}));
	} finally {
		loading.value = false;
	}
}

function open_dropdown() {
	if (props.disabled) return;
	search_text.value = "";
	is_open.value = true;
	fetch_options("");
}

function toggle_dropdown() {
	if (props.disabled) return;
	if (is_open.value) {
		is_open.value = false;
	} else {
		open_dropdown();
	}
}

function on_input(val) {
	search_text.value = val || "";
	if (!is_open.value) is_open.value = true;
	clearTimeout(timer);
	timer = setTimeout(() => fetch_options(search_text.value), 180);
}

function select_option(opt) {
	model.value = opt.value;
	search_text.value = opt.value;
	is_open.value = false;
}

function on_doc_pointerdown(e) {
	if (!is_open.value || !root_ref.value) return;
	const path = e.composedPath ? e.composedPath() : [];
	if (!path.includes(root_ref.value) && !root_ref.value.contains(e.target)) {
		is_open.value = false;
	}
}

onMounted(() => window.addEventListener("pointerdown", on_doc_pointerdown));
onBeforeUnmount(() => window.removeEventListener("pointerdown", on_doc_pointerdown));
watch(() => model.value, () => {
	if (!is_open.value) search_text.value = model.value || "";
});
</script>
