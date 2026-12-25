"""
A seeded fuzz run: a made-up project is written from a model, changed by a list of operations (files added, removed, renamed and touched; definitions added,
removed, changed, moved and renamed), committed as two tags, and the report has to hold the list that follows from the two models by the rules of the
README. The models never go through a parser, so this is an independent count and not a second run of the tool. MIT licence.
"""
import random
import unittest

from revision_diff import report as rep
from tests import support

SEEDS = 80
DIRS = ['', 'pkg/', 'pkg/sub/', 'tools/']


class Item:
    """One top-level function (with one or two lines of body) or one class with methods."""

    def __init__(self, kind, name, uid, branch=False, methods=()):
        self.kind, self.name, self.uid, self.branch, self.methods = kind, name, uid, branch, list(methods)

    def copy(self):
        return Item(self.kind, self.name, self.uid, self.branch, [dict(m) for m in self.methods])

    def text(self):
        if self.kind == 'func':
            if self.branch:
                return 'def %s(a):\n    if a:\n        return "u%d"\n    return None' % (self.name, self.uid)
            return 'def %s(a):\n    return "u%d"' % (self.name, self.uid)
        out = 'class %s:' % self.name
        for m in self.methods:
            out += '\n    def %s(self):\n        return "u%d"' % (m['name'], m['uid'])
        return out

    def definitions(self):
        """{(kind, qualname): (text, complexity, nesting)} of this item and of its methods. A branch is one more path and one level of nesting."""
        if self.kind == 'func':
            return {('function', self.name): (self.text(), 2 if self.branch else 1, 1 if self.branch else 0)}
        out = {('class', self.name): (self.text(), None, None)}
        for m in self.methods:
            out[('function', '%s.%s' % (self.name, m['name']))] = ('def %s(self):\n        return "u%d"' % (m['name'], m['uid']), 1, 0)
        return out


class Project:
    def __init__(self):
        self.files = {}
        self.stamp = {}

    def copy(self):
        p = Project()
        p.files = {k: [i.copy() for i in v] for k, v in self.files.items()}
        p.stamp = dict(self.stamp)
        return p

    def render(self):
        out = {}
        for path, items in self.files.items():
            head = '# module %s%s\n' % (self.stamp[path][0], ''.join('# touched %d\n' % n for n in range(self.stamp[path][1])))
            out[path] = head + ('\n\n' + '\n\n\n'.join(i.text() for i in items) + '\n' if items else '')
        return out


class Maker:
    def __init__(self, seed):
        self.rng = random.Random(seed)
        self.n = 0

    def counter(self):
        self.n += 1
        return self.n

    def item(self):
        if self.rng.random() < 0.3:
            k = self.counter()
            return Item('class', 'C%d' % k, k, methods=[{'name': 'm%d' % j, 'uid': self.counter()} for j in range(self.rng.randint(1, 2))])
        k = self.counter()
        return Item('func', 'f%d' % k, self.counter(), branch=self.rng.random() < 0.3)

    def path(self, project):
        while True:
            p = self.rng.choice(DIRS) + 'm%d.py' % self.counter()
            if p not in project.files:
                return p

    def first(self):
        p = Project()
        for _ in range(self.rng.randint(2, 6)):
            path = self.path(p)
            p.files[path] = [self.item() for _ in range(self.rng.randint(0, 4))]
            p.stamp[path] = (self.counter(), 0)
        return p

    def change(self, a):
        b = a.copy()
        for _ in range(self.rng.randint(1, 7)):
            op = self.rng.choice(['add_file', 'remove_file', 'rename_file', 'modify', 'toggle', 'add_item', 'remove_item', 'move', 'rename_item', 'touch', 'nothing'])
            paths = sorted(b.files)
            if op == 'add_file' or not paths:
                path = self.path(b)
                b.files[path] = [self.item() for _ in range(self.rng.randint(0, 3))]
                b.stamp[path] = (self.counter(), 0)
            elif op == 'remove_file' and len(paths) > 1:
                path = self.rng.choice(paths)
                del b.files[path], b.stamp[path]
            elif op == 'rename_file':
                old = self.rng.choice(paths)
                new = self.path(b)
                b.files[new], b.stamp[new] = b.files.pop(old), b.stamp.pop(old)
            elif op == 'modify':
                items = [(p, i) for p in paths for i in b.files[p]]
                if items:
                    _, i = self.rng.choice(items)
                    if i.kind == 'func':
                        i.uid = self.counter()
                    else:
                        self.rng.choice(i.methods)['uid'] = self.counter()
            elif op == 'toggle':
                items = [(p, i) for p in paths for i in b.files[p] if i.kind == 'func']
                if items:
                    self.rng.choice(items)[1].branch ^= True
            elif op == 'add_item':
                b.files[self.rng.choice(paths)].append(self.item())
            elif op == 'remove_item':
                path = self.rng.choice(paths)
                if b.files[path]:
                    b.files[path].pop(self.rng.randrange(len(b.files[path])))
            elif op == 'move' and len(paths) > 1:
                src = self.rng.choice(paths)
                if b.files[src]:
                    dst = self.rng.choice([p for p in paths if p != src])
                    b.files[dst].append(b.files[src].pop(self.rng.randrange(len(b.files[src]))))
            elif op == 'rename_item':
                items = [i for p in paths for i in b.files[p] if i.kind == 'func']
                if items:
                    self.rng.choice(items).name = 'g%d' % self.counter()
            elif op == 'touch':
                path = self.rng.choice(paths)
                b.stamp[path] = (b.stamp[path][0], b.stamp[path][1] + 1)
        return b


