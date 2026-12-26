// Shared by the .mjs scripts, not run by itself: options, the installed packages, the browser, a local server with a strict CSP, code used inside the page.
import { spawnSync } from 'node:child_process'; import http from 'node:http'; import fs from 'node:fs'; import os from 'node:os'; import path from 'node:path'; import { createRequire } from 'node:module'; import { fileURLToPath, pathToFileURL } from 'node:url';

export const HERE = path.dirname(fileURLToPath(import.meta.url));
export const die = (text) => { console.error(text); process.exit(2); };  // 2 = wrong use, or the check could not run

// ---- options. An unknown one stops the script: a silently ignored option gives a default result that looks right.
// spec: { '--out': 'value' | 'flag' | 'list' }; returns { _: [positional], out, ... }. --help prints the comment at the top of the script.
export function cli(url, spec, { min = 0, max = 1 } = {}) {
  const help = fs.readFileSync(fileURLToPath(url), 'utf8').split('\n').filter((l, i, a) => a.slice(0, i + 1).every((x) => x.startsWith('//'))).map((l) => l.slice(3)).join('\n');
  const o = { _: [] }, args = process.argv.slice(2);
  if (args.includes('--help') || args.includes('-h')) { console.log(help); process.exit(0); }
  const wrong = (t) => die(`${t}\n\n${help}`);
  for (let i = 0; i < args.length; i++) {
    let a = args[i], v; if (!a.startsWith('--')) { o._.push(a); continue; }
    if (a.includes('=')) { v = a.slice(a.indexOf('=') + 1); a = a.slice(0, a.indexOf('=')); }
    const kind = spec[a], key = a.slice(2); if (!kind) wrong(`unknown option ${a}; known: ${Object.keys(spec).join(' ')}`);
    if (kind === 'flag') { o[key] = true; continue; }
    if (v === undefined) { v = args[++i]; if (v === undefined || v.startsWith('--')) wrong(`${a} needs a value`); }
    if (kind === 'list') (o[key] ||= []).push(v); else o[key] = v;
  }
  if (o._.length < min || o._.length > max) wrong(o._.length < min ? 'something is missing' : `too many arguments: ${o._.join(' | ')} (quote paths with spaces)`);
  return o;
}
export const num = (v, d, name = 'the option') => { if (v === undefined) return d; const n = Number(v); if (!Number.isFinite(n)) die(`${name}: "${v}" is not a number`); return n; };

// ---- installed packages (setup.mjs puts them there)
export function dataDir() {
  const d = process.env.M3D_DATA; if (!d) return path.join(os.homedir(), '.cache', 'model3d-toolkit');
  if (d.includes('${')) die(`M3D_DATA is "${d}": the variable was not filled in. Leave M3D_DATA out to use ~/.cache/model3d-toolkit`);
  return path.resolve(d);
}
export const PINNED = JSON.parse(fs.readFileSync(path.join(HERE, 'deps/package.json'), 'utf8')).dependencies;
export const pkgDir = (name) => path.join(dataDir(), 'node_modules', name);
export function missing() { return Object.entries(PINNED).filter(([n, v]) => { try { return JSON.parse(fs.readFileSync(path.join(pkgDir(n), 'package.json'), 'utf8')).version !== v; } catch { return true; } }).map(([n]) => n); }
export function needDeps() { const m = missing(); if (m.length) die(`not installed yet: ${m.join(', ')} (looked in ${dataDir()}). Run once:  node "${path.join(HERE, 'setup.mjs')}"   with the same M3D_DATA`); }
export const load = async (name) => { needDeps(); const m = await import(pathToFileURL(createRequire(path.join(dataDir(), 'x.js')).resolve(name)).href); return m; };

