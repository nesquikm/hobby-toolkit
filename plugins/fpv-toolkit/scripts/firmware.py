#!/usr/bin/env python3
"""Firmware ledger: what is installed, what is released, how old that knowledge is. A new release is news, not advice.
  firmware.py status                           installed against the newest release last seen; no network
  firmware.py look [ID ...]                    ask GitHub about the github: rows and remember the answer
  firmware.py seen ID VERSION --read WHEN_HOW      note the newest version Claude or you read on the page of a url: row
  firmware.py installed ID VERSION --read WHEN_HOW     note what a device now reports (writes fleet.json, the old value goes into the log)
WHEN_HOW is text with a date, like "2026-12-01 CLI version".
Options: --fleet FILE_OR_FOLDER (see fleet.py).
Writes firmware-state.json and firmware-log.md next to fleet.json. A look that failed is reported as FAILED, never as "unchanged".
Exit code: 0 everything known and current, 1 something to read, 2 wrong use or a broken file."""
import argparse, datetime, functools, json, os, re, shutil, subprocess, sys, tempfile, urllib.error, urllib.request
from pathlib import Path

sys.dont_write_bytecode = True  # the plugin folder is read only
import fleet

API, WEB, AGENT = 'https://api.github.com', 'https://github.com', 'fpv-toolkit'
PAGE, TIMEOUT, OLD_DAYS = 100, 30, 30
NUMBERED = re.compile(r'[vV]?(\d+(?:\.\d+)+)(.*)\Z', re.S)
STAGE = re.compile(r'[-_. ]?(alpha|beta|rc)[-_. ]?(\d*)\Z', re.I)
ROLLING = re.compile(r'(?:^|[-_. ])(nightly|latest|snapshot|dev|continuous)(?:$|[-_. ])', re.I)
STAGES = {'alpha': 0, 'beta': 1, 'rc': 2, '': 3}


# ---- versions

def parse(version):
    """(number texts, stage) of a version, or None. Stage: (rank, n) with a release above rc above beta above alpha; a text if the ending is unknown."""
    m = NUMBERED.match(re.sub(r'\s*\([^()]*\)\s*\Z', '', version.strip()))  # "3.5.3 (abc123)": the commit is not part of the version
    if not m:
        return None
    s = STAGE.match(m[2])
    return m[1].split('.'), (STAGES[s[1].lower()], int(s[2] or 0)) if s else (3, 0) if not m[2] else m[2].lower()


def compare(a, b):
    """-1, 0 or 1; None if these two cannot be ordered."""
    a, b = parse(a), parse(b)
    if not a or not b:
        return None
    for i in range(max(len(a[0]), len(b[0]))):
        x, y = (p[0][i] if i < len(p[0]) else None for p in (a, b))
        # 01.00.0500 and 01.00.05.00 are two notations, and 1.05 may mean less or more than 1.4: padded numbers only compare at equal width
        if i and x and y and len(x) != len(y) and any(len(n) > 1 and n[0] == '0' for n in (x, y)):
            return None
        x, y = int(x or 0), int(y or 0)
        if x != y:
            return -1 if x < y else 1
    if a[1] == b[1]:
        return 0
    if isinstance(a[1], str) or isinstance(b[1], str):
        return None
    return -1 if a[1] < b[1] else 1


def newest(versions):
    """Those that no other one beats, equal ones once. More than one: they cannot be ordered."""
    top = []
    for v in versions:
        if any(compare(v, t) in (-1, 0) for t in top):
            continue
        top = [t for t in top if compare(t, v) != -1] + [v]
    return top


def line_of(version):
    """The release line: 2.12 of v2.12.6."""
    p = parse(version)
    return '.'.join(str(int(n)) for n in p[0][:2]) if p else None


# ---- GitHub

def releases(repo):
    """The newest published releases as [(tag, date, is a pre-release)], newest first."""
    q = urllib.request.Request(f'{API}/repos/{repo}/releases?per_page={PAGE}', headers={'User-Agent': AGENT, 'Accept': 'application/vnd.github+json'})
    with urllib.request.urlopen(q, timeout=TIMEOUT) as r:
        data = json.loads(r.read().decode('utf-8'))
    if not isinstance(data, list) or not all(isinstance(x, dict) and isinstance(x.get('tag_name'), str) and isinstance(x.get('prerelease'), bool) for x in data):
        raise ValueError('the answer is not a list of releases')
    return [(x['tag_name'], str(x.get('published_at') or '')[:10], x['prerelease']) for x in data if not x.get('draft')]


