import frappe


def execute():
	if frappe.db.exists("DocType", "Visual BOM Node") and not frappe.db.exists("DocType", "BOM Node"):
		frappe.rename_doc("DocType", "Visual BOM Node", "BOM Node", force=True)
