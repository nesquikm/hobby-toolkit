#!/usr/bin/env python3
"""Is a plugin ready for its release? Reads files and git, changes nothing, needs no internet.
  python3 tests/release.py <plugin> [--repo FOLDER]
Checks: files of the plugin changed since its last tag <plugin>--v<version> -> the version must be higher; the newest section of that plugin in CHANGELOG.md has the same version;
description and keywords are equal in plugin.json and marketplace.json, which holds no version; git writes a noreply address; commits and tags that are not pushed yet have it too, and the time zone +0000;
everything is committed, on the branch main; a tag of this version points at the files that are here.
It cannot find private data in texts, and does not know what is on GitHub since the last fetch. Exit code: 0 ready, 1 something is wrong, 2 wrong use."""
import json, re, subprocess, sys
from pathlib import Path

NOREPLY = '@users.noreply.github.com'


def main():
    args, repo = sys.argv[1:], Path(__file__).resolve().parents[1]
    if args and args[0] in ('-h', '--help'):
        print(__doc__)
        return 0
    if len(args) == 3 and args[1] == '--repo':
        repo = Path(args[2])
    elif len(args) != 1:
        print(__doc__, file=sys.stderr)
        return 2
    name, bad = args[0], []
    folder = repo / 'plugins' / name
    if not (folder / '.claude-plugin/plugin.json').is_file():
        print(f'no plugin {name}', file=sys.stderr)
        return 2

    def git(*a):
        r = subprocess.run(['git', '-C', str(repo), *a], capture_output=True, text=True)
        if r.returncode:
            print(f'git {" ".join(a)}: {r.stderr.strip()}', file=sys.stderr)
            sys.exit(2)
        return r.stdout.strip()

    plugin = json.loads((folder / '.claude-plugin/plugin.json').read_text())
    entry = next((p for p in json.loads((repo / '.claude-plugin/marketplace.json').read_text())['plugins'] if p['name'] == name), None)
    number = lambda v: tuple(map(int, v.split('.')))
    version = plugin.get('version', '')
    if not re.fullmatch(r'\d+\.\d+\.\d+', version):
        print(f'! version "{version}" is not of the form 1.2.3')
        return 1

    tags = [t for t in git('tag', '-l', f'{name}--v*').split() if re.fullmatch(re.escape(name) + r'--v\d+\.\d+\.\d+', t)]
    if not tags:
        bad.append(f'no tag {name}--v...: cannot tell what changed since the last release')
    else:
        last = max(tags, key=lambda t: number(t.split('--v')[1]))
        old = last.split('--v')[1]
        changed = set(git('diff', '--name-only', last, '--', f'plugins/{name}').split('\n')) | set(git('ls-files', '--others', '--exclude-standard', '--', f'plugins/{name}').split('\n'))
        changed.discard('')
        print(f'{name} {version}, last tag {old}, {len(changed)} file(s) changed since')
        if number(version) < number(old):
            bad.append(f'the version went down from {old}')
        elif changed and version == old:
            bad.append(f'files changed, but the version is still {old}, which has a tag: installed copies would not update. Raise the version (a tag is never moved)')
        elif not changed:
            print('  nothing to release')

    m = re.search(r'^## ' + re.escape(name) + r' \[([^\]]+)\] - (\S+)', (repo / 'CHANGELOG.md').read_text(), re.M)
    if not m or m[1] != version:
        bad.append(f'the newest section of {name} in CHANGELOG.md is {m[1] if m else "missing"}, not {version}')
    elif not re.fullmatch(r'\d{4}-\d\d-\d\d', m[2]):
        bad.append('the section in CHANGELOG.md has no date')
    if not entry:
        bad.append('not in marketplace.json')
    else:
        if 'version' in entry:
            bad.append('marketplace.json holds a version too. Only plugin.json may have it')
        for k in 'description', 'keywords':
            if entry.get(k) != plugin.get(k):
                bad.append(f'{k} differs between plugin.json and marketplace.json, and users see the second')

    if n := len(git('status', '--porcelain').splitlines()):
        bad.append(f'{n} file(s) are not committed')
    if (branch := git('rev-parse', '--abbrev-ref', 'HEAD')) != 'main':
        bad.append(f'on {branch}, not on main: users get what is on main')
    if not git('var', 'GIT_COMMITTER_IDENT').split('>')[0].endswith(NOREPLY):
        bad.append('git would write an address that is not a noreply address')
    pushed = ['--not', '--remotes=origin'] if git('for-each-ref', 'refs/remotes/origin') else []
    for line in git('log', '--format=%h %ae %ce %ad %cd', '--date=format:%z', 'HEAD', *pushed).split('\n'):
        if line:
            h, *mails, za, zc = line.split()
            if len(mails) != 2 or not all(x.endswith(NOREPLY) for x in mails):
                bad.append(f'commit {h} shows an address that is not a noreply address')
            if any(not x.endswith(NOREPLY) for x in re.findall(r'[\w.+-]+@[\w-]+(?:\.[\w-]+)+', git('log', '-1', '--format=%B', h))):
                bad.append(f'commit {h} has an address in its message')
            if (za, zc) != ('+0000', '+0000'):
                bad.append(f'commit {h} shows your time zone')
    for line in git('for-each-ref', '--format=%(refname:short) %(taggeremail) %(taggerdate:format:%z)', 'refs/tags').split('\n'):
        t = line.split()
        if len(t) == 3 and not (t[1].strip('<>').endswith(NOREPLY) and t[2] == '+0000'):
            bad.append(f'tag {t[0]} shows an address or a time zone')
    print('\n'.join('! ' + b for b in bad) if bad else 'ready')
    return bool(bad)


if __name__ == '__main__':
    sys.exit(main())
