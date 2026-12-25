"""
References that do not use the code of the tool or the code it reads with: the files of a tag as `git archive` writes them (not as `ls-tree` and `cat-file` give
them), the renames and changes that `git diff-tree` finds, and the definitions of each file as the `ast` module of Python finds them, with the text of each by
the line numbers of the syntax tree. They are held against the report for the made-up projects and for a slice of the standard library that is
changed by a seeded list of edits. MIT licence.
"""
import ast
import hashlib
import io
import os
import random
import sysconfig
import tarfile
import unittest

from tests import support
from tests.test_fuzz import Maker

SLICE = ('json', 'email', 'logging', 'concurrent', 'importlib', 'http', 'urllib', 'html', 'xml', 'collections', 'sqlite3', 'wsgiref', 'zoneinfo')


def archive_files(repo, tag):
    """The Python files of a tag, as `git archive` writes them."""
    raw = repo.git('archive', '--format=tar', 'refs/tags/' + tag)
    out = {}
    with tarfile.open(fileobj=io.BytesIO(raw)) as tar:
        for m in tar.getmembers():
            if m.isreg() and m.name.endswith('.py'):
                out[m.name] = tar.extractfile(m).read()
    return out


def git_changes(repo, a, b):
    """The added, removed, changed and renamed .py files as `git diff-tree` finds them, with renames of 100 per cent only."""
    raw = repo.git('diff-tree', '-r', '-z', '-M100%', '--name-status', 'refs/tags/' + a, 'refs/tags/' + b).decode('utf-8', 'surrogateescape')
    words = raw.split('\0')
    if words and words[-1] == '':
        words.pop()
    added, removed, changed, renamed = [], [], [], []
    i = 0
    while i < len(words):
        status = words[i]
        if status[0] == 'R':
            old, new = words[i + 1], words[i + 2]
            i += 3
            if old.endswith('.py') and new.endswith('.py'):
                renamed.append((old, new))
            elif old.endswith('.py'):
                removed.append(old)
            elif new.endswith('.py'):
                added.append(new)
            continue
        path = words[i + 1]
        i += 2
        if not path.endswith('.py'):
            continue
        {'A': added, 'D': removed, 'M': changed}[status[0]].append(path)
    return sorted(added), sorted(removed), sorted(changed), sorted(renamed)


def lines_of(data):
    return data.replace(b'\r\n', b'\n').replace(b'\r', b'\n').split(b'\n')


def inventory(data):
    """({(kind, qualname, ordinal): (first line, last line, sha256 of the lines)}, the qualified names of the classes that the file defines more than once) of one
    file, by the rule of Python for a qualified name. A class that has the name of an earlier class of the file (both branches of a conditional, a class of a
    function that is written twice) is one row, as code-facts lists it, and its text is not compared: which of the definitions code-facts keeps is its choice."""
    tree = ast.parse(data)
    lines = lines_of(data)
    found = []

    def walk(node, prefix):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                found.append(('function', prefix + child.name, child.lineno, child.end_lineno))
                walk(child, prefix + child.name + '.<locals>.')
            elif isinstance(child, ast.ClassDef):
                found.append(('class', prefix + child.name, child.lineno, child.end_lineno))
                walk(child, prefix + child.name + '.')
            else:
                walk(child, prefix)

    walk(tree, '')
    found.sort(key=lambda t: (t[2], t[0], t[1]))
    seen_classes, dups, kept = set(), set(), []
    for t in found:
        if t[0] == 'class':
            if t[1] in seen_classes:
                dups.add(t[1])
                continue
            seen_classes.add(t[1])
        kept.append(t)
    out, seen = {}, {}
    for kind, qual, first, last in kept:
        n = seen.get((kind, qual), 0)
        seen[(kind, qual)] = n + 1
        out[(kind, qual, n)] = (first, last, hashlib.sha256(b'\n'.join(lines[first - 1:last])).hexdigest())
    return out, dups


