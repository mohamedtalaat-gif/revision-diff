"""
The rules that say which files of a tree are read: each rule alone with its boundary, and a seeded comparison with the scan of code-facts on real
folders, which has to give the same files, the same counts and the same unread entries as my reading of the list of a tree. MIT licence.
"""
import os
import random
import shutil
import tempfile
import unicodedata
import unittest

import code_facts.rules as facts_rules
from code_facts import scan as facts_scan

from revision_diff import rules, tree
from tests import support

F, X, L, S = '100644', '100755', '120000', '160000'


def entry(path, mode=F, size=10, oid=None):
    return (path, mode, oid or 'o:' + path, size)


def run_plan(entries, exclude=(), max_bytes=1000, targets=None):
    folders = tree.structure(entries)
    return tree.plan(entries, folders, list(exclude), max_bytes, targets or {})


def reads(result):
    return [p for p, _, _ in result['read']]


def unread(result):
    return [(u['path'], u['reason']) for u in result['unread']]


class Limits:
    """Changes values of two LIMITS tables for a test and puts them back."""

    def __init__(self, **values):
        self.values = values

    def __enter__(self):
        self.saved = []
        for table in (rules.LIMITS, facts_rules.LIMITS):
            for k, v in self.values.items():
                if k in table:
                    self.saved.append((table, k, table[k]))
                    table[k] = v

    def __exit__(self, *exc):
        for table, k, v in reversed(self.saved):
            table[k] = v


class Matches(unittest.TestCase):
    CASES = [
        (['a.py'], 'a.py', True), (['a.py'], 'x/a.py', True), (['a.py'], 'x/ba.py', False), (['*.py'], 'x/y/z.py', True), (['*.txt'], 'a.py', False),
        (['/a.py'], 'a.py', True), (['/a.py'], 'x/a.py', False), (['/x/*'], 'x/a/b.py', True), (['/x/*'], 'y/x/a.py', False),
        (['x/a.py'], 'x/a.py', True), (['x/a.py'], 'y/x/a.py', False), (['x/*.py'], 'x/y/a.py', True), (['*/a.py'], 'x/y/a.py', True), (['*/a.py'], 'a.py', False),
        (['A.py'], 'a.py', False), (['[ab].py'], 'b.py', True), (['[!ab].py'], 'b.py', False), (['a?.py'], 'ab.py', True), (['a?.py'], 'a/.py', False),
        (['tests'], 'tests', True), (['tests'], 'src/tests', True), (['tests'], 'src/tests/a.py', False), ([], 'a.py', False), (['', 'x'], 'a.py', False),
        (['/'], 'a.py', False), (['a.py', 'b.py'], 'b.py', True),
    ]

    def test_the_patterns_are_matched_as_in_code_facts(self):
        for patterns, rel, want in self.CASES:
            self.assertEqual(tree.matches(patterns, rel), want, (patterns, rel))
            self.assertEqual(facts_scan._matches(patterns, rel), want, (patterns, rel))

    def test_a_random_pattern_and_path_are_matched_as_in_code_facts(self):
        rng = random.Random(20261225)
        pieces = ['a', 'b', '*', '?', '/', '.py', '[ab]', 'src', '.', '[!a]']
        for _ in range(3000):
            pattern = ''.join(rng.choice(pieces) for _ in range(rng.randint(1, 5)))
            rel = '/'.join(rng.choice(['a', 'b', 'src', 'a.py', 'b.py', 'x']) for _ in range(rng.randint(1, 4)))
            self.assertEqual(tree.matches([pattern], rel), facts_scan._matches([pattern], rel), (pattern, rel))


