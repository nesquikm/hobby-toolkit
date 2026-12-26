"""Do the texts and the scripts of a plugin agree?   commands.py check <plugin>            names, options, paths, limits of the skills
                                                  commands.py script <plugin> <skill>   the commands of a SKILL.md as a shell script. A placeholder <own files> becomes $OWN_FILES"""
import json, re, subprocess, sys
from pathlib import Path

if len(sys.argv) != {'check': 3, 'script': 4}.get(sys.argv[1] if len(sys.argv) > 1 else '') or not (Path(sys.argv[2]) / '.claude-plugin/plugin.json').is_file(): print(__doc__); sys.exit(2)
mode, root = sys.argv[1], Path(sys.argv[2]); S = root / 'scripts'
if mode == 'script':
    out = ''.join(re.findall(r'^```bash\n(.*?)^```', (root / 'skills' / sys.argv[3] / 'SKILL.md').read_text(), re.S | re.M))
    if not out: sys.exit(f'no commands in {sys.argv[3]}')
    out = '\n'.join(l.replace('<model>', '$MODEL-empty') if '--empty' in l else l for l in out.split('\n'))
    out = re.sub(r'<([a-z][a-z ]*)>', lambda m: '$' + m[1].upper().replace(' ', '_'), out)
    if '<' in re.sub(r'#.*', '', out): sys.exit('unknown placeholder in ' + out)
    print('set -eu\ntrap \'echo "FAILED at: $BASH_COMMAND" >&2\' ERR\n' + out); sys.exit()

plugin = json.loads((root / '.claude-plugin/plugin.json').read_text())['name']
LINES, CHARS = {'fpv-toolkit': (200, 1000)}.get(plugin, (500, 1536))     # of a SKILL.md, and of its description
OTHER = {'--help', '--script', '--bind', '--directory', '--marketplace',      # options of other programs
         '--show-toplevel', '--json', '--ignore-existing', '--norsrc', '--noextattr', '--noacl', '--install'}
EXAMPLES = {'0123456789abcdef01234567', '89abcdef0123456789abcdef'}     # the only controller numbers a plugin may show, both invented
bad, helps = [], {}
def options(script):
    if script not in helps:
        f = S / script; cmd = ['node'] if f.suffix == '.mjs' else ['uv', 'run', '-q', '--script'] if '# /// script' in f.read_text() else ['python3', '-B']
        r = subprocess.run([*cmd, f, '--help'], capture_output=True, text=True); helps[script] = set(re.findall(r'(?<![\w-])--[a-z][a-z-]*', r.stdout))
        if r.returncode or not r.stdout: bad.append(f'{script} --help fails')
    return helps[script]
source = ' '.join(f.read_text() for f in S.iterdir() if f.suffix in ('.mjs', '.py'))
texts, said = [*root.glob('skills/*/SKILL.md'), *root.glob('references/*.md'), root / 'README.md'], {}
for f in texts:
    t, n = f.read_text(), f.relative_to(root)
    for s in set(re.findall(r'[\w-]+\.(?:mjs|py)\b', t)) - {'assembly.mjs', 'grip.py', 'json.py'}:
        if not (S / s).exists(): bad.append(f'{n}: no script {s}')
    for line in re.sub(r'\\\n', ' ', t).split('\n'):  # options named on the same line as one script, else somewhere in the scripts
        names = {s for s in re.findall(r'[\w-]+\.(?:mjs|py)\b', line) if (S / s).exists()}
        for o in set(re.findall(r'(?<![\w-])--[a-z][a-z-]*', line)) - OTHER:
            if not (any(o in options(s) for s in names) if names else re.search(rf'(?<![\w-]){o}(?![\w-])', source) or o[2:] in source and plugin == 'model3d-toolkit'): bad.append(f'{n}: {o} is not an option of {" or ".join(sorted(names)) or "any script"}')
    for p in re.findall(r'\$\{CLAUDE_PLUGIN_ROOT\}/([\w./-]+)', t):
        if not (root / p).exists(): bad.append(f'{n}: no {p}')
    if 'CLAUDE_PLUGIN' in t and f.name != 'SKILL.md': bad.append(f'{n}: a plugin variable is not filled in outside SKILL.md')
    for s in re.findall(rf'{plugin}:([\w-]+)', t):
        if not (root / 'skills' / s / 'SKILL.md').exists(): bad.append(f'{n}: no skill {s}')
    if f.name == 'SKILL.md':
        head = t.split('---')[1]; d = re.search(r'description: >-\n(.*?)\n[a-z-]+:', head, re.S).group(1)
        if len(t.split('\n')) > LINES or len(d) > CHARS or '<' in d or f'name: {f.parent.name}\n' not in head: bad.append(f'{n}: too long, wrong name, or angle brackets in the description')
        for q in re.findall(r'"([^"]+)"', ' '.join(d.split()).lower()):  # two skills with one example phrase compete
            if said.setdefault(q, n) != n: bad.append(f'{n}: "{q}" is also an example in {said[q]}')
readme = (root.parent.parent / 'README.md')
for s in root.glob('skills/*'):
    if s.name not in (root / 'README.md').read_text(): bad.append(f'README.md: skill {s.name} is missing')
    if readme.is_file() and f'/{plugin}:{s.name}' not in readme.read_text(): bad.append(f'the README of the repository: /{plugin}:{s.name} is missing')
for f in root.rglob('*'):
    if not f.is_file() or f.suffix not in ('.md', '.mjs', '.js', '.py', '.json', '.html', '.css', '.c', '.h'): continue
    t = f.read_text(); n = f.relative_to(root)
    if m := re.search(r'/Users/\w|/home/[a-z]+/|/tmp/claude', t): bad.append(f'{n}: a path of one computer: {m[0]}')
    if m := set(re.findall(r'\b(?=[0-9a-f]*\d)[0-9a-f]{24}\b', t)) - EXAMPLES: bad.append(f'{n}: is this the number of a real controller? {m}')

if plugin == 'model3d-toolkit':
    for f in S.glob('*.py'):  # the way without uv installs the same versions
        t = f.read_text(); deps = re.search(r'^# dependencies = \[(.*)\]$', t, re.M); pip = re.search(r'/bin/pip" install (.*)', t)
        if deps and (not pip or pip[1].split() != re.findall(r'"([^"]+)"', deps[1])): bad.append(f'scripts/{f.name}: the pip line and the dependencies differ')
    photo, ref = (root / 'template/viewer/photo.js').read_text(), (root / 'references/renderer.md').read_text()
    for k in ('DEFAULTS', 'LITE'):
        real, told = re.search(rf'export const {k} = \{{.*?samples: (\d+)', photo, re.S)[1], re.search(rf'`{k}\.samples` = (\d+)', ref)
        if not told or told[1] != real: bad.append(f'references/renderer.md: {k}.samples is {real} in photo.js')
    hooks = set(re.findall(r'`(\w+)(?:\([^`]*\))?`', ref.split('## Test hooks')[1])) - {'needsRender', 'rotor', 'window'}
    app = (root / 'template/viewer/app.js').read_text().split('window.__model = {')[1]
    bad += [f'references/renderer.md: hook {h} is not in app.js' for h in hooks if not re.search(rf'\b{h}\b', app)]
print('\n'.join('  ' + b for b in bad) or f'{len(texts)} texts, {len(helps)} scripts'); sys.exit(bool(bad))
