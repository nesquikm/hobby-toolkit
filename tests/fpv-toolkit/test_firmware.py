"""Tests of firmware.py. Synthetic data, a local web server and a local git repository; no internet.
Run: python3 tests/fpv-toolkit/test_firmware.py. With FPV_TEST_NETWORK=1 one test also asks the real GitHub."""
import contextlib, datetime, http.server, io, json, os, subprocess, sys, tempfile, threading, unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
SCRIPTS = Path(__file__).resolve().parents[2] / 'plugins/fpv-toolkit/scripts'
sys.path.insert(0, str(SCRIPTS))
import firmware as fw


def rel(tag, date='2026-01-02', pre=False):
    return tag, date, pre


BASE = [rel('nightly', '2026-03-01', True), rel('v2.12.6', '2026-02-01'), rel('v2.11.0', '2025-06-01')]


class Versions(unittest.TestCase):
    def test_order(self):
        for low, high in (('4.5.2', '2026.6.2'), ('4.5.2', '4.5.10'), ('v2.11.0', '2.12.0'), ('3.5.3-RC1', '3.5.3'), ('3.5.3-RC1', '3.5.3-RC2'), ('3.5.2', '3.5.3-RC1'), ('2026.6.0-rc9', '2026.6.0-rc10'),
                          ('2025.12.5-alpha', '2025.12.5'), ('1.0-alpha2', '1.0-beta1'), ('1.0-beta9', '1.0rc1'), ('v2.19rc1', 'v2.19'), ('0.19', '0.19.2'), ('V01.00.0400', 'v01.00.0500'),
                          ('01.00.07.00', '01.00.08.00'), ('4.5.2-custom', '4.6.0'), ('3.5.3 (abc123)', '3.5.4')):
            self.assertEqual((fw.compare(low, high), fw.compare(high, low)), (-1, 1), (low, high))

    def test_equal(self):
        for a, b in (('v2.11.0', '2.11.0'), ('2.17', 'v2.17.0'), ('3.5.3-RC1', 'v3.5.3-rc1'), ('3.5.3 (abc123)', '3.5.3')):
            self.assertEqual(fw.compare(a, b), 0, (a, b))

    def test_no_order(self):
        for a, b in (('01.00.0500', '01.00.05.00'), ('1.05', '1.4'), ('4.5.2-custom', '4.5.2'), ('nightly', '4.5.2'), ('V216', 'V117'), ('', '1.0'), ('4.5.2x', '4.5.2-rc1')):
            self.assertIsNone(fw.compare(a, b), (a, b))
            self.assertIsNone(fw.compare(b, a), (b, a))


class Digest(unittest.TestCase):
    def test_newest_stable_and_pre(self):
        d = fw.digest(BASE + [rel('v3.0.0-rc1', pre=True), rel('v3.0.0-rc2', pre=True), rel('v2.12.0-rc1', pre=True), rel('v2.11.9', '2026-02-20')], 'releases')
        self.assertEqual((d['stable'], d['stable_date']), ('v2.12.6', '2026-02-01'))
        self.assertEqual([p['tag'] for p in d['pre']], ['v3.0.0-rc2', 'v3.0.0-rc1'])
        self.assertEqual(d['lines']['2.11'], 'v2.11.9')
        self.assertEqual(d['by_date']['tag'], 'v2.11.9')

    def test_marks_are_believed_both_ways(self):
        self.assertEqual(fw.digest([rel('v2.0', pre=True), rel('v1.9')], 'releases')['stable'], 'v1.9')
        self.assertEqual(fw.digest([rel('v2.0-RC1'), rel('v1.9')], 'releases')['stable'], 'v1.9')

    def test_rolling_builds_are_no_releases(self):
        self.assertEqual(fw.digest(BASE + [rel('v9.0.0-nightly'), rel('latest')], 'releases')['stable'], 'v2.12.6')

    def test_no_answer(self):
        for found in ([], [rel('nightly')], [rel('test-one')], [rel('v2.0'), rel('v2.0-special')]):
            with self.assertRaises(ValueError):
                fw.digest(found, 'releases')

    def test_unreadable_new_release_is_mentioned(self):
        self.assertEqual(fw.digest(BASE + [rel('spring-edition', '2026-03-03')], 'releases')['unread'], ['spring-edition'])

    def test_only_pre_releases(self):
        self.assertIsNone(fw.digest([rel('v0.1-rc1', pre=True)], 'releases')['stable'])


