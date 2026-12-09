import * as THREE from "three";
import { OBJLoader } from "three/examples/jsm/loaders/OBJLoader.js";
import { CSS2DObject, CSS2DRenderer } from "three/examples/jsm/renderers/CSS2DRenderer.js";
import { ModelViewer } from "erpnext/public/js/bom_creator/model_viewer";
import { get_meshes, make_material } from "erpnext/public/js/bom_creator/model_loaders";

const PALETTE = [
	0x24324f, 0xcdbb95, 0x4b5563, 0x8c939c, 0xb4232c,
	0xf3ead6, 0x2d6a4f, 0x4a6fa5, 0xb7791f, 0x6b46c1,
];

const MATERIAL_HINT_COLORS = [
	[/navy|wrap|blue/i, 0x24324f, 0.85, 0.0],
	[/kraft|board|cardboard|wood/i, 0xcdbb95, 0.85, 0.0],
	[/eva|foam|insert|rubber|dark/i, 0x3d3d3d, 0.9, 0.0],
	[/metal|iron|steel|magnet|plate|chrome|alu/i, 0x8c939c, 0.35, 0.8],
	[/ribbon|red|crimson/i, 0xb4232c, 0.55, 0.0],
	[/cream|tag|paper|white/i, 0xf3ead6, 0.8, 0.0],
];

function infer_material_props(name, mat_name, fallback_idx) {
	const hint = `${mat_name || ""} ${name || ""}`;
	for (const [re, hex, rough, metal] of MATERIAL_HINT_COLORS) {
		if (re.test(hint)) return { hex, rough, metal };
	}
	return { hex: PALETTE[fallback_idx % PALETTE.length], rough: 0.78, metal: 0.08 };
}

function tag_disjoint_obj_shells(obj_text) {
	const lines = obj_text.split(/\r?\n/);
	const out = [];
	let cur_obj = "Part";
	let cur_faces = [];
	let shell_idx = 0;

	const flush_faces = () => {
		if (!cur_faces.length) return;
		const n = cur_faces.length;
		const parent = Array.from({ length: n }, (_, i) => i);
		const find = (x) => (parent[x] === x ? x : (parent[x] = find(parent[x])));
		const unite = (a, b) => {
			const ra = find(a);
			const rb = find(b);
			if (ra !== rb) parent[rb] = ra;
		};
		const vmap = new Map();
		cur_faces.forEach((f, fi) => {
			for (const tok of f.vidxs) {
				if (vmap.has(tok)) unite(fi, vmap.get(tok));
				else vmap.set(tok, fi);
			}
		});
		const groups = new Map();
		cur_faces.forEach((f, fi) => {
			const r = find(fi);
			if (!groups.has(r)) groups.set(r, []);
			groups.get(r).push(f.raw);
		});
		if (groups.size === 1) {
			for (const f of cur_faces) out.push(f.raw);
		} else {
			for (const flist of groups.values()) {
				shell_idx++;
				out.push(`g ${cur_obj}__shell_${shell_idx}`);
				out.push(...flist);
			}
		}
		cur_faces = [];
	};

	for (const line of lines) {
		const t = line.trim();
		if (/^(o|g)\s+/.test(t)) {
			flush_faces();
			cur_obj = t.replace(/^(o|g)\s+/, "").trim();
			out.push(line);
		} else if (t.startsWith("usemtl ")) {
			flush_faces();
			out.push(line);
		} else if (t.startsWith("f ")) {
			const vidxs = t.split(/\s+/).slice(1).map((tok) => tok.split("/")[0]);
			cur_faces.push({ raw: line, vidxs });
		} else {
			out.push(line);
		}
	}
	flush_faces();
	return out.join("\n");
}

function clean_part_name(raw_name) {
	return String(raw_name || "").replace(/__shell_\d+$/, "").trim();
}

