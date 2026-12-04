frappe.ui.form.on("Visual BOM Builder", {
	refresh(frm) {
		if (!frm.is_new()) {
			frm.add_custom_button(__("Open Visual Designer"), () => {
				frappe.set_route("visual-bom-designer", frm.doc.name);
			}).addClass("btn-primary");
		}
	},
});
