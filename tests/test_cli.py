"""
The command line: the exit status of each outcome (0 complete, 1 incomplete, 2 refused or wrong), the text and the JSON, the file written with --out, and
a run as a separate program. MIT licence.
"""
import json
import os
import subprocess
import sys
import unittest
from unittest import mock

import code_facts

from revision_diff import api, cli, rules
from revision_diff import report as rep
from tests import support
from tests.support import Link, Repo, V1, V2


def program_env():
    here = os.path.dirname(os.path.dirname(code_facts.__file__))
    env = {k: v for k, v in os.environ.items() if k in ('PATH', 'SYSTEMROOT', 'TMPDIR', 'LANG')}
    env['PYTHONPATH'] = os.pathsep.join([support.ROOT, here])
    env.update(support.FIXED)
    env['GIT_CONFIG_NOSYSTEM'] = '1'
    return env


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.repo = support.two_tags(V1, V2)
        cls.work = support.Work()

    @classmethod
    def tearDownClass(cls):
        cls.repo.close()
        cls.work.close()

    def run_cli(self, *args):
        return support.run([self.repo.dir] + list(args))


class WrongFacts(Base):
    def test_a_code_facts_of_another_version_is_refused_with_status_2(self):
        saved = code_facts.__version__
        code_facts.__version__ = '1.0.0'
        try:
            code, out, err = self.run_cli('v1', 'v2')
        finally:
            code_facts.__version__ = saved
        self.assertEqual((code, out), (2, ''))
        self.assertIn('facts-version', err)
        self.assertIn('1.0.0', err)
        self.assertIn(rules.FACTS_VERSION, err)

    def test_the_version_that_was_found_is_said_in_20_characters(self):
        saved = code_facts.__version__
        code_facts.__version__ = '9' * 50
        try:
            e = support.refusal(api.diff, self.repo.dir, 'v1', 'v2')
        finally:
            code_facts.__version__ = saved
        self.assertEqual((e.code, e.detail), ('facts-version', {'found': '9' * 20, 'needed': rules.FACTS_VERSION}))

    def test_a_code_facts_that_cannot_be_imported_is_refused_the_same_way(self):
        saved = sys.modules['code_facts']
        sys.modules['code_facts'] = None
        try:
            e = support.refusal(api.diff, self.repo.dir, 'v1', 'v2')
        finally:
            sys.modules['code_facts'] = saved
        self.assertEqual((e.code, e.detail), ('facts-version', {'found': None, 'needed': rules.FACTS_VERSION}))


class FactsRefuses(Base):
    def test_a_refusal_of_code_facts_is_a_refusal_with_its_code_and_the_end_that_it_read(self):
        saved = code_facts.analyze

        def refuse(*args, **kw):
            raise code_facts.Refusal('too-many-files', found=50001)
        code_facts.analyze = refuse
        try:
            e = support.refusal(api.diff, self.repo.dir, 'v1', 'v2')
            code, out, err = self.run_cli('v1', 'v2')
        finally:
            code_facts.analyze = saved
        self.assertEqual((e.code, e.detail), ('facts-refused', {'end': 'from', 'facts_code': 'too-many-files'}))
        self.assertEqual((code, out), (2, ''))
        self.assertIn('facts-refused', err)
        self.assertIn('too-many-files', err)


