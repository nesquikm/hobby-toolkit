// Pictures of a model from any side, and from the camera of a photo.
//   node shots.mjs <model> [--shots shots.json] [--out shots] [--only name,name] [--software]
// Without --shots: a standard set (hero, front, back, left, right, top, below, exploded, dark, page, phone).
// shots.json: a list of shots; every key but "name" is optional, an unknown key stops the script.
//   name        file name of the PNG
//   dir         look from this side: [x,y,z] or front back left right top below iso; fitted to the visible parts. Left = the object's own left. In top and below the front is at the top of the picture
//   eye, target camera and look-at point in world mm (+X = the object's LEFT, +Y up, +Z front). target alone moves the middle of a dir shot
//   up, fov     picture-up direction; vertical field of view in degrees. A shot written by fit-camera.py has eye, target, up, fov, width, height
//   ortho, size true = no perspective; size = visible height in mm (fitted when left out). For comparing with drawings
//   zoom        2 = twice as large
//   explode     0-100;   variant {"key": "value"};   show / hide [ids or groups];   isolate id
//   theme light | dark;  quality photo | fast;  bg "#ffffff" = plain background without floor;  mode solid | xray | wire (if the viewer has setMode)
//   width, height, dpr   default 1200 x 900, 1.   samples = length of the averaged still, 192 by default: take 1024 if a soft shadow on a pale flat face shows faint wedges;  refine false = one quick frame
//   page        true = the whole page with its panels, at width x height
// Each shot starts from a reset model. Exit 1: viewer/data is older than specs/ or assembly.mjs (then no picture is taken), a shot failed, shows no part or one flat colour, or the page printed errors.
import fs from 'node:fs'; import path from 'node:path'; import { cli, die, openModel, stage, viewerOf } from './lib.mjs';
const o = cli(import.meta.url, { '--shots': 'value', '--out': 'value', '--only': 'value', '--software': 'flag' }, { min: 1 }); viewerOf(o._[0]);
const KEYS = 'name dir eye target up fov ortho size zoom explode variant show hide isolate theme quality bg mode width height dpr samples refine page'.split(' ');
const SIDES = { front: [0, 0, 1], back: [0, 0, -1], left: [1, 0, 0], right: [-1, 0, 0], top: [0, 1, 0], below: [0, -1, 0], iso: [-0.5, 0.32, 0.8] }; SIDES.rear = SIDES.back; SIDES.bottom = SIDES.below;
const STANDARD = [{ name: 'hero', dir: 'iso', dpr: 2 }, ...['front', 'back', 'left', 'right', 'top', 'below'].map((n) => ({ name: n, dir: n })), { name: 'exploded', dir: 'iso', explode: 100 }, { name: 'dark', dir: 'iso', theme: 'dark' },
  { name: 'page', page: true, width: 1400, height: 900 }, { name: 'phone', page: true, width: 390, height: 844 }];
let shots = STANDARD; if (o.shots) { try { shots = JSON.parse(fs.readFileSync(o.shots, 'utf8')); } catch (e) { die(`${o.shots}: ${e.message}`); } }
if (!Array.isArray(shots) || !shots.length) die('shots.json must be a list of shots');
const names = new Set(); for (const s of shots) {
  if (!s.name || !/^[\w.-]+$/.test(s.name) || names.has(s.name)) die(`every shot needs its own simple name (letters, digits, - _ .): ${JSON.stringify(s)}`); names.add(s.name);
  const bad = Object.keys(s).filter((k) => !KEYS.includes(k)); if (bad.length) die(`shot ${s.name}: unknown key ${bad.join(', ')}; known: ${KEYS.join(' ')}`);
  if (typeof s.dir === 'string') s.dir = SIDES[s.dir] || die(`shot ${s.name}: dir "${s.dir}" is not one of ${Object.keys(SIDES).join(' ')}`);
  for (const k of ['dir', 'eye', 'target', 'up']) if (s[k] && !(Array.isArray(s[k]) && s[k].length === 3 && s[k].every(Number.isFinite))) die(`shot ${s.name}: ${k} must be [x, y, z]`);
}
if (o.only) { const l = o.only.split(','); shots = shots.filter((s) => l.includes(s.name)); if (shots.length < l.length) die('--only: no such shot: ' + l.filter((n) => !names.has(n))); }
const out = path.resolve(o.out || 'shots'); fs.mkdirSync(out, { recursive: true });
const m = await openModel(o._[0], { software: o.software }); let page = m.page, fail = 0, dirty = false;
for (const s of shots) { const t0 = Date.now(), file = path.join(out, s.name + '.png');
  try {
    if (dirty) { await page.context().close(); ({ page } = await m.more({ dpr: 1 })); dirty = false; } // variants and page size have no way back but a fresh page
    if (s.page) { await page.context().close(); ({ page } = await m.more({ dpr: s.dpr || 1, size: [s.width || 1400, s.height || 900] })); } if (s.variant || s.page) dirty = true; // opened at its size, as a phone would
    await stage(page, s); await page.evaluate(LOOK, s); let wrong = '';
    if (s.page) { await page.evaluate(({ dir, eye, target, fov }) => { const Q = window.__model; if (eye) { Q.camera.position.set(...eye); Q.controls.target.set(...(target || [0, 0, 0])); if (fov) Q.camera.fov = fov; Q.camera.updateProjectionMatrix(); Q.controls.update(); } else if (dir) Q.setView(dir); Q.needsRender(); }, s);
      await page.waitForTimeout(700); if (s.refine !== false) await page.waitForFunction(() => window.__model.photo.refined, null, { timeout: 60000 }); await page.screenshot({ path: file }); }
    else { const r = await page.evaluate(RENDER, s); fs.writeFileSync(file, Buffer.from(r.png.split(',')[1], 'base64')); wrong = r.wrong; }
    if (wrong) { fail++; console.log(`FAIL ${s.name}: ${wrong}  ${file}`); } else console.log(`ok   ${s.name}  ${Date.now() - t0} ms  ${file}`);
  } catch (e) { fail++; dirty = true; console.log(`FAIL ${s.name}: ${e.message.split('\n')[0]}`); } }