def tags(repo):
    """All tag names, over the git protocol. An empty home folder keeps your GitHub login and git settings out of the question."""
    with tempfile.TemporaryDirectory() as home:
        env = {k: v for k, v in os.environ.items() if not k.startswith(('GIT_', 'SSH_', 'XDG_'))}
        env.update(HOME=home, USERPROFILE=home, GIT_CONFIG_NOSYSTEM='1', GIT_TERMINAL_PROMPT='0', GIT_HTTP_USER_AGENT=AGENT)
        r = subprocess.run(['git', '-c', 'credential.helper=', 'ls-remote', '--tags', '--refs', f'{WEB}/{repo}.git'],
                           cwd=home, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=2 * TIMEOUT)
    if r.returncode:
        raise ValueError('git: ' + (r.stderr.decode('utf-8', 'replace').strip().splitlines() or ['no message'])[-1])
    return [x.split('\trefs/tags/', 1)[1] for x in r.stdout.decode('utf-8', 'replace').splitlines() if '\trefs/tags/' in x]


def digest(found, method):
    """What is worth remembering of a list of releases. Raises ValueError when it gives no answer."""
    if not found:
        raise ValueError('no releases there')
    stable, pre, unread = {}, {}, []
    for tag, date, flagged in found:
        p = parse(tag)
        if ROLLING.search(tag):
            continue
        if not p:
            if not flagged:
                unread.append(tag)
        elif flagged or (method == 'tags' if isinstance(p[1], str) else p[1][0] < 3):
            pre[tag] = date
        else:
            stable[tag] = date
    if not stable and not pre:
        raise ValueError('no version number in any name: ' + (clean(', '.join(unread[:3])) or 'only rolling builds'))
    top = newest(stable)
    if len(top) > 1:
        raise ValueError('cannot tell which release is the newest: ' + ', '.join(clean(t) for t in top[:4]))
    best = top[0] if top else None
    lines = {}
    for tag in stable:
        lines.setdefault(line_of(tag), []).append(tag)
    order = functools.cmp_to_key(lambda t, u: compare(t, u) or 0)
    r = {'method': method, 'stable': best, 'stable_date': stable.get(best, ''),
         'pre': [{'tag': t, 'date': d} for t, d in sorted(pre.items(), key=lambda i: order(i[0]), reverse=True) if best is None or compare(t, best) != -1],
         'lines': {k: newest(v)[0] for k, v in lines.items() if len(newest(v)) == 1}}
    if method == 'releases':
        last = max(stable, key=lambda t: stable[t], default=None)
        if best and stable[last] > stable[best]:
            r['by_date'] = {'tag': last, 'date': stable[last]}
        r['unread'] = [clean(t) for t, d, f in found if t in unread and d >= r['stable_date']][:5]
    return r


def ask(repo):
    """What GitHub says about a repository: the release list, or the bare tags if that cannot be had. Raises ValueError with both reasons."""
    why = []
    for method, get in (('releases', releases), ('tags', lambda r: [(t, '', False) for t in tags(r)])):
        try:
            r = digest(get(repo), method)
            if why:
                r['why_tags'] = why[0]
            return r
        except urllib.error.HTTPError as e:
            why.append(f'{method}: HTTP {e.code}' + (' (too many questions from this address? wait an hour)' if e.code in (403, 429) else ' (no such public repository?)' if e.code == 404 else ''))
            e.close()
        except Exception as e:  # network, git missing, timeouts, broken answers: every one is a failed look and must be reported as one
            why.append(f'{method}: {clean(str(e) or type(e).__name__)}')
    raise ValueError('; '.join(why))


# ---- files

def clean(text):
    """Text from outside, safe for a terminal and one line of the log."""
    return re.sub(r'[^\x20-\x7e]+', ' ', str(text)).strip()[:200]


def now():
    return datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0)


