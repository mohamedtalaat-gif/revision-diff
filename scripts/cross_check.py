"""
Checks the report of two revisions of a folder of Python files against readers that share no code with the tool. The two sets of files are written into a
temporary repository as two commits with a tag each, the tool reads the tags, and the report is held against four readers of my own that do not use the tool:

  the files of each tag as `git archive` writes them (not as `ls-tree` and `cat-file` give them);
  the added, removed and changed files, and the pairs that are renamed, worked out again from the definition of a rename (exactly one removed and one added
  file with the same bytes) and held against what `git diff-tree` finds;
  the definitions of each file by the `ast` module (functions and classes, with the qualified name by the rule of Python, the first and the last line, and the
  hash of the lines), from which the added, the removed, the moved and the changed ones are worked out again;
  the first parts of the modules that the imports of level 0 name, from the statements, which gives the external names added and removed.

The files that the interpreter that runs this script cannot parse are the files that the tool must list as not parsed. Every difference is printed.

    python scripts/cross_check.py FOLDER_A FOLDER_B [--skip NAME ...] [--counts-only] [--record KEY]
    python scripts/cross_check.py --revisions REPOSITORY SUBFOLDER REVISION_A REVISION_B [--counts-only] [--record KEY]

The first form reads the Python files below each folder (the standard library of two interpreters, for example); the folders named by --skip are left out
wherever they are. The second form reads the subfolder of two revisions of a repository with `git archive`, which only reads it, and writes the files into a
temporary repository; --counts-only prints numbers and no name of any file, for a tree that is not public. Exit status 0 when every reader agrees,
1 when one does not. MIT licence.
"""
import argparse
import ast
import hashlib
import io
import json
import os
import subprocess
import sys
import tarfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from revision_diff import api  # noqa: E402
from tests import support, test_reference as tr  # noqa: E402

ALWAYS_SKIPPED = ('__pycache__', 'site-packages', '.git')


def collect(folder, skip=()):
    """{path from the folder, written with /: bytes} for the .py files below the folder, without the folders that are skipped."""
    out = {}
    for here, dirs, names in os.walk(folder):
        dirs[:] = sorted(d for d in dirs if d not in ALWAYS_SKIPPED and d not in skip)
        for n in sorted(names):
            if n.endswith('.py'):
                path = os.path.join(here, n)
                if os.path.islink(path) or not os.path.isfile(path):
                    continue
                with open(path, 'rb') as f:
                    out[os.path.relpath(path, folder).replace(os.sep, '/')] = f.read()
    return out


def from_revision(repository, subfolder, revision):
    """{path: bytes} of the .py files of one revision of a subfolder, read with `git archive`, which does not change the repository."""
    spec = '%s:%s' % (revision, subfolder) if subfolder else revision
    p = subprocess.run(['git', '--no-pager', '--git-dir', os.path.join(repository, '.git'), 'archive', '--format=tar', spec], capture_output=True)
    if p.returncode != 0:
        raise SystemExit('git archive failed (%d)' % p.returncode)
    out = {}
    with tarfile.open(fileobj=io.BytesIO(p.stdout)) as tar:
        for m in tar.getmembers():
            if m.isreg() and m.name.endswith('.py'):
                out[m.name] = tar.extractfile(m).read()
    return out


def parses(data):
    try:
        ast.parse(data)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return False
    return True