class Outcomes(Base):
    def test_a_complete_report_ends_with_status_0(self):
        code, out, err = self.run_cli('v1', 'v2')
        self.assertEqual((code, err), (0, ''))
        self.assertTrue(out.startswith('v1..v2: complete\n'))

    def test_a_report_that_is_incomplete_ends_with_status_1(self):
        r = Repo()
        self.addCleanup(r.close)
        c1 = r.snapshot({'a.py': 'x = 1\n', 'b.py': 'y = 1\n'})
        c2 = r.snapshot({'a.py': 'x = (\n', 'b.py': 'y = 2\n'}, c1)
        r.tag('v1', c1)
        r.tag('v2', c2)
        code, out, err = support.run([r.dir, 'v1', 'v2'])
        self.assertEqual((code, err), (1, ''))
        self.assertIn('v1..v2: incomplete', out)
        self.assertIn('not parsed at to: a.py: syntax-error, line 1', out)
        self.assertIn('not compared: a.py: parsed at the first tag, unparsed at the second', out)

    def test_a_link_makes_the_report_incomplete(self):
        r = Repo()
        self.addCleanup(r.close)
        c1 = r.snapshot({'a.py': 'x = 1\n'})
        c2 = r.snapshot({'a.py': 'x = 1\n', 'b.py': Link('a.py')}, c1)
        r.tag('v1', c1)
        r.tag('v2', c2)
        code, out, _ = support.run([r.dir, 'v1', 'v2'])
        self.assertEqual(code, 1)
        self.assertIn('not read at to: b.py: symlink', out)

    def test_a_refusal_ends_with_status_2_and_says_the_code_and_what_was_found(self):
        code, out, err = self.run_cli('v1', 'nope')
        self.assertEqual((code, out), (2, ''))
        self.assertIn('v1..nope: refused, tag-unknown: there is no tag of that name under refs/tags/', err)
        self.assertIn('  tag: nope', err)

    def test_a_tag_with_letters_that_are_not_ascii_is_written_as_escapes(self):
        code, out, err = self.run_cli('v1', 'v\u00e9')
        self.assertEqual(code, 2)
        self.assertTrue(err.isascii())
        self.assertIn('v\\xe9', err)

    def test_nothing_is_printed_to_the_wrong_stream(self):
        code, out, err = self.run_cli('v1', 'v2')
        self.assertEqual(err, '')
        code, out, err = self.run_cli('v1', 'nope')
        self.assertEqual(out, '')

    def test_a_missing_argument_an_unknown_option_and_a_bad_number_end_with_status_2(self):
        for argv in ([], [self.repo.dir], [self.repo.dir, 'v1'], [self.repo.dir, 'v1', 'v2', '--nope'], [self.repo.dir, 'v1', 'v2', '--max-bytes', 'big'],
                     [self.repo.dir, 'v1', 'v2', '--max-bytes'], [self.repo.dir, 'v1', 'v2', 'extra']):
            code, out, err = support.run(argv)
            self.assertEqual((code, out), (2, ''), argv)
            self.assertTrue(err, argv)

    def test_a_value_of_an_option_that_is_not_allowed_is_a_refusal(self):
        for args, option in ((['--max-bytes', '5'], 'max_bytes'), (['--max-bytes', '999999999999'], 'max_bytes'), (['--exclude', ''], 'exclude')):
            code, out, err = self.run_cli('v1', 'v2', *args)
            self.assertEqual(code, 2, args)
            self.assertIn('bad-option', err)
            self.assertIn('option: ' + option, err)

    def test_the_help_ends_with_status_0_and_names_every_option(self):
        code, out, err = support.run(['--help'])
        self.assertEqual(code, 0)
        text = out + err
        for word in ('--source-root', '--exclude', '--max-bytes', '--git', '--out', '--json', '--version'):
            self.assertIn(word, text)

    def test_the_version_is_printed(self):
        self.assertEqual(support.run(['--version']), (0, 'revision-diff 1.0.0\n', ''))

    def test_a_git_that_is_missing_is_a_refusal(self):
        code, out, err = self.run_cli('v1', 'v2', '--git', 'no-such-git-program')
        self.assertEqual(code, 2)
        self.assertIn('git-missing', err)


