#!/usr/bin/env node
// Builds <model>/viewer/data/ from <model>/specs/*.json and <model>/assembly.mjs, after checking both.
//   node assemble.mjs <model folder> [--check]
// --check: write nothing; viewer/data that is older than its sources is a finding too.
// Exit 0 ok, 1 finding (nothing is written), 2 wrong use.
//
// assembly.mjs exports a function that gets these helpers (object frame: x right, y forward, z up, mm):
//   meta({ name, subtitle, description, groups, views, variants, labels, front_label, spin_label })
//        expected_size: { size: [width, depth, height], source, tolerance? (0.1), variant?: { key: value }, hide?: [ids, "screw.*", groups] }   or a list of them; null = not known. facts.mjs compares it
//   add({ id, part, piece?, label, group, at: [x,y,z], facing?, rot?: [deg x,y,z in the part's frame], explode?: [dx,dy,dz], status, source?,
//         mesh?, spin?: { dir: 'CW'|'CCW', from, rps? }, tag?: { text, at }, when?: { variantKey: value }, notes?, visible_default?, hide_when_exploded? })
//   dims('part')   values of specs/<part>.json by name      spec('part')   the whole spec
// A key "private" anywhere in a spec, in meta or in add() stays out of viewer/data.
import fs from 'node:fs'; import path from 'node:path'; import { pathToFileURL } from 'node:url';

const argv = process.argv.slice(2), usage = 'usage: node assemble.mjs <model folder> [--check]';
if (argv.includes('--help') || argv.includes('-h')) { console.log(usage + '\nBuilds viewer/data from specs/ and assembly.mjs. --check: write nothing, only report.\nExit 0 ok, 1 finding, 2 wrong use.'); process.exit(0); }
const bad = argv.filter((a) => a.startsWith('-') && a !== '--check'), dirs = argv.filter((a) => !a.startsWith('-')), check = argv.includes('--check');
const stop = (m) => { console.error(m); process.exit(2); };
if (bad.length) stop(`unknown option ${bad.join(' ')}\n${usage}`); if (dirs.length !== 1) stop(usage);
const root = path.resolve(dirs[0]), at = (...p) => path.join(root, ...p);
for (const f of ['assembly.mjs', 'specs', 'viewer/index.html']) if (!fs.existsSync(at(f))) stop(`${root} is not a model folder: no ${f}`);

const errors = [], notes = [], err = (m) => errors.push(m), STATUS = ['verified', 'derived', 'est.'], day = /^\d{4}-\d\d-\d\d$/, num = (v) => typeof v === 'number' && Number.isFinite(v), vec = (v) => Array.isArray(v) && v.length === 3 && v.every(num), text = (v) => typeof v === 'string' && v.trim() !== '';
const extra = (o, keys, where) => { const l = Object.keys(o || {}).filter((k) => !keys.includes(k) && k !== 'private'); if (l.length) notes.push(`${where}: key ${l.join(', ')} is not known and has no effect; known: ${keys.join(', ')}`); }; // no fault, but often a typing error
const realDay = (t) => { if (!day.test(t || '')) return false; const d = new Date(t + 'T00:00:00Z'); return !Number.isNaN(+d) && d.toISOString().slice(0, 10) === t && +d < Date.now() + 864e5; }; // a day ahead: time zones
const strip = (v) => Array.isArray(v) ? v.map(strip) : v && typeof v === 'object' ? Object.fromEntries(Object.entries(v).filter(([k]) => k !== 'private').map(([k, x]) => [k, strip(x)])) : v;
const homePath = (v, where) => { if (typeof v === 'string') { if (/(\/Users\/|\/home\/|[A-Z]:\\Users\\|file:\/\/)/.test(v)) err(`${where}: path of your computer in a text that is published: ${v.slice(0, 80)}`); } else if (v && typeof v === 'object') for (const x of Object.values(v)) homePath(x, where); };

