import { mountVueIsland } from "@framework/ui/island";

import Page from "./visual_bom_designer.vue";

export const mount = (el, context) => {
	if (window.frappe?.csrf_token && !window.csrf_token) {
		window.csrf_token = window.frappe.csrf_token;
	}
	return mountVueIsland(el, { ...context, component: Page });
};