class Base(unittest.TestCase):
    ROWS = [{'id': 'radio-os', 'device': 'main', 'name': 'RadioOS', 'track': 'github:example/radio', 'installed': '2.12.6', 'read': '2026-01-05 About screen', 'hold': None}]

    def setUp(self):
        t = tempfile.TemporaryDirectory(prefix='firmware test ')
        self.addCleanup(t.cleanup)
        self.dir = Path(t.name).resolve()
        self.rows(self.ROWS)
        self.found, self.tags = {'example/radio': list(BASE)}, {}
        self.asked = []
        for name, table in (('releases', self.found), ('tags', self.tags)):
            p = mock.patch.object(fw, name, self.fake(name, table))
            p.start()
            self.addCleanup(p.stop)

    def fake(self, name, table):
        def get(repo):
            self.asked.append((name, repo))
            if repo not in table:
                raise OSError('planted: no network')
            return table[repo]
        return get

    def rows(self, rows):
        self.data = {'version': 1, 'backups': 'backups', 'radios': {'main': {'name': 'Ραδιόφωνο', 'volume': None}}, 'firmware': json.loads(json.dumps(rows))}
        (self.dir / 'fleet.json').write_text(json.dumps(self.data), encoding='utf-8')

    def run_(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            try:
                code = fw.main([*args, '--fleet', str(self.dir)])
            except SystemExit as e:
                code = e.code
        return code, out.getvalue()

    def text(self, name):
        f = self.dir / name
        return f.read_text(encoding='utf-8') if f.exists() else ''

    @property
    def state(self):
        return json.loads(self.text('firmware-state.json'))['rows']['radio-os']


class Look(Base):
    def test_clean_case(self):
        self.assertEqual(self.run_('look')[0], 1)  # the first look is news
        log = self.text('firmware-log.md')
        self.assertIn('v2.12.6', log)
        code, out = self.run_('look')
        self.assertEqual(code, 0, out)
        self.assertIn('nothing changed', out)
        self.assertEqual(self.text('firmware-log.md'), log)
        code, out = self.run_('status')
        self.assertEqual(code, 0, out)
        self.assertIn('= the newest release seen', out)

    def test_new_release(self):
        self.run_('look')
        self.found['example/radio'].insert(0, rel('v2.12.7', '2026-04-01'))
        code, out = self.run_('look')
        self.assertEqual(code, 1)
        self.assertIn('CHANGED: new release v2.12.6 -> v2.12.7', out)
        self.assertIn('news, not advice', out)
        self.assertIn('v2.12.6 -> v2.12.7', self.text('firmware-log.md'))
        self.assertEqual(self.run_('status')[0], 1)

    def test_new_pre_release(self):
        self.run_('look')
        self.found['example/radio'].insert(0, rel('v3.0.0-rc1', pre=True))
        code, out = self.run_('look')
        self.assertEqual(code, 1)
        self.assertIn('CHANGED: pre-release v3.0.0-rc1', out)
        self.assertEqual(self.state['stable'], 'v2.12.6')
        self.assertEqual(self.run_('look')[0], 0)

    def test_withdrawn_release(self):
        self.run_('look')
        self.found['example/radio'].remove(rel('v2.12.6', '2026-02-01'))
        self.assertIn('withdrawn', self.run_('look')[1])

    def test_failure_is_never_unchanged(self):
        self.run_('look')
        log, kept = self.text('firmware-log.md'), self.state
        del self.found['example/radio']
        code, out = self.run_('look')
        self.assertEqual(code, 1)
        self.assertIn('FAILED', out)
        self.assertIn('planted', out)
        for word in ('nothing changed', 'newest release seen', 'no new tag'):
            self.assertNotIn(word, out)
        self.assertEqual(self.text('firmware-log.md'), log)
        self.assertEqual((self.state['stable'], self.state['looked']), (kept['stable'], kept['looked']))
        code, out = self.run_('status')
        self.assertEqual(code, 1)
        self.assertIn('LAST LOOK FAILED', out)
        self.found['example/radio'] = list(BASE)
        self.assertEqual(self.run_('look')[0], 0)
        self.assertNotIn('failed', self.state)

    def test_one_failure_does_not_hide_the_others(self):
        self.rows([{**self.ROWS[0], 'id': 'bad', 'track': 'github:example/gone'}, *self.ROWS])
        code, out = self.run_('look')
        self.assertEqual(code, 1)
        self.assertIn('bad: FAILED', out)
        self.assertEqual(self.state['stable'], 'v2.12.6')

    def test_tags_are_the_weak_fallback(self):
        self.found['example/radio'].append(rel('v2.13.0', '2026-02-02', True))  # a pre-release only by its mark
        self.run_('look')
        self.tags['example/radio'] = ['nightly', 'v2.13.0', 'v2.12.6', 'v2.12.5', 'v3.0.0-rc1']
        del self.found['example/radio']
        code, out = self.run_('look')
        self.assertEqual(code, 1)
        self.assertIn('WEAK', out)
        self.assertNotIn('nothing changed', out)
        self.assertEqual(self.state['stable'], 'v2.12.6')
        self.assertEqual(self.run_('status')[0], 1)

    def test_url_row_is_not_passed_over(self):
        self.rows([{**self.ROWS[0], 'track': 'url:https://example.com/notes'}])
        code, out = self.run_('look')
        self.assertEqual(code, 1)
        self.assertIn('NOT LOOKED AT', out)
        self.assertEqual(self.asked, [])
        self.assertIn('NEVER LOOKED', self.run_('status')[1])

    def test_one_question_per_repository(self):
        self.rows([self.ROWS[0], {**self.ROWS[0], 'id': 'second', 'track': 'github:Example/Radio'}])
        self.found['Example/Radio'] = list(BASE)
        self.run_('look')
        self.assertEqual(len(self.asked), 1)

    def test_only_the_named_row(self):
        self.rows([self.ROWS[0], {**self.ROWS[0], 'id': 'second', 'track': 'github:example/other'}])
        self.run_('look', 'radio-os')
        self.assertEqual(self.asked, [('releases', 'example/radio')])
        self.assertEqual(self.run_('look', 'nobody')[0], 2)

    def test_nothing_to_watch(self):
        self.rows([])
        self.assertEqual((self.run_('look')[0], self.run_('status')[0]), (1, 1))

    def test_crash_while_writing_keeps_the_old_state(self):
        self.run_('look')
        before = self.text('firmware-state.json')
        self.found['example/radio'].insert(0, rel('v2.12.7'))
        with mock.patch.object(fw.os, 'replace', side_effect=OSError('planted')):
            self.assertEqual(self.run_('look')[0], 2)
        self.assertEqual(self.text('firmware-state.json'), before)
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), ['firmware-log.md', 'firmware-state.json', 'fleet.json'])


