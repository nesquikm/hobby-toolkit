// Prepares this computer for the model scripts. Run once; again after a plugin update (it does nothing when all is there).
//   node setup.mjs [--browser] [--check]
// Installs pinned packages (playwright-core, three, three-mesh-bvh, esbuild, meshoptimizer) with npm ci, checked against a lock file and with install scripts off,
// into the folder in M3D_DATA (without it ~/.cache/model3d-toolkit), and looks for a browser.
//   --browser   download a Chromium into the same folder when no Chrome, Chromium or Edge is found (large download)
//   --check     only say what is there
// Exit 0: ready. 1: something is missing, and the text says what.
import { spawnSync } from 'node:child_process'; import fs from 'node:fs'; import path from 'node:path';
import { cli, dataDir, findBrowser, missing, pkgDir, HERE } from './lib.mjs';
const o = cli(import.meta.url, { '--browser': 'flag', '--check': 'flag' }, { max: 0 }), dir = dataDir(), bad = [];
if (+process.versions.node.split('.')[0] < 20) bad.push(`Node 20 or newer is needed, this is ${process.version}`);
const there = path.join(dir, 'package.json'); let foreign = false; if (fs.existsSync(there)) { try { foreign = JSON.parse(fs.readFileSync(there, 'utf8')).name !== 'model3d-toolkit-deps'; } catch { foreign = true; } } else foreign = ['package-lock.json', 'node_modules'].some((f) => fs.existsSync(path.join(dir, f)));
if (foreign) bad.push(`${dir} holds packages of something else. Nothing was installed: set M3D_DATA to a folder of its own`);
else if (missing().length && !o.check) {
  fs.mkdirSync(dir, { recursive: true }); for (const f of ['package.json', 'package-lock.json']) { fs.rmSync(path.join(dir, f), { force: true }); fs.writeFileSync(path.join(dir, f), fs.readFileSync(path.join(HERE, 'deps', f))); } // not copyFile: a read-only plugin folder would leave files that the next update cannot replace
  console.log(`installing ${missing().join(', ')} into ${dir}`);
  const r = spawnSync('npm', ['ci', '--ignore-scripts', '--no-audit', '--no-fund', '--loglevel=error'], { cwd: dir, stdio: ['ignore', 'ignore', 'inherit'], shell: process.platform === 'win32' });
  if (r.error || r.status) bad.push(`npm ci failed${r.error ? ': ' + r.error.message : ''}. Is npm installed, and is there internet?`);
}
if (missing().length) bad.push(`packages missing in ${dir}: ${missing().join(', ')}`); else console.log(`packages: ok (${dir})`);
let exe = findBrowser();
if (!exe && o.browser && !missing().length) { spawnSync(process.execPath, [path.join(pkgDir('playwright-core'), 'cli.js'), 'install', 'chromium', '--no-shell'], { stdio: 'inherit', env: { ...process.env, PLAYWRIGHT_BROWSERS_PATH: path.join(dir, 'browsers') } }); exe = findBrowser(); }
if (exe) console.log(`browser: ${exe}`); else bad.push('no Chrome, Chromium or Edge found: install one, or run this again with --browser');
const uv = spawnSync('uv', ['--version'], { encoding: 'utf8' }); console.log(uv.error || uv.status ? 'uv: not found. The Python tools also run in a virtual environment; each prints how with --help' : `uv: ${uv.stdout.trim()}`);
console.log(bad.length ? bad.map((b) => '!! ' + b).join('\n') : 'ready'); process.exit(bad.length ? 1 : 0);
