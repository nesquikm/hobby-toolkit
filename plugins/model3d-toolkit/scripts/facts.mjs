// Numbers of the running model, read from its meshes and not from the code that built them: size, part boxes, triangles, bytes.
//   node facts.mjs <model> [--variant key=value]... [--hide id,id] [--parts] [--json file] [--ok text]... [--software]
// Sizes are millimetres in the object's own words: width (its right to left), depth (front to back), height; part centres in the object frame
// x right, y forward, z up. Hidden parts are left out.
//   --parts   the box of every part, not only the whole;   --json file   everything, for comparing before and after
// The size leaves out the 0.02 mm by which a flat print is lifted off its face. If assembly.mjs has meta({ expected_size }), it is compared in the state that it names (exit 1 when it differs).
// The other findings (exit 1) are lists to look at:
//   print that nobody can see a print() that faces into closed material, or has something solid less than 0.3 mm in front of it: usually "facing" is the wrong way round.
//                             Prints made in another way are not looked at
//   possibly mirrored print   the texture runs backwards on its visible side. A drawing that was mirrored on purpose for a mirrored part reads right: look, then
//                             silence it with --ok "<text from its line>". A print can still be wrong without a finding (a canvas drawn mirrored), so read each once.
//   inside out                a closed mesh whose faces point inwards: it shows its far wall instead of the near one
import fs from 'node:fs'; import path from 'node:path'; import { cli, ids, openModel, stage, untested, variants } from './lib.mjs';
const o = cli(import.meta.url, { '--variant': 'list', '--hide': 'value', '--parts': 'flag', '--json': 'value', '--ok': 'list', '--software': 'flag' }, { min: 1 });
const m = await openModel(o._[0], { software: o.software }); let f;
const wrong = [];
try { for (const x of await m.page.evaluate(() => [].concat(window.__model.state?.meta.expected_size || []))) { await stage(m.page, x); const b = await m.page.evaluate(() => window.__m3d.box()), tol = x.tolerance ?? 0.1, st = [...Object.entries(x.variant || {}).map((e) => e.join('=')), ...(x.hide || []).map((h) => 'without ' + h)].join(', ');
  const t = `${b.size.map((v) => v.toFixed(2)).join(' x ')} mm${st ? ` (${st})` : ''}; expected ${x.size.map((v) => v ?? '?').join(' x ')} +-${tol} (${x.source})`; if (x.size.some((v, k) => v !== null && Math.abs(b.size[k] - v) > tol + 1e-6)) wrong.push('wrong size: ' + t); else console.log('expected size agrees: ' + t); }
  await stage(m.page, { variant: variants(o.variant), hide: ids(o.hide) }); f = await m.page.evaluate(FACTS); } catch (e) { console.error(e.message.split('\n')[0]); await m.close(); process.exit(2); }
const other = await untested(m.page, o.variant); await m.close();
const walk = fs.readdirSync(m.viewer, { recursive: true, withFileTypes: true }).filter((x) => x.isFile()).map((x) => path.join(x.parentPath || x.path, x.name)); f.viewer_bytes = walk.reduce((s, x) => s + fs.statSync(x).size, 0);
const ok = (l) => (o.ok || []).some((t) => l.includes(t)), sz = (b) => b.size.map((x) => x.toFixed(2)).join(' x '), hits = [...wrong, ...f.unseen.map((x) => 'print that nobody can see: ' + x), ...f.mirrored.map((x) => 'possibly mirrored print: ' + x), ...f.inside_out.map((x) => 'inside out: ' + x)].filter((x) => !ok(x));
console.log(`size (width x depth x height): ${sz(f.box)} mm, lowest point z ${f.box.min[2].toFixed(2)}`);
console.log(`${f.parts.length} visible parts, ${f.meshes} meshes, ${f.triangles} triangles, viewer/ ${(f.viewer_bytes / 1e6).toFixed(2)} MB`);
if (f.unchecked.length) console.log(`too big for the inside-out test: ${f.unchecked.join(', ')}`);
if (o.parts) for (const p of f.parts) console.log(`  ${p.id.padEnd(28)} ${sz(p).padEnd(24)} centre ${p.centre.map((x) => x.toFixed(2)).join(', ').padEnd(24)} ${p.triangles} tri`);
for (const h of hits) console.log('!! ' + h); if (!hits.length) console.log('no mirrored or covered prints, nothing inside out');
if (other) console.log(other); if (m.log.length) console.log([...new Set(m.log)].map((l) => '!! ' + l).join('\n')); if (o.json) fs.writeFileSync(o.json, JSON.stringify(f, null, 1)); process.exit(hits.length || m.log.length ? 1 : 0);

