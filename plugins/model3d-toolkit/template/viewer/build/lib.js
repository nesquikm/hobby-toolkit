// Helpers for the part builders. Everything is in millimetres in the part's own frame, z up.
// Every builder returns a Group or Mesh. Its materials must be Standard or Physical (the selection tints their emissive colour).
// Positions are BAKED into the geometry: a mesh made here sits at (0, 0, 0), so its .geometry can be merged without losing an offset.
import * as THREE from 'three';
import { mergeGeometries, toCreasedNormals } from 'three/addons/utils/BufferGeometryUtils.js';
import { RoundedBoxGeometry } from 'three/addons/geometries/RoundedBoxGeometry.js';
export { THREE, toCreasedNormals };

export const V2 = (x, y) => new THREE.Vector2(x, y);
export const V3 = (x, y, z) => new THREE.Vector3(x, y, z);
// repeatable random numbers: a model must look the same on every load
export const rng = (seed) => () => (seed = (seed * 16807) % 2147483647) / 2147483647;

// dims(spec).width = value of the dimension named "width". A wrong name stops the page instead of building with NaN.
export const dims = (spec) => new Proxy(Object.fromEntries((spec.dims || []).map((d) => [d.name, d.value])), {
  get(t, k) { if (!(k in t)) throw new Error(`spec "${spec.name}" has no dimension "${String(k)}"`); return t[k]; } });

// ------------------------------------------------------------------ canvas textures
export function canvasTex(w, h, draw, srgb = true) {
  const c = document.createElement('canvas'); c.width = w; c.height = h;
  draw(c.getContext('2d', { willReadFrequently: true }), w, h);
  const t = new THREE.CanvasTexture(c);
  if (srgb) t.colorSpace = THREE.SRGBColorSpace;
  t.anisotropy = 16;
  return t;
}
const cache = new Map();
export const once = (key, make) => { if (!cache.has(key)) cache.set(key, make()); return cache.get(key); };

// tileable value noise, n x n values 0..1, `cells` lattice cells per side
export function noiseField(n, cells, octaves, seed) {
  const out = new Float32Array(n * n); let amp = 1, sum = 0;
  for (let o = 0; o < octaves; o++) {
    const c = cells << o, r = rng(seed + o * 7919), lat = new Float32Array(c * c).map(() => r());
    for (let y = 0; y < n; y++) for (let x = 0; x < n; x++) {
      const fx = x / n * c, fy = y / n * c, ix = fx | 0, iy = fy | 0, u = fx - ix, v = fy - iy;
      const a = u * u * (3 - 2 * u), b = v * v * (3 - 2 * v), x1 = (ix + 1) % c, y1 = (iy + 1) % c;
      out[y * n + x] += amp * ((lat[iy * c + ix] * (1 - a) + lat[iy * c + x1] * a) * (1 - b) + (lat[y1 * c + ix] * (1 - a) + lat[y1 * c + x1] * a) * b);
    }
    sum += amp; amp *= 0.6;
  }
  for (let i = 0; i < out.length; i++) out[i] /= sum;
  return out;
}
function greyTex(n, f) { return canvasTex(n, n, (g) => { const im = g.createImageData(n, n); for (let i = 0; i < n * n; i++) { const v = Math.max(0, Math.min(255, f(i) * 255)); im.data.set([v, v, v, 255], i * 4); } g.putImageData(im, 0, 0); }, false); }
// fine spark-eroded mould grain (bump) - one tile is `mm` wide when the uv is in millimetres
export const grainTex = (mm = 3, seed = 5) => once('grain' + mm + seed, () => {
  const a = noiseField(256, 64, 2, seed), b = noiseField(256, 24, 2, seed + 3), t = greyTex(256, (i) => 0.25 + 0.5 * a[i] * 0.7 + 0.35 * b[i]);
  t.wrapS = t.wrapT = THREE.RepeatWrapping; t.repeat.set(1 / mm, 1 / mm); return t;
});
// slow roughness variation (handling marks, uneven coating)
export const smudgeTex = (mm = 14, lo = 0.75, hi = 1) => once('smudge' + mm + lo + hi, () => {
  const a = noiseField(256, 5, 4, 77), t = greyTex(256, (i) => lo + (hi - lo) * a[i]);
  t.wrapS = t.wrapT = THREE.RepeatWrapping; t.repeat.set(1 / mm, 1 / mm); return t;
});