class Structure(unittest.TestCase):
    def refuse(self, entries):
        e = support.refusal(tree.structure, entries)
        return None if e is None else (e.code, e.detail.get('problem'))

    def test_a_good_list_gives_its_folders(self):
        folders = tree.structure([entry('a.py'), entry('x/y/b.py'), entry('x/c.py'), entry('z/l', L), entry('s', S)])
        self.assertEqual(folders, {'x', 'x/y', 'z'})

    def test_an_empty_list_has_no_folder(self):
        self.assertEqual(tree.structure([]), set())

    def test_a_path_that_leaves_the_tree_is_refused(self):
        for path in ('../a.py', 'a/../b.py', 'a/..', '.', './a.py', 'a/./b.py', '/a.py', 'a//b.py', 'a/', ''):
            e = support.refusal(tree.structure, [entry(path)])
            self.assertEqual(e.code if e else None, 'path-leaves-tree', repr(path))

    def test_a_path_that_is_listed_twice_is_refused(self):
        self.assertEqual(self.refuse([entry('a.py'), entry('a.py', X)]), ('tree-malformed', 'a path that is listed twice'))

    def test_a_name_that_is_a_file_and_a_folder_is_refused(self):
        self.assertEqual(self.refuse([entry('a'), entry('a/b.py')]), ('tree-malformed', 'a name that is both a file and a folder'))
        self.assertEqual(self.refuse([entry('a/b/c.py'), entry('a/b')]), ('tree-malformed', 'a name that is both a file and a folder'))
        self.assertEqual(self.refuse([entry('s', S), entry('s/x.py')]), ('tree-malformed', 'a name that is both a file and a folder'))

    def test_a_mode_that_git_does_not_write_is_refused(self):
        for mode in ('100664', '040000', '100000', '020000', '0', '', '120755', '1000644'):
            self.assertEqual(self.refuse([entry('a.py', mode)]), ('tree-malformed', 'a mode that git does not write'), mode)

    def test_the_detail_of_a_refusal_holds_only_ascii(self):
        e = support.refusal(tree.structure, [entry('caf\u00e9/../x'), ])
        self.assertEqual(e.code, 'path-leaves-tree')
        self.assertTrue(str(e.detail).isascii())
        e = support.refusal(tree.structure, [entry('caf\u00e9'), entry('caf\u00e9/x.py')])
        self.assertEqual(e.code, 'tree-malformed')
        self.assertTrue(str(e.detail).isascii())


class Links(unittest.TestCase):
    def go(self, entries, targets, exclude=()):
        return run_plan(entries, exclude, 1000, targets)

    def test_a_link_named_like_a_python_file_is_unread_whatever_it_points_to(self):
        r = self.go([entry('a.py', L, 3, 'l1'), entry('b.py', L, 3, 'l2'), entry('ok.py')], {'l1': b'ok.py', 'l2': b'/etc/passwd'})
        self.assertEqual(unread(r), [('a.py', 'symlink'), ('b.py', 'symlink')])
        self.assertEqual(reads(r), ['ok.py'])

    def test_a_link_to_a_folder_of_the_tree_is_unread(self):
        entries = [entry('pkg/a.py'), entry('lnk', L, 3, 'l1'), entry('deep/lnk2', L, 6, 'l2'), entry('up/x.py')]
        r = self.go(entries, {'l1': b'pkg', 'l2': b'../pkg'})
        self.assertEqual(unread(r), [('deep/lnk2', 'symlink'), ('lnk', 'symlink')])

    def test_a_link_to_the_top_of_the_tree_is_unread(self):
        r = self.go([entry('pkg/a.py'), entry('pkg/up', L, 2, 'l1')], {'l1': b'..'})
        self.assertEqual(unread(r), [('pkg/up', 'symlink')])
        r = self.go([entry('pkg/a.py'), entry('pkg/here', L, 1, 'l1')], {'l1': b'.'})
        self.assertEqual(unread(r), [('pkg/here', 'symlink')])

    def test_a_link_to_a_file_that_is_not_python_is_not_counted(self):
        r = self.go([entry('data.txt'), entry('lnk', L, 8, 'l1'), entry('a.py')], {'l1': b'data.txt'})
        self.assertEqual(unread(r), [])

    def test_a_link_that_leaves_the_tree_or_is_absolute_is_not_counted(self):
        entries = [entry('a/lnk', L, 5, 'l1'), entry('b/lnk', L, 5, 'l2'), entry('c/lnk', L, 5, 'l3'), entry('d/lnk', L, 5, 'l4'), entry('a/x.py')]
        r = self.go(entries, {'l1': b'../..', 'l2': b'/tmp', 'l3': b'../../x', 'l4': b''})
        self.assertEqual(unread(r), [])

    def test_a_chain_of_links_is_followed_up_to_eight_links(self):
        entries = [entry('pkg/a.py')] + [entry('l%d' % i, L, 2, 'o%d' % i) for i in range(10)]
        targets = {'o%d' % i: ('l%d' % (i + 1)).encode() for i in range(9)}
        targets['o9'] = b'pkg'
        r = self.go(entries, targets)
        self.assertEqual(sorted(p for p, _ in unread(r)), ['l%d' % i for i in range(2, 10)])
        # l9 is one link from pkg, l2 is eight links from it
        self.assertIn(('l9', 'symlink'), unread(r))
        self.assertIn(('l2', 'symlink'), unread(r))
        self.assertNotIn(('l1', 'symlink'), unread(r))
        self.assertNotIn(('l0', 'symlink'), unread(r))

    def test_a_loop_of_links_ends_and_is_not_counted(self):
        r = self.go([entry('a', L, 1, 'l1'), entry('b', L, 1, 'l2'), entry('self', L, 4, 'l3'), entry('x.py')], {'l1': b'b', 'l2': b'a', 'l3': b'self'})
        self.assertEqual(unread(r), [])

    def test_a_link_with_a_target_that_holds_a_nul_or_is_too_long_to_have_been_read_is_not_counted(self):
        r = self.go([entry('pkg/a.py'), entry('l', L, 4, 'l1'), entry('m', L, rules.LIMITS['max_link_bytes'] + 1, 'l2')], {'l1': b'pk\0g'})
        self.assertEqual(unread(r), [])

    def test_the_targets_that_are_read_are_those_of_short_links_not_named_like_python_files(self):
        entries = [entry('a.py', L, 3, 'x1'), entry('b', L, 3, 'x2'), entry('c', L, rules.LIMITS['max_link_bytes'], 'x3'), entry('d', L, rules.LIMITS['max_link_bytes'] + 1, 'x4'),
                   entry('e', L, 3, 'x2'), entry('f.txt', F, 3, 'x5')]
        self.assertEqual(tree.link_oids(entries), [('x2', 3), ('x3', rules.LIMITS['max_link_bytes'])])

    def test_a_link_in_a_folder_that_is_left_out_is_not_seen(self):
        entries = [entry('node_modules/x.py', L, 1, 'l1'), entry('pkg/a.py'), entry('node_modules/y/z.py', L, 1, 'l1')]
        r = self.go(entries, {'l1': b'a'})
        self.assertEqual(unread(r), [])
        self.assertEqual(r['excluded']['named-folder'], 1)

    def test_a_link_is_decided_before_a_pattern_is_looked_at(self):
        r = self.go([entry('a.py', L, 1, 'l1'), entry('b.py')], {'l1': b'b.py'}, exclude=['a.py', 'b.py'])
        self.assertEqual(unread(r), [('a.py', 'symlink')])
        self.assertEqual(r['excluded']['user-pattern'], 1)