async function FACTS() {
  const { MeshBVH } = await import('/__m3d/bvh.js'), Q = window.__model, T = Q.THREE, prints = [], solids = []; let meshes = 0; const mirrored = new Set(), inside = new Set(), unchecked = new Set(), parts = []; Q.scene.updateMatrixWorld(true);
  for (const p of Q.parts()) { let tris = 0;
    window.__m3d.meshes(p.object, (m, M, det) => { const g = m.geometry, a = g.attributes.position, I = g.index, uv = g.attributes.uv, n = I ? I.count : a.count, at = (i) => (I ? I.getX(i) : i), mats = [].concat(m.material); meshes++; tris += n / 3;
      const name = `${p.id} / ${m.name || mats.map((x) => x.name).filter(Boolean).join('+') || 'mesh without a name'}`;
      if (m.userData.decal) prints.push({ m, M: M.clone(), name }); else if (mats.some((x) => !x.transparent && !(x.transmission > 0))) solids.push({ g, M: M.clone(), inv: M.clone().invert() });
      if (mats.every((x) => x.side === T.FrontSide)) { const V = window.__m3d.volume(g); if (V === null) unchecked.add(name); else if (V * det < 0) inside.add(name + (det < 0 ? ' (mirrored instance: three.js does not turn its faces)' : '')); }
      const groups = mats.length > 1 && g.groups.length ? g.groups : [{ start: 0, count: n, materialIndex: 0 }];
      for (const G of groups) { const mat = mats[G.materialIndex], tex = mat?.map; if (!uv || !tex || tex.repeat.x > 1.01 && tex.wrapS !== T.ClampToEdgeWrapping) continue; let pos = 0, neg = 0; // a tiled texture is no print
        for (let i = G.start; i + 2 < Math.min(n, G.start + G.count); i += 3) { const [x, y, z] = [at(i), at(i + 1), at(i + 2)], s = (uv.getX(y) - uv.getX(x)) * (uv.getY(z) - uv.getY(x)) - (uv.getX(z) - uv.getX(x)) * (uv.getY(y) - uv.getY(x)); s > 0 ? pos += s : neg -= s; }
        const sign = Math.sign(M.determinant()) * (tex.flipY === false ? -1 : 1) * (mat.side === T.BackSide ? -1 : 1) * (Math.sign(tex.repeat.x * tex.repeat.y) || 1), share = (sign < 0 ? pos : neg) / (pos + neg || 1); if (share > 0.75) mirrored.add(`${name}${mat.name ? ' / ' + mat.name : ''} (${(share * 100).toFixed(0)} % of its area)`); } });
    if (tris) { parts.push({ id: p.id, group: p.group, part: p.part, ...window.__m3d.box([p.object]), triangles: tris }); } }
  // from points all over a print straight out of its front: the first skin is either the inside of a closed body (the print sits in the material) or something right in front of it
  const unseen = new Set(), bvh = new Map(), ray = new T.Ray(), a = new T.Vector3(), b = new T.Vector3(), c = new T.Vector3(), n = new T.Vector3(), o = new T.Vector3(), q = new T.Vector3(); for (const s of prints.length ? solids : []) { s.vol = window.__m3d.volume(s.g); if (!bvh.has(s.g)) bvh.set(s.g, new MeshBVH(s.g, { indirect: true })); }
  for (const { m, M, name } of prints) { const p = m.geometry.attributes.position, I = m.geometry.index, N = I ? I.count : p.count, st = 3 * Math.max(1, Math.ceil(N / 3 / 400)), flip = M.determinant() < 0 ? -1 : 1, mat = [].concat(m.material)[0], per = N / st < 20 ? 6 : 1; let all = 0, hidden = 0; if (mat.side === T.DoubleSide) continue;
    for (let i = 0; i + 2 < N; i += st) { [a, b, c].forEach((w, k) => w.fromBufferAttribute(p, I ? I.getX(i + k) : i + k).applyMatrix4(M)); n.crossVectors(b.clone().sub(a), c.clone().sub(a)).multiplyScalar(flip * (mat.side === T.BackSide ? -1 : 1)).normalize();
      for (let u = 0; u < per; u++) for (let w = 0; w < per - u; w++) { const x = (u + 1 / 3) / per, y = (w + 1 / 3) / per; o.copy(a).multiplyScalar(1 - x - y).addScaledVector(b, x).addScaledVector(c, y); let near = Infinity, out = false;
        for (const s of solids) { ray.origin.copy(o).applyMatrix4(s.inv); ray.direction.copy(q.copy(o).add(n)).applyMatrix4(s.inv).sub(ray.origin).normalize(); const h = bvh.get(s.g).raycastFirst(ray, T.DoubleSide); if (!h) continue; const d = q.copy(h.point).applyMatrix4(s.M).distanceTo(o); if (d < 1e-4 || d >= near) continue;
          near = d; out = !!s.vol && h.face.normal.dot(ray.direction) * Math.sign(s.vol) > 0; } // normal and ray in the mesh's own space, where mirroring changes nothing
        all++; if (out || near < 0.3) hidden++; } }
    if (hidden > 0.75 * all) unseen.add(`${name} (${Math.round(100 * hidden / all)} % of it covered)`); }
  return { frame: 'object: x right, y forward, z up, mm', box: window.__m3d.box(), triangles: parts.reduce((s, p) => s + p.triangles, 0), meshes, unseen: [...unseen], mirrored: [...mirrored], inside_out: [...inside], unchecked: [...unchecked], parts };
}
