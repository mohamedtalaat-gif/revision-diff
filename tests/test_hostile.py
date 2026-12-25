"""
Hostile input: trees that I made with the plumbing commands so that they hold what no checkout would: links that point out of the tree, huge files, names that
are not text, paths that leave the tree, modes that git does not write, submodules, trees that are too large, and contents that do not parse. None of it is
followed, run or repaired: it is refused, or listed as not read and the verdict says incomplete. MIT licence.
"""
import os
import unittest

from revision_diff import rules
from revision_diff import report as rep
from tests import support
from tests.support import Exec, Gitlink, Link, Repo

GOOD = 'def f():\n    return 1\n'


def code(fn, *args, **kw):
    e = support.refusal(fn, *args, **kw)
    return None if e is None else e.code


class Base(unittest.TestCase):
    def setUp(self):
        self.repo = Repo()
        self.addCleanup(self.repo.close)
        self.work = support.Work()
        self.addCleanup(self.work.close)

    def tags(self, first, second=None):
        """The tags v1 and v2 on trees that are given as nested specs (or as the ids of trees)."""
        t1 = first if isinstance(first, str) and len(first) == 40 else self.repo.tree(support.nest(first))
        c1 = self.repo.commit(t1)
        self.repo.tag('v1', c1)
        if second is None:
            second = first
        t2 = second if isinstance(second, str) and len(second) == 40 else self.repo.tree(support.nest(second))
        c2 = self.repo.commit(t2, c1)
        self.repo.tag('v2', c2)

    def diff(self, **kw):
        return support.diff(self.repo, **kw)

    def unread(self, report, end='to'):
        return [(u['path'], u['reason']) for u in report['coverage'][end]['unread']]