def imported_tops(data):
    """(the first parts of the modules named by the import statements of level 0, the first parts named by a call of __import__ or import_module with a string
    that is written in the call) of one file, from the syntax tree. Whether a call counts as an import depends on what its name is bound to, which is not worked out
    here, so the second set only bounds what the tool may report."""
    static, dynamic = set(), set()
    for node in ast.walk(ast.parse(data)):
        if isinstance(node, ast.Import):
            static.update(a.name.split('.')[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            static.add(node.module.split('.')[0])
        elif isinstance(node, ast.Call) and node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
            f = node.func
            named = (isinstance(f, ast.Name) and f.id in ('__import__', 'import_module')) or (
                isinstance(f, ast.Attribute) and f.attr == 'import_module' and isinstance(f.value, ast.Name) and f.value.id == 'importlib')
            text = node.args[0].value
            if named and text and not text.startswith('.') and not any(k.arg == 'level' for k in node.keywords):
                dynamic.add(text.split('.')[0])
    return static, dynamic


def module_top(path):
    parts = path[:-3].split('/')
    if parts[-1] == '__init__':
        parts = parts[:-1]
    return parts[0] if parts else None


def renames_of(a, b):
    """The renames by the definition: exactly one removed and exactly one added file with the same bytes. Returns (pairs, number of files left in groups that are not paired)."""
    gone = {}
    new = {}
    for p in a:
        if p not in b:
            gone.setdefault(hashlib.sha256(a[p]).hexdigest(), []).append(p)
    for p in b:
        if p not in a:
            new.setdefault(hashlib.sha256(b[p]).hexdigest(), []).append(p)
    pairs, left = [], 0
    for digest in sorted(set(gone) & set(new)):
        if len(gone[digest]) == 1 and len(new[digest]) == 1:
            pairs.append((gone[digest][0], new[digest][0]))
        else:
            left += len(gone[digest]) + len(new[digest])
    return sorted(pairs), left


def expected(a, b):
    """What the readers say that the report must hold, for two dictionaries of {path: bytes}. Returns a dictionary of lists and numbers."""
    renamed, unpaired = renames_of(a, b)
    old_of = {new: old for old, new in renamed}
    new_of = dict(renamed)
    added = sorted(p for p in b if p not in a and p not in old_of)
    removed = sorted(p for p in a if p not in b and p not in new_of)
    changed = sorted(p for p in a if p in b and a[p] != b[p])
    bad_a, bad_b = {p for p in a if not parses(a[p])}, {p for p in b if not parses(b[p])}
    # a path that has a file at both ends (a renamed file under its new name) and cannot be parsed at one of them is not compared
    left_out = set()
    for p in b:
        q = old_of.get(p, p)
        if q in a and (q in bad_a or p in bad_b):
            left_out.add(p)
    use_a = {p: d for p, d in a.items() if p not in bad_a and new_of.get(p, p) not in left_out}
    use_b = {p: d for p, d in b.items() if p not in bad_b and p not in left_out}
    ref = tr.reference(use_a, use_b, renamed)
    # a name is inside when a file of the tree has that module name, a file that cannot be parsed included
    top_a = {module_top(p) for p in a} - {None}
    top_b = {module_top(p) for p in b} - {None}
    sa, da, sb, db = set(), set(), set(), set()
    for d in use_a.values():
        s, y = imported_tops(d)
        sa |= s
        da |= y
    for d in use_b.values():
        s, y = imported_tops(d)
        sb |= s
        db |= y
    # a name is outside the tree at an end when it is imported there and is not a module name there; the calls that import by a string may or may not count
    sure_a, maybe_a = sa - top_a, (sa | da) - top_a
    sure_b, maybe_b = sb - top_b, (sb | db) - top_b
    return {
        'added': added, 'removed': removed, 'changed': changed, 'renamed': renamed, 'unpaired': unpaired,
        'unchanged': sum(1 for p in a if p in b and a[p] == b[p]),
        'not_parsed': (sorted(bad_a), sorted(bad_b)), 'not_compared': sorted(left_out),
        'defs': ref,
        'ext_added': (sorted(sure_b - maybe_a), sorted(maybe_b - sure_a)), 'ext_removed': (sorted(sure_a - maybe_b), sorted(maybe_a - sure_b)),
    }


def observed(report, ambiguous):
    f, d = report['files'], report['definitions']
    text, unchanged = tr.tool_side(report, ambiguous)
    return {
        'added': sorted(x['path'] for x in f['added']), 'removed': sorted(x['path'] for x in f['removed']), 'changed': sorted(x['path'] for x in f['changed']),
        'renamed': sorted((x['from'], x['to']) for x in f['renamed']), 'unchanged': f['unchanged'],
        'not_parsed': (sorted(e['path'] for e in report['coverage']['from']['parse_errors']), sorted(e['path'] for e in report['coverage']['to']['parse_errors'])),
        'not_compared': sorted(x['path'] for x in report['not_compared']['paths']),
        'defs_added': sorted((x['file'], x['kind'], x['qualname']) for x in d['added']),
        'defs_removed': sorted((x['file'], x['kind'], x['qualname']) for x in d['removed']),
        'defs_moved': sorted((x['kind'], x['qualname'], x['from_file'], x['to_file']) for x in d['moved']),
        'defs_text': text, 'defs_unchanged': unchanged,
        'ext_added': sorted(x['name'] for x in report['imports']['external']['added']),
        'ext_removed': sorted(x['name'] for x in report['imports']['external']['removed']),
    }


def compare(want, got):
    """The list of differences between what the readers say and what the report holds, each as (what, only in the readers, only in the report)."""
    diffs = []

    def lists(label, x, y):
        sx, sy = {tuple(e) if isinstance(e, list) else e for e in x}, {tuple(e) if isinstance(e, list) else e for e in y}
        if sx != sy:
            diffs.append((label, sorted(sx - sy, key=str), sorted(sy - sx, key=str)))

    def between(label, sure, maybe, actual):
        """The names of the report have to hold every name that is sure and none that is not even possible."""
        missing, extra = sorted(set(sure) - set(actual)), sorted(set(actual) - set(maybe))
        if missing or extra:
            diffs.append((label, missing, extra))

    for key in ('added', 'removed', 'changed', 'renamed', 'not_compared'):
        lists('files ' + key, want[key], got[key])
    if want['unchanged'] != got['unchanged']:
        diffs.append(('files unchanged', [want['unchanged']], [got['unchanged']]))
    for i, end in enumerate(('from', 'to')):
        lists('not parsed at ' + end, want['not_parsed'][i], got['not_parsed'][i])
    d = want['defs']
    lists('definitions added', d['added'], got['defs_added'])
    lists('definitions removed', d['removed'], got['defs_removed'])
    lists('definitions moved', d['moved'], got['defs_moved'])
    lists('definitions with a changed text', d['text_changed'], got['defs_text'])
    if d['unchanged'] != got['defs_unchanged']:
        diffs.append(('definitions unchanged', [d['unchanged']], [got['defs_unchanged']]))
    between('external names added', want['ext_added'][0], want['ext_added'][1], got['ext_added'])
    between('external names removed', want['ext_removed'][0], want['ext_removed'][1], got['ext_removed'])
    return diffs


def counts(want, report, a, b):
    d = want['defs']
    return [
        ('files', '%d at the first tag, %d at the second' % (len(a), len(b))),
        ('files added, removed, changed, renamed', '%d, %d, %d, %d' % (len(want['added']), len(want['removed']), len(want['changed']), len(want['renamed']))),
        ('files not parsed at the first tag, at the second', '%d, %d' % (len(want['not_parsed'][0]), len(want['not_parsed'][1]))),
        ('paths not compared', str(len(want['not_compared']))),
        ('definitions at the first tag (functions, classes)', '%d, %d' % (d['counts'][0]['functions'], d['counts'][0]['classes'])),
        ('definitions added, removed, moved, text changed, unchanged', '%d, %d, %d, %d, %d' % (len(d['added']), len(d['removed']), len(d['moved']), len(d['text_changed']), d['unchanged'])),
        ('classes defined more than once, left out of the text', str(len(d['ambiguous']))),
        ('external names added, removed (sure)', '%d, %d' % (len(want['ext_added'][0]), len(want['ext_removed'][0]))),
        ('external names that depend on a call that imports by a string', '%d added, %d removed' % (len(set(want['ext_added'][1]) - set(want['ext_added'][0])), len(set(want['ext_removed'][1]) - set(want['ext_removed'][0])))),
        ('verdict of the tool', report['verdict']),
    ]


LAST_ROWS = []


def check(a, b, counts_only=False, out=None):
    """Writes the two sets of files into a temporary repository, reads them with the tool and holds the report against the readers. Returns the number of differences."""
    out = out or sys.stdout
    repo = support.two_tags(a, b)
    try:
        report = api.diff(repo.dir, 'v1', 'v2')
        # the files as `git archive` writes them have to be the files that were written
        archived = (tr.archive_files(repo, 'v1'), tr.archive_files(repo, 'v2'))
        git_added, git_removed, git_changed, git_renamed = tr.git_changes(repo, 'v1', 'v2')
    finally:
        repo.close()
    problems = []
    if archived != (a, b):
        problems.append(('files of git archive', ['differ from the files written'], []))
    want = expected(a, b)
    got = observed(report, want['defs']['ambiguous'])
    problems += compare(want, got)
    if sorted(git_changed) != want['changed']:
        problems.append(('files changed by git diff-tree', sorted(set(git_changed) ^ set(want['changed'])), []))
    # git pairs renames by the similarity of the names when several files have the same bytes; the tool leaves those unpaired, so the pairs of the tool are a subset
    extra = sorted(set(want['renamed']) - set(git_renamed))
    if extra:
        problems.append(('renames that git diff-tree does not find', extra, []))
    rows = counts(want, report, a, b) + [('files in groups of the same bytes that are not paired', str(want['unpaired'])),
                                          ('pairs that git finds and the tool leaves unpaired', str(len(set(git_renamed) - set(want['renamed']))))]
    LAST_ROWS[:] = rows
    for label, value in rows:
        print('%-62s %s' % (label, value), file=out)
    for label, only_readers, only_report in problems:
        if counts_only:
            print('DIFFERENCE %s: %d only in the readers, %d only in the report' % (label, len(only_readers), len(only_report)), file=out)
        else:
            print('DIFFERENCE %s' % label, file=out)
            for x in only_readers[:20]:
                print('    only in the readers: %s' % (x,), file=out)
            for x in only_report[:20]:
                print('    only in the report: %s' % (x,), file=out)
    print('%s' % ('every reader agrees' if not problems else '%d readings differ' % len(problems)), file=out)
    return len(problems)


def main(argv):
    ap = argparse.ArgumentParser(prog='cross_check.py', description=__doc__.split('\n\n')[0])
    ap.add_argument('--revisions', nargs=4, metavar=('REPOSITORY', 'SUBFOLDER', 'A', 'B'))
    ap.add_argument('--skip', action='append', default=[])
    ap.add_argument('--counts-only', action='store_true')
    ap.add_argument('--record', metavar='KEY', help='write the numbers into tests/reference/measured.json under this key')
    ap.add_argument('folders', nargs='*')
    args = ap.parse_args(argv)
    if args.revisions:
        repository, subfolder, first, second = args.revisions
        a, b = from_revision(repository, subfolder, first), from_revision(repository, subfolder, second)
    elif len(args.folders) == 2:
        a, b = collect(args.folders[0], args.skip), collect(args.folders[1], args.skip)
    else:
        ap.error('give two folders, or --revisions')
    n = check(a, b, args.counts_only)
    if args.record:
        path = os.path.join(ROOT, 'tests', 'reference', 'measured.json')
        with open(path, encoding='utf-8') as f:
            stored = json.load(f)
        stored.setdefault('cross_check', {})[args.record] = {'python': '%d.%d' % sys.version_info[:2], 'agree': n == 0, 'rows': [list(r) for r in LAST_ROWS]}
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(stored, f, indent=1, sort_keys=True)
            f.write('\n')
    return 0 if n == 0 else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