def expected(a, b):
    """The report that follows from the two projects: the files, and the definitions with their moves and their changes."""
    ra, rb = a.render(), b.render()
    sha_a = {p: support.sha(t.encode()) for p, t in ra.items()}
    sha_b = {p: support.sha(t.encode()) for p, t in rb.items()}
    removed = sorted(p for p in sha_a if p not in sha_b)
    added = sorted(p for p in sha_b if p not in sha_a)
    renames = {}
    for old in removed:
        news = [n for n in added if sha_b[n] == sha_a[old]]
        olds = [o for o in removed if sha_a[o] == sha_a[old]]
        if len(news) == 1 and len(olds) == 1:
            renames[old] = news[0]
    files = {
        'added': [p for p in added if p not in renames.values()], 'removed': [p for p in removed if p not in renames],
        'renamed': sorted((o, n) for o, n in renames.items()), 'changed': sorted(p for p in sha_a if p in sha_b and sha_a[p] != sha_b[p]),
        'unchanged': sum(1 for p in sha_a if p in sha_b and sha_a[p] == sha_b[p]),
    }

    def defs(project, mapping):
        out = {}
        for path, items in project.files.items():
            for item in items:
                for (kind, qual), v in item.definitions().items():
                    out[(mapping.get(path, path), kind, qual)] = v
        return out

    da, db = defs(a, renames), defs(b, {})
    only_a = {k: v for k, v in da.items() if k not in db}
    only_b = {k: v for k, v in db.items() if k not in da}
    moved = []
    for ka, va in sorted(only_a.items()):
        mates = [kb for kb, vb in only_b.items() if kb[1:] == ka[1:] and vb[0] == va[0]]
        same = [k for k, v in only_a.items() if k[1:] == ka[1:] and v[0] == va[0]]
        if len(mates) == 1 and len(same) == 1 and mates[0][0] != ka[0]:
            moved.append((ka[1], ka[2], ka[0], mates[0][0]))
    gone_a = {(f, kind, q) for kind, q, f, _ in moved}
    gone_b = {(t, kind, q) for kind, q, _, t in moved}
    changed = {}
    for k in da:
        if k in db and da[k] != db[k]:
            what = [name for i, name in enumerate(('text', 'complexity', 'nesting')) if da[k][i] != db[k][i]]
            changed[k] = sorted(what)
    return {
        'files': files,
        'definitions': {'added': sorted(k for k in only_b if k not in gone_b), 'removed': sorted(k for k in only_a if k not in gone_a), 'moved': sorted(moved),
                        'changed': changed, 'unchanged': sum(1 for k in da if k in db) - len(changed)},
        'totals': ({'functions': sum(1 for k in da if k[1] == 'function'), 'classes': sum(1 for k in da if k[1] == 'class')},
                   {'functions': sum(1 for k in db if k[1] == 'function'), 'classes': sum(1 for k in db if k[1] == 'class')}),
    }