// ------------------------------------------------------------------ geometry
export function mesh(geo, mat) { const m = new THREE.Mesh(geo, mat); m.castShadow = true; m.receiveShadow = true; return m; }
export function group(...c) { const g = new THREE.Group(); for (const x of c.flat(3)) if (x) g.add(x); return g; }
// show an object only for these variant values, e.g. when({ finish: 'graphite' }, mesh)
export const when = (cond, o) => { o.userData.when = cond; return o; };
export function merge(...geos) { // one list or several geometries. position + normal + uv (+ colour if every part has it), non-indexed
  const list = geos.flat(3).filter(Boolean).map((g) => { const q = g.index ? g.toNonIndexed() : g;
    const o = new THREE.BufferGeometry(); o.setAttribute('position', q.attributes.position); o.setAttribute('normal', q.attributes.normal);
    o.setAttribute('uv', q.attributes.uv || new THREE.Float32BufferAttribute(new Float32Array(q.attributes.position.count * 2), 2));
    for (const k of ['color', 'tangent']) if (q.attributes[k]) o.setAttribute(k, q.attributes[k]); return o; });
  return mergeGeometries(list);
}
export function paint(geo, hex) { // constant vertex colour
  const c = new THREE.Color(hex), n = geo.attributes.position.count, a = new Float32Array(n * 3);
  for (let i = 0; i < n; i++) { a[i * 3] = c.r; a[i * 3 + 1] = c.g; a[i * 3 + 2] = c.b; }
  geo.setAttribute('color', new THREE.BufferAttribute(a, 3)); return geo;
}
export function mmUV(geo) { // box-projected uv in millimetres, for the grain textures
  const q = geo.index ? geo.toNonIndexed() : geo, p = q.attributes.position, n = q.attributes.normal, uv = new Float32Array(p.count * 2);
  for (let i = 0; i < p.count; i++) {
    const t = i - (i % 3), nx = Math.abs(n.getX(t) + n.getX(t + 1) + n.getX(t + 2)), ny = Math.abs(n.getY(t) + n.getY(t + 1) + n.getY(t + 2)), nz = Math.abs(n.getZ(t) + n.getZ(t + 1) + n.getZ(t + 2));
    const x = p.getX(i), y = p.getY(i), z = p.getZ(i);
    if (nz >= nx && nz >= ny) { uv[i * 2] = x; uv[i * 2 + 1] = y; } else if (nx >= ny) { uv[i * 2] = y; uv[i * 2 + 1] = z; } else { uv[i * 2] = x; uv[i * 2 + 1] = z; }
  }
  q.setAttribute('uv', new THREE.BufferAttribute(uv, 2)); return q;
}
// rounded box from ranges [x0, x1], [y0, y1], [z0, z1]
export function rbox(x, y, z, r = 0.1, seg = 2) {
  const w = x[1] - x[0], d = y[1] - y[0], h = z[1] - z[0], g = new RoundedBoxGeometry(w, d, h, seg, Math.min(r, w / 2.01, d / 2.01, h / 2.01));
  g.translate((x[0] + x[1]) / 2, (y[0] + y[1]) / 2, (z[0] + z[1]) / 2); return g;
}
export function bbox(x, y, z) { // plain box from ranges
  const g = new THREE.BoxGeometry(x[1] - x[0], y[1] - y[0], z[1] - z[0]); g.translate((x[0] + x[1]) / 2, (y[0] + y[1]) / 2, (z[0] + z[1]) / 2); return g;
}
export function cbox(cx, cy, w, d, z0, z1, rot = 0, r = 0) { // box at a centre, turned by rot degrees about z
  const g = r ? rbox([-w / 2, w / 2], [-d / 2, d / 2], [z0, z1], r, 1) : bbox([-w / 2, w / 2], [-d / 2, d / 2], [z0, z1]);
  if (rot) g.rotateZ(rot * Math.PI / 180); g.translate(cx, cy, 0); return g;
}
export function cylZ(r0, r1, z0, z1, x = 0, y = 0, seg = 32, open = false) { // radius r0 at z0, r1 at z1
  const g = new THREE.CylinderGeometry(r1, r0, z1 - z0, seg, 1, open); g.rotateX(Math.PI / 2); g.translate(x, y, (z0 + z1) / 2); return g;
}
export function tangents(geo) { // circumferential, for turned metal: material.anisotropy then smears the highlight across the grooves
  const p = geo.attributes.position, t = new Float32Array(p.count * 4); for (let i = 0; i < p.count; i++) { const r = Math.hypot(p.getX(i), p.getY(i)); t.set(r > 1e-6 ? [-p.getY(i) / r, p.getX(i) / r, 0, 1] : [1, 0, 0, 1], i * 4); } // a zero vector would turn the triangle black
  geo.setAttribute('tangent', new THREE.BufferAttribute(t, 4)); return geo;
}
// lathe about z. pts [r, z] run counter-clockwise in the (r, z) half plane (outer wall upward), so normals point outward.
// A corner sharper than `crease` degrees stays hard: its point is doubled.
export function latheZ(pts, seg = 96, crease = 25, a0 = 0, a1 = Math.PI * 2) {
  const pos = [], nor = [], uv = [], idx = []; let len = 0; const L = pts.map((p, i) => (i ? (len += Math.hypot(p[0] - pts[i - 1][0], p[1] - pts[i - 1][1])) : 0));
  const sn = []; for (let i = 0; i + 1 < pts.length; i++) { const dr = pts[i + 1][0] - pts[i][0], dz = pts[i + 1][1] - pts[i][1], l = Math.hypot(dr, dz) || 1; sn.push([dz / l, -dr / l]); }
  const rows = []; // [r, z, nr, nz, v]
  for (let i = 0; i + 1 < pts.length; i++) {
    const end = (k, other) => { if (other < 0 || other >= sn.length) return sn[k]; const c = sn[k][0] * sn[other][0] + sn[k][1] * sn[other][1]; if (c < Math.cos(crease * Math.PI / 180)) return sn[k];
      const a = sn[k][0] + sn[other][0], b = sn[k][1] + sn[other][1], l = Math.hypot(a, b); return [a / l, b / l]; };
    const n0 = end(i, i - 1), n1 = end(i, i + 1);
    rows.push([[...pts[i], ...n0, L[i]], [...pts[i + 1], ...n1, L[i + 1]]]);
  }
  for (const [p, q] of rows) { const b = pos.length / 3;
    for (let k = 0; k <= seg; k++) { const a = a0 + (a1 - a0) * k / seg, c = Math.cos(a), s = Math.sin(a);
      for (const e of [p, q]) { pos.push(e[0] * c, e[0] * s, e[1]); nor.push(e[2] * c, e[2] * s, e[3]); uv.push(k / seg, e[4] / len); } }
    for (let k = 0; k < seg; k++) { const i = b + k * 2; idx.push(i, i + 2, i + 1, i + 1, i + 2, i + 3); } }
  const g = new THREE.BufferGeometry(); g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3)); g.setAttribute('normal', new THREE.Float32BufferAttribute(nor, 3));
  g.setAttribute('uv', new THREE.Float32BufferAttribute(uv, 2)); g.setIndex(idx); return g;
}
// ---- outlines are closed lists of [x, y], without repeating the first point: outer counter-clockwise, holes clockwise.
export const circle = (r, x = 0, y = 0, n = 64) => Array.from({ length: n }, (_, i) => { const a = i / n * Math.PI * 2; return [x + r * Math.cos(a), y + r * Math.sin(a)]; });
export function rrect(w, h, r, x = 0, y = 0, n = 12) { // rounded rectangle about (x, y); r = h / 2 gives a slot
  r = Math.min(r, w / 2 - 1e-4, h / 2 - 1e-4); const p = [];
  [[1, -1, -90], [1, 1, 0], [-1, 1, 90], [-1, -1, 180]].forEach(([sx, sy, a0]) => { for (let i = 0; i <= n; i++) { const a = (a0 + 90 * i / n) * Math.PI / 180; p.push([x + sx * (w / 2 - r) + r * Math.cos(a), y + sy * (h / 2 - r) + r * Math.sin(a)]); } });
  return p.filter((q, i) => { const o = p.at(i - 1); return Math.hypot(q[0] - o[0], q[1] - o[1]) > 1e-3; }); // a slot has no straight ends
}
const area = (p) => p.reduce((s, a, i) => { const b = p[(i + 1) % p.length]; return s + a[0] * b[1] - b[0] * a[1]; }, 0) / 2;
const turn = (p, ccw) => (area(p) > 0) === ccw ? p : [...p].reverse();
// move an outline to its left by d: into the material, for an outer outline as well as for a hole. The number of points stays the same.
// Where d is larger than the radius of a corner, the round is used up and its points meet in one sharp corner.
export function inset(p, d, full = 1) {
  if (!d) return p; const n = p.length;
  const out = p.map((q, i) => { const a = p[(i + n - 1) % n], b = p[(i + 1) % n], u = [q[0] - a[0], q[1] - a[1]], v = [b[0] - q[0], b[1] - q[1]], lu = Math.hypot(...u) || 1, lv = Math.hypot(...v) || 1;
    const nx = -u[1] / lu - v[1] / lv, ny = u[0] / lu + v[0] / lv, k = 2 * d / Math.max(0.5, nx * nx + ny * ny); return [q[0] + nx * k, q[1] + ny * k]; });
  const E = p.map((q, i) => { const b = p[(i + 1) % n], l = Math.hypot(b[0] - q[0], b[1] - q[1]); return l > 1e-9 ? [(b[0] - q[0]) / l, (b[1] - q[1]) / l] : null; }), live = E.map(Boolean);
  for (let first = true; ; first = false) { // an edge that now runs backwards is used up: the lines beside it are joined where they cross
    let gone = first ? live.filter((x) => !x).length : 0; for (let i = 0; i < n; i++) if (live[i]) { const a = out[i], b = out[(i + 1) % n]; if ((b[0] - a[0]) * E[i][0] + (b[1] - a[1]) * E[i][1] < -1e-6) { live[i] = false; gone++; } }
    if (!gone) return out; if (live.filter(Boolean).length < 3) { // nothing left. A fully round end may miss its centre by a hair, because a circle has corners here: stop just before it
      const next = { 1: 0.995, 0.995: 0.98, 0.98: 0.95 }[full]; if (next) return inset(p, d / full * next, next); throw new Error(`an edge radius or inset of ${(Math.abs(d) / full).toFixed(3)} mm is more than this outline has room for: use a smaller one`); }
    for (let i = 0; i < n; i++) if (!(live[i] && live[(i + n - 1) % n])) { let a = (i + n - 1) % n, b = i; while (!live[a]) a = (a + n - 1) % n; while (!live[b]) b = (b + 1) % n; // point i lies between the edges i - 1 and i
      const [u, v] = [E[a], E[b]], A = [p[a][0] - u[1] * d, p[a][1] + u[0] * d], B = [p[b][0] - v[1] * d, p[b][1] + v[0] * d], x = u[0] * v[1] - u[1] * v[0], t = Math.abs(x) > 1e-6 ? ((B[0] - A[0]) * v[1] - (B[1] - A[1]) * v[0]) / x : null;
      out[i] = t === null ? [(A[0] + B[0]) / 2, (A[1] + B[1]) / 2] : [A[0] + u[0] * t, A[1] + u[1] * t]; } }
}
// quarter round from (inset 0, z) to (inset r, z + dir * r), as steps [inset, z, outward part of the normal, z part of the normal]
const round = (r, z, dir, seg) => Array.from({ length: seg + 1 }, (_, i) => { const a = i / seg * Math.PI / 2, c = Math.cos(a), s = Math.sin(a); return [r * (1 - c), z + dir * r * s, c, dir * s]; });
class Skin { // triangles with exact normals: averaged ones would shade a flat face with holes like crumpled paper
  constructor() { this.pos = []; this.nor = []; }
  wall(loop, steps, crease = 30) { // a face to the right of the outline's direction; steps with rising z. A corner sharper than crease degrees stays hard
    const n = loop.length, L = steps.map(([d, z]) => inset(loop, d).map((q) => [q[0], q[1], z])), lim = Math.cos(crease * Math.PI / 180);
    const e = loop.map((a, k) => { const b = loop[(k + 1) % n], l = Math.hypot(b[0] - a[0], b[1] - a[1]) || 1; return [(b[1] - a[1]) / l, (a[0] - b[0]) / l]; });
    const mix = (a, b) => { if (a[0] * b[0] + a[1] * b[1] < lim) return a; const x = a[0] + b[0], y = a[1] + b[1], l = Math.hypot(x, y); return [x / l, y / l]; }, first = e.map((a, k) => mix(a, e[(k + n - 1) % n])), last = e.map((a, k) => mix(a, e[(k + 1) % n]));
    const N = (q, [, , r = 1, z = 0]) => [q[0] * r, q[1] * r, z];
    for (let i = 0; i + 1 < L.length; i++) for (let k = 0; k < n; k++) { const j = (k + 1) % n, [s, t] = [steps[i], steps[i + 1]], a = first[k], b = last[k];
      this.pos.push(...L[i][k], ...L[i][j], ...L[i + 1][j], ...L[i][k], ...L[i + 1][j], ...L[i + 1][k]); this.nor.push(...N(a, s), ...N(b, s), ...N(b, t), ...N(a, s), ...N(b, t), ...N(a, t)); }
  }
  cap(outer, holes, z, up) {
    const one = (l) => l.filter((q, i) => { const p = l.at(i - 1); return Math.hypot(q[0] - p[0], q[1] - p[1]) > 1e-4; }); // points on one spot make the triangulation cover holes
    outer = one(outer); holes = holes.map(one).filter((h) => h.length > 2); if (outer.length < 3) return; // a dome that ends in a point has no cap
    const v = (l) => l.map((q) => V2(...q)), all = [outer, ...holes].flat(), T = THREE.ShapeUtils.triangulateShape(v(outer), holes.map(v)), sum = (n, l) => n + Math.abs(area(l)), want = Math.abs(area(outer)) - holes.reduce(sum, 0), is = T.reduce((n, t) => sum(n, t.map((i) => all[i])), 0);
    if (Math.abs(is - want) > 1e-3 + 1e-5 * Math.abs(want)) throw new Error(`a face with ${holes.length} hole(s) cannot be closed: ${is.toFixed(2)} mm2 of triangles for ${want.toFixed(2)} mm2. Do holes touch each other or the edge, or does the outline cross itself?`);
    for (const [a, b, c] of T) for (const i of up ? [a, b, c] : [a, c, b]) { this.pos.push(all[i][0], all[i][1], z); this.nor.push(0, 0, up ? 1 : -1); }
  }
  done() { const g = new THREE.BufferGeometry(); g.setAttribute('position', new THREE.Float32BufferAttribute(this.pos, 3)); g.setAttribute('normal', new THREE.Float32BufferAttribute(this.nor, 3)); return mmUV(g); }
}
// solid plate from z0 to z1. bevel (mm, or [bottom, top]) is rounded and eats into outline and height, so the outside sizes stay exact.
// (three's ExtrudeGeometry with a negative bevelOffset tears caps that have holes.)
export function plate(outer, holes, z0, z1, bevel = 0, holeBevel = bevel, seg = 3) {
  const B = (b) => [].concat(b, b), s = new Skin(), loops = [turn(outer, true), ...holes.map((h) => turn(h, false))], bev = (i) => B(i ? holeBevel : bevel);
  loops.forEach((l, i) => { const [b0, b1] = bev(i); s.wall(l, [...(b0 ? round(b0, z0 + b0, -1, seg).reverse() : [[0, z0]]), ...(b1 ? round(b1, z1 - b1, 1, seg) : [[0, z1]])]); });
  for (const e of [0, 1]) { const L = loops.map((l, i) => inset(l, bev(i)[e])); s.cap(L[0], L.slice(1), e ? z1 : z0, !!e); }
  return s.done();
}
// open box, one half of an enclosure: rim at z 0, closed face at z = depth. wall = thickness, edge = radius round the face,
// lip = small round along the rim (two halves together show it as the seam), holes = outlines in the face, holeEdge = their radius.
export function shell(outer, { depth, wall, edge, lip = 0, holes = [], holeEdge = 0, seg = 10 }) {
  const s = new Skin(), o = turn(outer, true), i = inset(o, wall), H = holes.map((h) => turn(h, false)), r = Math.max(0.01, edge - wall);
  s.wall(o, [...(lip ? round(lip, lip, -1, 3).reverse() : [[0, 0]]), ...round(edge, depth - edge, 1, seg)]); // outside
  s.cap(inset(o, edge), H.map((h) => inset(h, holeEdge)), depth, true);
  s.wall([...i].reverse(), [[0, 0], ...round(r, depth - wall - r, 1, seg).map(([d, z, a, b]) => [-d, z, a, -b])]);  // inside
  s.cap(inset(i, r), H, depth - wall, false);
  s.cap(inset(o, lip), [turn(i, false)], 0, false);                                                           // rim
  for (const h of H) s.wall(h, [[0, depth - wall], ...(holeEdge ? round(holeEdge, depth - holeEdge, 1, 3) : [[0, depth]])]);
  return s.done();
}
export const alongX = (g) => g.applyMatrix4(new THREE.Matrix4().set(0, 0, 1, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 1)); // shape (y, z) extruded along x
export const alongY = (g) => g.applyMatrix4(new THREE.Matrix4().set(0, 1, 0, 0, 0, 0, 1, 0, 1, 0, 0, 0, 0, 0, 0, 1)); // shape (z, x) extruded along y