class Status(Base):
    def test_never_looked_and_unknown(self):
        self.assertIn('NEVER LOOKED', self.run_('status')[1])
        self.rows([{k: v for k, v in self.ROWS[0].items() if k not in ('installed', 'read')}])
        self.run_('look')
        code, out = self.run_('status')
        self.assertEqual(code, 1)
        self.assertIn('NOT KNOWN', out)

    def test_age(self):
        self.run_('look')
        for days, code, word in ((29, 0, '29 days ago'), (31, 1, 'TOO OLD'), (-2, 1, 'FUTURE')):
            with mock.patch.object(fw, 'now', return_value=datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=days, minutes=1)):
                got, out = self.run_('status')
            self.assertEqual(got, code, out)
            self.assertIn(word, out)

    def test_hold_line_and_order(self):
        self.rows([{**self.ROWS[0], 'installed': '2.11.0', 'hold': '2026-02-02 wait for reports'}])
        self.found['example/radio'].append(rel('v2.11.9'))
        self.run_('look')
        code, out = self.run_('status')
        self.assertEqual(code, 1)
        for word in ('NEWER RELEASE SEEN: v2.12.6', 'HOLD: 2026-02-02 wait', '(2.11): v2.11.9'):
            self.assertIn(word, out)
        for version, word in (('9.0', 'is NEWER'), ('custom', 'CANNOT BE ORDERED')):
            self.rows([{**self.ROWS[0], 'installed': version}])
            code, out = self.run_('status')
            self.assertEqual(code, 1)
            self.assertIn(word, out)

    def test_another_track_forgets_the_old_answer(self):
        self.run_('look')
        self.rows([{**self.ROWS[0], 'track': 'github:example/fork'}])
        self.assertIn('NEVER LOOKED', self.run_('status')[1])

    def test_damaged_state(self):
        for text in ('{', '[]', '{"version": 1}', '{"version": 1, "rows": {"radio-os": 5}}', '{"version": 1, "rows": {"radio-os": {"track": "x", "looked": "yesterday"}}}'):
            (self.dir / 'firmware-state.json').write_text(text)
            for cmd in ('status', 'look'):
                self.assertEqual(self.run_(cmd)[0], 2, text)
            self.assertEqual(self.text('firmware-state.json'), text)

    def test_wrong_use(self):
        for args in (('status', '--nonsense'), ('update',), ('installed', 'radio-os', '2.13')):
            self.assertEqual(self.run_(*args)[0], 2)