class Submodules(unittest.TestCase):
    def test_a_submodule_is_unread_and_never_fetched(self):
        r = run_plan([entry('vendor/dep', S, 0), entry('a.py')])
        self.assertEqual(unread(r), [('vendor/dep', 'submodule')])
        self.assertEqual(reads(r), ['a.py'])

    def test_a_submodule_named_like_a_python_file_is_a_submodule(self):
        r = run_plan([entry('dep.py', S, 0), entry('a.py')])
        self.assertEqual(unread(r), [('dep.py', 'submodule')])

    def test_a_submodule_in_a_folder_that_is_left_out_is_not_counted(self):
        r = run_plan([entry('__pycache__/dep', S, 0), entry('x/node_modules/dep', S, 0), entry('a.py')])
        self.assertEqual(unread(r), [])

    def test_a_submodule_with_a_name_that_is_left_out_is_left_out(self):
        r = run_plan([entry('__pycache__', S, 0), entry('skip', S, 0), entry('a.py')], exclude=['skip'])
        self.assertEqual(unread(r), [])
        self.assertEqual((r['excluded']['named-folder'], r['excluded']['user-pattern']), (1, 1))

    def test_a_folder_with_a_pyvenv_file_is_left_out_with_its_submodule(self):
        r = run_plan([entry('env/pyvenv.cfg'), entry('env/dep', S, 0), entry('a.py')])
        self.assertEqual(unread(r), [])
        self.assertEqual(r['excluded']['virtual-environment'], 1)