// ---- browser: a Chromium from the Playwright cache first (it never touches the user's own browser), then an installed Chrome, Chromium or Edge
export function findBrowser() {
  const H = os.homedir(), P = process.platform, E = process.env, ok = (f) => f && fs.existsSync(f);
  const caches = [path.join(dataDir(), 'browsers'), E.PLAYWRIGHT_BROWSERS_PATH, P === 'darwin' ? path.join(H, 'Library/Caches/ms-playwright') : P === 'win32' ? path.join(E.LOCALAPPDATA || H, 'ms-playwright') : path.join(H, '.cache/ms-playwright')];
  const inside = ['chrome-mac-arm64', 'chrome-mac-x64', 'chrome-mac'].flatMap((d) => ['Google Chrome for Testing', 'Chromium'].map((n) => `${d}/${n}.app/Contents/MacOS/${n}`)).concat('chrome-linux64/chrome', 'chrome-linux/chrome', 'chrome-win64/chrome.exe', 'chrome-win/chrome.exe');
  for (const c of caches) { if (!ok(c)) continue;
    for (const d of fs.readdirSync(c).filter((x) => /^chromium-\d+$/.test(x)).sort((a, b) => b.split('-')[1] - a.split('-')[1])) for (const f of inside) if (ok(path.join(c, d, f))) return path.join(c, d, f); }
  const apps = ['Google Chrome', 'Chromium', 'Microsoft Edge'].flatMap((n) => [`/Applications/${n}.app/Contents/MacOS/${n}`, path.join(H, `Applications/${n}.app/Contents/MacOS/${n}`)]);
  const bins = ['google-chrome', 'google-chrome-stable', 'chromium', 'chromium-browser', 'microsoft-edge'].flatMap((n) => (E.PATH || '').split(path.delimiter).filter(Boolean).map((d) => path.join(d, n)));
  const wins = [E.PROGRAMFILES, E['PROGRAMFILES(X86)'], E.LOCALAPPDATA].filter(Boolean).flatMap((d) => ['Google/Chrome/Application/chrome.exe', 'Microsoft/Edge/Application/msedge.exe'].map((f) => path.join(d, f)));
  return (P === 'darwin' ? apps : P === 'win32' ? wins : bins).find(ok);
}
// limit: seconds until the whole run is stopped, so that a hung page does not keep a browser open. It lives in this process: after a hard kill (SIGKILL) the browser may stay and must be closed by hand
export async function launch({ software = false, limit = 900 } = {}) {
  const pw = await load('playwright-core'), exe = findBrowser();
  if (!exe) die(`no Chrome, Chromium or Edge found. Install one, or run:  node "${path.join(HERE, 'setup.mjs')}" --browser`);
  const gl = software ? ['--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist'] : [...(process.platform === 'darwin' ? ['--use-angle=metal'] : ['--enable-unsafe-swiftshader']), '--enable-gpu', '--ignore-gpu-blocklist'];
  const b = await (pw.chromium || pw.default.chromium).launch({ executablePath: exe, args: gl });
  setTimeout(async () => { console.error(`STOPPED: not finished after ${limit} s`); await Promise.race([b.close(), new Promise((r) => setTimeout(r, 5000))]); process.exit(2); }, limit * 1000).unref();
  return b;
}

// ---- model folder and server
export function viewerOf(model) { // <model> or <model>/viewer
  if (!model) die('which model folder?'); const m = path.resolve(model);
  for (const v of [path.join(m, 'viewer'), m]) if (fs.existsSync(path.join(v, 'index.html'))) return { viewer: v, model: v === m && path.basename(m) === 'viewer' ? path.dirname(m) : m };
  die(`no viewer/index.html in ${m}`);
}
// viewer/data older than specs/ or assembly.mjs shows and measures the old numbers, and everything looks right. So every script that opens or packs a model stops here first.
export function fresh({ viewer, model }) {
  if (!['assembly.mjs', 'specs'].every((f) => fs.existsSync(path.join(model, f)))) return console.log(`note: no specs/ and assembly.mjs beside ${viewer}, so nobody knows whether its data is up to date`);
  const r = spawnSync(process.execPath, [path.join(HERE, 'assemble.mjs'), model, '--check'], { encoding: 'utf8' }); if (r.status === 0) return;
  console.error(`STOPPED: viewer/data does not match specs/ and assembly.mjs, a result would be about the old numbers. Run assemble.mjs first.\n${(r.stderr || r.error?.message || '').trim()}`); process.exit(1);
}
// Like a strict page host: scripts only from the page itself and the CDN of the importmap, no data: fetch, no eval, no .glb.
export const CSP = "default-src 'none'; script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; font-src 'self'; connect-src 'self'; worker-src 'self' blob:";
const MIME = { '.html': 'text/html', '.js': 'text/javascript', '.mjs': 'text/javascript', '.css': 'text/css', '.json': 'application/json', '.svg': 'image/svg+xml', '.png': 'image/png', '.jpg': 'image/jpeg', '.webp': 'image/webp', '.woff2': 'font/woff2' };
export async function serve(root) { // the system picks a free port
  root = fs.realpathSync(root); const bvh = path.join(pkgDir('three-mesh-bvh'), 'build/index.module.js');
  const srv = http.createServer((q, r) => {
    let u; try { u = decodeURIComponent(q.url.split('?')[0]); } catch { r.writeHead(400); return r.end(); }
    const f = u === '/__m3d/bvh.js' ? bvh : path.join(root, u.endsWith('/') ? u + 'index.html' : u); if (u === '/favicon.ico') { r.writeHead(204); return r.end(); }
    if (f !== bvh && !f.startsWith(root + path.sep) || !fs.existsSync(f) || !fs.statSync(f).isFile()) { r.writeHead(404); return r.end(); }
    if (/\.glb$/i.test(f)) { r.writeHead(403); return r.end(); }
    r.writeHead(200, { 'content-type': MIME[path.extname(f).toLowerCase()] || 'application/octet-stream', 'content-security-policy': CSP, 'cache-control': 'no-store' }); fs.createReadStream(f).pipe(r); });
  await new Promise((ok) => srv.listen(0, '127.0.0.1', ok));
  return { url: `http://127.0.0.1:${srv.address().port}/`, close: () => { srv.closeAllConnections(); srv.close(); } };
}