class Links(Base):
    def test_a_link_named_like_a_python_file_is_never_followed_and_what_it_points_to_is_not_read(self):
        outside = self.work.write('outside/secret.py', 'def leaked():\n    return 1\n')
        self.work.write('outside/folder/inner.py', 'def leaked_inner():\n    return 1\n')
        first = {'a.py': GOOD}
        second = {'a.py': GOOD, 'abs.py': Link(outside), 'rel.py': Link('../outside/secret.py'), 'up.py': Link('../../../../../../../' + outside.lstrip('/')),
                  'dir.py': Link(os.path.dirname(os.path.dirname(outside)) + '/outside/folder')}
        self.tags(first, second)
        r = self.diff()
        self.assertEqual(r['verdict'], 'incomplete')
        self.assertEqual(self.unread(r), [('abs.py', 'symlink'), ('dir.py', 'symlink'), ('rel.py', 'symlink'), ('up.py', 'symlink')])
        self.assertNotIn('leaked', rep.canonical(r).decode())
        self.assertEqual([d['qualname'] for d in r['definitions']['added']], [])

    def test_a_link_to_a_folder_of_the_tree_is_listed_and_its_files_are_not_read_twice(self):
        first = {'pkg/a.py': GOOD}
        second = {'pkg/a.py': GOOD, 'alias': Link('pkg'), 'pkg/self': Link('.'), 'pkg/up': Link('..')}
        self.tags(first, second)
        r = self.diff()
        self.assertEqual(self.unread(r), [('alias', 'symlink'), ('pkg/self', 'symlink'), ('pkg/up', 'symlink')])
        self.assertEqual(r['coverage']['to']['read'], 1)
        self.assertEqual(r['verdict'], 'incomplete')

    def test_a_link_to_a_folder_outside_the_tree_is_not_counted_and_not_followed(self):
        outside = self.work.write('outside/x.py', 'def leaked():\n    pass\n')
        self.tags({'a.py': GOOD}, {'a.py': GOOD, 'out': Link(os.path.dirname(outside)), 'rel': Link('../..')})
        r = self.diff()
        self.assertEqual(self.unread(r), [])
        self.assertEqual(r['verdict'], 'complete')
        self.assertNotIn('leaked', rep.canonical(r).decode())

    def test_a_link_in_a_folder_that_is_left_out_is_not_seen(self):
        self.tags({'a.py': GOOD}, {'a.py': GOOD, 'node_modules/x.py': Link('/etc/passwd'), '__pycache__/y.py': Link('../a.py')})
        r = self.diff()
        self.assertEqual((self.unread(r), r['verdict']), ([], 'complete'))
        self.assertEqual(r['coverage']['to']['excluded']['named-folder'], 2)

    def test_a_loop_of_links_and_a_link_to_itself_end(self):
        self.tags({'a.py': GOOD}, {'a.py': GOOD, 'l1': Link('l2'), 'l2': Link('l1'), 'me': Link('me'), 'x.py': Link('x.py')})
        r = self.diff()
        self.assertEqual(self.unread(r), [('x.py', 'symlink')])

    def test_a_link_whose_target_is_very_long_is_not_read(self):
        self.tags({'a.py': GOOD}, {'a.py': GOOD, 'l': Link('x' * 10000), 'm.py': Link('y' * 10000)})
        r = self.diff()
        self.assertEqual(self.unread(r), [('m.py', 'symlink')])

    def test_a_link_with_a_target_that_holds_a_nul_or_a_line_break(self):
        self.tags({'a.py': GOOD}, {'a.py': GOOD, 'l': Link(b'a\0b'), 'm': Link(b'pkg\n'), 'n.py': Link(b'\0')})
        r = self.diff()
        self.assertEqual(self.unread(r), [('n.py', 'symlink')])

    def test_a_link_the_size_of_a_python_file_is_never_read_as_one(self):
        # the link is named like a Python file, so it is listed and its target is not looked at, whatever it says
        self.tags({'a.py': GOOD}, {'a.py': GOOD, 'b.py': Link('a.py')})
        r = self.diff()
        self.assertEqual((self.unread(r), r['files']['added']), ([('b.py', 'symlink')], []))

    def test_a_link_that_is_in_both_trees_is_listed_at_both_ends_and_the_path_is_not_compared(self):
        self.tags({'a.py': GOOD, 'b.py': Link('a.py')})
        r = self.diff()
        self.assertEqual((self.unread(r, 'from'), self.unread(r, 'to')), ([('b.py', 'symlink')], [('b.py', 'symlink')]))
        self.assertEqual(r['not_compared']['paths'], [{'path': 'b.py', 'from': 'unread', 'to': 'unread'}])

    def test_a_file_that_became_a_link_is_not_compared_and_the_rows_that_name_it_are_left_out(self):
        first = {'a.py': GOOD, 'b.py': 'import a\n\n\ndef g():\n    return a.f()\n'}
        second = {'a.py': Link('b.py'), 'b.py': 'import a\n\n\ndef g():\n    return a.f()\n'}
        self.tags(first, second)
        r = self.diff()
        self.assertEqual(r['not_compared']['paths'], [{'path': 'a.py', 'from': 'parsed', 'to': 'unread'}])
        self.assertEqual(r['verdict'], 'incomplete')
        left = r['not_compared']['left_out']
        self.assertGreater(left['definitions'] + left['edges'] + left['calls'], 0)
        # nothing that names a.py is in a list
        for section in (r['definitions']['added'], r['definitions']['removed'], r['imports']['edges']['added'], r['imports']['edges']['removed']):
            for row in section:
                self.assertNotIn('a.py', [row.get('file'), row.get('from'), row.get('to')])