def reference(files_a, files_b, renames):
    """The definitions that follow from the two sets of files: added, removed, moved, the keys whose text changed, the number that did not, and the classes
    (file, 'class', name) that are at both ends and are defined more than once at one of them, which are left out of the text and of the count that did not."""
    def defs(files, mapping):
        out, amb = {}, set()
        for path, data in files.items():
            rows, dups = inventory(data)
            for (kind, qual, n), v in rows.items():
                out[(mapping.get(path, path), kind, qual, n)] = v
            amb.update((mapping.get(path, path), 'class', q) for q in dups)
        return out, amb

    (da, amb_a), (db, amb_b) = defs(files_a, dict(renames)), defs(files_b, {})
    ambiguous = {(k[0], k[1], k[2]) for k in da if k in db and (k[0], k[1], k[2]) in (amb_a | amb_b)}
    only_a = {k: v for k, v in da.items() if k not in db}
    only_b = {k: v for k, v in db.items() if k not in da}
    by_a, by_b = {}, {}
    for k, v in only_a.items():
        by_a.setdefault((k[1], k[2], v[2]), []).append(k)
    for k, v in only_b.items():
        by_b.setdefault((k[1], k[2], v[2]), []).append(k)
    moved, gone_a, gone_b = [], set(), set()
    for t in sorted(set(by_a) & set(by_b)):
        if len(by_a[t]) == 1 and len(by_b[t]) == 1 and by_a[t][0][0] != by_b[t][0][0]:
            moved.append((t[0], t[1], by_a[t][0][0], by_b[t][0][0]))
            gone_a.add(by_a[t][0])
            gone_b.add(by_b[t][0])
    both = [k for k in da if k in db and (k[0], k[1], k[2]) not in ambiguous]
    return {
        'added': sorted((k[0], k[1], k[2]) for k in only_b if k not in gone_b),
        'removed': sorted((k[0], k[1], k[2]) for k in only_a if k not in gone_a),
        'moved': sorted(moved), 'text_changed': sorted((k[0], k[1], k[2]) for k in both if da[k][2] != db[k][2]),
        'unchanged': sum(1 for k in both if da[k][2] == db[k][2]), 'ambiguous': sorted(ambiguous),
        'counts': ({'functions': sum(1 for k in da if k[1] == 'function'), 'classes': sum(1 for k in da if k[1] == 'class')},
                   {'functions': sum(1 for k in db if k[1] == 'function'), 'classes': sum(1 for k in db if k[1] == 'class')}),
    }


def tool_side(report, ambiguous):
    """What the report says about the text of the definitions, with the classes that are defined more than once left out: (the keys whose text changed, the
    number of keys whose text did not change)."""
    d, amb = report['definitions'], set(ambiguous)

    def key(x):
        return (x['file'], x['kind'], x['qualname'])

    text = sorted(key(x) for x in d['changed'] if 'text' in x['changes'] and key(x) not in amb)
    amb_changed = sum(1 for x in d['changed'] if key(x) in amb)
    plain = sum(1 for x in d['changed'] if 'text' not in x['changes'] and key(x) not in amb)
    return text, d['unchanged'] - (len(amb) - amb_changed) + plain


class Holds:
    """What the two references say has to be what the report says."""

    def hold(self, repo, label):
        report = support.diff(repo)
        self.assertEqual(report['verdict'], 'complete', label)
        a, b = archive_files(repo, 'v1'), archive_files(repo, 'v2')
        added, removed, changed, renamed = git_changes(repo, 'v1', 'v2')
        f = report['files']
        self.assertEqual(sorted(x['path'] for x in f['added']), added, label)
        self.assertEqual(sorted(x['path'] for x in f['removed']), removed, label)
        self.assertEqual(sorted(x['path'] for x in f['changed']), changed, label)
        self.assertEqual(sorted((x['from'], x['to']) for x in f['renamed']), renamed, label)
        self.assertEqual(f['unchanged'], len(set(a) & set(b)) - len(changed), label)
        for x in f['added'] + f['removed']:
            self.assertEqual(x['sha256'], hashlib.sha256((b if x in f['added'] else a)[x['path']]).hexdigest(), label)
        for x in f['renamed']:
            self.assertEqual(x['sha256'], hashlib.sha256(a[x['from']]).hexdigest(), label)
            self.assertEqual(a[x['from']], b[x['to']], label)
        for x in f['changed']:
            self.assertEqual((x['from_sha256'], x['to_sha256']), (hashlib.sha256(a[x['path']]).hexdigest(), hashlib.sha256(b[x['path']]).hexdigest()), label)
        want = reference(a, b, renamed)
        d = report['definitions']
        self.assertEqual(sorted((x['file'], x['kind'], x['qualname']) for x in d['added']), want['added'], label)
        self.assertEqual(sorted((x['file'], x['kind'], x['qualname']) for x in d['removed']), want['removed'], label)
        self.assertEqual(sorted((x['kind'], x['qualname'], x['from_file'], x['to_file']) for x in d['moved']), want['moved'], label)
        with_text, unchanged = tool_side(report, want['ambiguous'])
        self.assertEqual(with_text, want['text_changed'], label)
        for x in d['changed']:
            if 'text' not in x['changes']:
                # nothing but the decorators lie outside the lines of a definition
                self.assertEqual(list(x['changes']), ['decorators'], (label, x))
        self.assertEqual(unchanged, want['unchanged'], label)
        totals = report['summary']['totals']
        self.assertEqual(({k: totals['from'][k] for k in ('functions', 'classes')}, {k: totals['to'][k] for k in ('functions', 'classes')}), want['counts'], label)
        self.assertEqual((totals['from']['files'], totals['to']['files']), (len(a), len(b)), label)
        return report