// ---- specs
const specs = {};
for (const f of fs.readdirSync(at('specs')).filter((x) => x.endsWith('.json')).sort()) {
  const slug = f.slice(0, -5), w = `specs/${f}`; let s; try { s = JSON.parse(fs.readFileSync(at('specs', f), 'utf8')); } catch (e) { err(`${w}: ${e.message}`); continue; }
  if (!s || typeof s !== 'object' || Array.isArray(s)) { err(`${w}: not an object`); continue; }
  specs[slug] = s;
  for (const k of ['name', 'geometry', 'material', 'dims', 'open_questions']) if (s[k] === undefined || s[k] === '') err(`${w}: "${k}" is missing`);
  for (const [k, l] of Object.entries({ mass_g: ['mass', 'massg', 'mass_gram', 'mass_grams', 'weight', 'weight_g'], qty: ['quantity', 'count', 'number'], mass_status: ['mass_state', 'massstatus'], open_questions: ['open_question', 'questions'] })) for (const x of l) if (s[x] !== undefined) notes.push(`${w}: "${x}" has no effect; did you mean "${k}"?`);
  if (s.open_questions !== undefined && !Array.isArray(s.open_questions)) err(`${w}: "open_questions" must be a list`);
  if (s.mass_g != null && !(num(s.mass_g) && s.mass_g >= 0)) err(`${w}: mass_g is not a number`); if (s.mass_status !== undefined && !STATUS.includes(s.mass_status)) err(`${w}: mass_status must be one of ${STATUS.join(', ')}`); if (s.qty !== undefined && !(Number.isInteger(s.qty) && s.qty > 0)) err(`${w}: qty is not a whole number`);
  if (!Array.isArray(s.dims)) { if (s.dims !== undefined) err(`${w}: "dims" must be a list`); continue; }
  const seen = new Set();
  s.dims.forEach((d, i) => { const n = `${w}: ${d?.name || 'dims[' + i + ']'}`; if (!d || typeof d !== 'object') return err(`${n}: not an object`);
    if (!text(d.name)) err(`${n}: no name`); else if (seen.has(d.name)) err(`${n}: name used twice`); seen.add(d.name);
    if (!num(d.value)) err(`${n}: value is not a number`); if (!text(d.unit)) err(`${n}: no unit`);
    if (!STATUS.includes(d.status)) err(`${n}: status must be one of ${STATUS.join(', ')}`);
    if (!text(d.source)) err(`${n}: no source (${d.status === 'est.' ? 'say what the estimate is based on' : 'without one it is "est."'})`);
    if (!realDay(d.checked)) err(`${n}: "checked" must be a date YYYY-MM-DD that exists and is not in the future`); extra(d, ['name', 'value', 'unit', 'source', 'checked', 'status', 'quote', 'note'], n); });
}
const values = (slug) => { if (!specs[slug]) throw new Error(`no specs/${slug}.json`); return new Proxy(Object.fromEntries((specs[slug].dims || []).map((d) => [d.name, d.value])), { get(t, k) { if (typeof k === 'string' && !(k in t)) throw new Error(`specs/${slug}.json has no dimension "${k}"`); return t[k]; } }); };

// ---- frames. Columns = the part's x, y, z in the object frame
const FACING = { top: [[1, 0, 0], [0, 1, 0], [0, 0, 1]], bottom: [[-1, 0, 0], [0, 1, 0], [0, 0, -1]], front: [[-1, 0, 0], [0, 0, 1], [0, 1, 0]], rear: [[1, 0, 0], [0, 0, 1], [0, -1, 0]], left: [[0, -1, 0], [0, 0, 1], [-1, 0, 0]], right: [[0, 1, 0], [0, 0, 1], [1, 0, 0]] };
const mul = (A, B) => A.map((r) => B[0].map((_, j) => r.reduce((s, v, k) => s + v * B[k][j], 0))), T = (A) => A[0].map((_, j) => A.map((r) => r[j]));
const eulerM = ([x, y, z]) => { const [a, b, c] = [x, y, z].map((v) => v * Math.PI / 180), X = [[1, 0, 0], [0, Math.cos(a), -Math.sin(a)], [0, Math.sin(a), Math.cos(a)]], Y = [[Math.cos(b), 0, Math.sin(b)], [0, 1, 0], [-Math.sin(b), 0, Math.cos(b)]], Z = [[Math.cos(c), -Math.sin(c), 0], [Math.sin(c), Math.cos(c), 0], [0, 0, 1]]; return mul(mul(X, Y), Z); }; // three.js order XYZ
const mEuler = (m) => { const b = Math.asin(Math.max(-1, Math.min(1, m[0][2]))), gimbal = Math.abs(m[0][2]) > 0.9999999; return (gimbal ? [Math.atan2(m[2][1], m[1][1]), b, 0] : [Math.atan2(-m[1][2], m[2][2]), b, Math.atan2(-m[0][1], m[0][0])]).map((v) => r(v * 180 / Math.PI, 6)); };
const r = (v, n = 4) => +v.toFixed(n) + 0, W = [[-1, 0, 0], [0, 0, 1], [0, 1, 0]], world = (p) => mul(W, p.map((v) => [v])).map(([v]) => r(v)); // world = [-x, z, y]