class Sizes(Base):
    def test_a_file_one_byte_over_the_limit_is_not_read(self):
        filler = '#' * 996 + '\n'
        ok = GOOD + '#' * (1000 - len(GOOD) - 1) + '\n'
        big = ok + '#'
        self.assertEqual((len(ok.encode()), len(big.encode())), (1000, 1001))
        self.tags({'a.py': GOOD}, {'a.py': GOOD, 'ok.py': ok, 'big.py': big, 'filler.py': filler})
        r = self.diff(max_bytes=1000)
        self.assertEqual(self.unread(r), [('big.py', 'too-large')])
        self.assertEqual([x['path'] for x in r['files']['added']], ['filler.py', 'ok.py'])

    def test_the_default_limit_is_five_million_bytes(self):
        ok = '#' * (rules.DEFAULTS['max_bytes'] - 1) + '\n'
        big = ok + '#'
        self.tags({'a.py': GOOD}, {'a.py': GOOD, 'ok.py': ok, 'big.py': big})
        r = self.diff()
        self.assertEqual(self.unread(r), [('big.py', 'too-large')])
        self.assertEqual([x['path'] for x in r['files']['added']], ['ok.py'])

    def test_a_limit_above_the_default_is_the_limit_that_code_facts_reads_with_too(self):
        ok = '#' * (rules.DEFAULTS['max_bytes'] + 500000 - 1) + '\n'
        self.tags({'a.py': GOOD}, {'a.py': GOOD, 'ok.py': ok})
        r = self.diff(max_bytes=rules.DEFAULTS['max_bytes'] + 1000000)
        self.assertEqual(self.unread(r), [])
        self.assertEqual([x['path'] for x in r['files']['added']], ['ok.py'])

    def test_a_blob_that_is_not_read_is_not_even_asked_for(self):
        # a file of 60 MB that is all zeros takes few bytes in the object store: the size is in the list of the tree, and the blob is never opened
        log = self.work.path('batch.log')
        wrapper = support.script(self.work, 'w/git', '#!/bin/sh\ncase "$*" in\n*"cat-file --batch"*) tee -a "%s" | "%s" "$@";;\n*) exec "%s" "$@";;\nesac\n'
                                 % (log, self.git_path(), self.git_path()))
        huge = self.repo.blob(b'#' + b'\0' * 60000000)
        t1 = self.repo.tree(support.nest({'a.py': GOOD}))
        t2 = self.repo.raw_tree([('100644', b'a.py', self.repo.blob(GOOD.encode())), ('100644', b'huge.py', huge)])
        self.tags(t1, t2)
        r = self.diff(git=wrapper)
        self.assertEqual(self.unread(r), [('huge.py', 'too-large')])
        asked = support.file_bytes(log).decode()
        self.assertNotIn(huge, asked)
        self.assertIn(self.repo.blob(GOOD.encode()), asked)

    def git_path(self):
        import shutil
        return shutil.which('git')

    def test_a_file_that_is_far_below_the_limit_but_has_a_huge_line_is_read(self):
        self.tags({'a.py': GOOD}, {'a.py': GOOD, 'long.py': 'x = "' + 'a' * 200000 + '"\n'})
        r = self.diff()
        self.assertEqual((r['verdict'], [x['path'] for x in r['files']['added']]), ('complete', ['long.py']))

    def test_more_files_than_the_limit_are_refused_and_not_cut(self):
        blob = self.repo.blob(b'x = 1\n')
        n = rules.LIMITS['max_files'] + 1
        names = ['f%06d.py' % i for i in range(n)]
        tree = self.repo.raw_tree([('100644', name.encode(), blob) for name in names])
        self.tags(tree)
        self.assertEqual(code(self.diff), 'too-many-files')

    def test_a_tree_of_more_bytes_than_the_limit_is_refused(self):
        blob = self.repo.blob(b'#' * 4000000 + b'\n')
        n = rules.LIMITS['max_total_bytes'] // 4000001 + 1
        tree = self.repo.raw_tree([('100644', ('f%04d.py' % i).encode(), blob) for i in range(n)])
        self.tags(tree)
        self.assertEqual(code(self.diff), 'tree-too-large')

    def test_a_tree_with_no_python_file_at_one_end_is_refused(self):
        self.tags({'readme.txt': 'text', 'pkg/data.json': '{}'}, {'a.py': GOOD})
        e = support.refusal(self.diff)
        self.assertEqual((e.code, e.detail['end']), ('no-python-files', 'from'))
        self.tags({'a.py': GOOD}, {'readme.txt': 'text'}) if False else None

    def test_a_tree_whose_only_python_files_are_links_is_refused_and_counts_them(self):
        self.tags({'a.py': GOOD}, {'a.py': Link('x'), 'b.py': Link('y')})
        e = support.refusal(self.diff)
        self.assertEqual((e.code, e.detail['end'], e.detail['unread']), ('no-python-files', 'to', 2))