// ---- open the page and wait for window.__model.ready. log collects everything that went wrong.
export async function open(browser, url, { size = [1400, 900], dpr = 1, offline = false, noStorage = false, localThree = true, log = [] } = {}) {
  const ctx = await browser.newContext({ viewport: { width: size[0], height: size[1] }, deviceScaleFactor: dpr, offline, colorScheme: 'light' }), p = await ctx.newPage();
  if (localThree) await ctx.route('https://cdn.jsdelivr.net/npm/three@' + PINNED.three + '/**', (r) => { // the same files from the installed package: quicker, and works without internet
    const f = path.join(pkgDir('three'), decodeURIComponent(new URL(r.request().url()).pathname.split(`three@${PINNED.three}/`)[1])); return fs.existsSync(f) ? r.fulfill({ path: f, contentType: 'text/javascript', headers: { 'access-control-allow-origin': '*' } }) : r.continue(); });
  let died; const dead = new Promise((_, no) => { died = no; }); dead.catch(() => {}); // after a script error wait 3 s for the other messages, not the full minute
  p.on('console', (m) => { if (/error|warning/.test(m.type()) && !/ReadPixels/.test(m.text())) log.push(`${m.type()}: ${m.text().slice(0, 300)}`); });
  p.on('pageerror', (e) => { log.push('page error: ' + e.message); setTimeout(() => died(new Error('the page never got ready')), 3000); });
  p.on('requestfailed', (r) => log.push(`request failed: ${r.url().slice(0, 200)} ${r.failure()?.errorText || ''}`)); p.on('response', (r) => { if (r.status() >= 400) log.push(`HTTP ${r.status()}: ${r.url().slice(0, 200)}`); });
  p.on('crash', () => { log.push('the page crashed'); died(new Error('the page crashed')); });
  await p.addInitScript(INPAGE); if (noStorage) await p.addInitScript(() => Object.defineProperty(window, 'localStorage', { get() { throw new DOMException('denied', 'SecurityError'); } }));
  await p.goto(url); await Promise.race([dead, p.waitForFunction(() => { const m = window.__model; if (m && !m.__seen) { m.__seen = true; m.whenReady?.catch?.(() => { m.__failed = true; }); } return m?.ready === true || m?.__failed; }, null, { timeout: 60000 })]);
  if (await p.evaluate(() => window.__model.ready !== true)) throw new Error('the page reports that loading failed');
  return { page: p, ctx, log };
}
// open the model for a measuring script; a page that does not start is a finding (exit 1), not a crash
export async function openModel(model, opts = {}) {
  const v = viewerOf(model); needDeps(); fresh(v); const srv = await serve(v.viewer), browser = await launch(opts), log = [], close = async () => { await browser.close(); srv.close(); };
  const more = async (o = {}) => { try { return await open(browser, srv.url, { ...opts, ...o, log }); } catch (e) { console.error(`the viewer did not start: ${e.message.split('\n')[0]}\n${[...new Set(log)].map((l) => '  !! ' + l).join('\n')}`); await close(); process.exit(1); } };
  return { ...v, srv, browser, log, close, more, ...(await more()) };
}
// one state of the model: { variant: {key: value}, hide: [ids], show: [ids], isolate: id, explode: 0-100 }
export const stage = (page, s = {}) => page.evaluate((s) => window.__m3d.stage(s), s);
export const variants = (list = []) => Object.fromEntries(list.map((t) => { const i = t.indexOf('='); if (i < 1) die(`--variant ${t}: write key=value`); return [t.slice(0, i), t.slice(i + 1)]; }));
export async function untested(page, given = []) { // which other states the model has: each needs its own run
  const l = await page.evaluate(() => (window.__model.variants || []).filter((v) => v.options?.length > 1).map((v) => [v.key, v.options.map((o) => String(o.value ?? o)), String(v.default ?? v.options[0].value ?? v.options[0])])), keys = given.map((g) => g.split('=')[0]);
  const more = l.filter(([k]) => !keys.includes(k)).flatMap(([k, o, d]) => o.filter((x) => x !== d).map((x) => `--variant ${k}=${x}`)); return more.length ? `note: other states of this model were not looked at: ${more.join('  ')}` : ''; }
