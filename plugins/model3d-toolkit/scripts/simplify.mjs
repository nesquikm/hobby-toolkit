// Fewer triangles in a .gltf.json made by sdf.py or cad2json.py, without visible change: positions and normals both count.
//   node simplify.mjs <file.gltf.json> [--err 0.01] [--out other.gltf.json]
// --err: how far the surface may move, in mm. Streaks on flat or softly curved faces mean it was too large. Without --out the file is replaced.
import fs from 'node:fs'; import { cli, die, load, num } from './lib.mjs';
const o = cli(import.meta.url, { '--err': 'value', '--out': 'value' }, { min: 1 }), err = num(o.err, 0.01, '--err'), file = o._[0]; if (!(err > 0)) die('--err must be above 0'); if (!fs.existsSync(file)) die('no such file: ' + file);
const S = (await load('meshoptimizer')).MeshoptSimplifier; await S.ready; const js = JSON.parse(fs.readFileSync(file, 'utf8')), uri = js.buffers?.[0]?.uri || ''; if (js.asset?.generator !== 'model3d-toolkit') die('only for files written by sdf.py or cad2json.py');
const src = Buffer.from(uri.slice(uri.indexOf(',') + 1), 'base64'), bin = new Uint8Array(src).buffer, chunks = []; let len = 0, was = 0, now = 0;
const put = (i, arr) => { const b = Buffer.from(arr.buffer, arr.byteOffset, arr.byteLength), pad = -b.length & 3; js.bufferViews[i].byteOffset = len; js.bufferViews[i].byteLength = b.length; chunks.push(b, Buffer.alloc(pad)); len += b.length + pad; };
for (const n of js.nodes) for (const p of js.meshes[n.mesh].primitives) { const A = js.accessors, V = js.bufferViews, ap = A[p.attributes.POSITION], an = A[p.attributes.NORMAL], ai = A[p.indices], s = n.scale[0];
  const P16 = new Int16Array(bin, V[ap.bufferView].byteOffset, ap.count * 4), N16 = new Int16Array(bin, V[an.bufferView].byteOffset, ap.count * 4), I = Uint32Array.from(new (ai.componentType === 5125 ? Uint32Array : Uint16Array)(bin, V[ai.bufferView].byteOffset, ai.count));
  const P = new Float32Array(ap.count * 3), N = new Float32Array(ap.count * 3); for (let i = 0; i < ap.count; i++) for (let k = 0; k < 3; k++) { P[3 * i + k] = P16[4 * i + k] / 32767 * s; N[3 * i + k] = N16[4 * i + k] / 32767; }
  // the weight turns a normal error into a length: 0.1 of a normal (about 6 degrees) counts like 2.5 x err
  const [idx] = S.simplifyWithAttributes(I, P, 3, N, 3, [25 * err, 25 * err, 25 * err], null, 0, err, ['ErrorAbsolute']); was += I.length / 3; now += idx.length / 3;
  const map = new Map(), out = new Uint32Array(idx.length); idx.forEach((v, i) => { let j = map.get(v); if (j === undefined) map.set(v, j = map.size); out[i] = j; }); const m = map.size, Q = new Int16Array(m * 4), M = new Int16Array(m * 4), lo = [32767, 32767, 32767], hi = [-32768, -32768, -32768];
  for (const [v, j] of map) for (let k = 0; k < 3; k++) { const x = Q[4 * j + k] = P16[4 * v + k]; M[4 * j + k] = N16[4 * v + k]; lo[k] = Math.min(lo[k], x); hi[k] = Math.max(hi[k], x); }
  put(ap.bufferView, Q); put(an.bufferView, M); put(ai.bufferView, m > 65535 ? out : Uint16Array.from(out)); Object.assign(ap, { count: m, min: lo, max: hi }); an.count = m; Object.assign(ai, { count: idx.length, componentType: m > 65535 ? 5125 : 5123 }); }
const all = Buffer.concat(chunks); js.buffers = [{ byteLength: all.length, uri: 'data:application/octet-stream;base64,' + all.toString('base64') }]; fs.writeFileSync(o.out || file, JSON.stringify(js)); console.log(`simplified ${was} -> ${now} triangles (--err ${err} mm)`);