class Names(Base):
    def test_a_file_whose_name_is_not_text_is_listed_and_not_read(self):
        tree = self.repo.raw_tree([('100644', b'a.py', self.repo.blob(GOOD.encode())), ('100644', b'caf\xe9.py', self.repo.blob(GOOD.encode())),
                                   ('100644', b'\xff\xfe.txt', self.repo.blob(b'text'))])
        self.tags({'a.py': GOOD}, tree)
        r = self.diff()
        self.assertEqual(self.unread(r), [('caf\udce9.py', 'name-not-text')])
        self.assertEqual(r['verdict'], 'incomplete')
        # the report has only ASCII, so the name is written as an escape that tells the byte
        text = rep.canonical(r).decode('ascii')
        self.assertIn('caf\\udce9.py', text)

    def test_a_folder_whose_name_is_not_text_is_listed_for_each_file_in_it(self):
        sub = self.repo.raw_tree([('100644', b'x.py', self.repo.blob(GOOD.encode())), ('100644', b'y.py', self.repo.blob(GOOD.encode()))])
        tree = self.repo.raw_tree([('100644', b'a.py', self.repo.blob(GOOD.encode())), ('40000', b'd\xff', sub)])
        self.tags(tree)
        r = self.diff()
        self.assertEqual(self.unread(r), [('d\udcff/x.py', 'name-not-text'), ('d\udcff/y.py', 'name-not-text')])

    def test_the_same_name_that_is_not_text_at_both_ends_is_a_path_that_is_not_compared(self):
        tree = self.repo.raw_tree([('100644', b'a.py', self.repo.blob(GOOD.encode())), ('100644', b'caf\xe9.py', self.repo.blob(GOOD.encode()))])
        self.tags(tree)
        r = self.diff()
        self.assertEqual(r['not_compared']['paths'], [{'path': 'caf\udce9.py', 'from': 'unread', 'to': 'unread'}])

    def test_names_that_leave_the_tree_are_refused(self):
        blob = self.repo.blob(GOOD.encode())
        for name in (b'..', b'.'):
            tree = self.repo.raw_tree([('100644', name, blob), ('100644', b'a.py', blob)])
            self.repo.tag('bad', self.repo.commit(tree))
            self.assertEqual(code(support.diff, self.repo, 'bad', 'bad'), 'path-leaves-tree', name)
            self.repo.git('tag', '-d', 'bad')

    def test_an_empty_name_is_a_tree_that_git_cannot_read_and_is_refused(self):
        blob = self.repo.blob(GOOD.encode())
        tree = self.repo.raw_tree([('100644', b'', blob), ('100644', b'a.py', blob)])
        self.repo.tag('bad', self.repo.raw_commit(tree))
        e = support.refusal(support.diff, self.repo, 'bad', 'bad')
        self.assertEqual((e.code, 'empty filename' in e.detail['problem']), ('tree-malformed', True))

    def test_a_tree_that_is_cut_short_or_has_a_mode_that_is_not_a_number_is_refused(self):
        blob = self.repo.blob(GOOD.encode())
        for data in (b'100644 a.py\0short', b'10x644 a.py\0' + bytes.fromhex(blob)):
            tree = self.repo.git('hash-object', '-t', 'tree', '--literally', '-w', '--stdin', input=data).decode().strip()
            self.repo.tag('bad', self.repo.raw_commit(tree))
            self.assertEqual(code(support.diff, self.repo, 'bad', 'bad'), 'tree-malformed', data)
            self.repo.git('tag', '-d', 'bad')

    def test_a_folder_named_dot_dot_is_refused(self):
        blob = self.repo.blob(GOOD.encode())
        sub = self.repo.raw_tree([('100644', b'x.py', blob)])
        tree = self.repo.raw_tree([('40000', b'..', sub), ('100644', b'a.py', blob)])
        self.repo.tag('bad', self.repo.commit(tree))
        self.assertEqual(code(support.diff, self.repo, 'bad', 'bad'), 'path-leaves-tree')

    def test_a_name_with_a_slash_in_it_that_makes_a_path_twice_is_refused(self):
        blob = self.repo.blob(GOOD.encode())
        sub = self.repo.raw_tree([('100644', b'b.py', blob)])
        tree = self.repo.raw_tree([('40000', b'a', sub), ('100644', b'a/b.py', blob)])
        self.repo.tag('bad', self.repo.commit(tree))
        e = support.refusal(support.diff, self.repo, 'bad', 'bad')
        self.assertEqual((e.code, e.detail['problem']), ('tree-malformed', 'a path that is listed twice'))

    def test_a_name_twice_in_one_tree_is_refused(self):
        blob = self.repo.blob(GOOD.encode())
        other = self.repo.blob(b'x = 2\n')
        tree = self.repo.raw_tree([('100644', b'a.py', blob), ('100755', b'a.py', other)])
        self.repo.tag('bad', self.repo.commit(tree))
        e = support.refusal(support.diff, self.repo, 'bad', 'bad')
        self.assertEqual((e.code, e.detail['problem']), ('tree-malformed', 'a path that is listed twice'))

    def test_a_name_that_is_a_file_and_a_folder_is_refused(self):
        blob = self.repo.blob(GOOD.encode())
        sub = self.repo.raw_tree([('100644', b'b.py', blob)])
        tree = self.repo.raw_tree([('100644', b'a', blob), ('40000', b'a', sub)])
        self.repo.tag('bad', self.repo.commit(tree))
        e = support.refusal(support.diff, self.repo, 'bad', 'bad')
        self.assertEqual((e.code, e.detail['problem']), ('tree-malformed', 'a name that is both a file and a folder'))

    def test_a_mode_that_git_does_not_write_is_read_as_git_reads_it(self):
        # git itself reads an odd mode as one of its four: a file that is not executable as 100644, a link as 120000, anything that is none of them as a submodule
        blob = self.repo.blob(GOOD.encode())
        tree = self.repo.raw_tree([('100664', b'a.py', blob), ('100000', b'b.py', blob), ('120755', b'c.py', blob), ('020000', b'd.py', blob)])
        self.tags({'a.py': GOOD}, tree)
        r = self.diff()
        self.assertEqual(self.unread(r), [('c.py', 'symlink'), ('d.py', 'submodule')])
        self.assertEqual(sorted(x['path'] for x in r['files']['added']), ['b.py'])
        self.assertEqual((r['files']['changed'], r['files']['unchanged']), ([], 1))

    def test_a_folder_entry_that_names_a_blob_is_refused(self):
        blob = self.repo.blob(GOOD.encode())
        tree = self.repo.raw_tree([('40000', b'sub', blob), ('100644', b'a.py', blob)])
        self.repo.tag('bad', self.repo.raw_commit(tree))
        self.assertEqual(code(support.diff, self.repo, 'bad', 'bad'), 'object-corrupt')

    def test_names_that_look_like_options_or_hold_control_characters_are_read_as_names(self):
        files = {'-rf.py': GOOD, '--help.py': 'x = 1\n', 'a\nb.py': 'y = 1\n', 'tab\tname.py': 'z = 1\n', '\x1b[31mred.py': 'w = 1\n', 'back\\slash.py': 'v = 1\n', '$(touch x).py': 'u = 1\n',
                 'semi;colon.py': 't = 1\n', 'sp ace.py': 's = 1\n', '*.py': 'r = 1\n'}
        self.tags({'a.py': GOOD}, dict(files, **{'a.py': GOOD}))
        r = self.diff()
        self.assertEqual(r['verdict'], 'complete')
        self.assertEqual(sorted(x['path'] for x in r['files']['added']), sorted(files))
        self.assertEqual(os.listdir(self.work.dir), [])

    def test_a_name_with_a_control_character_is_printed_as_an_escape(self):
        self.tags({'a.py': GOOD}, {'a.py': GOOD, '\x1b[31mred.py': 'w = 1\n', 'a\nb.py': 'y = 1\n'})
        code_, out, err = support.run([self.repo.dir, 'v1', 'v2'])
        self.assertNotIn('\x1b', out)
        self.assertEqual(len([ln for ln in out.splitlines() if ln.startswith('  added file')]), 2)
        self.assertIn('\\x1b[31mred.py', out)
        code_, out, err = support.run([self.repo.dir, 'v1', 'v\x1b[31m'])
        self.assertNotIn('\x1b', err)

    def test_two_names_that_a_case_insensitive_system_would_make_one_are_both_unread(self):
        self.tags({'a.py': GOOD}, {'a.py': GOOD, 'Mod.py': 'x = 1\n', 'mod.py': 'x = 2\n', 'Pkg/a.py': 'y = 1\n', 'pkg/b.py': 'y = 2\n'})
        r = self.diff()
        self.assertEqual(self.unread(r), [('Mod.py', 'name-collision'), ('Pkg/a.py', 'name-collision'), ('mod.py', 'name-collision'), ('pkg/b.py', 'name-collision')])
        self.assertEqual(r['verdict'], 'incomplete')

    def test_a_name_too_long_for_a_file_system_is_listed_and_not_read(self):
        long = 'a' * 253 + '.py'
        self.tags({'a.py': GOOD}, {'a.py': GOOD, long: GOOD})
        r = self.diff()
        self.assertEqual(self.unread(r), [(long, 'name-too-long')])

    def test_a_deep_tree_is_listed_where_it_is_too_deep(self):
        deep = {'a.py': GOOD}
        node = deep
        for i in range(rules.LIMITS['max_path_depth'] + 2):
            node['d'] = {}
            node = node['d']
        node['x.py'] = GOOD
        self.tags({'a.py': GOOD}, deep)
        r = self.diff()
        reasons = [reason for _, reason in self.unread(r)]
        self.assertEqual(sorted(set(reasons)), ['path-too-deep'])
        self.assertEqual(r['verdict'], 'incomplete')


