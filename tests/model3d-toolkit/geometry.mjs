// Are the bodies made by plate() and shell() closed, with every hole open?   node geometry.mjs <plugin>    needs $M3D_DATA with esbuild and three
import { createRequire } from 'node:module'; import fs from 'node:fs'; import os from 'node:os'; import path from 'node:path';
const data = process.env.M3D_DATA, dir = fs.mkdtempSync(path.join(os.tmpdir(), 'm3d-geo-')), out = path.join(dir, 'lib.mjs'); let L;
try { createRequire(path.join(data, 'x.js'))('esbuild').buildSync({ entryPoints: [path.join(process.argv[2], 'template/viewer/build/lib.js')], bundle: true, format: 'esm', platform: 'node', outfile: out, nodePaths: [path.join(data, 'node_modules')], logLevel: 'error' }); L = await import(out); } finally { fs.rmSync(dir, { recursive: true, force: true }); }
const { plate, shell, rrect, circle } = L; let bad = 0, n = 0;
const area = (p) => Math.abs(p.reduce((s, a, i) => { const b = p[(i + 1) % p.length]; return s + a[0] * b[1] - b[0] * a[1]; }, 0) / 2), say = (ok, t) => { n++; if (!ok) { bad++; console.log('wrong: ' + t); } };
const tris = (g) => { const p = g.attributes.position, l = []; for (let i = 0; i < p.count; i += 3) l.push([0, 1, 2].map((k) => [p.getX(i + k), p.getY(i + k), p.getZ(i + k)])); return l; };
const face = (g, z) => tris(g).filter((t) => t.every((q) => Math.abs(q[2] - z) < 1e-5)).reduce((s, [a, b, c]) => s + ((b[0] - a[0]) * (c[1] - a[1]) - (c[0] - a[0]) * (b[1] - a[1])) / 2, 0);
const open = (g) => { const m = new Map(), key = (q) => q.map((v) => Math.round(v * 500)).join(); for (const t of tris(g)) for (let j = 0; j < 3; j++) { const a = key(t[j]), b = key(t[(j + 1) % 3]); if (a !== b) m.set(a + '|' + b, (m.get(a + '|' + b) || 0) + 1); } return [...m].filter(([e, c]) => (m.get(e.split('|').reverse().join('|')) || 0) !== c).length; };
const slots = [-10, 0, 10].map((y) => rrect(30, 3.6, 1.8, 0, y));
for (const [r, e] of [[1.2, 0], [1.2, 0.6], [1.2, 1.19], [1.2, 1.2], [3, 3], [1.2, 1.5], [6, 1.5]]) { // corner radius, edge radius
  const g = plate(rrect(60, 40, r), slots, 0, 4, [0, e], 0, 8), want = (60 - 2 * e) * (40 - 2 * e) - (4 - Math.PI) * Math.max(0, r - e) ** 2 - slots.reduce((s, h) => s + area(h), 0), is = face(g, 4);
  say(Math.abs(is - want) < 0.4, `plate, corner ${r}, edge ${e}: face ${is.toFixed(2)} mm2, expected ${want.toFixed(2)}`); say(!open(g), `plate, corner ${r}, edge ${e}: not closed`);
  if (e) say(!open(shell(rrect(60, 40, r), { depth: 20, wall: 2, edge: e, holes: slots, holeEdge: 0.3 })), `shell, corner ${r}, edge ${e}: not closed`); }
let k = 7; const rnd = () => (k = (k * 16807) % 2147483647) / 2147483647;
for (let i = 0; i < 100; i++) { const r = 1 + rnd() * 3, h = [-40, -15, 10, 35].map((x) => circle(1.5 + rnd() * 2, x, rnd() * 50 - 25)), g = plate(rrect(118, 88, r), h, 0, 4, [0, r], 0, 4), want = (118 - 2 * r) * (88 - 2 * r) - h.reduce((s, q) => s + area(q), 0); say(Math.abs(face(g, 4) - want) < 0.05, `random holes ${i}, radius ${r}`); }
for (const [name, g] of [['button', plate(circle(5), [], 0, 8, [0, 5])], ['round pin', plate(rrect(20, 3, 1.5), [], 0, 4, [0, 1.5])]]) say(!open(g), `${name} with a fully round end: not closed`);
for (const [name, f] of [['holes that touch', () => plate(rrect(20, 20, 2), [circle(3), circle(3, 4)], 0, 2)], ['an edge radius larger than the part', () => plate(circle(5), [], 0, 8, [0, 6])]]) { let msg = ''; try { f(); } catch (x) { msg = x.message; } say(/cannot be closed|has room for/.test(msg), `${name}: no error`); }
console.log(`${n} shapes checked, ${bad} wrong`); process.exit(bad ? 1 : 0);
