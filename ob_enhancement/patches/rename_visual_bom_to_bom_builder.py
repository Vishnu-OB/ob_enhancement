import frappe


def execute():
	if frappe.db.exists("DocType", "Visual BOM Builder") and not frappe.db.exists("DocType", "BOM Builder"):
		frappe.rename_doc("DocType", "Visual BOM Builder", "BOM Builder", force=True)

	if frappe.db.exists("Page", "visual-bom-designer"):
		frappe.delete_doc("Page", "visual-bom-designer", ignore_permissions=True)
