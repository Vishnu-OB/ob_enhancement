(() => {
	const settings = frappe.treeview_settings["BOM"];
	if (!settings) return;

	const escape = frappe.utils.escape_html;
	let tree_view = null;

	settings.get_tree_nodes = "ob_enhancement.bom_tree.get_children";
	settings.show_expand_all = true;

	const is_bom_node = (node) =>
		Boolean((node.is_root && node.data.value !== "BOM") || node.data.is_bom);

	const original_onload = settings.onload;
	settings.onload = function (me) {
		tree_view = me;
		if (original_onload) {
			original_onload(me);
		}
		me.page.set_primary_action(__("New BOM"), () => open_create_bom_dialog(), "add");
	};

	settings.menu_items = [
		{
			label: __("New BOM"),
			action: () => open_create_bom_dialog(),
			condition: 'frappe.boot.user.can_create.indexOf("BOM") !== -1',
		},
		{
			label: __("Update Cost"),
			action: () => with_root_bom((bom) => run_bom_action(bom, "update_cost")),
		},
		{
			label: __("Submit BOM"),
			action: () => with_root_bom((bom) => run_bom_action(bom, "submit")),
		},
		{
			label: __("New Version"),
			action: () => with_root_bom((bom) => run_bom_action(bom, "new_version", true)),
		},
		{
			label: __("Amend BOM"),
			action: () => with_root_bom((bom) => run_bom_action(bom, "amend", true)),
		},
		{
			label: __("Cancel BOM"),
			action: () => with_root_bom((bom) => confirm_cancel_bom(bom)),
		},
		{
			label: __("Create Work Order"),
			action: () => with_root_bom((bom) => create_work_order(bom)),
		},
	];

	settings.toolbar = [
		{
			label: __("Edit"),
			icon: "pencil",
			inline: true,
			condition: (node) => Boolean(node.expandable && is_bom_node(node)),
			click: (node) => frappe.set_route("Form", "BOM", node.data.value),
		},
		{
			label: __("Add Material"),
			icon: "plus",
			inline: true,
			condition: (node) => is_bom_node(node),
			click: (node) => open_add_material_dialog(node),
		},
		{
			label: __("Add Operation"),
			icon: "cog",
			condition: (node) => is_bom_node(node),
			click: (node) => open_add_operation_dialog(node),
		},
		{
			label: __("Create Sub-BOM"),
			icon: "git-branch",
			condition: (node) => node.data?.node_type === "bom_item" && !node.data.is_bom,
			click: (node) => open_create_sub_bom_dialog(node),
		},
		{
			label: __("Update Cost"),
			condition: (node) => is_bom_node(node),
			click: (node) => run_bom_action(node.data.value, "update_cost", false, node),
		},
		{
			label: __("Submit BOM"),
			condition: (node) => is_bom_node(node),
			click: (node) => run_bom_action(node.data.value, "submit", false, node),
		},
		{
			label: __("New Version"),
			condition: (node) => is_bom_node(node),
			click: (node) => run_bom_action(node.data.value, "new_version", true),
		},
		{
			label: __("Amend BOM"),
			condition: (node) => is_bom_node(node),
			click: (node) => run_bom_action(node.data.value, "amend", true),
		},
		{
			label: __("Cancel BOM"),
			danger: true,
			condition: (node) => is_bom_node(node),
			click: (node) => confirm_cancel_bom(node.data.value, node),
		},
		{
			label: __("Create Work Order"),
			condition: (node) => is_bom_node(node),
			click: (node) => create_work_order(node.data.value),
		},
	];

	const original_post_render = settings.post_render;
	settings.post_render = function (me) {
		tree_view = me;
		if (original_post_render) {
			original_post_render(me);
		}
		if (me.tree && !me.tree._ob_fast_nodes) {
			me.tree._ob_fast_nodes = true;
			const orig_get_nodes = me.tree.get_nodes.bind(me.tree);
			me.tree.get_nodes = function (value, is_root) {
				const node = me.tree.nodes[value];
				if (node?.data?.preloaded_children) {
					return Promise.resolve(node.data.preloaded_children);
				}
				return orig_get_nodes(value, is_root);
			};
		}
	};

	const original_onrender = settings.onrender;
	settings.onrender = function (node) {
		if (original_onrender) {
			original_onrender(node);
		}
		if (["detail", "operation", "operations_group"].includes(node.data?.node_type)) {
			node.preview_empty = true;
		}
	};

	settings.get_label = function (node) {
		const data = node.data || {};

		if (node.is_root && data.value !== "BOM") {
			frappe.model.with_doc("BOM", data.value, function () {
				const bom = frappe.model.get_doc("BOM", data.value);
				data.item_name = bom.item_name || "";
				data.item_code = bom.item || "";
				data.qty = bom.quantity || "";
				data.stock_uom = bom.uom || "";
				return format_bom_root_label(node);
			});
			return format_bom_root_label(node);
		}

		if (data.node_type === "operations_group") {
			return escape(__("Operations"));
		}

		if (data.node_type === "operation") {
			return escape(data.operation || data.value || "");
		}

		if (data.node_type === "detail") {
			return `${escape(data.detail_label)}: ${escape(data.detail_value)}`;
		}

		if (data.node_type === "bom_item") {
			let label = escape(data.item_code || "");
			if (data.item_name && data.item_code !== data.item_name) {
				label += `: ${escape(data.item_name)}`;
			}
			return label;
		}

		return format_bom_root_label(node);
	};

	function format_bom_root_label(node) {
		const data = node.data || {};
		if (data.qty) {
			let label = node.is_root && data.value !== "BOM" ? escape(data.value) : escape(data.item_code);
			if (data.item_name && data.item_code !== data.item_name) {
				label += `: ${escape(data.item_name)}`;
			}
			return label;
		}
		return escape(data.item_code || data.value || "");
	}

	function with_root_bom(fn) {
		const bom = tree_view?.args?.bom;
		if (!bom || bom === "BOM") {
			frappe.msgprint(__("Please select a BOM first."));
			return;
		}
		fn(bom);
	}

	function switch_to_bom(bom_name) {
		const bom_field = tree_view?.page?.fields_dict?.bom;
		if (bom_field) {
			bom_field.set_value(bom_name);
		} else if (tree_view) {
			tree_view.args.bom = bom_name;
			tree_view.root_label = bom_name;
			tree_view.make_tree();
		}
	}

	function run_bom_action(bom_name, action, switch_after = false, node = null) {
		frappe.call({
			method: "ob_enhancement.bom_tree.perform_bom_action",
			args: { bom_name, action },
			freeze: true,
			callback: (r) => {
				if (r.exc || !r.message) return;
				frappe.show_alert({ message: r.message.message, indicator: "green" });
				if (switch_after && r.message.bom) {
					switch_to_bom(r.message.bom);
				} else if (node) {
					cur_tree.load_children(node);
				} else if (tree_view) {
					tree_view.make_tree();
				}
			},
		});
	}

	function confirm_cancel_bom(bom_name, node = null) {
		frappe.confirm(__("Cancel BOM {0}?", [bom_name]), () =>
			run_bom_action(bom_name, "cancel", false, node)
		);
	}

	function create_work_order(bom_name) {
		frappe.db.get_value("BOM", bom_name, ["item", "quantity", "company"], (r) => {
			if (!r) return;
			frappe.new_doc("Work Order", {
				bom_no: bom_name,
				production_item: r.item,
				qty: r.quantity || 1,
				company: r.company,
			});
		});
	}

	function get_bom_shared_fields(include_header = false, submit_default = 0) {
		const header = include_header
			? [
					{
						fieldname: "item",
						fieldtype: "Link",
						label: __("Finished Good Item"),
						options: "Item",
						reqd: 1,
					},
					{
						fieldname: "company",
						fieldtype: "Link",
						label: __("Company"),
						options: "Company",
						default: frappe.defaults.get_user_default("Company"),
						reqd: 1,
					},
			  ]
			: [];

		return [
			...header,
			{
				fieldname: "quantity",
				fieldtype: "Float",
				label: __("Quantity"),
				default: 1,
				reqd: 1,
			},
			{
				fieldname: "rm_cost_as_per",
				fieldtype: "Select",
				label: __("Rate Of Materials Based On"),
				options: ["Valuation Rate", "Last Purchase Rate", "Price List"],
				default: "Valuation Rate",
			},
			{
				fieldname: "buying_price_list",
				fieldtype: "Link",
				label: __("Price List"),
				options: "Price List",
				depends_on: 'eval:doc.rm_cost_as_per=="Price List"',
			},
			{
				fieldname: "items",
				fieldtype: "Table",
				label: __("Raw Materials"),
				cannot_add_rows: false,
				in_place_edit: true,
				reqd: 1,
				fields: [
					{
						fieldname: "item_code",
						fieldtype: "Link",
						label: __("Item"),
						options: "Item",
						in_list_view: 1,
						reqd: 1,
					},
					{
						fieldname: "qty",
						fieldtype: "Float",
						label: __("Qty"),
						default: 1,
						in_list_view: 1,
						reqd: 1,
					},
					{
						fieldname: "uom",
						fieldtype: "Link",
						label: __("UOM"),
						options: "UOM",
						in_list_view: 1,
					},
					{
						fieldname: "source_warehouse",
						fieldtype: "Link",
						label: __("Warehouse"),
						options: "Warehouse",
						in_list_view: 1,
					},
				],
			},
			{
				fieldname: "with_operations",
				fieldtype: "Check",
				label: __("With Operations"),
				default: 0,
			},
			{
				fieldname: "routing",
				fieldtype: "Link",
				label: __("Routing (Optional)"),
				options: "Routing",
				depends_on: "with_operations",
			},
			{
				fieldname: "operations",
				fieldtype: "Table",
				label: __("Operations"),
				cannot_add_rows: false,
				in_place_edit: true,
				depends_on: "with_operations",
				fields: [
					{
						fieldname: "operation",
						fieldtype: "Link",
						label: __("Operation"),
						options: "Operation",
						in_list_view: 1,
						reqd: 1,
					},
					{
						fieldname: "workstation",
						fieldtype: "Link",
						label: __("Workstation"),
						options: "Workstation",
						in_list_view: 1,
					},
					{
						fieldname: "time_in_mins",
						fieldtype: "Float",
						label: __("Operation Time (mins)"),
						default: 0,
						in_list_view: 1,
					},
					{
						fieldname: "operating_cost",
						fieldtype: "Currency",
						label: __("Operating Cost"),
						default: 0,
						in_list_view: 1,
					},
				],
			},
			{
				fieldname: "submit_bom",
				fieldtype: "Check",
				label: __("Submit BOM"),
				default: submit_default,
			},
		];
	}

	function open_create_bom_dialog() {
		const dialog = new frappe.ui.Dialog({
			title: __("Create New BOM"),
			size: "large",
			fields: get_bom_shared_fields(true, 0),
			primary_action_label: __("Create BOM"),
			primary_action: (values) => {
				frappe.call({
					method: "ob_enhancement.bom_tree.create_bom",
					args: values,
					freeze: true,
					callback: (r) => {
						if (r.exc || !r.message) return;
						dialog.hide();
						frappe.show_alert({
							message: __("Created BOM {0}", [r.message]),
							indicator: "green",
						});
						switch_to_bom(r.message);
					},
				});
			},
		});
		dialog.show();
	}

	function open_add_material_dialog(node) {
		const bom_name = node.data.value;
		const dialog = new frappe.ui.Dialog({
			title: __("Add Material to {0}", [bom_name]),
			fields: [
				{
					fieldname: "item_code",
					fieldtype: "Link",
					label: __("Item"),
					options: "Item",
					reqd: 1,
				},
				{
					fieldname: "qty",
					fieldtype: "Float",
					label: __("Quantity"),
					default: 1,
					reqd: 1,
				},
				{
					fieldname: "uom",
					fieldtype: "Link",
					label: __("UOM"),
					options: "UOM",
				},
				{
					fieldname: "source_warehouse",
					fieldtype: "Link",
					label: __("Source Warehouse"),
					options: "Warehouse",
				},
				{
					fieldname: "bom_no",
					fieldtype: "Link",
					label: __("Sub-BOM (Optional)"),
					options: "BOM",
					get_query: () => ({
						filters: { item: dialog.get_value("item_code"), docstatus: 1 },
					}),
				},
				{
					fieldname: "operation",
					fieldtype: "Link",
					label: __("Operation (Optional)"),
					options: "Operation",
				},
			],
			primary_action_label: __("Add"),
			primary_action: (values) => {
				frappe.call({
					method: "ob_enhancement.bom_tree.add_bom_item",
					args: { bom_name, ...values },
					freeze: true,
					callback: (r) => {
						if (r.exc) return;
						dialog.hide();
						frappe.show_alert({
							message: __("Material added to {0}", [bom_name]),
							indicator: "green",
						});
						cur_tree.load_children(node);
					},
				});
			},
		});
		dialog.show();
	}

	function open_add_operation_dialog(node) {
		const bom_name = node.data.value;
		const dialog = new frappe.ui.Dialog({
			title: __("Add Operation to {0}", [bom_name]),
			fields: [
				{
					fieldname: "operation",
					fieldtype: "Link",
					label: __("Operation"),
					options: "Operation",
					reqd: 1,
				},
				{
					fieldname: "workstation",
					fieldtype: "Link",
					label: __("Workstation"),
					options: "Workstation",
				},
				{
					fieldname: "time_in_mins",
					fieldtype: "Float",
					label: __("Operation Time (mins)"),
					default: 0,
				},
				{
					fieldname: "operating_cost",
					fieldtype: "Currency",
					label: __("Operating Cost"),
					default: 0,
				},
			],
			primary_action_label: __("Add"),
			primary_action: (values) => {
				frappe.call({
					method: "ob_enhancement.bom_tree.add_bom_operation",
					args: { bom_name, ...values },
					freeze: true,
					callback: (r) => {
						if (r.exc) return;
						dialog.hide();
						frappe.show_alert({
							message: __("Operation added to {0}", [bom_name]),
							indicator: "green",
						});
						cur_tree.load_children(node);
					},
				});
			},
		});
		dialog.show();
	}

	function open_create_sub_bom_dialog(node) {
		const data = node.data;
		const dialog = new frappe.ui.Dialog({
			title: __("Create Sub-BOM for {0}", [data.item_code]),
			size: "large",
			fields: get_bom_shared_fields(false, 1),
			primary_action_label: __("Create Sub-BOM"),
			primary_action: (values) => {
				frappe.call({
					method: "ob_enhancement.bom_tree.create_sub_bom",
					args: {
						parent_bom: data.bom_name,
						bom_item_name: data.name,
						...values,
					},
					freeze: true,
					callback: (r) => {
						if (r.exc || !r.message) return;
						dialog.hide();
						const { sub_bom, linked } = r.message;
						frappe.show_alert({
							message: linked
								? __("Created and linked Sub-BOM {0}", [sub_bom])
								: __("Created Sub-BOM {0} (parent BOM is submitted; amend it to link)", [sub_bom]),
							indicator: linked ? "green" : "blue",
						});
						if (linked && node.parent_node) {
							cur_tree.load_children(node.parent_node);
						}
					},
				});
			},
		});
		dialog.show();
	}
})();