// ---- assembly
let M = null; const instances = [], ids = new Set();
const KEYS = ['id', 'part', 'piece', 'label', 'group', 'at', 'facing', 'rot', 'explode', 'status', 'source', 'mesh', 'spin', 'tag', 'when', 'notes', 'visible_default', 'hide_when_exploded', 'private'];
const helpers = {
  meta(o) { M = { ...M, ...o }; }, dims: values, spec: (s) => { if (!specs[s]) throw new Error(`no specs/${s}.json`); return specs[s]; },
  add(o) {
    const n = `add(${o.id || '?'})`, unknown = Object.keys(o).filter((k) => !KEYS.includes(k)); if (unknown.length) err(`${n}: unknown key ${unknown.join(', ')}`);
    if (!/^[A-Za-z0-9_.-]+$/.test(o.id || '')) err(`${n}: id must be letters, digits, . _ -`); if (ids.has(o.id)) err(`${n}: id used twice`); ids.add(o.id);
    if (!specs[o.part]) err(`${n}: no specs/${o.part}.json`); if (!text(o.label)) err(`${n}: no label`); if (!text(o.group)) err(`${n}: no group`);
    if (!STATUS.includes(o.status)) err(`${n}: status of the place must be one of ${STATUS.join(', ')}`); else if (o.status !== 'est.' && !text(o.source)) err(`${n}: place is "${o.status}" but has no source`);
    const facing = o.facing || 'top', rot = o.rot || [0, 0, 0], ex = o.explode || [0, 0, 0]; if (!FACING[facing]) err(`${n}: facing must be one of ${Object.keys(FACING).join(', ')}`);
    if (!vec(o.at) || !vec(rot) || !vec(ex)) { err(`${n}: at, rot and explode are three finite numbers each`); return; } if (!FACING[facing]) return;
    if (o.mesh && !fs.existsSync(at('viewer/parts', o.mesh + '.gltf.json'))) err(`${n}: no viewer/parts/${o.mesh}.gltf.json`);
    extra(o.spin, ['dir', 'from', 'rps'], `${n}: spin`); extra(o.tag, ['text', 'at'], `${n}: tag`); if (o.spin && !['CW', 'CCW'].includes(o.spin.dir)) err(`${n}: spin.dir must be CW or CCW`);
    if (o.spin && o.spin.from !== undefined && !FACING[o.spin.from]) err(`${n}: spin.from must be one of ${Object.keys(FACING).join(', ')}`); if (o.tag && !(text(o.tag.text) && vec(o.tag.at))) err(`${n}: tag needs text and at: [x, y, z] in the part's frame`);
    const R = mul(T(FACING[facing]), eulerM(rot)), d = Math.hypot(...ex), i = { id: o.id, part: o.part, ...(o.piece && { piece: o.piece }), label: o.label, group: o.group, at: o.at.map((v) => r(v)), position: world(o.at), rotation: mEuler(mul(W, R)), explode: { direction: d ? world(ex.map((v) => v / d)) : [0, 1, 0], distance: r(d) }, status: o.status, source: o.source || '' };
    for (const k of ['mesh', 'tag', 'when', 'notes', 'visible_default', 'hide_when_exploded']) if (o[k] !== undefined) i[k] = o[k];
    if (o.spin) { // sign about the part's own z: seen from the side that z points to, CW is negative
      const from = o.spin.from || facing, z = T(R)[2], look = FACING[from]?.[2] || z, c = z.reduce((s, v, k) => s + v * look[k], 0); if (Math.abs(c) < 0.5) err(`${n}: spins about its z axis, which cannot be judged from the ${from}`);
      i.spin = { ...o.spin, from, sign: (o.spin.dir === 'CW' ? -1 : 1) * (c < 0 ? -1 : 1) }; }
    instances.push(i);
  },
};
try { const f = (await import(pathToFileURL(at('assembly.mjs')).href)).default; if (typeof f !== 'function') throw new Error('it must "export default" a function that gets { meta, add, dims, spec }'); await f(helpers); } catch (e) { err(`assembly.mjs: ${e.message}`); }