class Submodules(Base):
    def test_a_submodule_is_listed_and_never_fetched(self):
        self.tags({'a.py': GOOD}, {'a.py': GOOD, 'vendor/dep': Gitlink('1' * 40), '.gitmodules': '[submodule "vendor/dep"]\n\tpath = vendor/dep\n\turl = https://example.invalid/dep.git\n'})
        r = self.diff()
        self.assertEqual(self.unread(r), [('vendor/dep', 'submodule')])
        self.assertEqual(r['verdict'], 'incomplete')
        self.assertEqual(os.listdir(os.path.join(self.repo.dir, '.git')).count('modules'), 0)

    def test_a_submodule_that_is_named_like_a_left_out_folder_is_left_out(self):
        self.tags({'a.py': GOOD}, {'a.py': GOOD, 'node_modules': Gitlink('1' * 40)})
        r = self.diff()
        self.assertEqual((self.unread(r), r['verdict']), ([], 'complete'))

    def test_a_source_root_that_is_a_submodule_is_refused(self):
        self.tags({'a.py': GOOD, 'vendor': Gitlink('1' * 40)}, {'a.py': GOOD, 'vendor': Gitlink('2' * 40)})
        e = support.refusal(self.diff, source_roots=['vendor'])
        self.assertEqual((e.code, e.detail['kind']), ('source-root-not-folder', 'submodule'))

    def test_a_submodule_in_both_trees_is_a_path_that_is_not_compared(self):
        self.tags({'a.py': GOOD, 'dep': Gitlink('1' * 40)}, {'a.py': GOOD, 'dep': Gitlink('2' * 40)})
        r = self.diff()
        self.assertEqual(r['not_compared']['paths'], [{'path': 'dep', 'from': 'unread', 'to': 'unread'}])