async function load_obj_group(file_url) {
	const resp = await fetch(file_url, { credentials: "same-origin" });
	if (!resp.ok) throw new Error(__("The 3D file could not be loaded."));
	const text = tag_disjoint_obj_shells(await resp.text());
	const parsed = new OBJLoader().parse(text);
	const mat_cache = new Map();
	let color_idx = 0;

	parsed.traverse((child) => {
		if (!child.isMesh) return;
		const obj_name = clean_part_name(child.name || child.parent?.name || "") || `Part_${color_idx + 1}`;
		const src_mat = Array.isArray(child.material) ? child.material[0] : child.material;
		const mtl_name = src_mat?.name || "";
		if (!mat_cache.has(mtl_name || obj_name)) {
			mat_cache.set(mtl_name || obj_name, infer_material_props(obj_name, mtl_name, color_idx++));
		}
		const spec = mat_cache.get(mtl_name || obj_name);
		let color = new THREE.Color(spec.hex);
		const box = new THREE.Box3().setFromObject(child);
		const sz = box.getSize(new THREE.Vector3());
		// Keep top foam pockets dark charcoal to match cut-out recesses
		if (/insert[-_ ]?top/i.test(obj_name) && sz.y < 1.5) {
			color = new THREE.Color(0x111111);
		} else if (/insert[-_ ]?top/i.test(obj_name)) {
			color = new THREE.Color(0x2b2b2b);
		}
		const mat = make_material(color);
		mat.roughness = spec.rough;
		mat.metalness = spec.metal;
		child.material = mat;
		child.userData = { path: [obj_name], color };
	});
	return parsed;
}

function get_part_name(mesh, idx, fallback) {
	const path = Array.isArray(mesh.userData?.path) ? mesh.userData.path.filter(Boolean) : [];
	if (path.length) return clean_part_name(path[path.length - 1]);
	return clean_part_name(mesh.name) || `${fallback || "Part"}_${idx + 1}`;
}