def today():
    return datetime.date.today().isoformat()


def write(file, data):
    """Replace a JSON file in one step: a crash leaves the old one."""
    file = Path(os.path.realpath(file))
    handle, tmp = tempfile.mkstemp(dir=file.parent, prefix=file.name + '.')
    try:
        with os.fdopen(handle, 'w', encoding='utf-8') as f:
            f.write(json.dumps(data, indent=2, ensure_ascii=False) + '\n')
            f.flush()
            os.fsync(f.fileno())
        if file.exists():
            shutil.copymode(file, tmp)
        else:
            os.chmod(tmp, 0o644)
        os.replace(tmp, file)
    except BaseException:
        os.unlink(tmp)
        raise


def state_file(f):
    return f.root / 'firmware-state.json'


def read_state(f):
    file = state_file(f)
    if not file.exists():
        return {'version': 1, 'rows': {}}
    d = fleet.read(file)
    try:
        good = d['version'] == 1
        for x in d['rows'].values():
            good &= isinstance(x['track'], str) and all(isinstance(p['tag'], str) for p in x.get('pre', []))
            good &= all(isinstance(v, (str, type(None))) for v in (x.get('stable'), x.get('stable_date'), *x.get('lines', {}).values()))
            for t in ([x['looked']] if x.get('looked') else []) + ([x['failed']['when'], x['failed']['why']][:1] if x.get('failed') else []):
                good &= datetime.datetime.fromisoformat(t).tzinfo is not None
    except (KeyError, TypeError, ValueError, AttributeError):
        good = False
    if not good:
        fleet.stop(f'{file} is damaged. Move it away and run `look`: it is made again, only the memory of earlier looks is lost')
    return d


def log(f, lines):
    file = f.root / 'firmware-log.md'
    old = file.read_text(encoding='utf-8') if file.exists() else ''
    start = '# Firmware log\n\n' if not old else '' if old.endswith('\n') else '\n'
    with open(file, 'a', encoding='utf-8') as out:
        out.write(start + ''.join(f'- {today()} {x}\n' for x in lines))


def row(f, i):
    for x in f.firmware:
        if x['id'] == i:
            return x
    fleet.stop(f'no firmware "{i}" in {f.file}. There: ' + (', '.join(x['id'] for x in f.firmware) or 'none'))


def known(state, x):
    """What was seen for a row; nothing if the row now follows another place."""
    s = state['rows'].get(x['id'])
    return s if s and s['track'] == x['track'] else {'track': x['track']}


def dated(text):
    """The --read text, which must say when."""
    m = re.search(r'\b\d{4}-\d\d-\d\d\b', text)
    try:
        day = datetime.date.fromisoformat(m[0]) if m else None
    except ValueError:
        day = None
    if not day or re.search(r'[\x00-\x1f]', text) or not text.replace(m[0], '').strip(' ,.;:'):
        fleet.stop('--read needs a date and how it was read, like "2026-12-01 CLI version"')
    if day > datetime.date.today() + datetime.timedelta(days=1):
        fleet.stop(f'--read: {day} is in the future')
    return text.strip()


def version_text(v):
    if not v.strip() or re.search(r'[\x00-\x1f]', v) or len(v) > 80:
        fleet.stop('VERSION must be one short line')
    return v.strip()


# ---- commands

def verdict(x, s):
    """(sentence, is there something to read) for installed against released."""
    have, best = x.get('installed'), s.get('stable')
    if not have:
        return f'installed version NOT KNOWN: read it off the device. Newest release seen: {best or "none"}', True
    if not s.get('looked'):
        return f'installed {have}; NEVER LOOKED for releases', True
    if not best:
        return f'installed {have}; no stable release seen', True
    c = compare(have, best)
    if c is None:
        return f'installed {have}, newest seen {best}: these two CANNOT BE ORDERED by a script, read the page', True
    if c == 0:
        return f'installed {have} = the newest release seen', False
    if c > 0:
        return f'installed {have} is NEWER than the newest release seen, {best}: a test build, or a wrong entry?', True
    return f'installed {have}, NEWER RELEASE SEEN: {best}' + (f' of {s["stable_date"]}' if s.get('stable_date') else '') + ' (news, not advice)', True


