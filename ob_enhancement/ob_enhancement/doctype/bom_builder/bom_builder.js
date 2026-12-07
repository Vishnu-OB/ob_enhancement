frappe.ui.form.on("BOM Builder", {
	refresh(frm) {
		if (!frm.is_new()) {
			frm.add_custom_button(__("Open BOM Designer"), () => {
				frappe.set_route("bom-designer", frm.doc.name);
			}).addClass("btn-primary");
		}
	},
});
