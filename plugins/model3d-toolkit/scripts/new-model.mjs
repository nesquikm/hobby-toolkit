#!/usr/bin/env node
// Starts a new model: copies the template into a new or empty folder, puts the name in, builds viewer/data.
//   node new-model.mjs <folder> --name "Desk lamp" [--empty]
// --empty: without the sample object; one stand-in block is there, so that the page runs from the start.
// Exit 0 ok, 1 the new model does not assemble, 2 wrong use (also: the folder is not empty).
import fs from 'node:fs'; import path from 'node:path'; import { spawnSync } from 'node:child_process'; import { fileURLToPath } from 'node:url';

const usage = 'usage: node new-model.mjs <folder> --name "Desk lamp" [--empty]', stop = (m) => { console.error(m); process.exit(2); };
const argv = process.argv.slice(2); let name, empty = false; const dirs = [];
for (let i = 0; i < argv.length; i++) {
  const a = argv[i];
  if (a === '--help' || a === '-h') { console.log(usage + '\nCopies the template (with its sample object, or with --empty only a stand-in block) and builds viewer/data.\nExit 0 ok, 1 the new model does not assemble, 2 wrong use or folder not empty.'); process.exit(0); }
  else if (a === '--empty') empty = true; else if (a === '--name') { name = argv[++i]; } else if (a.startsWith('-')) stop(`unknown option ${a}\n${usage}`); else dirs.push(a);
}
if (dirs.length !== 1) stop(usage); if (!name?.trim() || name.startsWith('--')) stop(`--name is missing\n${usage}`); name = name.trim(); if (/[\r\n]/.test(name)) stop('--name must be one line');
const here = path.dirname(fileURLToPath(import.meta.url)), from = path.join(here, '..', 'template'), to = path.resolve(dirs[0]), SAMPLE = 'Pocket fan (sample)';
if (!fs.existsSync(path.join(from, 'viewer', 'index.html'))) stop(`template not found: ${from}`);
if (fs.existsSync(to)) { if (!fs.statSync(to).isDirectory()) stop(`${to} is a file`); if (fs.readdirSync(to).some((f) => f !== '.DS_Store')) stop(`${to} is not empty. Choose a new folder: nothing was changed`); }
if ((to + path.sep).startsWith(path.resolve(here, '..') + path.sep)) stop('choose a folder outside the plugin: it is replaced on every update');

// the plugin folder may be read only, so files are written fresh instead of copied with their modes
const KEEP = /^(viewer\/(index\.html|style\.css|app\.js|photo\.js|build\/lib\.js))$/, all = (d) => fs.readdirSync(d, { withFileTypes: true }).flatMap((e) => e.name.startsWith('.') ? [] : e.isDirectory() ? all(path.join(d, e.name)) : [path.join(d, e.name)]);
const put = (base, keep) => { for (const f of all(base)) { const rel = path.relative(base, f).replaceAll('\\', '/'); if (rel.startsWith('viewer/data/') || (base === from && rel.startsWith('_empty/')) || !keep(rel)) continue; fs.mkdirSync(path.dirname(path.join(to, rel)), { recursive: true }); fs.writeFileSync(path.join(to, rel), fs.readFileSync(f)); } };
put(from, (f) => !empty || KEEP.test(f)); if (empty) put(path.join(from, '_empty'), () => true);

const html = (s) => s.replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c])), js = (s) => s.replace(/[\\']/g, '\\$&');
for (const [f, esc] of [['viewer/index.html', html], ['README.md', (s) => s], ['assembly.mjs', js]]) { const p = path.join(to, f), s = fs.readFileSync(p, 'utf8'); if (!s.includes(SAMPLE)) stop(`template damaged: the name is not in ${f}`); fs.writeFileSync(p, s.replaceAll(SAMPLE, () => esc(name))); }
const r = spawnSync(process.execPath, [path.join(here, 'assemble.mjs'), to], { stdio: 'inherit' }); if (r.status !== 0) { console.error('the new model does not assemble'); process.exit(1); }
console.log(`${to}\n  "${name}", ${empty ? 'with a stand-in block' : 'with the sample object'}. Look at it: shots.mjs. Next: specs/, assembly.mjs, viewer/parts.js`);
