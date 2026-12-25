"""
The acceptance test: two made-up commits whose list of changes I wrote down by hand before I ran anything, and the report must hold exactly that list.
The numbers in the comments are counted by hand from the files in tests/support.py (V1 and V2). MIT licence.
"""
import hashlib
import unittest

from revision_diff import report as rep
from tests import support
from tests.support import V1, V2


def names(rows, *keys):
    return [tuple(r[k] for k in keys) for r in rows]


class KnownChanges(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.repo = support.two_tags(V1, V2)
        cls.report = support.diff(cls.repo)

    @classmethod
    def tearDownClass(cls):
        cls.repo.close()

    def test_the_verdict_is_complete_and_the_two_tags_are_described(self):
        r = self.report
        self.assertEqual(r['verdict'], 'complete')
        a, b = r['revisions']['from'], r['revisions']['to']
        self.assertEqual((a['tag'], a['kind'], b['tag'], b['kind']), ('v1', 'lightweight', 'v2', 'annotated'))
        self.assertEqual(a['object'], a['commit'])
        self.assertNotEqual(b['object'], b['commit'])
        self.assertFalse(r['revisions']['same_tree'])

    def test_the_ids_of_the_commits_and_trees_are_the_same_on_every_machine(self):
        # the identity, the dates, the messages and the files are fixed, so these ids do not depend on the machine or the version of git
        a, b = self.report['revisions']['from'], self.report['revisions']['to']
        self.assertEqual((a['commit'], a['tree']), ('d2b316b82cf8e20b1c43785ea61fbfd39c007114', 'ca45da22e782153a51408c1aeca7e5a4437f56e2'))
        self.assertEqual(b['object'], '3b37317596557a9b0681636b4d72bc18322f012b')
        self.assertEqual((b['commit'], b['tree']), ('bd56d923e8a19c52c4e18ae33710f276995ed9b4', '5d0081a964f0fcc6b9fa5d7c3c324024034e97e6'))

    def test_files_added_removed_renamed_and_changed(self):
        f = self.report['files']
        self.assertEqual(names(f['added'], 'path'), [('pkg/tools.py',)])
        self.assertEqual(f['removed'], [])
        self.assertEqual([(x['from'], x['to']) for x in f['renamed']], [('pkg/old.py', 'pkg/legacy_mod.py')])
        self.assertEqual(f['renamed'][0]['sha256'], support.sha(V1['pkg/old.py'].encode()))
        self.assertEqual(names(f['changed'], 'path'), [('pkg/core.py',), ('pkg/cyc_b.py',), ('pkg/util.py',)])
        self.assertEqual(f['unchanged'], 3)
        self.assertEqual(f['same_bytes_not_paired'], [])

    def test_the_input_hash_is_the_hash_of_the_hashes_of_the_two_ends_in_the_order_of_the_tags(self):
        r = self.report
        a, b = r['coverage']['from']['input_sha256'], r['coverage']['to']['input_sha256']
        want = hashlib.sha256(('["%s","%s"]' % (a, b)).encode('ascii')).hexdigest()
        self.assertEqual(r['provenance']['input_sha256'], want)
        self.assertNotEqual(hashlib.sha256(('["%s","%s"]' % (b, a)).encode('ascii')).hexdigest(), want)

    def test_a_changed_file_holds_the_hash_of_each_end(self):
        row = [x for x in self.report['files']['changed'] if x['path'] == 'pkg/util.py'][0]
        self.assertEqual((row['from_sha256'], row['to_sha256']), (support.sha(V1['pkg/util.py'].encode()), support.sha(V2['pkg/util.py'].encode())))

    def test_definitions_added_and_removed(self):
        d = self.report['definitions']
        self.assertEqual(names(d['added'], 'file', 'kind', 'qualname', 'complexity', 'nesting'), [('pkg/core.py', 'function', 'dump', 1, 0), ('pkg/util.py', 'function', 'write', 1, 0)])
        # save has a for and an if inside it: complexity 3, nesting 2. The setter of Store.size is the second definition of that name.
        self.assertEqual(names(d['removed'], 'file', 'kind', 'qualname', 'complexity', 'nesting'),
                         [('pkg/core.py', 'function', 'Store.size', 1, 0), ('pkg/core.py', 'function', 'save', 3, 2)])
        self.assertEqual([(x['line'], x['end_line']) for x in d['removed']], [(27, 28), (11, 15)])

    def test_the_second_definition_of_a_name_is_the_one_that_was_removed(self):
        # the property (line 23 of the first file) is matched with the property of the second file, and the setter (line 27) has nothing to match
        d = self.report['definitions']
        self.assertNotIn(('pkg/core.py', 'Store.size', 23), [(x['file'], x['qualname'], x['line']) for x in d['removed']])
        self.assertEqual(d['unchanged'], 5)

    def test_a_definition_that_moved_is_found_by_its_name_and_its_text(self):
        d = self.report['definitions']
        self.assertEqual(len(d['moved']), 1)
        m = d['moved'][0]
        self.assertEqual((m['kind'], m['qualname'], m['from_file'], m['to_file'], m['line']), ('function', 'helper', 'pkg/util.py', 'pkg/tools.py', [8, 1]))
        self.assertEqual(m['text_sha256'], support.sha(b'def helper(a, b):\n    return a and b'))

    def test_a_definition_that_moved_is_not_also_added_and_removed(self):
        d = self.report['definitions']
        for rows in (d['added'], d['removed']):
            self.assertNotIn('helper', [x['qualname'] for x in rows])

    def test_definitions_that_changed_say_what_changed(self):
        d = self.report['definitions']['changed']
        got = {(x['file'], x['qualname']): x for x in d}
        self.assertEqual(sorted(got), [('pkg/core.py', 'Store'), ('pkg/core.py', 'Store.get'), ('pkg/core.py', 'load'), ('pkg/cyc_b.py', 'b')])
        self.assertEqual(sorted(got[('pkg/core.py', 'load')]['changes']), ['complexity', 'text'])
        self.assertEqual(got[('pkg/core.py', 'load')]['changes']['complexity'], [2, 3])
        # only the text of the others changed: their complexity is the same
        for key in (('pkg/core.py', 'Store'), ('pkg/core.py', 'Store.get'), ('pkg/cyc_b.py', 'b')):
            self.assertEqual(list(got[key]['changes']), ['text'])
        self.assertEqual(got[('pkg/cyc_b.py', 'b')]['changes']['text'], [support.sha(b'def b():\n    return 1'), support.sha(b'def b():\n    return cyc_a.a()')])

    def test_a_renamed_file_keeps_its_definitions(self):
        # legacy is in pkg/old.py at the first tag and in pkg/legacy_mod.py at the second: nothing changed in it
        d = self.report['definitions']
        for rows in (d['added'], d['removed'], d['changed']):
            self.assertNotIn('legacy', [x['qualname'] for x in rows])

    def test_edges_between_files(self):
        e = self.report['imports']['edges']
        self.assertEqual([(x['from'], x['to'], x['kinds'], x['relation']) for x in e['added']], [('pkg/cyc_b.py', 'pkg/cyc_a.py', ['module'], 'explicit')])
        self.assertEqual((e['removed'], e['changed'], e['unchanged']), ([], [], 4))

    def test_modules_outside_the_tree(self):
        x = self.report['imports']['external']
        self.assertEqual([(r['name'], r['kinds']) for r in x['added']], [('yaml', ['module'])])
        self.assertEqual((x['removed'], x['changed'], x['unchanged']), ([], [], 2))

    def test_calls_with_the_reason_of_each_that_is_left_open(self):
        c = self.report['calls']
        added = {(x['file'], x['caller'], x['callee']): x['outcomes'] for x in c['added']}
        self.assertEqual(sorted(added), [('pkg/core.py', 'dump', 'util.write'), ('pkg/core.py', 'load', 'os.path.exists'), ('pkg/cyc_b.py', 'b', 'cyc_a.a'), ('pkg/util.py', 'write', 'json.dumps')])
        self.assertEqual(added[('pkg/core.py', 'dump', 'util.write')], [{'tier': 'module-attribute', 'target': {'file': 'pkg/util.py', 'qualname': 'write'}, 'reason': None, 'count': 1}])
        self.assertEqual(added[('pkg/core.py', 'load', 'os.path.exists')], [{'tier': None, 'target': None, 'reason': 'external', 'count': 1}])
        self.assertEqual(added[('pkg/util.py', 'write', 'json.dumps')][0]['reason'], 'external')
        self.assertEqual([(x['caller'], x['callee'], x['outcomes'][0]['reason']) for x in c['removed']], [('save', 'len', 'builtin')])
        self.assertEqual((c['changed'], c['unchanged']), ([], 4))

    def test_the_cycle_that_was_introduced(self):
        y = self.report['cycles']
        self.assertEqual((y['from'], y['to']), ([], [['pkg/cyc_a.py', 'pkg/cyc_b.py']]))
        self.assertEqual((y['introduced'], y['resolved'], y['unchanged']), ([['pkg/cyc_a.py', 'pkg/cyc_b.py']], [], 0))

    def test_what_each_end_holds_in_all(self):
        t = self.report['summary']['totals']
        self.assertEqual((t['from']['files'], t['from']['functions'], t['from']['classes'], t['from']['complexity']), (7, 11, 1, 15))
        self.assertEqual((t['to']['files'], t['to']['functions'], t['to']['classes'], t['to']['complexity']), (8, 11, 1, 14))
        self.assertEqual(t['from']['max_complexity'], {'value': 3, 'file': 'pkg/core.py', 'qualname': 'save'})
        self.assertEqual(t['to']['max_complexity'], {'value': 3, 'file': 'pkg/core.py', 'qualname': 'load'})
        self.assertEqual((t['from']['imports'], t['to']['imports']), (5, 7))

    def test_nothing_was_left_out_or_unread(self):
        r = self.report
        self.assertEqual(r['not_compared'], {'paths': [], 'left_out': {'definitions': 0, 'edges': 0, 'calls': 0, 'cycles': 0}})
        for end in ('from', 'to'):
            self.assertEqual((r['coverage'][end]['unread'], r['coverage'][end]['parse_errors']), ([], []))

    def test_the_summary_counts_what_the_lists_hold(self):
        s = self.report['summary']
        self.assertEqual(s['files'], {'added': 1, 'removed': 0, 'renamed': 1, 'changed': 3, 'unchanged': 3, 'same_bytes_not_paired': 0})
        self.assertEqual(s['definitions'], {'added': 2, 'removed': 2, 'moved': 1, 'changed': 4, 'unchanged': 5})
        self.assertEqual(s['edges'], {'added': 1, 'removed': 0, 'changed': 0, 'unchanged': 4})
        self.assertEqual(s['calls'], {'added': 4, 'removed': 1, 'changed': 0, 'unchanged': 4})
        self.assertEqual(s['cycles'], {'from': 0, 'to': 1, 'introduced': 1, 'resolved': 0, 'unchanged': 0})

    def test_the_report_is_the_same_bytes_on_a_second_run(self):
        again = support.diff(self.repo)
        self.assertEqual(rep.canonical(again), rep.canonical(self.report))

    def test_the_provenance_has_no_date_and_no_platform(self):
        p = self.report['provenance']
        self.assertEqual(sorted(p), ['facts_rules_sha256', 'facts_version', 'input_sha256', 'parameters', 'rules_sha256', 'tool_version'])
        self.assertEqual(p['parameters'], {'source_roots': ['.'], 'exclude': [], 'max_bytes': 5000000})
        text = rep.canonical(self.report).decode('ascii')
        self.assertNotIn(self.repo.dir, text)
        self.assertNotIn(self.repo.home, text)

    def test_the_order_of_the_two_tags_turns_every_list_round(self):
        back = support.diff(self.repo, 'v2', 'v1')
        d = self.report['definitions']
        self.assertEqual(sorted(names(back['definitions']['added'], 'qualname')), sorted(names(d['removed'], 'qualname')))
        self.assertEqual(sorted(names(back['definitions']['removed'], 'qualname')), sorted(names(d['added'], 'qualname')))
        self.assertEqual([(x['from'], x['to']) for x in back['files']['renamed']], [('pkg/legacy_mod.py', 'pkg/old.py')])
        self.assertEqual(back['cycles']['resolved'], [['pkg/cyc_a.py', 'pkg/cyc_b.py']])
        self.assertEqual(names(back['files']['removed'], 'path'), [('pkg/tools.py',)])
        self.assertEqual([x['qualname'] for x in back['definitions']['moved']], ['helper'])
        self.assertEqual((back['definitions']['moved'][0]['from_file'], back['definitions']['moved'][0]['to_file']), ('pkg/tools.py', 'pkg/util.py'))


class SameTree(unittest.TestCase):
    def test_two_tags_on_one_commit_have_nothing_to_report(self):
        r = support.Repo()
        try:
            c = r.snapshot(V1)
            r.tag('a', c)
            r.tag('b', c, annotated=True)
            report = support.diff(r, 'a', 'b')
            self.assertTrue(report['revisions']['same_tree'])
            self.assertEqual(report['verdict'], 'complete')
            for key in ('added', 'removed', 'renamed', 'changed'):
                self.assertEqual(report['files'][key], [])
            self.assertEqual(report['files']['unchanged'], 7)
            self.assertEqual(report['definitions']['changed'], [])
        finally:
            r.close()

    def test_two_commits_with_one_tree_are_the_same_tree(self):
        r = support.Repo()
        try:
            c1 = r.snapshot(V1, message='one')
            c2 = r.snapshot(V1, c1, message='two')
            self.assertNotEqual(c1, c2)
            r.tag('a', c1)
            r.tag('b', c2)
            report = support.diff(r, 'a', 'b')
            self.assertTrue(report['revisions']['same_tree'])
            self.assertEqual(report['revisions']['from']['tree'], report['revisions']['to']['tree'])
            self.assertNotEqual(report['revisions']['from']['commit'], report['revisions']['to']['commit'])
            self.assertEqual(report['summary']['definitions'], {'added': 0, 'removed': 0, 'moved': 0, 'changed': 0, 'unchanged': 12})
        finally:
            r.close()


class SameNameTwice(unittest.TestCase):
    """A class with the name of an earlier class of the file is one row, and a function with the name of an earlier one is a row each time."""

    FIRST = ('import sys\nif sys.platform == "a":\n    class K:\n        x = 1\n    def f():\n        return 1\nelse:\n    class K:\n        x = 2\n'
             '        y = 3\n    def f():\n        return 2\n')
    SECOND_BRANCH_CHANGED = FIRST.replace('x = 2', 'x = 20').replace('return 2', 'return 20')
    FIRST_BRANCH_CHANGED = FIRST.replace('x = 1', 'x = 10').replace('return 1', 'return 10')

    def diff(self, first, second):
        repo = support.two_tags({'a.py': first}, {'a.py': second})
        try:
            return support.diff(repo)
        finally:
            repo.close()

    def test_a_change_in_the_later_class_is_not_seen_and_the_change_in_the_later_function_is(self):
        d = self.diff(self.FIRST, self.SECOND_BRANCH_CHANGED)['definitions']
        self.assertEqual(names(d['changed'], 'kind', 'qualname'), [('function', 'f')])
        self.assertEqual((d['added'], d['removed'], d['moved']), ([], [], []))
        self.assertEqual(d['unchanged'], 2)

    def test_a_change_in_the_earliest_class_is_seen_with_the_function_that_sits_beside_it(self):
        d = self.diff(self.FIRST, self.FIRST_BRANCH_CHANGED)['definitions']
        self.assertEqual(sorted(names(d['changed'], 'kind', 'qualname')), [('class', 'K'), ('function', 'f')])
        self.assertEqual(d['unchanged'], 1)

    def test_two_functions_of_one_name_are_listed_in_the_order_of_the_file_when_added_and_when_removed(self):
        added = self.diff('import sys\n', self.FIRST)['definitions']['added']
        removed = self.diff(self.FIRST, 'import sys\n')['definitions']['removed']
        for rows in (added, removed):
            self.assertEqual([(r['kind'], r['qualname'], r['line']) for r in rows], [('class', 'K', 3), ('function', 'f', 5), ('function', 'f', 11)])

    def test_the_totals_count_one_class_and_two_functions(self):
        t = self.diff(self.FIRST, self.SECOND_BRANCH_CHANGED)['summary']['totals']['from']
        self.assertEqual((t['classes'], t['functions']), (1, 2))


if __name__ == '__main__':
    unittest.main()
