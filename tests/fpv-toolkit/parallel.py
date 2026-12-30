"""Runs the slow tests of one file side by side: parallel.py test_osd RealBetaflight test_digital_clean_both_versions
The other classes run together with the last name, which fills the download cache ($FPV_DATA). Then every other test of the slow class runs in a process
of its own with its own copy of that cache, so no two builds meet. Fails if the number of tests that ran is not the number of tests in the file."""
import os, re, subprocess, sys, tempfile, time, unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.dont_write_bytecode = True
module, slow, first = sys.argv[1:]
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
names = [t.id() for suite in unittest.defaultTestLoader.loadTestsFromName(module) for t in suite]
rest = [n for n in names if n.startswith(f'{module}.{slow}.') and not n.endswith('.' + first)]
if f'{module}.{slow}.{first}' not in names or not rest: sys.exit('no such test')


def run(ids, data):
    t0 = time.time()
    r = subprocess.run([sys.executable, '-B', '-m', 'unittest', *ids], capture_output=True, text=True, cwd=HERE, env={**os.environ, 'FPV_DATA': str(data)})
    n = re.search(r'^Ran (\d+) test', r.stderr, re.M)
    ok = r.returncode == 0 and n and int(n[1]) == len(ids) and 'skipped' not in r.stderr.split('Ran ')[-1]
    print(('ok    ' if ok else 'FAIL  ') + (ids[0] if len(ids) == 1 else f'{len(ids)} quick tests and {first}') + f' ({time.time() - t0:.0f} s)' + ('' if ok else '\n' + r.stdout + r.stderr), flush=True)
    return len(ids) if ok else 0


def alone(n):
    with tempfile.TemporaryDirectory() as t:
        subprocess.run(['cp', '-Rc' if sys.platform == 'darwin' else '-R', str(cache), t + '/da ta'], check=True)     # -c: a clone, no real copy
        return run([n], t + '/da ta')


with tempfile.TemporaryDirectory() as t:
    cache = Path(os.environ.get('FPV_DATA') or t + '/da ta')
    done = run([n for n in names if n not in rest], cache)
    if done:
        with ThreadPoolExecutor(8) as pool: done += sum(pool.map(alone, rest))
print(f'{done} of {len(names)} tests passed'); print('OK' if done == len(names) else 'FAILED'); sys.exit(done != len(names))
