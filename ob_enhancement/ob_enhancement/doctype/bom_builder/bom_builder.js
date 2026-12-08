const LOCKED_STATUSES = ["Generating", "Generated", "Archived"];

frappe.ui.form.on("BOM Builder", {
	refresh(frm) {
		if (frm.is_new()) return;

		if (LOCKED_STATUSES.includes(frm.doc.status)) {
			frm.disable_save();
		} else {
			frm.enable_save();
		}

		frm.add_custom_button(__("Open BOM Designer"), () => {
			frappe.set_route("bom-designer", frm.doc.name);
		}).addClass("btn-primary");

		if (frm.doc.status === "Validated") {
			frm.add_custom_button(__("Approve Design"), () => {
				frappe.call({
					method: "ob_enhancement.ob_enhancement.doctype.bom_builder.bom_builder.approve_design",
					args: { builder_name: frm.doc.name },
					callback: () => frm.reload_doc(),
				});
			});
		}

		if (frm.doc.status === "Generated") {
			frm.add_custom_button(__("Create New Revision"), () => {
				frappe.call({
					method: "ob_enhancement.ob_enhancement.doctype.bom_builder.bom_builder.create_revision",
					args: { builder_name: frm.doc.name },
					callback: (r) => {
						const rev_name = r.message?.builder?.name;
						if (rev_name) frappe.set_route("Form", "BOM Builder", rev_name);
					},
				});
			});
		}
	},
});