await m.close(); const log = [...new Set(m.log)]; if (log.length) console.log('the page printed:\n' + log.map((l) => '  !! ' + l).join('\n'));
process.exit(fail || log.length ? 1 : 0);

async function LOOK(s) { const Q = window.__model, t = s.theme || 'light', h = document.documentElement; if (h.dataset.theme !== t) { h.dataset.theme = t; Q.applyTheme?.(); await window.__m3d.settle(); }
  if (Q.setMode) Q.setMode(s.mode || 'solid'); else if (s.mode) throw new Error('this viewer has no setMode'); Q.setQuality(s.quality || 'photo'); }

function RENDER(s) { // through the viewer's own pipeline, with an own camera and size, no labels or panels
  const Q = window.__model, T = Q.THREE, r = Q.renderer, V = (a) => new T.Vector3(...a), w = s.width || 1200, h = s.height || 900, fov = s.fov || Q.camera.fov; Q.scene.updateMatrixWorld(true);
  const pts = [], box = new T.Box3(), v = new T.Vector3(); // exact vertices of what is visible, thinned out
  for (const p of Q.parts()) window.__m3d.meshes(p.object, (m, M) => { const a = m.geometry.attributes.position, st = Math.max(1, Math.floor(a.count / 3000)); for (let i = 0; i < a.count; i += st) { v.fromBufferAttribute(a, i).applyMatrix4(M); pts.push(v.x, v.y, v.z); box.expandByPoint(v); } });
  if (!pts.length) throw new Error('nothing is visible');
  let target = s.target ? V(s.target) : box.getCenter(new T.Vector3()), eye = s.eye && V(s.eye), size = s.size; const d = eye ? eye.clone().sub(target).normalize() : V(s.dir || [-0.5, 0.32, 0.8]).normalize();
  const up = s.up ? V(s.up) : Math.abs(d.y) > 0.98 ? new T.Vector3(0, 0, 1) : new T.Vector3(0, 1, 0), right = new T.Vector3().crossVectors(up, d).normalize(), cu = new T.Vector3().crossVectors(d, right);
  const ty = Math.tan(fov * Math.PI / 360), tx = ty * w / h; let dist = 1, hh = 0;
  for (let i = 0; i < pts.length; i += 3) { v.set(pts[i], pts[i + 1], pts[i + 2]).sub(target); const x = Math.abs(v.dot(right)) * 1.06, y = Math.abs(v.dot(cu)) * 1.06, z = v.dot(d); dist = Math.max(dist, z + x / tx, z + y / ty); hh = Math.max(hh, y, x * h / w); }
  const reach = box.getSize(new T.Vector3()).length(); if (!eye) eye = target.clone().addScaledVector(d, s.ortho ? reach * 3 : dist / (s.zoom || 1)); else if (s.zoom && !s.ortho) eye = target.clone().addScaledVector(d, eye.distanceTo(target) / s.zoom);
  size ||= 2 * hh / (s.zoom || 1); const far = eye.distanceTo(target) + reach * 20;
  const cam = s.ortho ? new T.OrthographicCamera(-size * w / h / 2, size * w / h / 2, size / 2, -size / 2, 0.1, far) : new T.PerspectiveCamera(fov, w / h, Math.max(0.1, eye.distanceTo(target) / 500), far);
  cam.up.copy(up); cam.position.copy(eye); cam.lookAt(target); cam.updateProjectionMatrix(); cam.updateMatrixWorld();
  const G = Q.ground || Q.photo.ground, gv = G?.visible, grid = Q.grid, rv = grid?.visible, pr = r.getPixelRatio(), z = r.getSize(new T.Vector2());
  if (eye.y < (G?.position.y ?? -1e9)) { if (G) G.visible = false; if (grid) grid.visible = false; } // from below, look through the floor
  r.setPixelRatio(s.dpr || 1); r.setSize(w, h, false); if (s.bg) Q.photo.setBackdrop(s.bg); Q.photo.markShadowDirty?.();
  try { if (s.refine === false || s.quality === 'fast') Q.photo.renderFrame(cam, true); else Q.photo.renderRefined(cam, { samples: s.samples, focus: eye.distanceTo(target) });
    const png = r.domElement.toDataURL('image/png'), c = document.createElement('canvas'); c.width = c.height = 64; const x = c.getContext('2d'); x.drawImage(r.domElement, 0, 0, 64, 64); const D = x.getImageData(0, 0, 64, 64).data; let lo = 255, hi = 0; for (let i = 0; i < D.length; i++) if (i % 4 < 3) { lo = Math.min(lo, D[i]); hi = Math.max(hi, D[i]); }
    let seen = 0; for (let i = 0; i < pts.length; i += 3) { v.set(pts[i], pts[i + 1], pts[i + 2]).project(cam); if (Math.abs(v.x) < 1 && Math.abs(v.y) < 1 && Math.abs(v.z) < 1) seen++; }
    return { png, wrong: hi - lo < 4 ? 'the picture is one flat colour' : seen ? '' : 'no part is in view' };
  } finally { if (s.bg) Q.photo.setBackdrop(null); r.setPixelRatio(pr); r.setSize(z.x, z.y, false); if (G) G.visible = gv; if (grid) grid.visible = rv; Q.needsRender(); }
}
