"""
Measures what a run costs on the machine that runs it. Each run of the tool is made in a new process, so that no import and no cache of an earlier run is
counted, and the least time of three runs is kept. The cases are the made-up project of the tests, a slice of the standard library of the interpreter that
is changed by a seeded list of edits, a tree of many small files, a tree of large files, and the number of git processes that a run starts. The tests of the
budget use these functions and compare them with the limits that are written in tests/test_budget.py. Run it to see the numbers, with --json to get them as one JSON
object, or with --update to put them into tests/reference/measured.json under the version of the interpreter:

    python scripts/measure_budget.py [--json | --update]

MIT licence.
"""
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from tests import support, test_reference  # noqa: E402

CHILD = r'''
import json, resource, sys, time
from revision_diff import api, report


def peak():
    # On Linux the figure that getrusage gives for a process that a bigger process started can hold the size of the bigger one, so I read the peak of this process.
    try:
        with open('/proc/self/status') as f:
            for line in f:
                if line.startswith('VmHWM:'):
                    return int(line.split()[1]) * 1024
    except OSError:
        pass
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return rss if sys.platform == 'darwin' else rss * 1024


t = time.perf_counter()
r = api.diff(sys.argv[1], 'v1', 'v2', git=sys.argv[2])
took = time.perf_counter() - t
rss = peak()
print(json.dumps({'seconds': took, 'bytes': len(report.canonical(r)), 'rss': rss, 'verdict': r['verdict'], 'files': r['summary']['totals']['to']['files'],
                  'functions': r['summary']['totals']['to']['functions'], 'definitions': sum(r['summary']['definitions'].values())}))
'''


def environment():
    env = {k: v for k, v in os.environ.items() if k in ('PATH', 'TMPDIR', 'LANG', 'SYSTEMROOT')}
    import code_facts
    env['PYTHONPATH'] = os.pathsep.join([ROOT, os.path.dirname(os.path.dirname(code_facts.__file__))])
    return env


def counting_git(work):
    """A program in place of git that writes down one line for each process that it starts and runs the real one."""
    log = os.path.join(work, 'git.log')
    path = os.path.join(work, 'counting-git')
    with open(path, 'w') as f:
        f.write('#!/bin/sh\necho x >> "%s"\nexec "%s" "$@"\n' % (log, shutil.which('git')))
    os.chmod(path, 0o755)
    return path, log


def cold_diff(repo, times=3):
    """The least time of `times` runs in new processes, with the size of the report, the peak memory and the number of git processes of the last run."""
    work = tempfile.mkdtemp(prefix='revision-diff-measure-')
    try:
        program, log = counting_git(work)
        best = None
        for _ in range(times):
            if os.path.exists(log):
                os.remove(log)
            p = subprocess.run([sys.executable, '-c', CHILD, repo.dir, program], capture_output=True, text=True, env=environment(), cwd=work)
            if p.returncode != 0:
                raise RuntimeError(p.stderr[-400:])
            row = json.loads(p.stdout)
            row['git_processes'] = 0
            if os.path.exists(log):
                with open(log) as f:
                    row['git_processes'] = sum(1 for _ in f)
            if best is None or row['seconds'] < best['seconds']:
                best = dict(row, rss=max(row['rss'], best['rss'] if best else 0))
            else:
                best['rss'] = max(best['rss'], row['rss'])
        return best
    finally:
        shutil.rmtree(work, ignore_errors=True)


def small():
    """The made-up project of the tests, which has a known list of changes."""
    repo = support.two_tags(support.V1, support.V2)
    try:
        return cold_diff(repo)
    finally:
        repo.close()


def stdlib_slice():
    """A slice of the standard library of the interpreter (about 120 files and 1.9 MB) and the seeded list of edits of the tests."""
    files = test_reference.stdlib_slice()
    if len(files) < 100:
        return None
    repo = support.two_tags(files, test_reference.edit(files, 1))
    try:
        return cold_diff(repo)
    finally:
        repo.close()


def many_files(n=600):
    """`n` small files at each end, one in three of them changed: the number of files grows and the size of a file does not."""
    first = {'pkg%d/m%d.py' % (i % 20, i): 'def f%d(a):\n    return a + %d\n\n\ndef g%d(a):\n    if a:\n        return %d\n    return None\n' % (i, i, i, i) for i in range(n)}
    second = dict(first)
    for i in range(0, n, 3):
        second['pkg%d/m%d.py' % (i % 20, i)] += '\n\ndef h%d():\n    return %d\n' % (i, i)
    repo = support.two_tags(first, second)
    try:
        row = cold_diff(repo)
        row['files_changed_each'] = n // 3
        return row
    finally:
        repo.close()


def large_files(n=30, size=1000000):
    """`n` files of about a megabyte at each end, made of comments, so that the size is large and the syntax tree is small."""
    first = {'big%d.py' % i: '#' * (size - 40) + '\ndef f%d():\n    return %d\n' % (i, i) for i in range(n)}
    second = dict(first)
    for i in range(0, n, 2):
        second['big%d.py' % i] += 'x = 1\n'
    repo = support.two_tags(first, second)
    try:
        row = cold_diff(repo)
        row['bytes_per_end'] = sum(len(v) for v in first.values())
        return row
    finally:
        repo.close()


def largest_file():
    """One file of the size that is the default limit, and one byte more at the other end: the one that is read, and the one that is listed."""
    ok = '#' * 4999999 + '\n'
    repo = support.two_tags({'a.py': 'def f():\n    return 1\n', 'ok.py': ok}, {'a.py': 'def f():\n    return 2\n', 'ok.py': ok})
    try:
        return cold_diff(repo)
    finally:
        repo.close()


def all_cases():
    return {'small': small(), 'stdlib_slice': stdlib_slice(), 'many_files': many_files(), 'large_files': large_files(), 'largest_file': largest_file()}


def key():
    return '%d.%d' % sys.version_info[:2]


def main(argv):
    cases = all_cases()
    if '--update' in argv:
        path = os.path.join(ROOT, 'tests', 'reference', 'measured.json')
        stored = {}
        if os.path.exists(path):
            with open(path) as f:
                stored = json.load(f)
        stored.setdefault('machine', platform.machine() + ', ' + platform.system())
        for case, row in cases.items():
            if row is None:
                continue
            for field in ('seconds', 'bytes', 'rss', 'git_processes', 'files'):
                stored.setdefault('budget', {}).setdefault(case + '.' + field, {})[key()] = round(row[field], 4) if field == 'seconds' else row[field]
        with open(path, 'w') as f:
            json.dump(stored, f, indent=1, sort_keys=True)
            f.write('\n')
        print('updated', path, 'for Python', key())
    elif '--json' in argv:
        print(json.dumps(cases, indent=1, sort_keys=True))
    else:
        for case, row in cases.items():
            print(case, row)


if __name__ == '__main__':
    main(sys.argv[1:])