class Names(unittest.TestCase):
    def test_a_name_that_is_not_text_is_unread(self):
        bad = b'caf\xe9.py'.decode('utf-8', 'surrogateescape')
        r = run_plan([entry(bad), entry('ok.py'), entry('d/' + bad)])
        self.assertEqual(sorted(unread(r)), sorted([(bad, 'name-not-text'), ('d/' + bad, 'name-not-text')]))
        self.assertEqual(reads(r), ['ok.py'])

    def test_a_folder_name_that_is_not_text_makes_what_is_below_it_unread(self):
        bad = b'd\xff'.decode('utf-8', 'surrogateescape')
        r = run_plan([entry(bad + '/a.py')])
        self.assertEqual(unread(r), [(bad + '/a.py', 'name-not-text')])

    def test_a_name_that_is_not_text_and_not_python_is_not_counted(self):
        bad = b'caf\xe9.txt'.decode('utf-8', 'surrogateescape')
        self.assertEqual(unread(run_plan([entry(bad), entry('a.py')])), [])

    def test_a_component_of_255_bytes_is_read_and_one_of_256_is_not(self):
        ok = 'a' * 252 + '.py'
        long = 'a' * 253 + '.py'
        self.assertEqual((len(ok.encode()), len(long.encode())), (255, 256))
        r = run_plan([entry(ok), entry(long)])
        self.assertEqual((reads(r), unread(r)), ([ok], [(long, 'name-too-long')]))

    def test_the_length_of_a_component_is_counted_in_bytes_and_not_letters(self):
        two = '\u00e9' * 126 + '.py'
        three = '\u00e9' * 127 + '.py'
        self.assertEqual((len(two.encode()), len(three.encode())), (255, 257))
        r = run_plan([entry(two), entry(three)])
        self.assertEqual((reads(r), unread(r)), ([two], [(three, 'name-too-long')]))

    def test_a_path_of_700_bytes_is_read_and_one_of_701_is_not(self):
        parts = ['d' * 99] * 6
        base = '/'.join(parts) + '/'
        ok = base + 'a' * (700 - len(base) - 3) + '.py'
        long = ok[:-3] + 'a.py'
        self.assertEqual((len(ok.encode()), len(long.encode())), (700, 701))
        r = run_plan([entry(ok), entry(long)])
        self.assertEqual((reads(r), unread(r)), ([ok], [(long, 'name-too-long')]))

    def test_two_names_that_differ_in_case_are_both_unread(self):
        r = run_plan([entry('A.py'), entry('a.py'), entry('b.py')])
        self.assertEqual(unread(r), [('A.py', 'name-collision'), ('a.py', 'name-collision')])
        self.assertEqual(reads(r), ['b.py'])

    def test_two_spellings_of_one_letter_are_both_unread(self):
        nfc = unicodedata.normalize('NFC', 'caf\u00e9.py')
        nfd = unicodedata.normalize('NFD', 'caf\u00e9.py')
        self.assertNotEqual(nfc, nfd)
        r = run_plan([entry(nfc), entry(nfd)])
        self.assertEqual(sorted(unread(r)), sorted([(nfc, 'name-collision'), (nfd, 'name-collision')]))

    def test_two_folders_that_differ_in_case_make_every_file_below_them_unread(self):
        r = run_plan([entry('Pkg/a.py'), entry('pkg/b.py'), entry('other/c.py')])
        self.assertEqual(unread(r), [('Pkg/a.py', 'name-collision'), ('pkg/b.py', 'name-collision')])
        self.assertEqual(reads(r), ['other/c.py'])

    def test_a_folder_that_is_left_out_does_not_collide(self):
        r = run_plan([entry('Build/a.py'), entry('build/b.py'), entry('ok.py')], exclude=['build'])
        self.assertEqual(sorted(reads(r)), ['Build/a.py', 'ok.py'])

    def test_a_name_of_a_file_that_is_not_python_does_not_collide(self):
        r = run_plan([entry('A.txt'), entry('a.txt'), entry('a.py')])
        self.assertEqual(unread(r), [])