def describe(x, s):
    """The lines of one row, and whether there is something to read."""
    text, todo = verdict(x, s)
    out = [f'{x["id"]}: {x["name"]} on {x.get("device") or "no device"}', '  ' + text]
    if x.get('installed') and x.get('read'):
        out.append(f'  read: {x["read"]}')
    if x.get('hold'):
        out.append(f'  HOLD: {x["hold"]}')
    have, line = x.get('installed') or '', s.get('lines', {}).get(line_of(x.get('installed') or '') or '')
    if line and line != s.get('stable') and compare(have, line) == -1:
        out.append(f'  newest in the line you are on ({line_of(have)}): {line}')
    if s.get('pre'):
        more = len(s['pre']) - 3
        out.append('  pre-releases: ' + ', '.join(p['tag'] + (f' ({p["date"]})' if p.get('date') else '') for p in s['pre'][:3]) + (f' and {more} more' if more > 0 else ''))
    if s.get('by_date'):
        out.append(f'  published later, but with a lower number: {s["by_date"]["tag"]} ({s["by_date"]["date"]}). An older line, or did the numbering change?')
    if s.get('unread'):
        out.append('  releases without a readable version number: ' + ', '.join(s['unread']))
        todo = True
    if s.get('looked'):
        days = (now() - datetime.datetime.fromisoformat(s['looked'])).days
        age = 'in the FUTURE, check the clock' if days < 0 else 'today' if days == 0 else f'{days} days ago'
        old = days < 0 or days > OLD_DAYS
        todo |= old
        out.append(f'  last look that worked: {s["looked"][:10]}, {age}' + (': TOO OLD to say anything about today' if old and days > 0 else '') + (f' ({s["source"]})' if s.get('source') else ''))
        if s.get('method') == 'tags':
            todo = True
            out.append(f'  WEAK: from tag names only ({s.get("why_tags", "")}); a tag may be no release, or a pre-release')
    if s.get('failed'):
        todo = True
        out.append(f'  LAST LOOK FAILED {s["failed"]["when"][:10]}: {s["failed"]["why"]}')
    return out, todo


def status(f):
    state, todo = read_state(f), False
    if not f.firmware:
        print(f'no firmware in {f.file}: nothing is watched')
        return 1
    for x in f.firmware:
        lines, more = describe(x, known(state, x))
        todo |= more
        print('\n'.join(lines))
    return 1 if todo else 0


def changes(x, old, new):
    """What a look found that was not known before, as log lines."""
    name, weak = f'{x["id"]} ({x["name"]})', ' (from tag names only)' if new.get('method') == 'tags' else ''
    r = []
    if not old.get('looked'):
        r.append(f'{name}: first look, newest release {new.get("stable") or "none"}{weak}')
    elif old.get('stable') != new.get('stable'):
        c = compare(old['stable'], new['stable']) if old.get('stable') and new.get('stable') else -1 if new.get('stable') else 1
        r.append(f'{name}: ' + (('new version tag ' if weak else 'new release ') if c == -1 else 'the newest release is now LOWER, was one withdrawn? ' if c == 1 else 'newest release changed ') + f'{old.get("stable") or "none"} -> {new.get("stable") or "none"}{weak}')
    before = {p['tag'] for p in old.get('pre', [])}
    fresh = [p['tag'] for p in new.get('pre', []) if p['tag'] not in before]
    if fresh:
        r.append(f'{name}: pre-release {", ".join(fresh[:5])}{weak}')
    return r