class Text(Base):
    def test_the_text_holds_the_counts_and_the_changes(self):
        code, out, err = self.run_cli('v1', 'v2')
        lines = out.splitlines()
        self.assertIn('  from v1 (lightweight tag, commit d2b316b82cf8, tree ca45da22e782)', lines)
        self.assertIn('  to v2 (annotated tag, commit bd56d923e8a1, tree 5d0081a964f0)', lines)
        self.assertIn('  files: 1 added, 0 removed, 1 renamed, 3 changed, 3 unchanged', lines)
        self.assertIn('  definitions: 2 added, 2 removed, 1 moved, 4 changed, 5 unchanged', lines)
        self.assertIn('  edges between files: 1 added, 0 removed, 0 changed, 4 unchanged', lines)
        self.assertIn('  modules outside the tree: 1 added, 0 removed, 0 changed', lines)
        self.assertIn('  calls: 4 groups added, 1 removed, 0 changed, 4 unchanged', lines)
        self.assertIn('  cycles at module scope: 0 before, 1 after, 1 introduced, 0 resolved', lines)
        self.assertIn('  from: 7 files, 11 functions, complexity 15 in all, 1 class, 5 imports', lines)
        self.assertIn('  to: 8 files, 11 functions, complexity 14 in all, 1 class, 7 imports', lines)
        self.assertIn('  renamed: pkg/old.py -> pkg/legacy_mod.py', lines)
        self.assertIn('  moved: function helper: pkg/util.py -> pkg/tools.py', lines)
        self.assertIn('  changed: function pkg/core.py load: complexity 2 -> 3, text', lines)
        self.assertIn('  cycle introduced: pkg/cyc_a.py, pkg/cyc_b.py', lines)
        self.assertIn('  outside added: yaml (module)', lines)

    def test_a_group_of_files_with_the_same_bytes_is_one_line_with_the_first_12_digits_of_the_hash(self):
        r = support.two_tags({'a.py': 'x = 1\n', 'b.py': 'x = 1\n'}, {'c.py': 'x = 1\n'})
        self.addCleanup(r.close)
        digest = support.diff(r)['files']['same_bytes_not_paired'][0]['sha256']
        code, out, err = support.run([r.dir, 'v1', 'v2'])
        self.assertIn('  same bytes, not paired: %s: 2 removed, 1 added' % digest[:12], out.splitlines())

    def test_the_text_ends_with_the_input_hash_and_what_is_not_checked(self):
        _, out, _ = self.run_cli('v1', 'v2')
        lines = out.splitlines()
        report = support.diff(self.repo)
        self.assertIn('  input ' + report['provenance']['input_sha256'], lines)
        self.assertEqual(len([ln for ln in lines if ln.startswith('  not checked: ')]), len(rules.NOT_CHECKED))

    def test_a_list_longer_than_the_limit_shows_the_first_and_counts_the_rest(self):
        r = Repo()
        self.addCleanup(r.close)
        c1 = r.snapshot({'a.py': 'x = 1\n'})
        c2 = r.snapshot(dict({'a.py': 'x = 1\n'}, **{'m%02d.py' % i: 'def f%d():\n    pass\n' % i for i in range(23)}), c1)
        r.tag('v1', c1)
        r.tag('v2', c2)
        _, out, _ = support.run([r.dir, 'v1', 'v2'])
        self.assertEqual(len([ln for ln in out.splitlines() if ln.startswith('  added file: ')]), 21)
        self.assertIn('  added file: 3 more', out)
        self.assertIn('  added: 3 more', out)

    def test_a_name_that_is_not_ascii_is_written_as_escapes(self):
        r = Repo()
        self.addCleanup(r.close)
        c1 = r.snapshot({'a.py': 'x = 1\n'})
        c2 = r.snapshot({'a.py': 'x = 1\n', 'caf\u00e9.py': 'def f():\n    pass\n'}, c1)
        r.tag('v1', c1)
        r.tag('v2', c2)
        _, out, _ = support.run([r.dir, 'v1', 'v2'])
        self.assertTrue(out.isascii())
        self.assertIn('added file: caf\\xe9.py', out)

    def test_the_same_tree_is_said_in_the_text(self):
        r = Repo()
        self.addCleanup(r.close)
        c = r.snapshot({'a.py': 'x = 1\n'})
        r.tag('a', c)
        r.tag('b', c)
        _, out, _ = support.run([r.dir, 'a', 'b'])
        self.assertIn('the two tags name trees with the same files', out)