// round tube along points [[x, y, z], ...]
export function tube(pts, r, { seg = 0, radial = 12, caps = true, spaced = true } = {}) {
  const curve = pts.length > 2 ? new THREE.CatmullRomCurve3(pts.map((p) => V3(...p)), false, 'centripetal') : new THREE.LineCurve3(V3(...pts[0]), V3(...pts[1]));
  const n = seg || Math.max(8, Math.ceil(curve.getLength() / Math.max(0.35, r * 0.7)));
  return sweep(Array.from({ length: n + 1 }, (_, i) => spaced ? curve.getPointAt(i / n) : curve.getPoint(i / n)), r, radial, caps);
}
// sweep a circle (radius number or function of t) along Vector3 points with parallel-transport frames; uv = (length mm, angle 0..1)
export function sweep(P, rad, radial = 12, caps = true, close = false) {
  const n = P.length, pos = [], nor = [], uv = [], idx = [], R = (i) => typeof rad === 'function' ? rad(i / (n - 1)) : rad;
  const T = P.map((p, i) => P[close ? (i + 1) % n : Math.min(i + 1, n - 1)].clone().sub(P[close ? (i - 1 + n) % n : Math.max(i - 1, 0)]).normalize());
  let N = Math.abs(T[0].z) < 0.9 ? V3(0, 0, 1) : V3(1, 0, 0); N.addScaledVector(T[0], -N.dot(T[0])).normalize(); let len = 0; const F = [];
  for (let i = 0; i < n; i++) { if (i) { len += P[i].distanceTo(P[i - 1]); N = N.clone().addScaledVector(T[i], -N.dot(T[i])).normalize(); } F.push([N, T[i].clone().cross(N), len]); }
  const m = close ? n + 1 : n;
  for (let j = 0; j < m; j++) { const i = j % n, [A, B] = F[i], r = R(i), dr = i && i < n - 1 ? (R(i + 1) - R(i - 1)) / (P[i + 1].distanceTo(P[i - 1]) || 1) : 0;
    for (let k = 0; k <= radial; k++) { const a = k / radial * Math.PI * 2, c = Math.cos(a), s = Math.sin(a), d = V3(0, 0, 0).addScaledVector(A, c).addScaledVector(B, s), q = d.clone().addScaledVector(T[i], -dr).normalize();
      pos.push(P[i].x + d.x * r, P[i].y + d.y * r, P[i].z + d.z * r); nor.push(q.x, q.y, q.z); uv.push(F[i][2], k / radial); } }
  const w = radial + 1; for (let i = 0; i + 1 < m; i++) for (let k = 0; k < radial; k++) { const a = i * w + k; idx.push(a, a + 1, a + w, a + 1, a + w + 1, a + w); }
  if (caps && !close) for (const [i, s] of [[0, -1], [n - 1, 1]]) { const b = pos.length / 3; pos.push(P[i].x, P[i].y, P[i].z); nor.push(T[i].x * s, T[i].y * s, T[i].z * s); uv.push(F[i][2], 0);
    for (let k = 0; k <= radial; k++) { const j = i * w + k; pos.push(pos[j * 3], pos[j * 3 + 1], pos[j * 3 + 2]); nor.push(T[i].x * s, T[i].y * s, T[i].z * s); uv.push(F[i][2], k / radial); }
    for (let k = 0; k < radial; k++) s > 0 ? idx.push(b, b + 1 + k, b + 2 + k) : idx.push(b, b + 2 + k, b + 1 + k); }
  const g = new THREE.BufferGeometry(); g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3)); g.setAttribute('normal', new THREE.Float32BufferAttribute(nor, 3)); g.setAttribute('uv', new THREE.Float32BufferAttribute(uv, 2)); g.setIndex(idx); return g;
}
// loft a list of closed rings (same point count, [x, y, z]); ends are fanned shut
export function loft(rings, crease = 40, caps = [true, true], flip = false) {
  const pos = [], tri = (a, b, c) => flip ? pos.push(...a, ...c, ...b) : pos.push(...a, ...b, ...c), n = rings[0].length;
  for (let i = 0; i + 1 < rings.length; i++) for (let k = 0; k < n; k++) { const a = rings[i][k], b = rings[i][(k + 1) % n], c = rings[i + 1][k], d = rings[i + 1][(k + 1) % n]; tri(a, b, d); tri(a, d, c); }
  const fan = (r, s) => { const m = [0, 1, 2].map((j) => r.reduce((t, p) => t + p[j], 0) / n); for (let k = 0; k < n; k++) s ? tri(m, r[k], r[(k + 1) % n]) : tri(m, r[(k + 1) % n], r[k]); };
  if (caps[0]) fan(rings[0], false); if (caps[1]) fan(rings[rings.length - 1], true);
  const g = new THREE.BufferGeometry(); g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3)); g.computeVertexNormals(); return toCreasedNormals(g, crease * Math.PI / 180);
}
// ------------------------------------------------------------------ see-through plastic and glass
// Alpha blending normally fades the highlight together with the body. Here only the body is faded; the reflection stays at full
// strength and also covers what is behind it, as on real clear plastic. Alpha comes from opacity x vertex alpha (4-component colour).
// rim, rimPow: how much denser the body gets toward grazing view, and how fast.
export function clearMat(o, { rim = 0.25, rimPow = 2.5, tag = 'clear', fresnel = 1 } = {}) {
  const m = new THREE.MeshPhysicalMaterial({ transparent: true, depthWrite: false, premultipliedAlpha: true, ...o });
  m.blending = THREE.CustomBlending; m.blendSrc = THREE.OneFactor; m.blendDst = THREE.OneMinusSrcAlphaFactor; m.blendEquation = THREE.AddEquation;
  m.onBeforeCompile = function (sh) {
    sh.uniforms.clFade = (this.userData.clFade ??= { value: 1 }); sh.fragmentShader = sh.fragmentShader.replace('#include <common>', '#include <common>\nuniform float clFade;'); // x-ray: the viewer turns the whole surface down, reflection included
    const a = '#include <opaque_fragment>', b = '#include <premultiplied_alpha_fragment>';
    if (!sh.fragmentShader.includes(a) || !sh.fragmentShader.includes(b)) throw new Error('clearMat: hook not found');
    sh.fragmentShader = sh.fragmentShader.replace(a, `
  { float ndv = saturate(abs(dot(geometryNormal, geometryViewDir)));
    float F = 0.04 + 0.96 * pow(1.0 - ndv, 5.0), body = clamp(diffuseColor.a + ${rim.toFixed(3)} * pow(1.0 - ndv, ${rimPow.toFixed(2)}), 0.0, 1.0);
    vec3 spec = max(outgoingLight - totalDiffuse, vec3(0.0)) * mix(1.0, ${fresnel.toFixed(2)}, pow(1.0 - ndv, 2.0));
    gl_FragColor = vec4(totalDiffuse * body + spec, clamp(body + F * (1.0 - body), 0.0, 1.0)) * clFade; }`).replace(b, '');
  };
  m.customProgramCacheKey = () => tag + rim.toFixed(3) + rimPow + fresnel;
  return m;
}
// shadow of a see-through part: only a share of the texels block light (the refined still averages the pattern away)
export const ditherDepth = (keep) => once('dither' + keep, () => { const m = new THREE.MeshDepthMaterial({ depthPacking: THREE.RGBADepthPacking });
  m.onBeforeCompile = (sh) => { sh.fragmentShader = sh.fragmentShader.replace('#include <clipping_planes_fragment>', `#include <clipping_planes_fragment>
  if (fract(52.9829189 * fract(dot(floor(gl_FragCoord.xy), vec2(0.06711056, 0.00583715)))) > ${keep.toFixed(3)}) discard;`); };
  m.customProgramCacheKey = () => 'dither' + keep; return m; });

