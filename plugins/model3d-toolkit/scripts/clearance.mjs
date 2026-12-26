// How close does every part come to the space that a spinning part sweeps? One picture, and collisions.mjs too, sees the blades at one angle only.
//   node clearance.mjs <model> [--variant key=value]... [--hide id,id] [--min 0.5] [--step 0.4] [--top 8] [--json file] [--software]
// Spinning pieces are the child Groups named "rotor"; each turns about its own local z. Everything visible is tested against the full turn: the other parts, and the still
// pieces of the same part, listed as "(own body)". Those normally touch at the bearing, so they only count as a finding with --own or with a rule.
//   gap    distance to the space the rotor really sweeps, from its measured profile (0 = touches or runs through it)
//   beside distance seen along the axis, for what lies at the height of the rotor; negative = within its circle
// Distances are sampled every --step mm, so a gap can be up to about that much too large next to a big flat face.
// Exit 1: viewer/data older than specs/ or assembly.mjs, a gap under --min mm without a rule in <model>/collisions.json: { "clearance": [ { "rotor": "fan", "part": "motor", "min_mm": 0, "why": "sits on the shaft" } ] }
//   --own  the own body must keep --min too. No rotor in the model: exit 0 and it says so.
import fs from 'node:fs'; import { cli, glob, ids, num, openModel, rules, stage, untested, variants, viewerOf } from './lib.mjs';
const o = cli(import.meta.url, { '--variant': 'list', '--hide': 'value', '--min': 'value', '--step': 'value', '--top': 'value', '--json': 'value', '--own': 'flag', '--software': 'flag' }, { min: 1 });
const R = rules(viewerOf(o._[0]).model).clearance, min = num(o.min, 0.5, '--min'), step = num(o.step, 0.4, '--step'), top = num(o.top, 8, '--top'); if (step < 0.05) { console.error('--step: 0.05 or more'); process.exit(2); }
const m = await openModel(o._[0], { software: o.software }); let r;
try { await stage(m.page, { variant: variants(o.variant), hide: ids(o.hide) }); r = await m.page.evaluate(SWEPT, { step }); } catch (e) { console.error(e.message.split('\n')[0]); await m.close(); process.exit(2); }
const other = await untested(m.page, o.variant); await m.close(); let bad = 0; if (!r.length) console.log('no visible part has a child Group named "rotor": nothing spins, nothing to check');
for (const d of r) { console.log(`${d.rotor}: radius ${d.radius}, ${d.height} high along its axis, ${d.near.length} parts within 12 mm`); let shown = 0;
  for (const x of d.near) { const rule = R.find((q) => glob(q.rotor).test(d.rotor) && glob(q.part).test(x.part)), need = rule ? rule.min_mm : min; x.ok = x.gap >= need || (x.own && !o.own && !rule); if (!x.ok) bad++;
    if (!x.ok || shown++ < top) console.log(`${x.ok ? '  ' : '!!'} ${x.part}${x.own ? ' (own body)' : ''}: gap ${x.gap}${x.beside === null ? '' : `, beside ${x.beside}`} at ${x.at.join(', ')}${x.ok ? (rule ? '  ' + rule.why : '') : `  less than ${need} mm`}`); } }
if (r.length) console.log(`places are in the object frame: x right, y forward, z up, mm\n${bad} too close`); if (other) console.log(other); if (m.log.length) console.log([...new Set(m.log)].map((l) => '!! ' + l).join('\n'));
if (o.json) fs.writeFileSync(o.json, JSON.stringify(r, null, 1)); process.exit(bad || m.log.length ? 1 : 0);