class Notes(Base):
    def test_installed(self):
        self.run_('look')
        code, out = self.run_('installed', 'radio-os', '2.13.0', '--read', '2026-02-03 About screen')
        self.assertEqual(code, 0, out)
        want = json.loads(json.dumps(self.data))
        want['firmware'][0].update(installed='2.13.0', read='2026-02-03 About screen')
        self.assertEqual(json.loads(self.text('fleet.json')), want)
        self.assertIn('Ραδιόφωνο', self.text('fleet.json'))
        self.assertIn('2.13.0 (2026-02-03 About screen), before: 2.12.6 (2026-01-05 About screen)', self.text('firmware-log.md'))

    def test_installed_refuses(self):
        before = self.text('fleet.json')
        far = str(datetime.date.today() + datetime.timedelta(days=9))
        for version, how in (('2.13', 'About screen'), ('2.13', '2026-02-31 screen'), ('2.13', '2026-02-03'), ('2.13', far + ' screen'), ('', '2026-02-03 screen'), ('2.13\n- x', '2026-02-03 screen')):
            self.assertEqual(self.run_('installed', 'radio-os', version, '--read', how)[0], 2, (version, how))
        self.assertEqual(self.run_('installed', 'nobody', '1.0', '--read', '2026-02-03 screen')[0], 2)
        self.assertEqual(self.text('fleet.json'), before)
        self.assertEqual(self.text('firmware-log.md'), '')

    def test_hold_stays(self):
        self.rows([{**self.ROWS[0], 'hold': 'wait'}])
        self.assertIn('HOLD is still', self.run_('installed', 'radio-os', '2.13', '--read', '2026-02-03 screen')[1])
        self.assertEqual(json.loads(self.text('fleet.json'))['firmware'][0]['hold'], 'wait')

    def test_log_by_hand_without_a_line_end(self):
        (self.dir / 'firmware-log.md').write_text('# My log\n- by hand')
        self.run_('look')
        self.assertTrue(self.text('firmware-log.md').startswith('# My log\n- by hand\n- '))

    def test_seen(self):
        today = str(datetime.date.today())
        self.assertEqual(self.run_('seen', 'radio-os', '2.13', '--read', today + ' page')[0], 2)  # a GitHub row
        self.rows([{**self.ROWS[0], 'installed': 'V01.00.0400', 'track': 'url:https://example.com/notes'}])
        code, out = self.run_('seen', 'radio-os', 'V01.00.0500', '--read', today + ' release notes')
        self.assertEqual(code, 1)
        self.assertIn('NEWER RELEASE SEEN: V01.00.0500', out)
        log = self.text('firmware-log.md')
        self.run_('seen', 'radio-os', 'V01.00.0500', '--read', today + ' release notes')
        self.assertEqual(self.text('firmware-log.md'), log)
        self.assertEqual(self.run_('seen', 'radio-os', 'V01.00.0400', '--read', '2020-01-01 old page')[0], 2)
        self.assertEqual(self.state['stable'], 'V01.00.0500')