class Sizes(unittest.TestCase):
    def test_a_file_of_the_largest_size_is_read_and_one_more_byte_is_not(self):
        r = run_plan([entry('a.py', F, 1000), entry('b.py', F, 1001), entry('c.py', X, 0)], max_bytes=1000)
        self.assertEqual((reads(r), unread(r)), (['a.py', 'c.py'], [('b.py', 'too-large')]))

    def test_a_file_that_is_left_out_by_a_pattern_is_not_counted_as_too_large(self):
        r = run_plan([entry('b.py', F, 5000)], exclude=['b.py'], max_bytes=1000)
        self.assertEqual((unread(r), r['excluded']['user-pattern']), ([], 1))

    def test_more_files_than_the_limit_are_refused_and_not_cut(self):
        entries = [entry('f%d.py' % i) for i in range(4)]
        with Limits(max_files=3):
            self.assertEqual(support.refusal(run_plan, entries).code, 'too-many-files')
        with Limits(max_files=4):
            self.assertEqual(len(run_plan(entries)['read']), 4)

    def test_more_bytes_than_the_limit_are_refused_and_not_cut(self):
        entries = [entry('f%d.py' % i, F, 100) for i in range(4)]
        with Limits(max_total_bytes=399):
            self.assertEqual(support.refusal(run_plan, entries).code, 'tree-too-large')
        with Limits(max_total_bytes=400):
            self.assertEqual(len(run_plan(entries)['read']), 4)

    def test_the_bytes_of_a_file_that_is_too_large_are_not_added(self):
        entries = [entry('a.py', F, 100), entry('b.py', F, 5000)]
        with Limits(max_total_bytes=100):
            self.assertEqual(len(run_plan(entries)['read']), 1)


class Folders(unittest.TestCase):
    def test_every_name_in_the_list_of_code_facts_is_left_out(self):
        self.assertEqual(tuple(rules.EXCLUDED_DIRS), tuple(facts_rules.EXCLUDED_DIRS))
        for name in rules.EXCLUDED_DIRS:
            r = run_plan([entry(name + '/a.py'), entry('ok/b.py'), entry('x/' + name + '/c.py')])
            self.assertEqual((reads(r), r['excluded']['named-folder']), (['ok/b.py'], 2), name)

    def test_a_name_that_only_looks_like_one_is_entered(self):
        r = run_plan([entry('__pycache__x/a.py'), entry('x__pycache__/b.py'), entry('.gitx/c.py')])
        self.assertEqual(len(reads(r)), 3)

    def test_a_folder_is_left_out_once_however_many_files_it_holds(self):
        r = run_plan([entry('build/a.py'), entry('build/b.py'), entry('build/c/d.py'), entry('x/__pycache__/e.py')], exclude=['build'])
        self.assertEqual((r['read'], r['excluded']['user-pattern']), ([], 1))
        self.assertEqual(r['excluded']['named-folder'], 1)

    def test_a_folder_below_one_that_is_left_out_is_not_counted(self):
        r = run_plan([entry('__pycache__/__pycache__/a.py'), entry('__pycache__/node_modules/b.py')])
        self.assertEqual(r['excluded']['named-folder'], 1)

    def test_a_folder_that_holds_only_files_that_are_not_python_is_still_left_out_and_counted(self):
        r = run_plan([entry('node_modules/readme.txt'), entry('a.py')])
        self.assertEqual(r['excluded']['named-folder'], 1)

    def test_a_folder_with_a_pyvenv_file_is_left_out(self):
        r = run_plan([entry('env/pyvenv.cfg'), entry('env/lib/a.py'), entry('ok.py'), entry('top/pyvenv.cfg', L, 1, 'l'), entry('top/b.py')], targets={'l': b'x'})
        self.assertEqual((reads(r), r['excluded']['virtual-environment']), (['ok.py'], 2))

    def test_a_pyvenv_file_at_the_top_leaves_nothing_out(self):
        # the root is always read, as the root of code-facts is: only the folders below it are looked at
        r = run_plan([entry('pyvenv.cfg'), entry('a.py')])
        self.assertEqual((reads(r), r['excluded']['virtual-environment']), (['a.py'], 0))

    def test_a_pyvenv_file_that_is_a_folder_or_a_submodule_leaves_its_parent_out(self):
        r = run_plan([entry('env/pyvenv.cfg/x.txt'), entry('env/a.py'), entry('env2/pyvenv.cfg', S, 0), entry('env2/b.py'), entry('ok.py')])
        self.assertEqual((reads(r), r['excluded']['virtual-environment']), (['ok.py'], 2))

    def test_a_pattern_leaves_out_a_folder_by_its_path(self):
        r = run_plan([entry('src/gen/a.py'), entry('gen/b.py'), entry('src/c.py')], exclude=['/src/gen'])
        self.assertEqual(sorted(reads(r)), ['gen/b.py', 'src/c.py'])
        r = run_plan([entry('src/gen/a.py'), entry('gen/b.py'), entry('src/c.py')], exclude=['gen'])
        self.assertEqual(reads(r), ['src/c.py'])

    def test_a_folder_of_the_largest_depth_is_entered_and_one_deeper_is_not(self):
        with Limits(max_path_depth=3):
            r = run_plan([entry('a/b/c/x.py'), entry('a/b/c/d/y.py'), entry('a/b/c/d/e/z.py'), entry('top.py')])
            self.assertEqual(sorted(reads(r)), ['a/b/c/x.py', 'top.py'])
            self.assertEqual(unread(r), [('a/b/c/d', 'path-too-deep')])

    def test_the_limit_of_depth_and_the_limit_of_the_length_of_a_path(self):
        # a folder 400 levels down is entered, and the path of a file in it is longer than 700 bytes, so that file is unread for its name; a folder one
        # level deeper is not entered at all
        n = rules.LIMITS['max_path_depth']
        ok = '/'.join(['d'] * n) + '/a.py'
        deep = '/'.join(['d'] * (n + 1)) + '/a.py'
        r = run_plan([entry(ok), entry(deep)])
        self.assertEqual(reads(r), [])
        self.assertEqual(unread(r), [(ok, 'name-too-long'), ('/'.join(['d'] * (n + 1)), 'path-too-deep')])

    def test_the_order_of_the_list_does_not_change_the_result(self):
        entries = [entry('pkg/A.py'), entry('pkg/a.py'), entry('x/b.py'), entry('node_modules/c.py'), entry('v/pyvenv.cfg'), entry('v/d.py'), entry('s', S, 0),
                   entry('big.py', F, 5000), entry('l.py', L, 1, 'l')]
        want = run_plan(entries, ['x'], 1000, {'l': b'a'})
        rng = random.Random(7)
        for _ in range(20):
            shuffled = list(entries)
            rng.shuffle(shuffled)
            self.assertEqual(run_plan(shuffled, ['x'], 1000, {'l': b'a'}), want)