export const ids = (t) => (t ? t.split(',').map((x) => x.trim()).filter(Boolean) : undefined);
export const glob = (g) => new RegExp('^' + g.split('*').map((x) => x.replace(/[.+?^${}()|[\]\\]/g, '\\$&')).join('.*') + '$');
// <model>/collisions.json: overlaps, gaps and loose parts that are right, each with its reason
export function rules(model) {
  const f = path.join(model, 'collisions.json'); if (!fs.existsSync(f)) return { allowed: [], floating: [], clearance: [] };
  let j; try { j = JSON.parse(fs.readFileSync(f, 'utf8')); } catch (e) { die(`${f}: ${e.message}`); }
  const need = { allowed: ['a', 'b', 'max_mm', 'why'], floating: ['id', 'why'], clearance: ['rotor', 'part', 'min_mm', 'why'] }, out = {};
  for (const k of Object.keys(j)) if (!need[k] && !/^(_|\$|note)/.test(k)) die(`${f}: unknown key "${k}"; known: ${Object.keys(need).join(', ')}`);
  for (const [k, keys] of Object.entries(need)) out[k] = (j[k] || []).map((r) => { for (const q of keys) if (r[q] === undefined || r[q] === '') die(`${f}: a rule in "${k}" has no "${q}": ${JSON.stringify(r)}`); return { ...r, used: 0 }; });
  return out;
}