M ??= {}; if (!text(M.name)) err('meta: no name'); if (!instances.length && !errors.length) err('assembly.mjs places no part');
const groups = [...new Set([...(M.groups || []), ...instances.map((i) => i.group)])]; M.groups = groups.filter((g) => instances.some((i) => i.group === g));
for (const v of M.variants || []) { if (!text(v.key) || !v.options?.length) err(`variant ${v.key || '?'}: needs key and options`); else if (v.default !== undefined && !v.options.some((o) => o.value === v.default)) err(`variant ${v.key}: default "${v.default}" is not an option`); }
for (const i of instances) for (const [k, x] of Object.entries(i.when || {})) { const v = (M.variants || []).find((q) => q.key === k), miss = [].concat(x).filter((y) => !v?.options?.some((o) => o.value === y)); if (miss.length) err(`${i.id}: "when" names an unknown variant ${k}=${miss.join(', ')}`); }
extra(M, ['name', 'subtitle', 'description', 'groups', 'views', 'variants', 'labels', 'front_label', 'spin_label', 'expected_size'], 'meta'); for (const v of M.variants || []) extra(v, ['key', 'label', 'default', 'options'], `variant ${v.key}`);
for (const x of [].concat(M.expected_size || [])) { const n = 'meta: expected_size'; if (!(Array.isArray(x.size) && x.size.length === 3 && x.size.every((v) => v === null || (num(v) && v > 0)) && x.size.some((v) => v !== null))) err(`${n} needs size: [width, depth, height] in mm, null for one that is not known`); if (!text(x.source)) err(`${n} has no source`); if (x.hide !== undefined && !Array.isArray(x.hide)) err(`${n}: hide must be a list`);
  if (x.tolerance !== undefined && !(num(x.tolerance) && x.tolerance > 0)) err(`${n}: tolerance is not a number above 0`); extra(x, ['size', 'source', 'tolerance', 'variant', 'hide'], n); for (const h of [].concat(x.hide || [])) if (!instances.some((i) => i.id === h || i.group === h || (String(h).endsWith('.*') && i.id.startsWith(h.slice(0, -1))))) err(`${n}: hide names no part or group ${h}. Write a full id, the start of ids as "screw.*", or a group: ${[...new Set(instances.map((i) => i.group))].join(', ')}`);
  for (const [k, y] of Object.entries(x.variant || {})) if (!(M.variants || []).find((v) => v.key === k)?.options?.some((q) => q.value === y)) err(`${n}: unknown variant ${k}=${y}`); }
if (M.front_label) { if (text(M.front_label.text) && vec(M.front_label.at)) M.front_label = { ...M.front_label, at: world(M.front_label.at) }; else err('meta: front_label needs text and at: [x, y, z]'); }
for (const s of Object.keys(specs)) if (!instances.some((i) => i.part === s)) notes.push(`specs/${s}.json is not placed, so it is not copied`);
{ // a part that parts.js does not mention would come out empty. Read as text: parts.js needs a browser
  const f = at('viewer/parts.js'), js = (fs.existsSync(f) ? fs.readFileSync(f, 'utf8') : '').replace(/(['"`])(?:\\.|(?!\1)[^\\])*\1|\/\/[^\n]*|\/\*[\s\S]*?\*\//g, (x, q) => (q ? x : ' ')); if (!js) err('no viewer/parts.js'); // comments out: a case in one builds nothing
  for (const k of new Set(instances.filter((i) => !i.mesh && specs[i.part]).map((i) => i.piece ? `${i.part}:${i.piece}` : i.part))) if (js && !["'", '"', '`'].some((q) => new RegExp(`(?:case\\s*|==\\s*|[{,]\\s*)${q}${k.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}${q}`).test(js))) err(`viewer/parts.js has no case '${k}'`); }

// ---- write, or compare
const out = new Map([['data/assembly.json', { note: 'Generated by assemble.mjs from specs/ and assembly.mjs. Do not edit.', meta: strip(M), instances: strip(instances) }]]);
for (const s of new Set(instances.map((i) => i.part))) if (specs[s]) out.set(`data/specs/${s}.json`, strip(specs[s]));
for (const [f, o] of out) homePath(o, f);
const str = (o) => JSON.stringify(o, null, 1) + '\n', old = fs.existsSync(at('viewer/data')) ? fs.readdirSync(at('viewer/data'), { recursive: true }).map((f) => 'data/' + String(f).replaceAll('\\', '/')).filter((f) => f === 'data/assembly.json' || /^data\/specs\/[^/]+\.json$/.test(f)) : [], stale = old.filter((f) => !out.has(f));
if (check && !errors.length) { for (const [f, o] of out) if (!fs.existsSync(at('viewer', f)) || fs.readFileSync(at('viewer', f), 'utf8') !== str(o)) err(`viewer/${f} is out of date: run assemble.mjs`); for (const f of stale) err(`viewer/${f} belongs to no part: run assemble.mjs`); }
for (const n of notes) console.log('note  ' + n);
if (errors.length) { for (const e of errors) console.error('FAIL  ' + e); console.error(`${errors.length} finding(s)${check ? '' : ', nothing written'}`); process.exit(1); }
if (!check) { fs.mkdirSync(at('viewer/data/specs'), { recursive: true }); for (const [f, o] of out) fs.writeFileSync(at('viewer', f), str(o)); for (const f of stale) fs.rmSync(at('viewer', f)); }
const D = [...out.keys()].filter((f) => f.includes('/specs/')).flatMap((f) => out.get(f).dims || []), count = (s) => D.filter((d) => d.status === s).length;
console.log(`ok    ${instances.length} parts from ${out.size - 1} specs in ${M.groups.length} groups; dimensions: ${STATUS.map((s) => `${count(s)} ${s}`).join(', ')}; places est.: ${instances.filter((i) => i.status === 'est.').length}${check ? ' (checked, nothing written)' : ''}`);