def tool_view(report):
    d = report['definitions']
    return {
        'files': {'added': [x['path'] for x in report['files']['added']], 'removed': [x['path'] for x in report['files']['removed']],
                  'renamed': sorted((x['from'], x['to']) for x in report['files']['renamed']), 'changed': sorted(x['path'] for x in report['files']['changed']),
                  'unchanged': report['files']['unchanged']},
        'definitions': {'added': sorted((x['file'], x['kind'], x['qualname']) for x in d['added']), 'removed': sorted((x['file'], x['kind'], x['qualname']) for x in d['removed']),
                        'moved': sorted((x['kind'], x['qualname'], x['from_file'], x['to_file']) for x in d['moved']),
                        'changed': {(x['file'], x['kind'], x['qualname']): sorted(x['changes']) for x in d['changed']}, 'unchanged': d['unchanged']},
        'totals': tuple({'functions': t['functions'], 'classes': t['classes']} for t in (report['summary']['totals']['from'], report['summary']['totals']['to'])),
    }


class Fuzz(unittest.TestCase):
    def check(self, seed):
        maker = Maker(seed)
        a = maker.first()
        b = maker.change(a)
        want = expected(a, b)
        repo = support.two_tags(dict(a.render()), dict(b.render()))
        try:
            report = support.diff(repo)
        finally:
            repo.close()
        got = tool_view(report)
        self.assertEqual(report['verdict'], 'complete', seed)
        for section in ('files', 'definitions', 'totals'):
            self.assertEqual(got[section], want[section], (seed, section))
        return report

    def test_the_report_holds_the_known_list_of_changes(self):
        for seed in range(SEEDS):
            self.check(seed)

    def test_the_two_tags_in_the_other_order_give_the_turned_lists(self):
        for seed in range(0, SEEDS, 4):
            maker = Maker(seed)
            a = maker.first()
            b = maker.change(a)
            repo = support.two_tags(a.render(), b.render())
            try:
                forward = tool_view(support.diff(repo, 'v1', 'v2'))
                back = tool_view(support.diff(repo, 'v2', 'v1'))
            finally:
                repo.close()
            self.assertEqual(forward['files']['added'], back['files']['removed'], seed)
            self.assertEqual(forward['files']['removed'], back['files']['added'], seed)
            self.assertEqual(sorted((n, o) for o, n in forward['files']['renamed']), back['files']['renamed'], seed)
            self.assertEqual(forward['files']['changed'], back['files']['changed'], seed)
            self.assertEqual(forward['definitions']['added'], back['definitions']['removed'], seed)
            self.assertEqual(forward['definitions']['removed'], back['definitions']['added'], seed)
            self.assertEqual(forward['definitions']['moved'], sorted((k, q, t, f) for k, q, f, t in back['definitions']['moved']), seed)
            self.assertEqual(set(forward['definitions']['changed']), set(back['definitions']['changed']), seed)

    def test_a_tag_against_itself_has_no_change_at_all(self):
        for seed in range(0, SEEDS, 8):
            maker = Maker(seed)
            a = maker.first()
            repo = support.two_tags(a.render(), a.render())
            try:
                report = support.diff(repo, 'v1', 'v1')
                other = support.diff(repo, 'v1', 'v2')
            finally:
                repo.close()
            for r in (report, other):
                self.assertEqual((r['files']['added'], r['files']['removed'], r['files']['renamed'], r['files']['changed']), ([], [], [], []), seed)
                self.assertEqual({k: len(r['definitions'][k]) for k in ('added', 'removed', 'moved', 'changed')}, {'added': 0, 'removed': 0, 'moved': 0, 'changed': 0}, seed)

    def test_the_bytes_of_a_report_are_the_same_in_a_second_repository_with_the_same_content(self):
        for seed in (3, 17, 41):
            maker = Maker(seed)
            a = maker.first()
            b = maker.change(a)
            texts = []
            for _ in range(2):
                repo = support.two_tags(a.render(), b.render())
                try:
                    texts.append(rep.canonical(support.diff(repo)))
                finally:
                    repo.close()
            self.assertEqual(texts[0], texts[1], seed)

    def test_the_generator_makes_every_kind_of_change_in_the_seeds_that_are_run(self):
        seen = set()
        for seed in range(SEEDS):
            maker = Maker(seed)
            a = maker.first()
            b = maker.change(a)
            w = expected(a, b)
            for key in ('added', 'removed', 'renamed', 'changed'):
                if w['files'][key]:
                    seen.add('files-' + key)
            for key in ('added', 'removed', 'moved', 'changed'):
                if w['definitions'][key]:
                    seen.add('defs-' + key)
            if any('complexity' in v for v in w['definitions']['changed'].values()):
                seen.add('complexity')
        self.assertEqual(seen, {'files-added', 'files-removed', 'files-renamed', 'files-changed', 'defs-added', 'defs-removed', 'defs-moved', 'defs-changed', 'complexity'})


if __name__ == '__main__':
    unittest.main()