// ---- runs inside the page
function INPAGE() {
  window.__m3d = {
    // every visible mesh of an object, instanced ones once per instance: cb(mesh, matrixWorld, instanceDeterminant)
    meshes(root, cb) { const Q = window.__model, T = Q.THREE, others = new Set(Q.parts().map((p) => p.object)); for (let o = root; o; o = o.parent) if (!o.visible) return;
      const go = (o) => { if (!o.visible || (o !== root && others.has(o))) return;
        if (o.isMesh && [].concat(o.material).some((m) => m && m.visible !== false && !(m.transparent && m.opacity === 0))) { if (o.isInstancedMesh) for (let i = 0; i < o.count; i++) { const l = new T.Matrix4(); o.getMatrixAt(i, l); cb(o, new T.Matrix4().multiplyMatrices(o.matrixWorld, l), l.determinant()); } else cb(o, o.matrixWorld, 1); }
        o.children.forEach(go); }; go(root); },
    // size of these objects (all parts when left out) in the object frame. A flat print is lifted off its face by a few hundredths of a millimetre, which is no size: it counts only where it reaches further
    box(roots) { const Q = window.__model, v = new Q.THREE.Vector3(), B = [[1e9, 1e9, 1e9], [-1e9, -1e9, -1e9]], P = [[1e9, 1e9, 1e9], [-1e9, -1e9, -1e9]], r3 = (x) => Math.round(x * 1000) / 1000;
      for (const root of roots || Q.parts().map((p) => p.object)) this.meshes(root, (m, M) => { const a = m.geometry.attributes.position, [lo, hi] = m.userData.decal ? P : B; for (let i = 0; i < a.count; i++) { v.fromBufferAttribute(a, i).applyMatrix4(M); [-v.x, v.z, v.y].forEach((c, k) => { lo[k] = Math.min(lo[k], c); hi[k] = Math.max(hi[k], c); }); } });
      const lo = B[0].map((x, k) => (P[0][k] < x - 0.05 ? P[0][k] : x)), hi = B[1].map((x, k) => (P[1][k] > x + 0.05 ? P[1][k] : x));
      return { min: lo.map(r3), max: hi.map(r3), size: hi.map((h, k) => r3(h - lo[k])), centre: hi.map((h, k) => r3((h + lo[k]) / 2)) }; },
    // signed volume of a closed mesh (negative: its faces look inwards); 0 = open, null = too big to test. Pinholes at a lathe pole or a seam (under 2 % of the edges) are let through
    volume(g) { this.known ||= new Map(); if (this.known.has(g)) return this.known.get(g); const T = window.__model.THREE, a = g.attributes.position, I = g.index, n = I ? I.count : a.count, at = (i) => (I ? I.getX(i) : i); let out = null;
      if (n <= 1.5e6) { g.computeBoundingBox(); const c = g.boundingBox.getCenter(new T.Vector3()), q = Math.max(1e-9, g.boundingBox.getSize(new T.Vector3()).length() * 1e-6), key = new Map(), id = new Uint32Array(a.count);
        for (let i = 0; i < a.count; i++) { const k = `${Math.round(a.getX(i) / q)},${Math.round(a.getY(i) / q)},${Math.round(a.getZ(i) / q)}`; let j = key.get(k); if (j === undefined) key.set(k, j = key.size); id[i] = j; }
        const N = key.size, E = new Map(), A = new T.Vector3(), B = new T.Vector3(), C = new T.Vector3(); let V = 0, loose = 0; for (let i = 0; i + 2 < n; i += 3) { const p = [at(i), at(i + 1), at(i + 2)], w = p.map((x) => id[x]); if (w[0] === w[1] || w[1] === w[2] || w[2] === w[0]) continue;
          for (let k = 0; k < 3; k++) { const x = w[k], y = w[(k + 1) % 3], e = x < y ? x * N + y : y * N + x; E.set(e, (E.get(e) || 0) + (x < y ? 1 : -1)); } A.fromBufferAttribute(a, p[0]).sub(c); B.fromBufferAttribute(a, p[1]).sub(c); C.fromBufferAttribute(a, p[2]).sub(c); V += A.dot(B.cross(C)) / 6; }
        for (const x of E.values()) if (x) loose++; out = loose < 0.02 * E.size ? V : 0; } this.known.set(g, out); return out; },
    async stage(s) { const Q = window.__model; Q.reset(); for (const [k, v] of Object.entries(s.variant || {})) { await Q.setVariant(k, v); } Q.setExplode(s.explode || 0);
      for (const l of [s.show, s.hide, s.isolate && [s.isolate]]) for (const id of l || []) { const n = Q.match([id]); if (!n || !n.length) throw new Error('no such part or group: ' + id); }
      if (s.show) Q.show(s.show, true); if (s.hide) Q.hide(s.hide); if (s.isolate) Q.isolate(s.isolate); await this.settle(); },
    async settle() { const Q = window.__model, key = () => { Q.scene.updateMatrixWorld(true); return Q.parts().map((p) => p.object.matrixWorld.elements.map((e) => e.toFixed(4)).join()).join(); }; let a = key(), same = 0; // wait until nothing moves
      for (let i = 0; i < 300 && same < 3; i++) { await new Promise((r) => requestAnimationFrame(r)); const b = key(); same = a === b ? same + 1 : 0; a = b; } if (same < 3) throw new Error('the parts never stop moving'); },
  };
}
export async function pool(jobs, n = 2) { const out = []; let i = 0; await Promise.all(Array.from({ length: Math.min(n, jobs.length) }, async () => { while (i < jobs.length) { const k = i++; out[k] = await jobs[k](); } })); return out; }