class Roots(unittest.TestCase):
    def test_roots_are_written_inside_the_tree(self):
        self.assertEqual(tree.source_roots(['.']), ['.'])
        self.assertEqual(tree.source_roots(['src', './lib/', 'a//b', 'src']), ['src', 'lib', 'a/b'])
        self.assertEqual(tree.source_roots(['a\\b']), ['a/b'])
        self.assertEqual(tree.source_roots(['./']), ['.'])

    def test_a_root_that_leaves_the_tree_is_refused(self):
        for r in ('..', '../x', 'a/../b', '/abs', '', 'a\x00', 5, None):
            e = support.refusal(tree.source_roots, [r])
            self.assertEqual(e.code if e else None, 'source-root-outside', repr(r))

    def test_a_root_has_to_be_a_folder_of_the_tree_at_each_end(self):
        entries = [entry('src/a.py'), entry('f.py'), entry('l', L, 1, 'x'), entry('s', S, 0)]
        folders = tree.structure(entries)
        tree.check_source_roots(['.', 'src'], entries, folders, 'from')
        e = support.refusal(tree.check_source_roots, ['nope'], entries, folders, 'to')
        self.assertEqual((e.code, e.detail['end']), ('source-root-missing', 'to'))
        for name, kind in (('f.py', 'file'), ('l', 'link'), ('s', 'submodule')):
            e = support.refusal(tree.check_source_roots, [name], entries, folders, 'from')
            self.assertEqual((e.code, e.detail['kind']), ('source-root-not-folder', kind), name)