class Json(Base):
    def test_the_json_is_the_report_of_the_api(self):
        code, out, err = self.run_cli('v1', 'v2', '--json')
        self.assertEqual((code, err), (0, ''))
        self.assertEqual(json.loads(out), json.loads(rep.canonical(support.diff(self.repo))))
        self.assertTrue(out.isascii())

    def test_the_file_is_the_canonical_bytes_of_the_report_and_a_line_break(self):
        path = self.work.path('report.json')
        code, out, err = self.run_cli('v1', 'v2', '--out', path)
        self.assertEqual((code, err), (0, ''))
        self.assertEqual(support.file_bytes(path), rep.canonical(support.diff(self.repo)) + b'\n')
        self.assertTrue(out.startswith('v1..v2: complete'))

    def test_a_report_that_is_incomplete_is_still_written(self):
        r = Repo()
        self.addCleanup(r.close)
        c1 = r.snapshot({'a.py': 'x = 1\n'})
        c2 = r.snapshot({'a.py': 'x = (\n'}, c1)
        r.tag('v1', c1)
        r.tag('v2', c2)
        path = self.work.path('incomplete.json')
        code, _, _ = support.run([r.dir, 'v1', 'v2', '--out', path])
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(support.file_bytes(path))['verdict'], 'incomplete')

    def test_a_refused_run_writes_no_file(self):
        path = self.work.path('none.json')
        code, _, _ = self.run_cli('v1', 'nope', '--out', path)
        self.assertEqual(code, 2)
        self.assertFalse(os.path.exists(path))

    def test_a_file_that_cannot_be_written_is_a_refusal(self):
        code, out, err = self.run_cli('v1', 'v2', '--out', self.work.path('missing-folder', 'r.json'))
        self.assertEqual(code, 2)
        self.assertIn('output-unwritable', err)
        self.assertIn('problem: FileNotFoundError', err)

    def test_a_file_inside_the_git_folder_is_refused_and_nothing_is_written(self):
        for inside in (os.path.join(self.repo.dir, '.git', 'report.json'), os.path.join(self.repo.dir, '.git', 'refs', 'tags', 'x.json')):
            code, out, err = self.run_cli('v1', 'v2', '--out', inside)
            self.assertEqual(code, 2)
            self.assertIn('output-unwritable', err)
            self.assertFalse(os.path.exists(inside))

    def test_a_file_inside_a_bare_repository_is_refused(self):
        bare = Repo(bare=True)
        self.addCleanup(bare.close)
        c = bare.snapshot({'a.py': 'x = 1\n'})
        bare.tag('v1', c)
        inside = os.path.join(bare.dir, 'objects', 'report.json')
        code, _, err = support.run([bare.dir, 'v1', 'v1', '--out', inside])
        self.assertEqual(code, 2)
        self.assertIn('output-unwritable', err)
        self.assertFalse(os.path.exists(inside))

    def test_a_file_through_a_link_into_the_git_folder_is_refused(self):
        link = self.work.path('into-git')
        os.symlink(os.path.join(self.repo.dir, '.git'), link)
        code, _, err = self.run_cli('v1', 'v2', '--out', os.path.join(link, 'report.json'))
        self.assertEqual(code, 2)
        self.assertIn('output-unwritable', err)
        self.assertFalse(os.path.exists(os.path.join(self.repo.dir, '.git', 'report.json')))

    def test_a_file_in_the_working_tree_of_the_repository_is_written(self):
        path = os.path.join(self.repo.dir, 'report.json')
        code, _, _ = self.run_cli('v1', 'v2', '--out', path)
        self.assertEqual(code, 0)
        self.assertTrue(os.path.isfile(path))


    def test_a_name_that_is_not_ascii_is_written_as_an_escape_in_the_json_that_is_printed(self):
        r = support.two_tags({'caf\u00e9.py': 'x = 1\n'}, {'caf\u00e9.py': 'x = 2\n'})
        self.addCleanup(r.close)
        code, out, err = support.run([r.dir, 'v1', 'v2', '--json'])
        self.assertEqual((code, err), (0, ''))
        self.assertTrue(out.isascii())
        self.assertIn('"caf\\u00e9.py"', out)
        self.assertEqual(json.loads(out)['files']['changed'][0]['path'], 'caf\u00e9.py')

    def test_a_folder_named_objects_or_a_file_named_head_in_a_working_tree_is_not_taken_for_a_git_folder(self):
        for make in (lambda top: os.mkdir(os.path.join(top, 'objects')), lambda top: open(os.path.join(top, 'HEAD'), 'w').close()):
            r = support.two_tags(V1, V2)
            self.addCleanup(r.close)
            make(r.dir)
            path = os.path.join(r.dir, 'report.json')
            code, _, err = support.run([r.dir, 'v1', 'v2', '--out', path])
            self.assertEqual((code, err), (0, ''))
            self.assertTrue(os.path.isfile(path))

    def test_the_name_in_a_refusal_to_write_is_cut_after_80_characters(self):
        long = 'n' * 100 + '.json'
        for where, problem in ((os.path.join(self.repo.dir, '.git', long), 'inside the git folder of the repository'),
                               (self.work.path('missing-folder', long), 'FileNotFoundError')):
            code, out, err = self.run_cli('v1', 'v2', '--out', where)
            self.assertEqual(code, 2)
            lines = err.splitlines()
            self.assertIn('  path: ' + 'n' * 80, lines)
            self.assertIn('  problem: ' + problem, lines)

    def test_the_json_that_is_printed_is_indented_by_two_spaces(self):
        code, out, err = self.run_cli('v1', 'v2', '--json')
        lines = out.splitlines()
        self.assertEqual(lines[0], '{')
        self.assertTrue(lines[1].startswith('  "') and not lines[1].startswith('   '))
        self.assertTrue(out.endswith('}\n'))
        self.assertEqual(out, json.dumps(json.loads(out), sort_keys=True, indent=2, ensure_ascii=True) + '\n')