export async function mount_bom_cad_viewer(container, { file_url, filename, on_pick }) {
	const label_renderer = new CSS2DRenderer();
	Object.assign(label_renderer.domElement.style, {
		position: "absolute",
		inset: "0",
		pointerEvents: "none",
		overflow: "hidden",
	});

	let last_state = {
		highlight_names: new Set(),
		hidden_names: new Set(),
		explode: 0,
		lid_deg: 112,
		fade: true,
		mode: "shaded",
		section: false,
		labels: false,
		dims: true,
	};
	let tween = null;
	let raf_id = 0;
	let model_center = new THREE.Vector3();
	let model_span = 200;

	const viewer = new ModelViewer(container, (picked) => on_pick?.(picked));
	viewer.renderer.shadowMap.enabled = true;
	viewer.renderer.shadowMap.type = THREE.PCFSoftShadowMap;
	viewer.renderer.localClippingEnabled = true;
	Object.assign(viewer.renderer.domElement.style, {
		display: "block",
		width: "100%",
		height: "100%",
	});
	container.appendChild(label_renderer.domElement);

	viewer.controls.enableDamping = true;
	viewer.controls.dampingFactor = 0.08;

	if (/\.obj$/i.test(filename || file_url || "")) {
		const group = await load_obj_group(file_url);
		for (const mesh of get_meshes(group)) {
			viewer.model.add(mesh);
			viewer.meshes.push(mesh);
		}
	} else {
		await viewer.load(file_url);
	}

	if (!viewer.meshes.length) {
		viewer.destroy();
		label_renderer.domElement.remove();
		throw new Error(__("No 3D mesh geometry found in file."));
	}

	// Ground model on y=0 centered around x=0, z=0
	viewer.model.updateMatrixWorld(true);
	const raw_box = new THREE.Box3().setFromObject(viewer.model);
	const raw_center = raw_box.getCenter(new THREE.Vector3());
	const raw_size = raw_box.getSize(new THREE.Vector3());
	model_span = Math.max(raw_size.length(), 1);
	viewer.model.position.set(-raw_center.x, -raw_box.min.y, -raw_center.z);
	viewer.model.updateMatrixWorld(true);
	const base_model_y = viewer.model.position.y;

	const seated_box = new THREE.Box3().setFromObject(viewer.model);
	model_center = seated_box.getCenter(new THREE.Vector3());
	const seated_height = Math.max(seated_box.getSize(new THREE.Vector3()).y, 1e-4);

	// Lighting, shadows & ground grid scaled to the loaded model
	const sun = new THREE.DirectionalLight(0xffffff, 1.5);
	sun.position.set(model_span * 0.9, model_span * 1.8, model_span * 1.1);
	sun.castShadow = true;
	sun.shadow.mapSize.set(2048, 2048);
	const sh = model_span * 1.1;
	Object.assign(sun.shadow.camera, {
		left: -sh, right: sh, top: sh, bottom: -sh,
		near: model_span * 0.05, far: model_span * 6,
	});
	viewer.scene.add(sun);

	const ground = new THREE.Mesh(
		new THREE.PlaneGeometry(model_span * 8, model_span * 8),
		new THREE.ShadowMaterial({ opacity: 0.12 }),
	);
	ground.rotation.x = -Math.PI / 2;
	ground.receiveShadow = true;
	viewer.scene.add(ground);

	const grid = new THREE.GridHelper(model_span * 4.5, 48, 0xdcdcdc, 0xe9e9e9);
	grid.position.y = model_span * 0.0005;
	viewer.scene.add(grid);

	const section_plane = new THREE.Plane(new THREE.Vector3(-1, 0, 0), 0);
	const dim_box = new THREE.Box3();
	const dim_helper = new THREE.Box3Helper(dim_box, 0x1d4ed8);
	dim_helper.visible = false;
	viewer.scene.add(dim_helper);

	// Identify core box body & hinged lid group when present
	const base_name = (filename || "Part").replace(/\.[^.]+$/, "");
	const mesh_infos = viewer.meshes.map((mesh, idx) => {
		const name = get_part_name(mesh, idx, base_name);
		const mbox = new THREE.Box3().setFromObject(mesh);
		return { mesh, name, mbox, size: mbox.getSize(new THREE.Vector3()), center: mbox.getCenter(new THREE.Vector3()) };
	});

	const body_box = new THREE.Box3();
	const shell_box = new THREE.Box3();
	const lid_infos = [];
	for (const info of mesh_infos) {
		const is_lid = /lid|wrap[-_ ]?lid|iron[-_ ]?plate/i.test(info.name);
		if (is_lid) {
			lid_infos.push(info);
		} else if (!/tag/i.test(info.name)) {
			body_box.union(info.mbox);
			if (/tray|wrap[-_ ]?outer|shell|bottom[-_ ]?box|body/i.test(info.name)) {
				shell_box.union(info.mbox);
			}
		}
	}
	if (body_box.isEmpty()) body_box.copy(seated_box);
	if (shell_box.isEmpty()) shell_box.copy(body_box);
	const body_size = body_box.getSize(new THREE.Vector3());
	const body_center = body_box.getCenter(new THREE.Vector3());
	const body_span = Math.max(body_size.length(), 1);

	let lid_pivot = null;
	let lid_pivot_base_pos = null;
	let initial_lid_deg = 0;
	let lid_up_dir = new THREE.Vector3(0, 1, 0);
	let lid_front_dir = new THREE.Vector3(0, 0, 1);

	if (lid_infos.length) {
		const hinge_world = new THREE.Vector3(
			shell_box.getCenter(new THREE.Vector3()).x,
			shell_box.max.y,
			shell_box.min.z,
		);
		// Pick largest lid slab and measure its exact Y-Z angle via 2D PCA so closing to 0° lies flush
		const main_lid = [...lid_infos].sort((a, b) => b.size.lengthSq() - a.size.lengthSq())[0];
		const dy = main_lid.center.y - hinge_world.y;
		const dz = main_lid.center.z - hinge_world.z;
		const raw_deg = THREE.MathUtils.radToDeg(Math.atan2(dy, dz));

		let measured_deg = 0;
		const pos_attr = main_lid.mesh.geometry?.attributes?.position;
		if (raw_deg > 10 && pos_attr && pos_attr.count > 2) {
			main_lid.mesh.updateWorldMatrix(true, false);
			const v = new THREE.Vector3();
			let my = 0;
			let mz = 0;
			const pts = [];
			for (let i = 0; i < pos_attr.count; i++) {
				v.fromBufferAttribute(pos_attr, i).applyMatrix4(main_lid.mesh.matrixWorld);
				my += v.y;
				mz += v.z;
				pts.push([v.y, v.z]);
			}
			my /= pts.length;
			mz /= pts.length;
			let szz = 0;
			let syy = 0;
			let syz = 0;
			for (const [py, pz] of pts) {
				const dyy = py - my;
				const dzz = pz - mz;
				szz += dzz * dzz;
				syy += dyy * dyy;
				syz += dyy * dzz;
			}
			const trace = szz + syy;
			const disc = Math.hypot(szz - syy, 2 * syz);
			const l1 = (trace + disc) * 0.5;
			const l2 = Math.max((trace - disc) * 0.5, 1e-6);
			if (l1 / l2 > 4) {
				const ang = 0.5 * Math.atan2(2 * syz, szz - syy);
				let ez = Math.cos(ang);
				let ey = Math.sin(ang);
				if (ez * dz + ey * dy < 0) {
					ez = -ez;
					ey = -ey;
				}
				measured_deg = THREE.MathUtils.radToDeg(Math.atan2(ey, ez));
			}
		}
		if (measured_deg <= 10 && raw_deg > 10) {
			const slab_len = Math.max(Math.hypot(dy, dz), 1);
			const slab_half_t = Math.min(main_lid.size.y, main_lid.size.z) * 0.4;
			measured_deg = raw_deg - THREE.MathUtils.radToDeg(Math.atan2(slab_half_t, slab_len));
		}
		initial_lid_deg = measured_deg > 10 ? Number(measured_deg.toFixed(2)) : 0;

		const init_rad = THREE.MathUtils.degToRad(-initial_lid_deg);
		lid_up_dir = new THREE.Vector3(0, 1, 0).applyAxisAngle(new THREE.Vector3(1, 0, 0), init_rad).normalize();
		lid_front_dir = new THREE.Vector3(0, 0, 1).applyAxisAngle(new THREE.Vector3(1, 0, 0), init_rad).normalize();

		lid_pivot = new THREE.Group();
		lid_pivot.position.copy(hinge_world);
		viewer.model.worldToLocal(lid_pivot.position);
		viewer.model.add(lid_pivot);
		viewer.model.updateMatrixWorld(true);
		lid_pivot_base_pos = lid_pivot.position.clone();
	}

	const part_map = new Map();
	const part_labels = new Map();
	const label_els = [];

	for (const info of mesh_infos) {
		const { mesh, name, mbox, size, center } = info;
		const path = Array.isArray(mesh.userData?.path) ? mesh.userData.path : [name];
		const base_color = mesh.userData?.color?.clone() || new THREE.Color(0x8c939c);

		if (mesh.material) {
			mesh.material = mesh.material.clone();
			mesh.material.transparent = true;
		}
		mesh.castShadow = true;
		mesh.receiveShadow = true;

		const edges = new THREE.LineSegments(
			new THREE.EdgesGeometry(mesh.geometry, 30),
			new THREE.LineBasicMaterial({ color: 0x000000, transparent: true, opacity: 0.22 }),
		);
		edges.raycast = () => {};
		mesh.add(edges);

		const is_lid_mesh = lid_infos.includes(info);
		if (is_lid_mesh && lid_pivot) {
			lid_pivot.attach(mesh);
		}

		// Compute crisp exploded direction vector matching box assembly layering
		let dir;
		if (is_lid_mesh && lid_pivot) {
			if (/wrap[-_ ]?lid/i.test(name)) {
				const max_dim = Math.max(size.y, size.z);
				const is_front_lip = max_dim < body_size.z * 0.45;
				dir = (is_front_lip ? lid_front_dir : lid_up_dir).clone();
			} else if (/iron[-_ ]?plate/i.test(name)) {
				dir = lid_front_dir.clone().multiplyScalar(-0.6);
			} else {
				dir = new THREE.Vector3(0, 0, 0);
			}
		} else if (/wrap[-_ ]?outer/i.test(name)) {
			const is_bottom = size.y < body_span * 0.05 && center.y < body_box.min.y + body_span * 0.04;
			if (is_bottom) {
				dir = new THREE.Vector3(0, 0, 0);
			} else {
				const dx = center.x - body_center.x;
				const dz = center.z - body_center.z;
				dir = Math.abs(dx) / Math.max(body_size.x, 1) > Math.abs(dz) / Math.max(body_size.z, 1)
					? new THREE.Vector3(Math.sign(dx), 0, 0)
					: new THREE.Vector3(0, 0, Math.sign(dz));
			}
		} else if (/tray[-_ ]?board/i.test(name) || /tag/i.test(name)) {
			dir = new THREE.Vector3(0, 0, 0);
		} else if (/insert[-_ ]?base/i.test(name)) {
			dir = new THREE.Vector3(0, 1.6, 0);
		} else if (/insert[-_ ]?top/i.test(name)) {
			dir = new THREE.Vector3(0, 2.6, 0);
		} else if (/magnet/i.test(name)) {
			dir = new THREE.Vector3(0, 1.2, 0);
		} else if (/ribbon/i.test(name)) {
			dir = new THREE.Vector3(0, 0, 1.4);
		} else {
			const lift = mbox.min.y <= model_span * 0.005 ? 0 : (mbox.min.y / seated_height) * 1.4;
			dir = new THREE.Vector3(center.x - model_center.x, lift * (model_span * 0.35), center.z - model_center.z);
			if (dir.lengthSq() < 1e-6) dir.set(0, lift > 0 ? 1 : 0, 0);
			else dir.normalize();
		}

		mesh.userData = {
			...mesh.userData,
			part_name: name,
			path,
			color: base_color,
			base_pos: mesh.position.clone(),
			base_min_y: mbox.min.y,
			is_lid: is_lid_mesh,
			explode_dir: dir,
			edges,
			box_size: size,
		};

		if (!part_map.has(name)) {
			const c = base_color.getHexString();
			part_map.set(name, {
				id: name,
				name,
				color: `#${c}`,
				meshes: [],
				box: new THREE.Box3(),
				tri_count: 0,
			});
		}
		const entry = part_map.get(name);
		entry.meshes.push(mesh);
		entry.box.union(mbox);
		entry.tri_count += mesh.geometry.index
			? Math.floor(mesh.geometry.index.count / 3)
			: Math.floor((mesh.geometry.attributes.position?.count || 0) / 3);
	}

	for (const entry of part_map.values()) {
		const sz = entry.box.getSize(new THREE.Vector3());
		entry.raw_size = `${sz.x.toFixed(1)} × ${sz.y.toFixed(1)} × ${sz.z.toFixed(1)}`;
		const el = document.createElement("div");
		el.textContent = entry.name;
		Object.assign(el.style, {
			fontSize: "10px",
			fontWeight: "600",
			padding: "2px 6px",
			borderRadius: "999px",
			background: "rgba(255,255,255,0.92)",
			border: "1px solid #d4d4d4",
			color: "#171717",
			boxShadow: "0 1px 2px rgba(0,0,0,0.08)",
			whiteSpace: "nowrap",
		});
		const obj = new CSS2DObject(el);
		const host = entry.meshes[0];
		const local_center = entry.box.getCenter(new THREE.Vector3());
		host.worldToLocal(local_center);
		obj.position.copy(local_center);
		obj.visible = false;
		host.add(obj);
		part_labels.set(entry.name, { el, obj });
		label_els.push(el);
	}

	// Override ModelViewer.pick so raycasting respects opacity (> 0.5) & section cut
	viewer.pick = (event) => {
		const bounds = viewer.renderer.domElement.getBoundingClientRect();
		const pointer = new THREE.Vector2(
			((event.clientX - bounds.left) / bounds.width) * 2 - 1,
			-((event.clientY - bounds.top) / bounds.height) * 2 + 1,
		);
		const raycaster = new THREE.Raycaster();
		raycaster.setFromCamera(pointer, viewer.camera);
		const visible = viewer.meshes.filter((m) => m.visible && m.material.opacity > 0.5);
		const hits = raycaster.intersectObjects(visible, false);
		const hit = hits.find((h) => !last_state.section || h.point.x <= 0);
		on_pick?.(hit ? hit.object.userData.part_name : null);
	};

	const dist = model_span * 1.45;
	const target = model_center.clone();
	const VIEWS = {
		iso: [target.clone().add(new THREE.Vector3(0.75, 0.62, 0.92).normalize().multiplyScalar(dist)), target],
		front: [target.clone().add(new THREE.Vector3(0, 0.08, 1).normalize().multiplyScalar(dist)), target],
		top: [target.clone().add(new THREE.Vector3(0, 1, 0.02).normalize().multiplyScalar(dist)), target],
		right: [target.clone().add(new THREE.Vector3(1, 0.08, 0).normalize().multiplyScalar(dist)), target],
	};

	viewer.camera.near = Math.max(0.01, model_span / 500);
	viewer.camera.far = Math.max(2000, model_span * 50);
	viewer.camera.position.copy(VIEWS.iso[0]);
	viewer.controls.target.copy(VIEWS.iso[1]);
	viewer.controls.update();

	function go_to(preset) {
		const [pos, tgt] = VIEWS[preset] || VIEWS.iso;
		tween = {
			from: viewer.camera.position.clone(),
			to: pos.clone(),
			tf: viewer.controls.target.clone(),
			tt: tgt.clone(),
			start: performance.now(),
		};
	}

	function apply_state(state) {
		last_state = state;
		const hi = state.highlight_names;
		const has_hi = hi && hi.size > 0;
		const explode = state.explode || 0;
		const explode_dist = (lid_pivot ? body_span * 0.16 : model_span * 0.28) * explode;
		dim_box.makeEmpty();
		let any_dim = false;

		if (lid_pivot && lid_pivot_base_pos) {
			const deg = state.lid_deg ?? initial_lid_deg;
			lid_pivot.rotation.x = THREE.MathUtils.degToRad(-(deg - initial_lid_deg));
			lid_pivot.position
				.copy(lid_pivot_base_pos)
				.add(new THREE.Vector3(0, body_span * 0.27 * explode, -body_span * 0.15 * explode));
		}

		viewer.model.position.y = base_model_y;
		let min_exploded_y = Infinity;
		for (const mesh of viewer.meshes) {
			const pname = mesh.userData.part_name;
			mesh.visible = !state.hidden_names?.has(pname);
			mesh.position.copy(mesh.userData.base_pos).addScaledVector(mesh.userData.explode_dir, explode_dist);
			if (!mesh.userData.is_lid && mesh.visible) {
				min_exploded_y = Math.min(min_exploded_y, mesh.userData.base_min_y + mesh.userData.explode_dir.y * explode_dist);
			}
		}
		if (min_exploded_y < 0) {
			viewer.model.position.y = base_model_y - min_exploded_y;
		}
		viewer.model.updateMatrixWorld(true);

		for (const mesh of viewer.meshes) {
			const pname = mesh.userData.part_name;
			const on = !has_hi || hi.has(pname);

			let opacity = 1;
			if (state.mode === "xray") opacity = on && has_hi ? 0.9 : 0.25;
			if (!on && state.fade) opacity = Math.min(opacity, 0.08);
			mesh.material.opacity = opacity;
			mesh.material.depthWrite = opacity > 0.5;
			mesh.material.wireframe = state.mode === "wire";
			mesh.material.side = state.section ? THREE.DoubleSide : THREE.FrontSide;
			mesh.material.clippingPlanes = state.section ? [section_plane] : [];
			mesh.castShadow = on || !state.fade;

			const edges = mesh.userData.edges;
			edges.material.clippingPlanes = state.section ? [section_plane] : [];
			edges.visible = state.mode !== "wire";
			edges.material.color.setHex(has_hi && on ? 0x1d4ed8 : 0x000000);
			edges.material.opacity = has_hi && on ? 0.9 : on ? 0.22 : 0.04;

			if (state.dims && has_hi && on && mesh.visible) {
				dim_box.expandByObject(mesh);
				any_dim = true;
			}
		}

		dim_helper.visible = any_dim;
		for (const [pname, lbl] of part_labels.entries()) {
			const active = has_hi && hi.has(pname);
			lbl.obj.visible = Boolean(state.labels && !state.hidden_names?.has(pname));
			lbl.el.style.background = active ? "#171717" : "rgba(255,255,255,0.92)";
			lbl.el.style.color = active ? "#ffffff" : "#171717";
			lbl.el.style.borderColor = active ? "#171717" : "#d4d4d4";
		}
		viewer.draw();
	}

	function resize_labels() {
		const w = container.clientWidth;
		const h = container.clientHeight;
		if (w && h) label_renderer.setSize(w, h);
	}
	const label_ro = new ResizeObserver(resize_labels);
	label_ro.observe(container);
	resize_labels();

	const orig_draw = viewer.draw.bind(viewer);
	viewer.draw = () => {
		orig_draw();
		label_renderer.render(viewer.scene, viewer.camera);
	};

	const tick = () => {
		raf_id = requestAnimationFrame(tick);
		if (tween) {
			const k = Math.min(1, (performance.now() - tween.start) / 350);
			const ease = 1 - Math.pow(1 - k, 3);
			viewer.camera.position.lerpVectors(tween.from, tween.to, ease);
			viewer.controls.target.lerpVectors(tween.tf, tween.tt, ease);
			if (k === 1) tween = null;
		}
		viewer.controls.update();
		viewer.renderer.render(viewer.scene, viewer.camera);
		label_renderer.render(viewer.scene, viewer.camera);
	};
	raf_id = requestAnimationFrame(tick);

	return {
		parts: [...part_map.values()].map(({ id, name, color, raw_size, tri_count }) => ({
			id,
			name,
			color,
			raw_size,
			tri_count,
		})),
		has_lid: Boolean(lid_pivot),
		initial_lid_deg,
		go_to,
		reset: () => go_to("iso"),
		update: apply_state,
		screenshot(name_out = "bom_3d_model.png") {
			viewer.renderer.render(viewer.scene, viewer.camera);
			const a = document.createElement("a");
			a.href = viewer.renderer.domElement.toDataURL("image/png");
			a.download = name_out;
			a.click();
		},
		destroy() {
			cancelAnimationFrame(raf_id);
			label_ro.disconnect();
			label_els.forEach((el) => el.remove());
			label_renderer.domElement.remove();
			for (const m of viewer.meshes) {
				m.userData?.edges?.geometry?.dispose();
				m.userData?.edges?.material?.dispose();
			}
			viewer.destroy();
		},
	};
}

frappe.provide("ob_enhancement.cad_3d");
ob_enhancement.cad_3d.mount = mount_bom_cad_viewer;
