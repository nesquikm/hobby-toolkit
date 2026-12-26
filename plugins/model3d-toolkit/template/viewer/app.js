// Viewer: loads data/assembly.json, the part specs and any meshes, asks parts.js for the rest, and runs the page.
// Nothing in this file is about one object; sizes, texts, groups, variants and views come from data/.
import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { CSS2DRenderer, CSS2DObject } from 'three/addons/renderers/CSS2DRenderer.js';
import { installPhoto, FOV, keepHooks } from './photo.js';
import { buildPart } from './parts.js';

const $ = (s) => document.querySelector(s), $$ = (s) => document.querySelectorAll(s);
const D2R = Math.PI / 180, V3 = (...a) => new THREE.Vector3(...a);
const esc = (s) => String(s ?? '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));

const state = {
  meta: {}, entries: [], byId: new Map(), groups: new Map(), specs: {}, variants: {},
  explode: 0, explodeTarget: 0, selected: null, isolate: false, ghost: false, mode: 'solid',
  ruler: false, labels: false, spin: false, spinRate: 0, camTween: null, dirtyRuler: true, ground: [0, 0],
};

// ------------------------------------------------------------------ scene
const host = $('#view');
const renderer = new THREE.WebGLRenderer({ antialias: true, powerPreference: 'high-performance' });
renderer.setPixelRatio(Math.min(devicePixelRatio, 2)); host.appendChild(renderer.domElement);
const labelRenderer = new CSS2DRenderer(); labelRenderer.domElement.className = 'labels'; host.appendChild(labelRenderer.domElement);
const scene = new THREE.Scene(), camera = new THREE.PerspectiveCamera(FOV, 1, 1, 6000), controls = new OrbitControls(camera, renderer.domElement);
camera.position.set(-150, 120, 300); controls.enableDamping = true; controls.dampingFactor = 0.08;
const partsRoot = new THREE.Group(); scene.add(partsRoot);
let grid = null;

const photo = installPhoto({
  renderer, scene, camera, getGrid: () => grid,
  skip: (o) => !o.castShadow || (o.material && !Array.isArray(o.material) && o.material.transparent && o.material.opacity < 0.2), // blocks no light: ghosts, noShadow parts
  aoAllowed: () => state.mode === 'solid',
  refineAllowed: () => state.mode !== 'wire',
  focus: (cam) => cam.position.distanceTo(controls.target),
  partOf: (mesh) => state.byId.get(mesh.userData.entryId)?.group,
});
const ground = photo.ground, invalidate = photo.invalidate; // invalidate(): the picture changed; invalidate(true): parts moved or appeared
addEventListener('model:needsRender', () => invalidate(true)); // for builders that finish a texture later

const QKEY = 'model3d.quality';
function setQuality(q, keep = true) {
  photo.setQuality(q); if (keep) try { localStorage.setItem(QKEY, photo.quality); } catch {}
  $('#btn-quality').textContent = 'Quality: ' + (photo.quality === 'photo' ? 'Photo' : 'Fast'); invalidate(true);
}
function initialQuality() { const q = new URLSearchParams(location.search).get('q'); if (q) return q; try { return localStorage.getItem(QKEY) || 'photo'; } catch { return 'photo'; } }

const isDark = () => { const t = document.documentElement.dataset.theme; return t === 'dark' || (t !== 'light' && matchMedia('(prefers-color-scheme: dark)').matches); };
function applyTheme() {
  photo.setTheme(isDark()); makeGrid(); setGround(state.explode); if (state.mode === 'xray' || state.ghost) applyMaterials();
  $('#btn-theme').textContent = 'Theme: ' + (document.documentElement.dataset.theme || 'auto');
}
function makeGrid() { // shown with the ruler only
  if (grid) { scene.remove(grid); grid.geometry.dispose(); grid.material.dispose(); }
  const L = photo.stats.size, p = 10 ** Math.floor(Math.log10(L / 6)), step = [1, 2, 5, 10].map((k) => k * p).find((s) => s >= L / 12), n = 2 * Math.ceil(1.7 * L / step), dark = isDark();
  grid = new THREE.GridHelper(n * step, n, dark ? 0x3a3f47 : 0xb9bec7, dark ? 0x262a30 : 0xd9dde3); grid.userData.step = step;
  Object.assign(grid.material, { transparent: true, opacity: 0.8, depthWrite: false, visible: state.ruler }); scene.add(grid);
}

// ------------------------------------------------------------------ loading
const loader = new GLTFLoader(); let loadDone = 0, loadTotal = 1;
function progress(label) { loadDone++; $('#load-bar').style.width = Math.min(100, 100 * loadDone / loadTotal) + '%'; $('#load-text').textContent = `${label} (${loadDone}/${loadTotal})`; }
async function getJSON(url) {
  for (let i = 0; ; i++) try { const r = await fetch(url); if (!r.ok) throw new Error(`${url}: HTTP ${r.status}`); const j = await r.json(); progress(url.split('/').pop()); return j; }
  catch (e) { if (i >= 2) throw e; await new Promise((ok) => setTimeout(ok, 400 * (i + 1))); }
}
// Meshes are glTF JSON with the buffer inlined as base64: some hosts serve no .glb, and a strict CSP blocks fetch() of data: URIs.
// So decode it here and hand GLTFLoader an in-memory GLB.
async function loadMesh(name) {
  const js = await getJSON(`parts/${name}.gltf.json`), uri = js.buffers?.[0]?.uri; let bin = new Uint8Array(0);
  if (uri?.startsWith('data:')) { bin = Uint8Array.from(atob(uri.slice(uri.indexOf(',') + 1)), (c) => c.charCodeAt(0)); delete js.buffers[0].uri; }
  const pad = (n) => (n + 3) & ~3, jb = new TextEncoder().encode(JSON.stringify(js)), jl = pad(jb.length), bl = pad(bin.length), total = 20 + jl + (bl ? 8 + bl : 0);
  const out = new Uint8Array(total), dv = new DataView(out.buffer); [0x46546C67, 2, total, jl, 0x4E4F534A].forEach((v, i) => dv.setUint32(i * 4, v, true));
  out.set(jb, 20); out.fill(0x20, 20 + jb.length, 20 + jl);
  if (bl) { dv.setUint32(20 + jl, bl, true); dv.setUint32(24 + jl, 0x004E4942, true); out.set(bin, 28 + jl); }
  return (await loader.parseAsync(out.buffer, '')).scene;
}

async function main() {
  const asm = await getJSON('data/assembly.json'), M = state.meta = asm.meta; state.asm = asm;
  $('#m-name').textContent = M.name; document.title = M.name + ' - 3D model'; if (M.subtitle) $('#m-sub').textContent = M.subtitle + ' \u00b7 ';
  for (const v of M.variants || []) state.variants[v.key] = v.default ?? v.options[0].value;
  const slugs = [...new Set(asm.instances.map((i) => i.part))], names = [...new Set(asm.instances.map((i) => i.mesh).filter(Boolean))], meshes = {};
  loadTotal = 1 + slugs.length + names.length;
  await Promise.all([...slugs.map(async (s) => { state.specs[s] = await getJSON(`data/specs/${s}.json`); }), ...names.map(async (n) => { meshes[n] = await loadMesh(n); })]);
  $('#load-text').textContent = 'building the parts';
  for (const inst of asm.instances) { addEntry(inst, meshes); await new Promise((r) => setTimeout(r)); } // one part per task keeps the page alive
  if (M.front_label) { const f = tag(M.front_label.text, 'front'); f.position.fromArray(M.front_label.at); partsRoot.add(f); state.frontLabel = f; }
  applyVisibility();
  const b = boxAt(0); photo.setSubject(b); photo.fitCamera(camera, controls); measureGround();
  photo.setQuality(initialQuality()); buildUI(); applyMaterials();
  $('#loading').classList.add('done'); setTimeout(() => $('#loading').remove(), 600);
  frameView('iso', false);
}

const tag = (text, cls = '') => new CSS2DObject(Object.assign(document.createElement('div'), { className: 'tag ' + cls, textContent: text }));
function addEntry(inst, meshes) {
  const group = new THREE.Group(), spec = state.specs[inst.part]; group.name = inst.id;
  group.position.fromArray(inst.position); group.rotation.set(...inst.rotation.map((a) => a * D2R), 'XYZ');
  const content = buildPart(inst, spec, state.specs, meshes) || meshes[inst.mesh]?.clone();
  if (!content) console.warn(`parts.js builds nothing for "${inst.id}" (part ${inst.part})`); else group.add(content);
  const mats = [], conv = (m) => { // own materials per part, for the highlight and x-ray. clone() copies userData through JSON, so hand over the original
    const c = keepHooks(m, m.clone()); c.userData = { ...m.userData, orig: { color: c.color?.clone(), transparent: c.transparent, opacity: c.opacity, depthWrite: c.depthWrite, emissive: c.emissive?.clone() } }; mats.push(c); return c; };
  group.traverse((o) => {
    if (!o.isMesh) return; if (inst.mesh && !o.userData.noShadow) o.castShadow = true; // glTF meshes come without the flag
    if (!o.castShadow) o.userData.noShadow = true; o.receiveShadow = true; o.userData.entryId = inst.id;
    o.material = Array.isArray(o.material) ? o.material.map(conv) : conv(o.material);
  });
  const e = { id: inst.id, inst, spec, group, mats, base: group.position.clone(), dir: V3(...inst.explode.direction), dist: inst.explode.distance, on: inst.visible_default !== false };
  partsRoot.add(group);
  if (inst.spin) { e.rotor = group.getObjectByName('rotor'); if (!e.rotor) console.warn(`${inst.id} has "spin" but no child Group named "rotor"`); }
  if (inst.tag) { e.label = tag(inst.tag.text); e.label.position.fromArray(inst.tag.at); group.add(e.label); }
  state.entries.push(e); state.byId.set(e.id, e); if (!state.groups.has(inst.group)) state.groups.set(inst.group, []); state.groups.get(inst.group).push(e);
}

// ------------------------------------------------------------------ sizes: always from exact vertices of what is visible
const boxCache = new WeakMap(), _m = new THREE.Matrix4(), _p = V3(), _b = new THREE.Box3();
function exactBox(o, out) { // kept per mesh and orientation, a move only shifts it
  const e = o.matrixWorld.elements, key = [0, 1, 2, 4, 5, 6, 8, 9, 10].map((i) => e[i].toFixed(5)).join() + o.geometry.id; let c = boxCache.get(o);
  if (!c || c.key !== key) { _m.copy(o.matrixWorld).setPosition(0, 0, 0); const a = o.geometry.attributes.position, b = new THREE.Box3(); for (let i = 0; i < a.count; i++) b.expandByPoint(_p.fromBufferAttribute(a, i).applyMatrix4(_m)); boxCache.set(o, c = { key, b }); }
  return out.copy(c.b).translate(_p.setFromMatrixPosition(o.matrixWorld));
}
// the vertices that reach furthest in 26 directions: a tight stand-in for the outline when the camera is fitted
const DIRS = []; for (let x = -1; x < 2; x++) for (let y = -1; y < 2; y++) for (let z = -1; z < 2; z++) if (x || y || z) DIRS.push([x, y, z]);
const extCache = new WeakMap();
function extremes(g) {
  if (extCache.has(g)) return extCache.get(g); const a = g.attributes.position, best = DIRS.map(() => -Infinity), at = [];
  for (let i = 0; i < a.count; i++) { const x = a.getX(i), y = a.getY(i), z = a.getZ(i); DIRS.forEach((d, k) => { const s = x * d[0] + y * d[1] + z * d[2]; if (s > best[k]) { best[k] = s; at[k] = i; } }); }
  const out = [...new Set(at)].map((i) => V3().fromBufferAttribute(a, i)); extCache.set(g, out); return out;
}
// A flat print is lifted off its face by a few hundredths of a millimetre. That is no size: it counts only where it reaches further
const withPrints = (b, p) => { if (!p.isEmpty()) for (const k of ['x', 'y', 'z']) { if (p.min[k] < b.min[k] - 0.05) b.min[k] = p.min[k]; if (p.max[k] > b.max[k] + 0.05) b.max[k] = p.max[k]; } return b; };
function boxAt(t, { entries = state.entries.filter((e) => e.group.visible), pts } = {}) { // box of the visible parts at explode t
  const b = new THREE.Box3(), prints = new THREE.Box3(), saved = state.explode; place(t); partsRoot.updateMatrixWorld(true);
  for (const e of entries) e.group.traverseVisible((o) => { if (!o.isMesh) return; (o.userData.decal ? prints : b).union(exactBox(o, _b)); if (pts) for (const p of extremes(o.geometry)) pts.push(p.clone().applyMatrix4(o.matrixWorld)); });
  place(saved); partsRoot.updateMatrixWorld(true); return withPrints(b, prints);
}

// ------------------------------------------------------------------ explode / visibility / materials
const place = (t) => { state.explode = t; for (const e of state.entries) e.group.position.copy(e.base).addScaledVector(e.dir, e.dist * t); };
function setExplode(t) { place(t); setGround(t); applyVisibility(); }
function measureGround() { const y = boxAt(0).min.y, y1 = boxAt(1).min.y; if (Number.isFinite(y)) state.ground = [y - 0.02, Math.min(y, y1) - 0.02]; }
function setGround(t) { const [a, b] = state.ground; ground.position.y = a + (b - a) * t; if (grid) grid.position.y = ground.position.y + 0.02; invalidate(true); }
const variantOk = (when) => !when || Object.entries(when).every(([k, v]) => [].concat(v).includes(state.variants[k]));
function isVisible(e) { return e.on && variantOk(e.inst.when) && !(state.isolate && state.selected && e !== state.selected) && !(e.inst.hide_when_exploded && state.explode > 0.02); }
const ghosted = (e) => (state.mode === 'xray' || (state.ghost && state.selected)) && state.selected !== e;
function applyVisibility() {
  for (const e of state.entries) {
    const gh = ghosted(e); e.group.visible = isVisible(e); if (e.label) e.label.visible = state.labels && e.group.visible;
    e.group.traverse((o) => { const u = o.userData; if (!(u.when || u.cable || u.xrayHide)) return; o.visible = variantOk(u.when) && !(u.cable && state.explode > 0.02) && !(u.xrayHide && gh); }); // cables cannot follow parts that travel
  }
  if (state.frontLabel) state.frontLabel.visible = state.labels;
  state.dirtyRuler = true; invalidate(true);
}
const HILITE = new THREE.Color(0x2a8cff);
// a faded part keeps its hue, but must differ from the page: pale ones are darkened on a light page, black ones lifted on a dark page
function ghostColor(c) { const l = 0.2126 * c.r + 0.7152 * c.g + 0.0722 * c.b; if (!isDark()) return l > 0.12 ? c.multiplyScalar(0.12 / l) : c; return l < 0.3 ? c.addScalar(0.3 - l) : c; }
function applyMaterials() {
  for (const e of state.entries) {
    const sel = state.selected === e, gh = ghosted(e), wire = state.mode === 'wire';
    for (const m of e.mats) {
      const o = m.userData.orig, T = gh || o.transparent; if (m.transparent !== T || m.wireframe !== wire) m.needsUpdate = true;
      m.transparent = T; m.opacity = gh ? Math.min(o.opacity, 0.12) : o.opacity; m.depthWrite = gh ? false : o.depthWrite; m.wireframe = wire;
      if (m.userData.clFade) m.userData.clFade.value = gh ? 0.22 : 1;
      if (o.color) { m.color.copy(o.color); if (gh) ghostColor(m.color); }
      if (o.emissive) { m.emissive.copy(o.emissive); if (sel && !state.isolate) m.emissive.lerp(HILITE, 0.5); }
    }
    e.group.traverse((o) => { if (o.isMesh) o.castShadow = !gh && !o.userData.noShadow; });
  }
  applyVisibility();
}
function setMode(m) { state.mode = m; $$('[data-mode]').forEach((x) => x.classList.toggle('on', x.dataset.mode === m)); applyMaterials(); }
function setVariant(key, value) {
  const v = (state.meta.variants || []).find((x) => x.key === key); if (!v) throw new Error(`no variant "${key}"`);
  if (!v.options.some((o) => o.value === value)) throw new Error(`variant "${key}" has no value "${value}"`);
  state.variants[key] = value; const s = $(`select[data-variant="${key}"]`); if (s) s.value = value; if (state.selected && !variantOk(state.selected.inst.when)) select(null); syncChecks(); massTable(); measureGround(); setGround(state.explode); renderInfo();
}

// ------------------------------------------------------------------ selection
const ray = new THREE.Raycaster(); let downAt = null;
renderer.domElement.addEventListener('pointerdown', (ev) => { downAt = [ev.clientX, ev.clientY]; });
renderer.domElement.addEventListener('pointerup', (ev) => {
  if (!downAt || Math.hypot(ev.clientX - downAt[0], ev.clientY - downAt[1]) > 6) return; const r = renderer.domElement.getBoundingClientRect();
  ray.setFromCamera(new THREE.Vector2((ev.clientX - r.left) / r.width * 2 - 1, 1 - (ev.clientY - r.top) / r.height * 2), camera);
  const hit = ray.intersectObjects(partsRoot.children, true).find((h) => {
    if (!h.object.isMesh) return false; for (let o = h.object; o; o = o.parent) if (!o.visible) return false; const e = state.byId.get(h.object.userData.entryId); return !ghosted(e); });
  select(hit ? state.byId.get(hit.object.userData.entryId) : null);
});
function select(e, fromList) {
  if (e !== state.selected) state.ghost = false; state.selected = e; if (!e) state.isolate = false;
  $$('.part-row').forEach((r) => r.classList.toggle('sel', !!e && r.dataset.id === e.id));
  if (e && !fromList) { const row = $(`.part-row[data-id="${CSS.escape(e.id)}"]`); if (row) { row.closest('details').open = true; row.scrollIntoView({ block: 'nearest' }); } }
  if (e && innerWidth < 760) document.body.classList.add('panel-closed'); // a phone has room for the card or the panel
  $('#btn-isolate').classList.toggle('on', state.isolate); applyMaterials(); renderInfo();
}
function toggleIsolate() { if (!state.selected) return; state.isolate = !state.isolate; $('#btn-isolate').classList.toggle('on', state.isolate); applyMaterials(); renderInfo(); }
function focusOn(e) { state.ghost = true; const b = boxAt(state.explode, { entries: [e] }); tweenCamera(...fitBox(b, viewDir(), 0.6)); applyMaterials(); renderInfo(); }

// ------------------------------------------------------------------ info card
const link = (u) => /^https?:\/\//.test(u || '') ? `<a href="${esc(u)}" target="_blank" rel="noopener noreferrer">${esc(u.replace(/^https?:\/\/(www\.)?/, '').slice(0, 60))}</a>` : esc(u);
const badge = (s) => s ? `<span class="st st-${s === 'est.' ? 'e' : 'v'}">${esc(s)}</span>` : '';
const estimated = (e) => (e.spec.dims || []).some((d) => d.status === 'est.');
const num = (v) => typeof v === 'number' ? +v.toFixed(3) : v;
function ownSize(e) { // in the part's own axes
  const b = new THREE.Box3(), prints = new THREE.Box3(), inv = e.group.matrixWorld.clone().invert(), v = V3();
  e.group.traverseVisible((o) => { if (!o.isMesh) return; const m = inv.clone().multiply(o.matrixWorld), a = o.geometry.attributes.position, to = o.userData.decal ? prints : b; for (let i = 0; i < a.count; i++) to.expandByPoint(v.fromBufferAttribute(a, i).applyMatrix4(m)); });
  return withPrints(b, prints).isEmpty() ? null : b.getSize(V3()).toArray().map((x) => x.toFixed(2)).join(' x ') + ' mm';
}
function renderInfo() {
  const e = state.selected, box = $('#info'); if (!e) { if (!box.hidden) { box.hidden = true; resize(); } return; }
  const s = e.spec, i = e.inst, size = ownSize(e), row = (k, v) => v ? `<dt>${k}</dt><dd>${v}</dd>` : '';
  const geo = [].concat(s.geometry || []).map((g) => typeof g === 'string' ? esc(g) : `${g.name ? `<b>${esc(g.name)}</b>: ` : ''}${esc(g.note || g.text || g.shape || '')}`);
  const dims = (s.dims || []).map((d) => `<tr title="${esc([d.quote, d.note].filter(Boolean).join(' - '))}"><td>${esc(d.name.replace(/_/g, ' '))}</td><td class="num">${esc(num(d.value))} ${esc(d.unit)}</td><td>${badge(d.status)}</td><td class="muted small">${link(d.source)}${d.checked ? ` <span class="nb">${esc(d.checked)}</span>` : ''}</td></tr>`).join('');
  box.innerHTML = `<div class="info-head"><div><h3>${esc(i.label)}</h3><div class="muted">${esc(s.name)}</div></div><button class="x" id="info-close" aria-label="Close">&times;</button></div>
    <div class="info-actions"><button id="i-iso" class="${state.isolate ? 'on' : ''}">${state.isolate ? 'Show all' : 'Isolate'}</button><button id="i-focus" class="${state.ghost ? 'on' : ''}" title="Zoom to this part and fade the others">Focus</button><button id="i-hide">Hide</button></div>
    <dl>${row('Size', size && `${size} <span class="muted">(model, own axes)</span>`)}${row('Material', esc(s.material))}${row('Mass', s.mass_g != null && `${num(s.mass_g)} g${s.qty > 1 ? ` each, ${s.qty} pieces` : ''} ${badge(s.mass_status)}`)}
    ${row('Shape', geo.length && geo.map((g) => `<div>${g}</div>`).join(''))}${row('Place', `${esc((i.at || i.position).map(num).join(', '))} mm <span class="muted">(x right, y front, z up)</span> ${badge(i.status)} <span class="muted small">${link(i.source)}</span>`)}${row('Spins', i.spin && `${esc(i.spin.dir)} seen from the ${esc(i.spin.from || 'front')}`)}${row('Notes', esc(i.notes))}</dl>
    ${dims ? `<h4>Dimensions and sources</h4><table class="dims"><tbody>${dims}</tbody></table>` : ''}
    ${s.open_questions?.length ? `<details><summary>Open questions (${s.open_questions.length})</summary><ul class="src">${s.open_questions.map((q) => `<li>${esc(q)}</li>`).join('')}</ul></details>` : ''}`;
  if (box.hidden) { box.hidden = false; resize(); }
  $('#info-close').onclick = () => select(null); $('#i-iso').onclick = toggleIsolate; $('#i-hide').onclick = () => { e.on = false; select(null); syncChecks(); };
  $('#i-focus').onclick = () => { if (state.ghost) { state.ghost = false; applyMaterials(); renderInfo(); } else focusOn(e); };
}

// ------------------------------------------------------------------ panel
function buildUI() {
  const list = $('#parts'), M = state.meta, order = [...(M.groups || []), ...state.groups.keys()].filter((g, i, a) => state.groups.has(g) && a.indexOf(g) === i);
  for (const g of order) {
    const es = state.groups.get(g), det = document.createElement('details'); det.className = 'grp'; det.open = es.length < 14;
    det.innerHTML = `<summary><label class="chk"><input type="checkbox" data-group="${esc(g)}"></label><span class="gname">${esc(g)}</span><span class="count"></span></summary>`;
    det.querySelector('label.chk').addEventListener('click', (ev) => ev.stopPropagation());
    for (const e of es) {
      const row = document.createElement('div'); row.className = 'part-row'; row.dataset.id = e.id;
      row.innerHTML = `<label class="chk"><input type="checkbox" data-id="${esc(e.id)}"></label><span class="pname" title="${esc(e.id)}">${esc(e.inst.label)}</span><i class="dot ${estimated(e) ? 'd-e' : 'd-v'}"></i>`;
      const n = row.querySelector('.pname'); n.onclick = () => select(state.selected === e ? null : e, true); n.ondblclick = () => { select(e, true); focusOn(e); }; det.appendChild(row);
    }
    list.appendChild(det);
  }
  list.addEventListener('change', ({ target: t }) => { if (t.dataset.group) state.groups.get(t.dataset.group).forEach((e) => { e.on = t.checked; }); if (t.dataset.id) state.byId.get(t.dataset.id).on = t.checked; syncChecks(); });
  for (const v of M.variants || []) {
    const l = document.createElement('label'); l.innerHTML = `${esc(v.label || v.key)} <select data-variant="${esc(v.key)}">${v.options.map((o) => `<option value="${esc(o.value)}">${esc(o.label || o.value)}</option>`).join('')}</select>`;
    const s = l.querySelector('select'); s.value = state.variants[v.key]; s.onchange = () => setVariant(v.key, s.value); $('#variants').appendChild(l);
  }
  $('#row-labels').hidden = !(state.frontLabel || state.entries.some((e) => e.label)); $('#row-spin').hidden = !state.entries.some((e) => e.rotor); if (M.spin_label) $('#spin-text').textContent = M.spin_label;
  state.labels = !!M.labels && innerWidth >= 760; $('#tg-labels').checked = state.labels;
  massTable();
  $('#explode').oninput = (ev) => { state.explodeTarget = ev.target.value / 100; $('#explode-val').textContent = ev.target.value + '%'; markView(null); };
  $('#explode').onchange = () => { state.refit = true; };
  $$('[data-preset]').forEach((b) => { b.onclick = () => { resetVisibility(); const t = b.dataset.preset === 'exploded' ? 1 : 0; explodeTo(t); frameView(t ? 'exploded' : 'iso', true, t); markView(b); }; });
  $$('[data-view]').forEach((b) => { b.onclick = () => { frameView(b.dataset.view); markView(b); }; });
  $$('[data-mode]').forEach((b) => { b.onclick = () => setMode(b.dataset.mode); });
  $('#btn-isolate').onclick = toggleIsolate;
  $('#tg-ruler').onchange = (ev) => { state.ruler = ev.target.checked; state.dirtyRuler = true; grid.material.visible = state.ruler; invalidate(); };
  $('#tg-labels').onchange = (ev) => { state.labels = ev.target.checked; applyVisibility(); };
  $('#tg-spin').onchange = (ev) => { state.spin = ev.target.checked; };
  $('#btn-quality').onclick = () => setQuality(photo.quality === 'photo' ? 'fast' : 'photo');
  $('#btn-theme').onclick = () => { const o = ['auto', 'light', 'dark'], d = document.documentElement.dataset, n = o[(o.indexOf(d.theme || 'auto') + 1) % 3]; if (n === 'auto') delete d.theme; else d.theme = n; };
  new MutationObserver(applyTheme).observe(document.documentElement, { attributeFilter: ['data-theme'] }); matchMedia('(prefers-color-scheme: dark)').addEventListener('change', applyTheme);
  $('#btn-panel').onclick = () => { document.body.classList.toggle('panel-closed'); resize(); };
  if (innerWidth < 760) document.body.classList.add('panel-closed'); resize();
  addEventListener('keydown', (ev) => { if (ev.key === 'Escape') select(null); });
  setQuality(photo.quality, false); syncChecks(); applyTheme();
}
const markView = (b) => $$('[data-preset], [data-view]').forEach((x) => x.classList.toggle('on', x === b));
const explodeTo = (t) => { state.explodeTarget = t; $('#explode').value = t * 100; $('#explode-val').textContent = Math.round(t * 100) + '%'; };
function syncChecks() {
  // parts of another variant are not in the list and not in the counts; a tick on the group still holds for them
  $$('#parts input[data-id]').forEach((i) => { const e = state.byId.get(i.dataset.id); i.checked = e.on; i.closest('.part-row').hidden = !variantOk(e.inst.when); });
  $$('#parts input[data-group]').forEach((i) => { const es = state.groups.get(i.dataset.group).filter((e) => variantOk(e.inst.when)), n = es.filter((e) => e.on).length, det = i.closest('details'); det.hidden = !es.length; det.querySelector('.count').textContent = es.length; i.checked = n === es.length; i.indeterminate = n > 0 && n < es.length; });
  applyVisibility();
}
function resetVisibility() { state.entries.forEach((e) => { e.on = e.inst.visible_default !== false; }); state.isolate = state.ghost = false; applyMaterials(); syncChecks(); renderInfo(); }
function massTable() { // mass_g x qty of every spec that has one and is part of this variant
  const specs = [...new Set(state.entries.filter((e) => variantOk(e.inst.when)).map((e) => e.spec))]; $('#mass-sec').hidden = true;
  const rows = specs.filter((s) => s.mass_g != null).map((s) => [s.name, s.mass_g * (s.qty || 1), `${s.qty > 1 ? `${s.qty} x ${num(s.mass_g)}` : ''} ${s.mass_status || ''}`.trim()]).sort((a, b) => b[1] - a[1]); if (!rows.length) return;
  const sum = rows.reduce((t, r) => t + r[1], 0), guess = specs.some((s) => s.mass_g != null && s.mass_status === 'est.'), missing = specs.filter((s) => s.mass_g == null).length, tr = (r, c = '') => `<tr${c}><td>${esc(r[0])}</td><td class="num">${r[1].toFixed(1)}</td><td class="muted">${esc(r[2])}</td></tr>`;
  $('#mass-sec').hidden = false; $('#mass-sum').textContent = `${sum.toFixed(1)} g${guess ? ' est.' : ''}${missing ? `, ${missing} not weighed` : ''}`; $('#mass-rows').innerHTML = rows.map((r) => tr(r)).join('') + tr(['Sum', sum, 'g'], ' class="sum"');
}

// ------------------------------------------------------------------ camera
const VIEWS = { iso: [-0.5, 0.32, 0.8], exploded: [-0.78, 0.36, 0.5], front: [0, 0, 1], rear: [0, 0, -1], left: [1, 0, 0], right: [-1, 0, 0], top: [0, 1, 0.0015], bottom: [0, -1, 0.0015] };
const viewDir = () => camera.position.clone().sub(controls.target).normalize();
function frameView(kind, animate = true, t = state.explodeTarget) { // kind: a name, or the direction from the model to the eye (world)
  const d = Array.isArray(kind) ? kind : { ...VIEWS, ...state.meta.views }[kind]; if (!d) throw new Error(`no view "${kind}"`);
  const pts = [], b = boxAt(t, { pts }); if (!b.isEmpty()) tweenCamera(...fitBox(b, V3(...d).normalize(), 0.92, pts), animate);
}
function freeArea() { // the part of the canvas that the panel and the card leave free
  const w = host.clientWidth, h = host.clientHeight, phone = w < 760, M = 12, P = $('#panel'), I = $('#info'), open = !document.body.classList.contains('panel-closed');
  let l = M, r = w - M, t = $('#topbar').offsetTop + $('#topbar').offsetHeight + 6, b = h - M;
  if (open) phone ? b = h - P.offsetHeight - 6 : l = P.offsetLeft + P.offsetWidth + M;
  if (!I.hidden) { if (phone) b = Math.min(b, I.offsetTop - 6); else if (I.offsetLeft - M - l >= 300) r = I.offsetLeft - M; }
  if (b - t < 120) t = Math.max(M, b - 120); return { w, h, l, r, t, b };
}
function fitBox(b, back, fill, pts) { // smallest distance at which every point lies inside the free area; perspective moves the centre, so repeat
  const c = b.getCenter(V3()), a = freeArea(), hw = (a.r - a.l) / 2 * fill, hh = (a.b - a.t) / 2 * fill, f = a.h / 2 / Math.tan(camera.fov * D2R / 2);
  const right = V3().crossVectors(Math.abs(back.y) > 0.99 ? V3(0, 0, -Math.sign(back.y)) : V3(0, 1, 0), back).normalize(), up = V3().crossVectors(back, right), p = V3(); let dist;
  pts ??= Array.from({ length: 8 }, (_, i) => V3(i & 1 ? b.max.x : b.min.x, i & 2 ? b.max.y : b.min.y, i & 4 ? b.max.z : b.min.z));
  for (let k = 0; k < 4; k++) {
    dist = controls.minDistance; let x0 = Infinity, x1 = -x0, y0 = x0, y1 = -x0;
    for (const q of pts) { p.copy(q).sub(c); dist = Math.max(dist, p.dot(back) + Math.max(Math.abs(p.dot(right)) * f / hw, Math.abs(p.dot(up)) * f / hh)); }
    for (const q of pts) { p.copy(q).sub(c); const w = dist / (dist - p.dot(back)), x = p.dot(right) * w, y = p.dot(up) * w; x0 = Math.min(x0, x); x1 = Math.max(x1, x); y0 = Math.min(y0, y); y1 = Math.max(y1, y); }
    if (k < 3) c.addScaledVector(right, (x0 + x1) / 2).addScaledVector(up, (y0 + y1) / 2);
  }
  return [c.clone().addScaledVector(back, dist), c];
}
function tweenCamera(pos, target, animate = true) {
  if (!animate) { state.camTween = null; camera.position.copy(pos); controls.target.copy(target); controls.update(); invalidate(); return; }
  state.camTween = { p0: camera.position.clone(), t0: controls.target.clone(), p1: pos, t1: target, start: performance.now() };
}
controls.addEventListener('start', () => { state.camTween = null; });

// ------------------------------------------------------------------ ruler
const rulerGroup = new THREE.Group(), rulerBox = new THREE.Box3Helper(new THREE.Box3(), 0xff8a00); rulerBox.material.depthTest = false; rulerBox.renderOrder = 10; rulerGroup.add(rulerBox); scene.add(rulerGroup);
const rulerTags = [0, 1, 2].map(() => { const t = tag('', 'ruler'); rulerGroup.add(t); return t; });
function updateRuler() {
  const b = boxAt(state.explode), s = b.getSize(V3()), [x, y, z] = rulerTags; rulerGroup.visible = state.ruler && !b.isEmpty();
  $('#bbox').textContent = b.isEmpty() ? 'nothing visible' : `${state.explode > 0.001 ? 'exploded ' : ''}${s.x.toFixed(1)} wide x ${s.z.toFixed(1)} deep x ${s.y.toFixed(1)} high mm`; if (!rulerGroup.visible) return;
  rulerBox.box.copy(b); const c = b.getCenter(V3());
  x.element.textContent = `${s.x.toFixed(2)} mm wide`; x.position.set(c.x, b.min.y, b.max.z); z.element.textContent = `${s.z.toFixed(2)} mm deep`; z.position.set(b.min.x, b.min.y, c.z); y.element.textContent = `${s.y.toFixed(2)} mm high`; y.position.set(b.min.x, c.y, b.min.z);
}

// ------------------------------------------------------------------ loop
function resize() {
  const w = host.clientWidth, h = host.clientHeight; if (!w || !h) return; renderer.setSize(w, h, false); labelRenderer.setSize(w, h); camera.aspect = w / h;
  const a = freeArea(), ox = Math.round(w / 2 - (a.l + a.r) / 2), oy = Math.round(h / 2 - (a.t + a.b) / 2); // keep the model centred in the free area
  if (ox || oy) camera.setViewOffset(w, h, ox, oy, w, h); else camera.clearViewOffset(); camera.updateProjectionMatrix(); invalidate();
}
new ResizeObserver(resize).observe(host); resize();
const clock = new THREE.Clock();
renderer.setAnimationLoop(() => {
  const rdt = Math.min(clock.getDelta(), 0.5), dt = Math.min(rdt, 0.05), exploding = Math.abs(state.explodeTarget - state.explode) > 1e-4, tweening = !!state.camTween;
  if (exploding) {
    let x = state.explode + (state.explodeTarget - state.explode) * (1 - Math.exp(-rdt * 7)); if (Math.abs(state.explodeTarget - x) < 0.002) x = state.explodeTarget; setExplode(x);
    if (x === state.explodeTarget && state.refit) { state.refit = false; frameView(viewDir().toArray()); }
  }
  if (state.camTween) { const w = state.camTween, k = Math.min(1, (performance.now() - w.start) / 700), s = k * k * (3 - 2 * k); camera.position.lerpVectors(w.p0, w.p1, s); controls.target.lerpVectors(w.t0, w.t1, s); if (k >= 1) state.camTween = null; }
  // spin with inertia, and stop where it stops. spinRate runs 0..1, each part has its own display speed
  let w = state.spinRate; if (state.spin) w += (1 - w) * (1 - Math.exp(-dt / 0.4)); else if (w > 0) w = Math.max(0, w - (0.6 * w * w + 0.2) * dt); state.spinRate = w;
  if (w > 0) for (const e of state.entries) if (e.rotor) e.rotor.rotation.z += (e.inst.spin.sign || 1) * (e.inst.spin.rps || 0.8) * 2 * Math.PI * w * dt;
  if (state.dirtyRuler || (state.ruler && w > 0)) { updateRuler(); state.dirtyRuler = false; }
  controls.update(); if (grid) grid.visible = camera.position.y > ground.position.y;
  if (photo.tick(camera, { moving: tweening, exploding, spinning: w > 0 })) labelRenderer.render(scene, camera); // draws only after a change, refines at rest, then stops
});

// ------------------------------------------------------------------ hook for the test scripts. ids or group names wherever "ids" appears; world mm
const model = window.__model = {
  ready: false, THREE, scene, camera, controls, renderer, photo, state, ground, partsRoot,
  parts: () => state.entries.map((e) => ({ id: e.id, group: e.inst.group, part: e.inst.part, label: e.inst.label, on: e.on, visible: e.group.visible, object: e.group, rotor: e.rotor || null, spin: e.inst.spin || null })),
  match(ids) { const l = [].concat(ids || []); return state.entries.filter((e) => l.includes(e.id) || l.includes(e.inst.group) || l.some((x) => x.endsWith('.*') && e.id.startsWith(x.slice(0, -1)))); },
  show(ids, only = false) { if (only) state.entries.forEach((e) => { e.on = false; }); model.match(ids).forEach((e) => { e.on = true; }); syncChecks(); },
  hide(ids) { model.match(ids).forEach((e) => { e.on = false; }); syncChecks(); },
  reset() { // the page as it opens, apart from camera, theme and quality
    state.selected = null; state.ruler = state.spin = false; state.spinRate = 0; state.labels = !!state.meta.labels && innerWidth >= 760; $('#tg-ruler').checked = $('#tg-spin').checked = false; $('#tg-labels').checked = state.labels; grid.material.visible = false; state.entries.forEach((e) => { if (e.rotor) e.rotor.rotation.z = 0; });
    explodeTo(0); setExplode(0); setMode('solid'); for (const v of state.meta.variants || []) setVariant(v.key, v.default ?? v.options[0].value); resetVisibility(); },
  isolate(id) { const e = state.byId.get(id); if (!e) throw new Error('no part ' + id); state.isolate = true; select(e); },
  select: (id) => select(id ? state.byId.get(id) || null : null), setMode, setVariant, get variants() { return state.meta.variants || []; },
  setExplode(pct) { explodeTo(pct / 100); setExplode(pct / 100); },
  setQuality: (q) => setQuality(q, false), setTheme(t) { if (t === 'light' || t === 'dark') document.documentElement.dataset.theme = t; else delete document.documentElement.dataset.theme; applyTheme(); },
  setView: (v, animate = false) => frameView(v, animate), needsRender: () => invalidate(true), applyTheme,
};
model.whenReady = main().then(() => { model.ready = true; return model; });
model.whenReady.catch((err) => { console.error(err); $('#load-text').textContent = err.message; $('#loading .lt').textContent = 'Load failed'; $('#loading').classList.add('error'); });