class Options(Base):
    def test_source_roots_and_patterns_and_the_size_limit_reach_the_report(self):
        code, out, err = self.run_cli('v1', 'v2', '--source-root', 'pkg', '--source-root', 'scripts', '--exclude', 'cyc_*.py', '--exclude', 'tools.py', '--max-bytes', '2000', '--json')
        self.assertEqual((code, err), (0, ''))
        report = json.loads(out)
        self.assertEqual(report['provenance']['parameters'], {'source_roots': ['pkg', 'scripts'], 'exclude': ['cyc_*.py', 'tools.py'], 'max_bytes': 2000})
        self.assertEqual(report['cycles']['to'], [])

    def test_a_source_root_that_is_not_a_folder_is_refused(self):
        code, out, err = self.run_cli('v1', 'v2', '--source-root', 'nope')
        self.assertEqual(code, 2)
        self.assertIn('source-root-missing', err)
        self.assertIn('end: from', err)
        code, _, err = self.run_cli('v1', 'v2', '--source-root', '../x')
        self.assertEqual(code, 2)
        self.assertIn('source-root-outside', err)


    def test_more_source_roots_or_patterns_than_the_limit_are_refused_and_the_limit_itself_is_read(self):
        lim = rules.LIMITS
        ok_roots = ['pkg'] * lim['max_source_roots']
        e = support.refusal(api.diff, self.repo.dir, 'v1', 'v2', source_roots=ok_roots)
        self.assertIsNone(e)
        e = support.refusal(api.diff, self.repo.dir, 'v1', 'v2', source_roots=ok_roots + ['pkg'])
        self.assertEqual((e.code, e.detail), ('too-many-options', {'source_roots': lim['max_source_roots'] + 1, 'patterns': len(rules.DEFAULTS['exclude'])}))
        patterns = ['x%d.py' % i for i in range(lim['max_excludes'])]
        self.assertIsNone(support.refusal(api.diff, self.repo.dir, 'v1', 'v2', exclude=patterns))
        e = support.refusal(api.diff, self.repo.dir, 'v1', 'v2', exclude=patterns + ['y.py'])
        self.assertEqual(e.code, 'too-many-options')
        args = sum((['--exclude', p] for p in patterns + ['y.py']), [])
        code, out, err = self.run_cli('v1', 'v2', *args)
        self.assertEqual((code, out), (2, ''))
        self.assertIn('too-many-options', err)

    def test_a_pattern_of_the_longest_length_is_read_and_one_character_more_is_refused(self):
        longest = rules.LIMITS['max_pattern_length']
        self.assertIsNone(support.refusal(api.options, None, ['x' * longest], None))
        e = support.refusal(api.options, None, ['x' * (longest + 1)], None)
        self.assertEqual((e.code, e.detail['option']), ('bad-option', 'exclude'))
        e = support.refusal(api.options, None, ['a\x00b'], None)
        self.assertEqual(e.code, 'bad-option')

    def test_the_smallest_and_the_largest_size_limit_are_read_and_the_values_beside_them_are_refused(self):
        lim = rules.LIMITS
        for good in (lim['min_file_bytes'], lim['max_file_bytes']):
            self.assertEqual(api.options(None, None, good)[2], good)
        for bad in (lim['min_file_bytes'] - 1, lim['max_file_bytes'] + 1, True, '5000', 5000.0):
            e = support.refusal(api.options, None, None, bad)
            self.assertEqual((e.code, e.detail['option']), ('bad-option', 'max_bytes'), bad)

    def test_the_patterns_are_made_one_each_and_put_in_order(self):
        self.assertEqual(api.options(None, ['b', 'a', 'b', 'c'], None)[1], ['a', 'b', 'c'])
        code, out, err = self.run_cli('v1', 'v2', '--exclude', 'z*', '--exclude', 'a*', '--exclude', 'z*', '--json')
        self.assertEqual(json.loads(out)['provenance']['parameters']['exclude'], ['a*', 'z*'])

    def test_what_code_facts_leaves_out_is_added_to_what_the_listing_left_out(self):
        saved = code_facts.analyze

        def analyze(*args, **kw):
            facts = saved(*args, **kw)
            facts['coverage']['excluded']['user-pattern'] += 3
            return facts
        code_facts.analyze = analyze
        try:
            plain = support.diff(self.repo)['coverage']['from']['excluded']
            code, out, err = self.run_cli('v1', 'v2', '--exclude', 'cyc_*.py', '--json')
        finally:
            code_facts.analyze = saved
        listed = json.loads(out)['coverage']['from']['excluded']
        self.assertEqual(plain['user-pattern'], 3)
        self.assertEqual(listed['user-pattern'], 3 + 2)

    def test_a_file_that_code_facts_skipped_is_listed_unread_with_the_reason_that_it_gave(self):
        saved = code_facts.analyze

        def analyze(*args, **kw):
            facts = saved(*args, **kw)
            facts['coverage']['skipped'].append({'path': 'zz.py', 'reason': 'unreadable'})
            return facts
        code_facts.analyze = analyze
        try:
            report = support.diff(self.repo)
        finally:
            code_facts.analyze = saved
        self.assertEqual(report['coverage']['from']['unread'], [{'path': 'zz.py', 'reason': 'unreadable'}])
        self.assertEqual(report['verdict'], 'incomplete')