// ------------------------------------------------------------------ stroke lettering (the same on every device, unlike a system font)
// glyph: [width, path] with cap height 6, x-height 4, y down, baseline at 6. After a new glyph look at the text close up.
const O = 'M2.2,0 C3.7,0 4.4,1.1 4.4,3 C4.4,4.9 3.7,6 2.2,6 C.7,6 0,4.9 0,3 C0,1.1 .7,0 2.2,0 Z', Pp = 'M0,6 V0 H2.1 A1.6,1.6 0 0 1 2.1,3.2 H0', bowlL = 'M3,4 C3,2.7 2.4,2 1.5,2 C.6,2 0,2.8 0,4 C0,5.2 .6,6 1.5,6 C2.4,6 3,5.3 3,4', bowlR = 'M0,4 C0,2.7 .6,2 1.5,2 C2.4,2 3,2.8 3,4 C3,5.2 2.4,6 1.5,6 C.6,6 0,5.3 0,4', arch = 'M0,3.7 C.1,2.6 .8,2 1.6,2 C2.5,2 2.9,2.5 2.9,3.5 V6';
const GLYPHS = {
  A: [4.4, 'M0,6 L2.2,0 L4.4,6 M.8,4 H3.6'], B: [3.75, 'M0,2.9 H2.2 A1.45,1.45 0 0 0 2.2,0 H0 V6 H2.2 A1.55,1.55 0 0 0 2.2,2.9'], C: [4, 'M4,1.5 C3.7,.5 3,0 2.1,0 C.7,0 0,1.1 0,3 C0,4.9 .7,6 2.1,6 C3,6 3.7,5.5 4,4.5'],
  D: [4.1, 'M0,0 H1.8 C3.3,0 4.1,1.1 4.1,3 C4.1,4.9 3.3,6 1.8,6 H0 Z'], E: [3.4, 'M3.4,0 H0 V6 H3.4 M0,2.9 H2.9'], F: [3.3, 'M3.3,0 H0 V6 M0,2.9 H2.8'], G: [4.2, 'M4,1.4 C3.7,.5 3,0 2.1,0 C.7,0 0,1.1 0,3 C0,4.9 .7,6 2.1,6 C3.4,6 4.2,5.2 4.2,3.9 V3.2 H2.4'],
  H: [4, 'M0,0 V6 M4,0 V6 M0,2.9 H4'], I: [0, 'M0,0 V6'], J: [2.8, 'M2.8,0 V4.4 C2.8,5.5 2.3,6 1.4,6 C.6,6 0,5.5 0,4.6'], K: [3.8, 'M0,0 V6 M3.7,0 L0,3.6 M1.3,2.4 L3.8,6'], L: [3.2, 'M0,0 V6 H3.2'], M: [4.8, 'M0,6 V0 L2.4,4 L4.8,0 V6'], N: [4, 'M0,6 V0 L4,6 V0'],
  O: [4.4, O], P: [3.7, Pp], Q: [4.4, O + ' M2.7,4.4 L4.4,6.4'], R: [3.8, Pp + ' M2,3.2 L3.8,6'], S: [3.7, 'M3.6,1.3 C3.4,.5 2.7,0 1.85,0 C.8,0 .1,.6 .1,1.5 C.1,3.5 3.7,2.5 3.7,4.5 C3.7,5.4 2.9,6 1.85,6 C.9,6 .2,5.5 0,4.6'], T: [3.8, 'M0,0 H3.8 M1.9,0 V6'],
  U: [4, 'M0,0 V3.9 C0,5.3 .7,6 2,6 C3.3,6 4,5.3 4,3.9 V0'], V: [4.2, 'M0,0 L2.1,6 L4.2,0'], W: [6, 'M0,0 L1.5,6 L3,1 L4.5,6 L6,0'], X: [4, 'M0,0 L4,6 M4,0 L0,6'], Y: [4, 'M0,0 L2,3 L4,0 M2,3 V6'], Z: [3.6, 'M0,0 H3.6 L0,6 H3.6'],
  0: [3.6, 'M1.8,0 C3,0 3.6,1.1 3.6,3 C3.6,4.9 3,6 1.8,6 C.6,6 0,4.9 0,3 C0,1.1 .6,0 1.8,0 Z'], 1: [1.6, 'M0,1.3 L1.6,0 V6'], 2: [3.6, 'M.1,1.6 C.1,.6 .8,0 1.8,0 C2.8,0 3.5,.6 3.5,1.6 C3.5,3 .2,4.3 0,6 H3.6'],
  3: [3.6, 'M.1,1.2 C.4,.4 1,0 1.8,0 C2.8,0 3.4,.6 3.4,1.45 C3.4,2.3 2.8,2.8 1.7,2.8 C2.9,2.8 3.6,3.4 3.6,4.4 C3.6,5.4 2.8,6 1.8,6 C.9,6 .2,5.5 0,4.7'], 4: [3.7, 'M2.8,6 V0 L0,4.2 H3.7'], 5: [3.6, 'M3.3,0 H.6 L.3,2.8 C.7,2.4 1.2,2.2 1.8,2.2 C2.9,2.2 3.6,2.9 3.6,4.1 C3.6,5.3 2.9,6 1.8,6 C.9,6 .2,5.6 0,4.8'],
  6: [3.6, 'M3.3,1 C3,.3 2.5,0 1.9,0 C.7,0 0,1.3 0,3.6 C0,5.1 .7,6 1.8,6 C2.9,6 3.6,5.2 3.6,4.1 C3.6,3 2.9,2.3 1.8,2.3 C.9,2.3 .2,2.8 0,3.6'], 7: [3.6, 'M0,0 H3.6 L1.3,6'],
  8: [3.6, 'M1.8,2.8 C.8,2.8 .25,2.2 .25,1.4 C.25,.55 .9,0 1.8,0 C2.7,0 3.35,.55 3.35,1.4 C3.35,2.2 2.8,2.8 1.8,2.8 C.7,2.8 0,3.4 0,4.4 C0,5.4 .7,6 1.8,6 C2.9,6 3.6,5.4 3.6,4.4 C3.6,3.4 2.9,2.8 1.8,2.8 Z'], 9: [3.6, 'M.3,5 C.6,5.7 1.1,6 1.7,6 C2.9,6 3.6,4.7 3.6,2.4 C3.6,.9 2.9,0 1.8,0 C.7,0 0,.8 0,1.9 C0,3 .7,3.7 1.8,3.7 C2.7,3.7 3.4,3.2 3.6,2.4'],
  a: [3, bowlL + ' M3,2 V6'], b: [3, bowlR + ' M0,0 V6'], c: [2.8, 'M2.8,2.9 C2.5,2.3 2.1,2 1.5,2 C.6,2 0,2.8 0,4 C0,5.2 .6,6 1.5,6 C2.1,6 2.5,5.7 2.8,5.1'], d: [3, bowlL + ' M3,0 V6'], e: [3, 'M0,3.9 H3 C3,2.7 2.4,2 1.5,2 C.6,2 0,2.8 0,4 C0,5.2 .6,6 1.5,6 C2.1,6 2.6,5.7 2.9,5.1'],
  f: [1.8, 'M1.8,0 C.9,0 .6,.4 .6,1.3 V6 M0,2 H1.7'], g: [3, bowlL + ' M3,2 V6 C3,7.2 2.4,7.7 1.5,7.7 C.9,7.7 .4,7.5 .2,7'], h: [2.9, 'M0,0 V6 ' + arch], i: [0, 'M0,2 V6 M0,.4 V.41'], j: [0.6, 'M.6,2 V6.6 C.6,7.4 .4,7.7 -.2,7.7 M.6,.4 V.41'], k: [2.8, 'M0,0 V6 M2.7,2 L0,4.5 M1,3.6 L2.8,6'], l: [0, 'M0,0 V6'],
  m: [4.8, 'M0,2 V6 M0,3.6 C.1,2.6 .6,2 1.3,2 C2.1,2 2.4,2.5 2.4,3.4 V6 M2.4,3.6 C2.5,2.6 3,2 3.7,2 C4.5,2 4.8,2.5 4.8,3.4 V6'], n: [2.9, 'M0,2 V6 ' + arch], o: [3.2, 'M1.6,2 C2.6,2 3.2,2.8 3.2,4 C3.2,5.2 2.6,6 1.6,6 C.6,6 0,5.2 0,4 C0,2.8 .6,2 1.6,2 Z'], p: [3, bowlR + ' M0,2 V7.7'], q: [3, bowlL + ' M3,2 V7.7'],
  r: [1.8, 'M0,2 V6 M0,3.8 C.2,2.6 .9,2 1.8,2.1'], s: [2.6, 'M2.5,2.9 C2.3,2.3 1.9,2 1.3,2 C.6,2 .1,2.4 .1,3 C.1,4.4 2.6,3.6 2.6,5 C2.6,5.6 2.1,6 1.3,6 C.6,6 .1,5.7 0,5.1'], t: [1.8, 'M.6,.6 V4.9 C.6,5.7 .9,6 1.8,6 M0,2 H1.7'], u: [2.9, 'M0,2 V4.5 C0,5.5 .4,6 1.3,6 C2.1,6 2.8,5.4 2.9,4.3 M2.9,2 V6'],
  v: [2.8, 'M0,2 L1.4,6 L2.8,2'], w: [4.4, 'M0,2 L1.1,6 L2.2,2.6 L3.3,6 L4.4,2'], x: [2.8, 'M0,2 L2.8,6 M2.8,2 L0,6'], y: [2.8, 'M0,2 L1.4,6 M2.8,2 L1.2,6.8 C1,7.4 .7,7.7 .1,7.7'], z: [2.6, 'M0,2 H2.6 L0,6 H2.6'],
  '.': [0, 'M0,5.9 V6'], ',': [0.4, 'M.4,5.8 L0,7'], ':': [0, 'M0,2.9 V3 M0,5.9 V6'], '-': [2, 'M0,3.4 H2'], '+': [3, 'M0,3.4 H3 M1.5,1.9 V4.9'], '=': [3, 'M0,2.6 H3 M0,4.2 H3'], '/': [2.4, 'M0,6.4 L2.4,-.4'], '(': [1.2, 'M1.2,-.4 C-.4,1.8 -.4,4.6 1.2,6.8'], ')': [1.2, 'M0,-.4 C1.6,1.8 1.6,4.6 0,6.8'],
  '%': [5, 'M4.2,0 L.8,6 M1,0 A1,1.3 0 0 1 1,2.6 A1,1.3 0 0 1 1,0 M4,3.4 A1,1.3 0 0 1 4,6 A1,1.3 0 0 1 4,3.4'], '\u00b0': [1.6, 'M.8,0 A.8,.8 0 0 1 .8,1.6 A.8,.8 0 0 1 .8,0'], '#': [3.6, 'M1.2,0 L.6,6 M3,0 L2.4,6 M0,2 H3.6 M0,4 H3.6'], '_': [3, 'M0,6.6 H3'], '~': [3, 'M0,3.8 C.6,2.6 1.2,2.8 1.5,3.4 C1.8,4 2.4,4.2 3,3'], ' ': [1.2, ''] };
