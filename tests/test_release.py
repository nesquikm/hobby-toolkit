"""Tests of release.py in an invented repository. Run: python3 tests/test_release.py"""
import json, os, subprocess, sys, tempfile, unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent


class Release(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = Path(t.name)
        self.env = {**os.environ, 'TZ': 'UTC', 'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_CONFIG_SYSTEM': os.devnull}
        for k in list(self.env):
            if k.startswith(('GIT_AUTHOR', 'GIT_COMMITTER')):
                del self.env[k]
        self.git('init', '-q', '-b', 'main')
        self.mail('1+sample@users.noreply.github.com')
        self.git('config', 'user.name', 'sample')
        (self.d / 'plugins/kit/.claude-plugin').mkdir(parents=True)
        (self.d / '.claude-plugin').mkdir()
        self.market = {'plugins': [{'name': 'kit', 'description': 'a', 'keywords': ['x']}]}
        self.write('0.1.0')
        self.commit()
        self.git('tag', '-a', 'kit--v0.1.0', '-m', 'x')

    def git(self, *a, **env):
        subprocess.run(['git', '-C', str(self.d), *a], check=True, env={**self.env, **env}, capture_output=True)

    def mail(self, x):
        self.git('config', 'user.email', x)

    def commit(self, text='x', **env):
        self.git('add', '-A')
        self.git('commit', '-qm', text, '--allow-empty', **env)

    def write(self, version, log=None, text='a'):
        (self.d / 'plugins/kit/.claude-plugin/plugin.json').write_text(json.dumps({'name': 'kit', 'version': version, 'description': text, 'keywords': ['x']}))
        (self.d / '.claude-plugin/marketplace.json').write_text(json.dumps(self.market))
        (self.d / 'CHANGELOG.md').write_text(f'# Changelog\n\n## kit [{log or version}] - 2026-01-02\n')

    def run_(self, code, words=''):
        r = subprocess.run([sys.executable, str(HERE / 'release.py'), 'kit', '--repo', str(self.d)], capture_output=True, text=True, env=self.env)
        self.assertEqual(r.returncode, code, r.stdout + r.stderr)
        self.assertIn(words, r.stdout)

    def test_ready(self):
        self.run_(0, 'nothing to release')
        self.write('0.2.0')
        self.run_(1, 'not committed')
        self.commit()
        self.run_(0, 'ready')

    def test_forgotten_bump(self):
        (self.d / 'plugins/kit/new.md').write_text('not in git yet')
        self.run_(1, 'still 0.1.0')
        self.commit()
        self.run_(1, 'still 0.1.0')

    def test_version_goes_down(self):
        self.write('0.0.9')
        self.run_(1, 'went down')

    def test_changelog(self):
        self.write('0.2.0', log='0.1.0')
        self.run_(1, 'CHANGELOG.md is 0.1.0')

    def test_marketplace(self):
        self.write('0.2.0', text='b')
        self.run_(1, 'description differs')
        self.market['plugins'][0]['version'] = '0.2.0'
        self.write('0.2.0')
        self.run_(1, 'holds a version')

    def test_branch(self):
        self.git('checkout', '-qb', 'side')
        self.run_(1, 'on side, not on main')

    def test_address_in_a_message(self):
        self.commit('x\n\nCo-authored-by: A <a@example.com>')
        self.run_(1, 'address in its message')

    def test_no_tag(self):
        self.git('tag', '-d', 'kit--v0.1.0')
        self.run_(1, 'no tag')

    def test_identity(self):
        self.mail('someone@example.com')
        self.run_(1, 'git would write')
        self.commit()
        self.run_(1, 'commit')
        self.git('tag', '-a', 'other--v1.0.0', '-m', 'x')
        self.run_(1, 'tag other--v1.0.0')

    def test_time_zone(self):
        self.commit(TZ='Asia/Tokyo')
        self.run_(1, 'time zone')


if __name__ == '__main__':
    unittest.main()