class Printing(unittest.TestCase):
    def test_the_delete_character_is_written_as_an_escape_and_the_space_and_the_tilde_are_not(self):
        self.assertEqual(cli._safe('a b~c\x7fd\x1fe\n'), 'a b~c\\x7fd\\x1fe\\x0a')

    def test_a_character_beyond_the_first_256_is_written_as_a_unicode_escape(self):
        self.assertEqual(cli._safe('\u20ac\u00e9\U0001f600'), '\\u20ac\\xe9\\U0001f600')

    def test_a_change_is_written_as_the_two_values_or_as_changed_when_the_first_is_a_list(self):
        self.assertEqual(cli._changes({'complexity': [2, 3]}), 'complexity 2 -> 3')
        self.assertEqual(cli._changes({'bases': [['a'], ['b']]}), 'bases changed')
        self.assertEqual(cli._changes({'bases': [['a'], 'b']}), 'bases changed')
        self.assertEqual(cli._changes({'bases': ['a', ['b']]}), "bases a -> ['b']")
        self.assertEqual(cli._changes({'text': ['x', 'y'], 'async': [False, True]}), 'async False -> True, text')


class AsAProgram(Base):
    def test_the_module_is_run_as_a_program(self):
        p = subprocess.run([sys.executable, '-m', 'revision_diff', self.repo.dir, 'v1', 'v2', '--json'], capture_output=True, env=program_env(), cwd=self.work.dir, check=False)
        self.assertEqual((p.returncode, p.stderr), (0, b''))
        self.assertEqual(json.loads(p.stdout)['verdict'], 'complete')

    def test_the_status_of_the_program_is_the_status_of_the_run(self):
        p = subprocess.run([sys.executable, '-m', 'revision_diff', self.repo.dir, 'v1', 'nope'], capture_output=True, env=program_env(), cwd=self.work.dir, check=False)
        self.assertEqual(p.returncode, 2)
        self.assertIn(b'tag-unknown', p.stderr)

    def test_a_program_with_no_git_on_the_path_says_so(self):
        env = program_env()
        env['PATH'] = self.work.dir
        p = subprocess.run([sys.executable, '-m', 'revision_diff', self.repo.dir, 'v1', 'v2'], capture_output=True, env=env, cwd=self.work.dir, check=False)
        self.assertEqual(p.returncode, 2)
        self.assertIn(b'git-missing', p.stderr)


class Module(unittest.TestCase):
    def test_main_returns_the_status_and_does_not_exit(self):
        self.assertEqual(cli.main(['--version'], stdout=_Sink(), stderr=_Sink()), 0)
        self.assertEqual(cli.main([], stdout=_Sink(), stderr=_Sink()), 2)

    def test_an_exit_of_the_parser_ends_with_status_0_when_it_is_a_success_and_with_status_2_when_it_is_not(self):
        for code, want in ((0, 0), (None, 0), (1, 2), (3, 2), ('no', 2)):
            with mock.patch.object(cli, '_parser', side_effect=SystemExit(code)):
                self.assertEqual(cli.main(['x'], stdout=_Sink(), stderr=_Sink()), want, code)


class _Sink:
    def write(self, text):
        return len(text)


if __name__ == '__main__':
    unittest.main()