class Contents(Base):
    def test_files_that_do_not_parse_are_listed_with_the_code_of_code_facts(self):
        bad = {'syntax.py': 'def (:\n', 'nul.py': 'x = 1\0\n', 'latin.py': b'# -*- coding: utf-8 -*-\nx = "\xe9"\n', 'deep.py': 'x = ' + '(' * 300 + '1' + ')' * 300 + '\n',
               'enc.py': b'# -*- coding: no-such-codec -*-\nx = 1\n'}
        self.tags({'a.py': GOOD}, dict(bad, **{'a.py': GOOD}))
        r = self.diff()
        got = {e['path']: e['code'] for e in r['coverage']['to']['parse_errors']}
        self.assertEqual(sorted(got), sorted(bad))
        self.assertEqual(r['verdict'], 'incomplete')
        self.assertTrue(all(c in __import__('code_facts').rules.PARSE_CODES for c in got.values()), got)
        self.assertEqual(sorted(x['path'] for x in r['files']['added']), sorted(bad))

    def test_a_file_that_does_not_parse_at_both_ends_is_not_compared(self):
        self.tags({'a.py': GOOD, 'b.py': 'def (:\n'}, {'a.py': GOOD, 'b.py': 'def ):\n'})
        r = self.diff()
        self.assertEqual(r['not_compared']['paths'][0]['from'], 'unparsed')
        self.assertEqual(r['not_compared']['paths'][0]['to'], 'unparsed')
        self.assertEqual([x['path'] for x in r['files']['changed']], ['b.py'])

    def test_a_file_that_is_empty_or_holds_only_a_byte_order_mark_is_read(self):
        self.tags({'a.py': GOOD}, {'a.py': GOOD, 'empty.py': '', 'bom.py': b'\xef\xbb\xbfx = 1\n', 'crlf.py': b'def g():\r\n    return 1\r\n', 'cr.py': b'def h():\r    return 1\r'})
        r = self.diff()
        self.assertEqual(r['verdict'], 'complete')
        self.assertEqual(sorted(d['qualname'] for d in r['definitions']['added']), ['g', 'h'])

    def test_a_tree_holds_code_that_would_do_harm_if_it_were_run_and_none_of_it_is_run(self):
        marker = self.work.path('ran')
        harm = 'import os\nopen(%r, "w").write("ran")\nos.system("touch %s")\n\n\ndef f():\n    return 1\n' % (marker, marker)
        files = {'a.py': GOOD, 'setup.py': harm, 'conftest.py': harm, 'sitecustomize.py': harm, 'usercustomize.py': harm, 'pkg/__init__.py': harm, 'pkg/__main__.py': harm,
                 'x.pth': 'import os; os.system("touch %s")\n' % marker, 'tox.ini': '[testenv]\ncommands = touch %s\n' % marker}
        self.tags({'a.py': GOOD}, files)
        r = self.diff()
        self.assertEqual(r['verdict'], 'complete')
        self.assertFalse(os.path.exists(marker))

    def test_a_tree_with_executable_files_and_a_shebang_is_read_as_text_and_not_run(self):
        marker = self.work.path('ran')
        self.tags({'a.py': GOOD}, {'a.py': GOOD, 'tool.py': Exec(('#!/bin/sh\ntouch %s\n' % marker).encode()), 'run.py': Exec(('#!/usr/bin/env python\nopen(%r, "w")\n' % marker).encode())})
        r = self.diff()
        self.assertFalse(os.path.exists(marker))
        self.assertIn(r['verdict'], ('complete', 'incomplete'))

    def test_the_report_holds_no_path_of_the_machine(self):
        self.tags({'a.py': GOOD}, {'a.py': GOOD, 'b.py': Link('/etc/passwd'), 'c.py': 'import x\n'})
        r = self.diff()
        text = rep.canonical(r).decode()
        import tempfile
        for secret in (self.repo.dir, self.repo.home, tempfile.gettempdir(), os.path.expanduser('~'), '/Users', '/private', '/var/folders'):
            self.assertNotIn(secret, text, secret)
        self.assertNotIn('revision-diff-', text)


if __name__ == '__main__':
    unittest.main()