const glyph = (ch) => once('gl' + ch, () => { if (!GLYPHS[ch]) console.warn(`strokeText: no glyph for "${ch}"`); const [w, d] = GLYPHS[ch] || GLYPHS[' ']; return { w, p: new Path2D(d) }; });
// text of cap height h with its middle at height y (canvas units, y down); returns its width. weight = stroke / height
export function strokeText(g, text, x, y, h, { rot = 0, weight = 0.13, align = 'center', gap = 1.5 } = {}) {
  const u = h / 6, L = [...text].map(glyph), W = L.reduce((t, c) => t + c.w + gap, -gap) * u;
  g.save(); g.translate(x, y); g.rotate(rot * Math.PI / 180); g.translate(align === 'center' ? -W / 2 : align === 'right' ? -W : 0, -h / 2); g.scale(u, u); g.lineWidth = 6 * weight; g.lineCap = g.lineJoin = 'round';
  for (const c of L) { g.stroke(c.p); g.translate(c.w + gap, 0); } g.restore(); return W;
}
// flat print: a w x h mm canvas on a plane, drawn in millimetres from the centre, y DOWN. Facing +z at height z, readable from +z. px = pixels per mm; take 40 or more for text that is read close up
export function print(w, h, draw, { z = 0.02, px = 24, x = 0, y = 0, ...mat } = {}) {
  const t = canvasTex(Math.round(w * px), Math.round(h * px), (g, W, H) => { g.setTransform(W / w, 0, 0, H / h, W / 2, H / 2); draw(g); });
  const geo = new THREE.PlaneGeometry(w, h); geo.translate(x, y, z);
  const m = mesh(geo, new THREE.MeshPhysicalMaterial({ map: t, transparent: true, depthWrite: false, polygonOffset: true, polygonOffsetFactor: -1, polygonOffsetUnits: -1, roughness: 0.5, specularIntensity: 0.4, name: 'print', ...mat }));
  m.castShadow = false; m.userData.decal = true; return m;
}
// print that is there but cannot be read in any photo: a faint soft bar, never invented characters. (x, y) = left end, middle height, canvas y down
export function smear(g, x, y, w, h, colour, a = 0.3) {
  g.save(); g.fillStyle = colour; for (let i = 0; i < 6; i++) { const d = h * (0.5 - i * 0.09); g.globalAlpha = a / 6; g.beginPath(); g.roundRect(x - d * 0.3, y - d, w + d * 0.6, 2 * d, d); g.fill(); } g.restore();
}
// ------------------------------------------------------------------ materials used by more than one part
const P = (o) => new THREE.MeshPhysicalMaterial(o);
export const MAT = {
  get steel() { return once('steel', () => P({ color: 0xc6c4c0, metalness: 1, roughness: 0.2, name: 'steel' })); },
  get solder() { return once('solder', () => P({ color: 0xd2d3d6, metalness: 1, roughness: 0.28, name: 'solder' })); },
  get tin() { return once('tin', () => P({ color: 0xd8d8d8, metalness: 1, roughness: 0.34, name: 'tin plating' })); },
  get gold() { return once('gold', () => P({ color: 0xe0b06a, metalness: 1, roughness: 0.3, name: 'gold plating (ENIG)' })); },
  get brass() { return once('brass', () => P({ color: 0xd6ae62, metalness: 1, roughness: 0.22, name: 'brass' })); },
  get screwBlack() { return once('screwBlack', () => P({ color: 0x1c1c1e, metalness: 0.6, roughness: 0.34, clearcoat: 0.3, clearcoatRoughness: 0.3, name: 'black screw' })); },
  get wireBlack() { return once('wireBlack', () => P({ color: 0x222224, roughness: 0.34, specularIntensity: 0.9, sheen: 0.35, sheenColor: 0x555555, sheenRoughness: 0.5, name: 'black silicone wire' })); },
  get chip() { return once('chip', () => P({ color: 0x1c1c1e, roughness: 0.62, bumpMap: grainTex(1.2, 9), bumpScale: 0.25, name: 'IC package' })); },
  get dark() { return once('dark', () => P({ color: 0x050506, roughness: 0.9, name: 'dark gap' })); },
};