def look(f, only):
    rows = [row(f, i) for i in only] or f.firmware
    state, answers, todo, news = read_state(f), {}, False, []
    if not rows:
        print(f'no firmware in {f.file}: nothing to look for')
        return 1
    for x in rows:
        old = known(state, x)
        if x['track'].startswith('url:'):
            todo = True
            print(f'{x["id"]}: NOT LOOKED AT, a script cannot read this page. Read {x["track"][4:]} and note the result with `seen`')
            continue
        repo = x['track'].split(':', 1)[1]
        if repo.lower() not in answers:
            try:
                answers[repo.lower()] = ask(repo)
            except ValueError as e:
                answers[repo.lower()] = str(e)
        a = answers[repo.lower()]
        if isinstance(a, str):
            todo = True
            state['rows'][x['id']] = {**old, 'failed': {'when': now().isoformat(), 'why': a}}
            print(f'{x["id"]}: FAILED, nothing is known about new releases of {repo}: {a}')
            continue
        new = {'track': x['track'], 'looked': now().isoformat(), **a}
        if a['method'] == 'tags':  # tags have no pre-release mark: keep the marks that an earlier look saw
            marked = {p['tag'] for p in old.get('pre', [])}
            if new['stable'] in marked:
                new.update(stable=old.get('stable'), stable_date=old.get('stable_date', ''), pre=old['pre'])
            elif new['stable'] == old.get('stable'):
                new['stable_date'] = old.get('stable_date', '')
        found = changes(x, old, new)
        news += found
        state['rows'][x['id']] = new
        lines, more = describe(x, new)
        todo |= more or bool(found)
        print('\n'.join(lines + ['  CHANGED: ' + n.split(': ', 1)[1] for n in found] + ([] if found else ['  no new tag since the look before' if a['method'] == 'tags' else '  nothing changed since the look before'])))
    if news:
        log(f, news)
    write(state_file(f), state)
    return 1 if todo else 0


def seen(f, i, version, how):
    x, state = row(f, i), read_state(f)
    if not x['track'].startswith('url:'):
        fleet.stop(f'"{i}" is followed on GitHub: use `look {i}`')
    version, how = version_text(version), dated(how)
    old = known(state, x)
    day = re.search(r'\d{4}-\d\d-\d\d', how)[0]
    new = {'track': x['track'], 'looked': f'{day}T00:00:00+00:00', 'method': 'page', 'stable': version, 'source': how}
    if day == today() or new['looked'] > now().isoformat():
        new['looked'] = now().isoformat()
    if old.get('looked') and new['looked'][:10] < old['looked'][:10]:
        fleet.stop(f'"{i}" was already read later, on {old["looked"][:10]}: nothing was changed')
    found = changes(x, old, new)
    if found:
        log(f, [n + f'; {how}' for n in found])
    state['rows'][i] = new
    write(state_file(f), state)
    lines, todo = describe(x, new)
    print('\n'.join(lines))
    return 1 if todo else 0


def installed(f, i, version, how):
    x, state = row(f, i), read_state(f)
    version, how = version_text(version), dated(how)
    was = f'{x.get("installed") or "not known"}' + (f' ({x["read"]})' if x.get('read') else '')
    x.update(installed=version, read=how)
    bad = fleet.problems(f.data)
    if bad:
        fleet.stop('\n'.join(bad))
    log(f, [f'{i} ({x["name"]}): installed {version} ({how}), before: {was}'])
    write(f.file, f.data)
    print(f'{i}: installed {version} ({how})\n  before: {was}')
    if not parse(version):
        print('  this is no version number that a script can compare')
    if x.get('hold'):
        print(f'  HOLD is still in fleet.json: {x["hold"]}\n  Is it over? Then set "hold" to null')
    print('  ' + verdict(x, known(state, x))[0])
    return 0


def main(argv=None):
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument('--fleet', default=argparse.SUPPRESS)
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False, parents=[common])
    sub = ap.add_subparsers(dest='cmd', required=True)
    add = lambda name: sub.add_parser(name, parents=[common], allow_abbrev=False)
    add('status')
    add('look').add_argument('ids', nargs='*', metavar='ID')
    for name in ('seen', 'installed'):
        p = add(name)
        p.add_argument('id', metavar='ID')
        p.add_argument('version', metavar='VERSION')
        p.add_argument('--read', required=True, metavar='WHEN_HOW')
    a = ap.parse_args(argv)
    f = fleet.load(getattr(a, 'fleet', None))
    try:
        if a.cmd == 'status':
            return status(f)
        if a.cmd == 'look':
            return look(f, a.ids)
        return (seen if a.cmd == 'seen' else installed)(f, a.id, a.version, a.read)
    except (OSError, UnicodeDecodeError) as e:
        fleet.stop(f'cannot read or write a file: {e}')


if __name__ == '__main__':
    sys.exit(main())