class MadeUp(Holds, unittest.TestCase):
    def test_the_made_up_project_with_a_known_list_of_changes(self):
        repo = support.two_tags(support.V1, support.V2)
        try:
            self.hold(repo, 'V1 to V2')
        finally:
            repo.close()

    def test_twenty_fuzz_projects(self):
        for seed in range(100, 120):
            maker = Maker(seed)
            a = maker.first()
            b = maker.change(a)
            repo = support.two_tags(a.render(), b.render())
            try:
                self.hold(repo, 'fuzz %d' % seed)
            finally:
                repo.close()


def stdlib_slice():
    lib = sysconfig.get_paths()['stdlib']
    out = {}
    for top in SLICE:
        base = os.path.join(lib, top)
        if not os.path.isdir(base):
            continue
        for folder, dirs, names in os.walk(base):
            dirs[:] = sorted(d for d in dirs if d not in ('test', 'tests', '__pycache__'))
            for n in sorted(names):
                if n.endswith('.py'):
                    path = os.path.join(folder, n)
                    with open(path, 'rb') as f:
                        out[os.path.relpath(path, lib).replace(os.sep, '/')] = f.read()
    return out


def top_level_blocks(data):
    """[(first line with its decorators, last line)] of the top-level functions and classes of a file."""
    tree = ast.parse(data)
    return [(min([d.lineno for d in n.decorator_list] + [n.lineno]), n.end_lineno) for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))]


def edit(files, seed):
    """A seeded list of edits of the files of the standard library: files removed, renamed, added, touched, and top-level definitions deleted, edited and moved."""
    rng = random.Random(seed)
    new = dict(files)
    paths = sorted(new)
    for p in rng.sample(paths, 6):
        del new[p]
    paths = sorted(new)
    for p in rng.sample(paths, 5):
        new['renamed/' + p] = new.pop(p)
    paths = sorted(new)
    for p in rng.sample(paths, 8):
        new[p] = new[p] + b'\n# touched\n'
    paths = sorted(new)
    for p in rng.sample(paths, 10):
        lines = new[p].split(b'\n')
        blocks = top_level_blocks(new[p])
        if blocks:
            first, last = rng.choice(blocks)
            del lines[first - 1:last]
            new[p] = b'\n'.join(lines)
    paths = sorted(new)
    for p in rng.sample(paths, 10):
        blocks = [b for b in top_level_blocks(new[p]) if b[1] > b[0]]
        if blocks:
            first, last = rng.choice(blocks)
            lines = new[p].split(b'\n')
            block = lines[first - 1:last]
            del lines[first - 1:last]
            new[p] = b'\n'.join(lines)
            target = rng.choice([q for q in sorted(new) if q != p])
            new[target] = new[target].rstrip(b'\n') + b'\n\n\n' + b'\n'.join(block) + b'\n'
    for i, p in enumerate(rng.sample(sorted(new), 6)):
        tree = ast.parse(new[p])
        funcs = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.body and n.body[0].lineno > n.lineno]
        if funcs:
            node = rng.choice(funcs)
            lines = new[p].split(b'\n')
            at = node.body[0].lineno - 1
            lines.insert(at, b' ' * node.body[0].col_offset + b'_marker_%d = %d' % (i, i))
            new[p] = b'\n'.join(lines)
    for i in range(4):
        new['added/mod%d.py' % i] = b'def added_%d(x):\n    return x + %d\n' % (i, i)
    return new


class StandardLibrary(Holds, unittest.TestCase):
    def test_a_slice_of_the_standard_library_changed_by_a_seeded_list_of_edits(self):
        files = stdlib_slice()
        if len(files) < 100:
            self.skipTest('the standard library of this Python is not on disk')
        renamed = changed = 0
        for seed in (1, 2):
            second = edit(files, seed)
            for path, data in list(second.items()):
                try:
                    ast.parse(data)
                except (SyntaxError, ValueError):
                    second[path] = files.get(path, b'x = 1\n')
            repo = support.two_tags(files, second)
            try:
                report = self.hold(repo, 'standard library, seed %d' % seed)
            finally:
                repo.close()
            renamed += len(report['files']['renamed'])
            changed += len(report['definitions']['changed'])
            self.assertGreater(len(report['definitions']['added']) + len(report['definitions']['removed']), 5)
        # the files of the library differ from one version of Python to the next, and an edit that touches a renamed file leaves it no rename
        self.assertGreaterEqual(renamed, 3)
        self.assertGreaterEqual(changed, 6)

    def test_the_slice_alone_has_nothing_to_report_against_itself(self):
        files = stdlib_slice()
        if len(files) < 100:
            self.skipTest('the standard library of this Python is not on disk')
        repo = support.two_tags(files, files)
        try:
            report = support.diff(repo)
        finally:
            repo.close()
        self.assertEqual(report['verdict'], 'complete')
        self.assertEqual(report['files']['unchanged'], len(files))
        self.assertEqual([len(report['definitions'][k]) for k in ('added', 'removed', 'moved', 'changed')], [0, 0, 0, 0])


if __name__ == '__main__':
    unittest.main()
