// Does the real page work, and does it stay healthy? One command after every edit, and before packing or sharing.
//   node page.mjs <model> [--file packed.html]... [--out dir] [--cycles 6] [--theme dark] [--size 1600x1000] [--dpr 2] [--software]
//   node page.mjs --file packed.html            only the packed page
// <model>: served with a strict content security policy (scripts only from the page and the three.js CDN, no data: fetch, no eval, no .glb) and without localStorage;
//          three.js really comes from the CDN, so this needs internet.
// --file:  opened from the disk with the network off.
// About half a minute for each page, nearly all of it waiting on purpose; two pages run at the same time.
// It loads, waits for the refined still, orbits --cycles times, explodes, isolates, clicks and rests. Exit 1 on: a console error or warning, a failed request, a missing
// test hook, viewer/data older than specs/ or assembly.mjs, a page that never gets ready or never refines, textures or geometries that grow from the third still on (GPU leak), or drawing while idle.
//   --out dir   a screenshot of each page. Other sizes find other faults: --size 390x844 is a phone.
import fs from 'node:fs'; import path from 'node:path'; import { cli, die, launch, fresh, needDeps, num, open, pool, serve, viewerOf } from './lib.mjs';
const o = cli(import.meta.url, { '--file': 'list', '--out': 'value', '--cycles': 'value', '--theme': 'value', '--size': 'value', '--dpr': 'value', '--software': 'flag' }), jobs = [...o._.map((p) => ({ viewer: viewerOf(p).viewer })), ...(o.file || []).map((f) => ({ file: path.resolve(f) }))];
if (!jobs.length) die('usage: node page.mjs <model> [--file packed.html]'); for (const j of jobs) if (j.file && !fs.existsSync(j.file)) die('no such file: ' + j.file);
const size = (o.size || '1600x1000').split('x').map(Number), cycles = num(o.cycles, 6, '--cycles'); if (size.length !== 2 || size.some((x) => !(x > 0))) die('--size: write 1600x1000'); if (cycles < 3) die('--cycles: 3 or more, a leak needs them'); if (o.out) fs.mkdirSync(o.out, { recursive: true }); needDeps(); for (const p of o._) fresh(viewerOf(p));
const HOOKS = 'ready whenReady THREE scene camera controls renderer photo parts match show hide reset isolate setExplode setVariant setQuality setView needsRender'.split(' ');
const browser = await launch({ software: o.software }); let bad = 0; try { await pool(jobs.map((j) => () => check(j))); } finally { await browser.close(); } process.exit(bad ? 1 : 0);

async function check(j) {
  const log = [], res = {}, srv = j.viewer ? await serve(j.viewer) : null, name = j.file ? path.basename(j.file) : path.basename(path.dirname(j.viewer)) + '/viewer', t0 = Date.now(), [W, H] = size;
  try {
    const { page: p } = await open(browser, srv ? srv.url : 'file://' + encodeURI(j.file).replace(/[?#]/g, encodeURIComponent), { size, dpr: num(o.dpr, 2, '--dpr'), offline: !srv, noStorage: !!srv, localThree: false, log }); res.load_ms = Date.now() - t0;
    const gone = await p.evaluate((l) => l.filter((k) => window.__model[k] === undefined), HOOKS); if (gone.length) log.push('missing test hooks: ' + gone.join(', '));
    let patience = 40000; const refined = (what) => p.waitForFunction(() => window.__model.photo.refined, null, { timeout: patience }).catch(() => { log.push('no refined still ' + what); patience = 2000; }), mem = () => p.evaluate(() => { const m = window.__model.renderer.info.memory; return [m.textures, m.geometries]; });
    if (o.theme) { await p.evaluate((t) => { document.documentElement.dataset.theme = t; window.__model.applyTheme?.(); }, o.theme); await p.waitForTimeout(300); } await refined('after loading'); res.first_still_ms = Date.now() - t0;
    if (o.out) { res.picture = path.join(path.resolve(o.out), name.replace(/[^\w.-]+/g, '_') + `${o.theme ? '-' + o.theme : ''}-${W}x${H}.png`); await p.screenshot({ path: res.picture }); }
    // the middle of the largest free piece of the canvas, so that the drag does not land on a panel
    const [cx, cy] = await p.evaluate(() => { const c = window.__model.renderer.domElement, r = c.getBoundingClientRect(); let best = [0, r.x + r.width / 2, r.y + r.height / 2]; for (let i = 2; i < 9; i++) for (let k = 2; k < 9; k++) { const x = r.x + r.width * i / 10, y = r.y + r.height * k / 10; let n = 0; for (const [a, b] of [[0, 0], [70, 0], [-70, 0], [0, 40], [0, -40]]) { const e = document.elementFromPoint(x + a, y + b); if (e && (e === c || e.contains(c))) n++; } const s = n - Math.hypot(i - 5, k - 5) / 20; if (s > best[0]) best = [s, x, y]; } return best.slice(1); });
    const cam = () => p.evaluate(() => window.__model.camera.position.toArray()), c0 = await cam(), m = [await mem()];
    for (let i = 0; i < cycles; i++) { await p.mouse.move(cx, cy); await p.mouse.down(); await p.mouse.move(cx + (i % 2 ? 60 : -60), cy + (i % 3 - 1) * 15, { steps: 4 }); await p.mouse.up(); await p.waitForTimeout(250); await refined('after orbit ' + (i + 1)); m.push(await mem()); if (!i) { const c1 = await cam(); if (c0.every((v, k) => Math.abs(v - c1[k]) < 1e-6)) log.push('dragging does not turn the model'); } }
    res.textures = m.map((x) => x[0]).join(' '); res.geometries = m.map((x) => x[1]).join(' '); const a = m[2], b = m.at(-1); if (b[0] > a[0] || b[1] > a[1]) log.push(`GPU memory grows while orbiting: textures ${a[0]} -> ${b[0]}, geometries ${a[1]} -> ${b[1]}`);
    await p.evaluate(() => window.__model.setExplode(100)); await p.waitForTimeout(400); await refined('exploded'); await p.evaluate(() => window.__model.setExplode(0)); await p.waitForTimeout(400);
    await p.evaluate(() => { const Q = window.__model; Q.isolate(Q.parts().find((x) => x.visible).id); }); await p.waitForTimeout(300); await p.evaluate(() => window.__model.reset()); await p.mouse.click(cx, cy); await p.waitForTimeout(400); await p.evaluate(() => window.__model.reset()); await p.waitForTimeout(300); await refined('after a click');
    await p.waitForTimeout(500); res.idle_frames_in_1s = await p.evaluate(async () => { const i = window.__model.renderer.info.render, f = i.frame; await new Promise((r) => setTimeout(r, 1000)); return i.frame - f; }); if (res.idle_frames_in_1s) log.push('still drawing while idle');
    if (srv) { const f = fs.readdirSync(j.viewer, { recursive: true }).map(String).filter((x) => /\.(glb|exe|zip|step|stp|stl)$/i.test(x)); if (f.length) log.push('files that do not belong in viewer/: ' + f.join(', ')); }
    await p.context().close();
  } catch (e) { log.push('STOPPED: ' + e.message.split('\n')[0]); }
  srv?.close(); if (log.length) bad++; console.log(`${log.length ? 'FAIL' : 'ok  '} ${name}\n${Object.entries(res).map(([k, v]) => `     ${k}: ${v}`).join('\n')}${[...new Set(log)].map((l) => '\n  !! ' + l).join('')}`);
}