class Writing(unittest.TestCase):
    def setUp(self):
        self.work = support.Work()
        self.addCleanup(self.work.close)

    def test_only_regular_files_are_made_and_equal_bytes_are_written_for_each_path(self):
        files = [('a.py', 'o1', 1), ('d/b.py', 'o2', 1), ('d/e/c.py', 'o1', 1)]
        tree.write(self.work.dir, files, iter([('o1', b'x'), ('o2', b'y')]))
        found = []
        for base, dirs, names in os.walk(self.work.dir):
            for n in names:
                p = os.path.join(base, n)
                self.assertTrue(os.path.isfile(p) and not os.path.islink(p))
                found.append((os.path.relpath(p, self.work.dir), support.file_bytes(p)))
        self.assertEqual(sorted(found), [('a.py', b'x'), ('d/b.py', b'y'), ('d/e/c.py', b'x')])

    def test_a_file_that_is_there_is_not_overwritten(self):
        self.work.write('a.py', 'old')
        e = support.refusal(tree.write, self.work.dir, [('a.py', 'o1', 1)], iter([('o1', b'x')]))
        self.assertEqual(e.code, 'workdir-failed')
        self.assertEqual(support.file_bytes(self.work.path('a.py')), b'old')

    def test_a_link_that_is_there_is_not_written_through(self):
        outside = support.Work()
        self.addCleanup(outside.close)
        os.symlink(self.work.path('nowhere'), self.work.path('a.py'))
        os.symlink(os.path.join(outside.dir, 'made.py'), self.work.path('b.py'))
        for name in ('a.py', 'b.py'):
            e = support.refusal(tree.write, self.work.dir, [(name, 'o1', 1)], iter([('o1', b'x')]))
            self.assertEqual(e.code, 'workdir-failed', name)
        self.assertEqual(os.listdir(outside.dir), [])
        self.assertFalse(os.path.exists(self.work.path('nowhere')))

    def test_roots_are_made_as_folders(self):
        tree.make_roots(self.work.dir, ['.', 'src/lib'])
        self.assertTrue(os.path.isdir(self.work.path('src', 'lib')))


class SameAsCodeFacts(unittest.TestCase):
    """A made-up folder is scanned by code-facts, and the list of the same tree is planned here; the files read, the counts of what was left out and
    the entries that were not read have to be the same."""
    POOL_DIRS = ['src', 'pkg', 'lib', '__pycache__', 'node_modules', 'venv', 'tests', '.git', 'build', 'a', 'b', 'gen']
    POOL_FILES = ['a.py', 'b.py', 'c.txt', 'pyvenv.cfg', 'd.py', 'e.pyc', 'README', 'x.PY', 'data.py', 'z.py']
    PATTERNS = ['a.py', 'pkg', '*/b.py', '/src/*', 'tests', 'build*', '*.txt', 'gen/*', '/a', 'z.py']
    SIZES = [0, 10, 999, 1000, 1001, 2000]

    def model(self, rng):
        dirs = ['']
        used = {'': set()}
        files = {}
        for _ in range(rng.randint(3, 14)):
            parent = rng.choice(dirs)
            name = rng.choice(self.POOL_DIRS)
            path = parent + '/' + name if parent else name
            if name in used[parent] or path.count('/') >= 4:
                continue
            used[parent].add(name)
            used[path] = set()
            dirs.append(path)
        for _ in range(rng.randint(4, 24)):
            parent = rng.choice(dirs)
            name = rng.choice(self.POOL_FILES)
            if name in used[parent]:
                continue
            used[parent].add(name)
            files[parent + '/' + name if parent else name] = ('file', rng.choice(self.SIZES))
        links = {}
        for i in range(rng.randint(0, 6)):
            parent = rng.choice(dirs)
            name = rng.choice(['l%d.py' % i, 'link%d' % i, 'dl%d' % i])
            if name in used[parent]:
                continue
            used[parent].add(name)
            path = parent + '/' + name if parent else name
            kind = rng.choice(['dir', 'dir', 'file', 'missing', 'chain'])
            here = parent or '.'
            above_files = {''}
            for fpath, (fkind, _) in files.items():
                if fkind == 'file':
                    parts = fpath.split('/')[:-1]
                    above_files.update('/'.join(parts[:i]) for i in range(1, len(parts) + 1))
            if kind == 'dir':
                target = os.path.relpath(rng.choice(sorted(above_files)) or '.', here)
            elif kind == 'file' and files:
                target = os.path.relpath(rng.choice(sorted(files)), here)
            elif kind == 'chain' and links:
                target = os.path.relpath(rng.choice(sorted(links)), here)
            else:
                target = 'missing' + str(i)
            links[path] = target
            files[path] = ('link', target)
        # git holds no empty folder: only the folders above a file or a link are kept
        held = {''}
        for path in files:
            parts = path.split('/')[:-1]
            for i in range(1, len(parts) + 1):
                held.add('/'.join(parts[:i]))
        return [d for d in dirs if d in held], files

    def build(self, root, dirs, files):
        for d in dirs:
            if d:
                os.makedirs(os.path.join(root, *d.split('/')), exist_ok=True)
        for path, (kind, v) in sorted(files.items(), key=lambda kv: kv[1][0] == 'link'):
            real = os.path.join(root, *path.split('/'))
            if kind == 'file':
                with open(real, 'wb') as f:
                    f.write(b'#' * v)
            else:
                os.symlink(v, real)

    def entries(self, files):
        out, targets = [], {}
        for path, (kind, v) in files.items():
            if kind == 'file':
                out.append((path, F, 'o:' + path, v))
            else:
                out.append((path, L, 'l:' + path, len(v)))
                targets['l:' + path] = v.encode()
        return out, targets

    def test_a_hundred_made_up_folders_give_the_same_result(self):
        rng = random.Random(20261225)
        for n in range(200):
            dirs, files = self.model(rng)
            patterns = rng.sample(self.PATTERNS, rng.randint(0, 3))
            root = tempfile.mkdtemp(prefix='revision-diff-same-')
            try:
                self.build(root, dirs, files)
                want = facts_scan.scan(root, patterns, 1000)
                entries, targets = self.entries(files)
                got = run_plan(entries, patterns, 1000, targets)
            finally:
                shutil.rmtree(root, ignore_errors=True)
            self.assertEqual(sorted(reads(got)), [p for p, _ in want['files']], (n, patterns, files))
            self.assertEqual(got['excluded'], want['excluded'], (n, patterns, files))
            self.assertEqual([(u['path'], u['reason']) for u in got['unread']], [(s['path'], s['reason']) for s in want['skipped']], (n, patterns, files))

    def test_the_same_with_a_small_limit_of_depth(self):
        rng = random.Random(99)
        with Limits(max_path_depth=2):
            for n in range(60):
                dirs, files = self.model(rng)
                root = tempfile.mkdtemp(prefix='revision-diff-same-')
                try:
                    self.build(root, dirs, files)
                    want = facts_scan.scan(root, [], 1000)
                    entries, targets = self.entries(files)
                    got = run_plan(entries, [], 1000, targets)
                finally:
                    shutil.rmtree(root, ignore_errors=True)
                self.assertEqual(sorted(reads(got)), [p for p, _ in want['files']], (n, files))
                self.assertEqual([(u['path'], u['reason']) for u in got['unread']], [(s['path'], s['reason']) for s in want['skipped']], (n, files))