class Transport(unittest.TestCase):
    """The real releases() and tags(), against a local server and a local repository."""
    def setUp(self):
        self.answer, self.headers = (200, b'[]'), []
        test = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                test.headers.append((self.path, dict(self.headers)))
                self.send_response(test.answer[0])
                self.end_headers()
                self.wfile.write(test.answer[1])

            def log_message(self, *a):
                pass
        server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(lambda: (server.shutdown(), server.server_close(), thread.join()))
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.dir = Path(t.name)
        for p in (mock.patch.object(fw, 'API', f'http://127.0.0.1:{server.server_address[1]}'), mock.patch.object(fw, 'WEB', self.dir.as_uri()),
                  mock.patch.dict(os.environ, {'no_proxy': '127.0.0.1', 'GITHUB_TOKEN': 'planted-token', 'GH_TOKEN': 'planted-token'})):
            p.start()
            self.addCleanup(p.stop)

    def repo(self, *names):
        d = self.dir / 'example/radio.git'
        env = {**os.environ, 'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_CONFIG_NOSYSTEM': '1'}
        git = lambda *a: subprocess.run(['git', '-c', 'user.name=t', '-c', 'user.email=t@example.com', *a], check=True, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        git('init', '--bare', str(d))
        tree = subprocess.run(['git', '-C', str(d), 'hash-object', '-t', 'tree', '-w', '--stdin'], input=b'', check=True, env=env, stdout=subprocess.PIPE).stdout.decode().strip()
        head = git('-C', str(d), 'commit-tree', tree, '-m', 'x').stdout.decode().strip()
        for n in names:
            git('-C', str(d), 'tag', '-a', n, '-m', n, head)

    def test_releases(self):
        self.answer = 200, json.dumps([{'tag_name': 'v1.2', 'prerelease': False, 'published_at': '2026-01-02T03:04:05Z'}]).encode()
        d = fw.ask('example/radio')
        self.assertEqual((d['method'], d['stable'], d['stable_date']), ('releases', 'v1.2', '2026-01-02'))
        path, headers = self.headers[0]
        self.assertTrue(path.startswith('/repos/example/radio/releases'))
        self.assertEqual(headers['User-Agent'], 'fpv-toolkit')
        self.assertNotIn('planted-token', str(headers))

    def test_fallback_to_tags(self):
        self.repo('v1.2', 'v1.3', 'v1.4-rc1', 'latest')
        for answer in ((403, b''), (404, b''), (200, b'[]'), (200, b'[{"tag_'), (200, b'{"message": "limit"}'), (200, b'[{"tag_name": "v9"}]')):
            self.answer = answer
            d = fw.ask('example/radio')
            self.assertEqual((d['method'], d['stable'], [p['tag'] for p in d['pre']]), ('tags', 'v1.3', ['v1.4-rc1']), answer)
            self.assertTrue(d['why_tags'])

    def test_both_fail(self):
        self.answer = 500, b''
        for prepare in (lambda: None, lambda: self.repo()):  # no repository, then one without tags
            prepare()
            with self.assertRaises(ValueError) as e:
                fw.ask('example/radio')
            self.assertIn('HTTP 500', str(e.exception))
            self.assertIn('tags: ', str(e.exception))

    def test_no_git(self):
        self.answer = 500, b''
        with mock.patch.object(fw.subprocess, 'run', side_effect=FileNotFoundError('git')), self.assertRaises(ValueError):
            fw.ask('example/radio')

    @unittest.skipUnless(os.environ.get('FPV_TEST_NETWORK'), 'needs the internet')
    def test_real_github(self):
        with mock.patch.object(fw, 'API', 'https://api.github.com'), mock.patch.object(fw, 'WEB', 'https://github.com'):
            a = fw.digest(fw.releases('betaflight/betaflight'), 'releases')
            b = fw.digest([(t, '', False) for t in fw.tags('betaflight/betaflight')], 'tags')
        self.assertIsNotNone(fw.compare(a['stable'], '4.5.2'))
        self.assertIsNotNone(b['stable'])


if __name__ == '__main__':
    unittest.main()