function SWEPT({ step }) {
  const Q = window.__model, T = Q.THREE, A = new T.Vector3(), B = new T.Vector3(), C = new T.Vector3(), P = new T.Vector3(), FAR = 12; Q.scene.updateMatrixWorld(true);
  const under = (o, set) => { for (; o; o = o.parent) if (set.has(o)) return true; return false; };
  const samples = (root, keep, st, f) => window.__m3d.meshes(root, (m, M) => { if (!keep(m)) return; const g = m.geometry, p = g.attributes.position, I = g.index, n = I ? I.count : p.count, at = (i) => (I ? I.getX(i) : i);
    for (let t = 0; t + 2 < n; t += 3) { [A, B, C].forEach((v, k) => v.fromBufferAttribute(p, at(t + k)).applyMatrix4(M)); if (f.skip?.(A, B, C)) continue; const k = Math.min(400, Math.max(1, Math.ceil(Math.max(A.distanceTo(B), B.distanceTo(C), C.distanceTo(A)) / st)));
      for (let u = 0; u <= k; u++) for (let w = 0; w <= k - u; w++) f(P.set(0, 0, 0).addScaledVector(A, 1 - (u + w) / k).addScaledVector(B, u / k).addScaledVector(C, w / k)); } });
  const parts = Q.parts(), discs = []; for (const x of parts) x.object.traverse((o) => { if (o.name === 'rotor') discs.push({ id: x.id, obj: o }); }); const turning = new Set(discs.map((d) => d.obj)), out = [], seen = {}; for (const d of discs) seen[d.id] = (seen[d.id] || 0) + 1;
  for (const d of discs) { const c = new T.Vector3().setFromMatrixPosition(d.obj.matrixWorld), ax = new T.Vector3(0, 0, 1).transformDirection(d.obj.matrixWorld), q = new T.Vector3(), G = 0.2; let Rm = 0, h0 = Infinity, h1 = -Infinity; const cells = new Map();
    const rh = (w) => { q.copy(w).sub(c); const h = q.dot(ax); return [Math.sqrt(Math.max(0, q.lengthSq() - h * h)), h]; }; // radius and height on the rotor's own axis
    samples(d.obj, () => true, 0.25, (w) => { const [r, h] = rh(w); Rm = Math.max(Rm, r); h0 = Math.min(h0, h); h1 = Math.max(h1, h); const i = Math.round(r / G), j = Math.round(h / G), k = i + ',' + j; if (!cells.has(k)) cells.set(k, [r, h, i, j]); }); if (!cells.size) continue;
    // fill the thickness of the blades: along the axis, between two skins less than 3 mm apart at the same radius, everything is swept or cannot be entered
    const rows = new Map(); for (const v of cells.values()) { if (!rows.has(v[2])) rows.set(v[2], []); rows.get(v[2]).push(v[3]); } for (const [i, l] of rows) { l.sort((a, b) => a - b); for (let k = 1; k < l.length; k++) if (l[k] - l[k - 1] > 1 && (l[k] - l[k - 1]) * G < 3) for (let j = l[k - 1] + 1; j < l[k]; j++) cells.set(i + ',' + j, [i * G, j * G, i, j]); }
    const prof = new Float32Array([...cells.values()].flatMap((v) => [v[0], v[1]])), best = new Map();
    for (const x of parts) { let g3 = Infinity, pl = Infinity, where = null; const f = (w) => { const [r, h] = rh(w), dr = r - Rm, dh = Math.max(0, h0 - h, h - h1), lower = Math.hypot(Math.max(0, dr), dh); if (!dh && dr < pl && dr < FAR) pl = dr; if (lower >= g3 || lower > FAR) return;
        let b = Infinity; for (let i = 0; i < prof.length; i += 2) { const s = (r - prof[i]) ** 2 + (h - prof[i + 1]) ** 2; if (s < b) b = s; } b = Math.sqrt(b); if (b < g3) { g3 = b; where = [-w.x, w.z, w.y].map((v) => +v.toFixed(1)); } };
      f.skip = (a, b, c2) => { let r0 = Infinity, lo = Infinity, hi = -Infinity; for (const v of [a, b, c2]) { const [r, h] = rh(v); r0 = Math.min(r0, r); lo = Math.min(lo, h); hi = Math.max(hi, h); } const e = Math.max(a.distanceTo(b), b.distanceTo(c2), c2.distanceTo(a)); return r0 - e > Rm + FAR || lo > h1 + FAR || hi < h0 - FAR; };
      samples(x.object, (m) => !under(m, x.id === d.id ? turning : new Set([d.obj])), step, f); if (g3 <= FAR) best.set(x.id, { part: x.id, own: x.id === d.id, gap: g3 < 0.15 ? 0 : +g3.toFixed(2), beside: pl === Infinity ? null : +pl.toFixed(2), at: where }); }
    out.push({ rotor: d.id, radius: +Rm.toFixed(2), height: +(h1 - h0).toFixed(2), near: [...best.values()].sort((a, b) => a.gap - b.gap) }); }
  return out;
}