class Cuts(unittest.TestCase):
    """A name in a refusal is cut after 80 characters, a mode after 12."""

    LONG = 'n' * 100

    def detail(self, fn, *args):
        e = support.refusal(fn, *args)
        self.assertIsNotNone(e)
        return e.code, e.detail

    def test_the_path_of_a_listing_that_is_refused(self):
        long = self.LONG
        self.assertEqual(self.detail(tree.structure, [entry(long + '/../x.py')]), ('path-leaves-tree', {'path': 'n' * 80}))
        self.assertEqual(self.detail(tree.structure, [entry(long), entry(long, X)]),
                         ('tree-malformed', {'problem': 'a path that is listed twice', 'path': 'n' * 80}))
        self.assertEqual(self.detail(tree.structure, [entry(long), entry(long + '/x.py')]),
                         ('tree-malformed', {'problem': 'a name that is both a file and a folder', 'path': 'n' * 80}))

    def test_the_mode_of_a_listing_that_is_refused(self):
        self.assertEqual(self.detail(tree.structure, [entry('a.py', '1' * 20)]), ('tree-malformed', {'problem': 'a mode that git does not write', 'mode': '1' * 12}))

    def test_a_source_root_that_is_refused(self):
        self.assertEqual(self.detail(tree.source_roots, ['/' + 'r' * 100]), ('source-root-outside', {'source_root': '/' + 'r' * 79}))
        self.assertEqual(self.detail(tree.source_roots, ['r' * 100 + '/../x']), ('source-root-outside', {'source_root': 'r' * 80}))
        self.assertEqual(self.detail(tree.source_roots, [int('7' * 100)]), ('source-root-outside', {'source_root': '7' * 80}))

    def test_a_source_root_that_the_tree_does_not_have_as_a_folder(self):
        name = 'f' * 100
        self.assertEqual(self.detail(tree.check_source_roots, [name], [], set(), 'to'), ('source-root-missing', {'source_root': 'f' * 80, 'end': 'to'}))
        self.assertEqual(self.detail(tree.check_source_roots, [name], [entry(name)], set(), 'from'),
                         ('source-root-not-folder', {'source_root': 'f' * 80, 'end': 'from', 'kind': 'file'}))


if __name__ == '__main__':
    unittest.main()
