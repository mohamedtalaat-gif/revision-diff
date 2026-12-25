"""
The cross check script, tried on made-up files whose changes are known: the readers have to agree with the tool on them, they have to find a difference that is put
into the report on purpose, the output for a tree that is not public holds numbers and no name, and the files are read from two revisions with `git archive`. MIT licence.
"""
import io
import os
import sys
import unittest
from contextlib import redirect_stdout
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'scripts'))
import cross_check as cc  # noqa: E402

from revision_diff import api  # noqa: E402
from tests import support  # noqa: E402
from tests.support import V1, V2  # noqa: E402


def bytes_of(files):
    return {k: v.encode('utf-8') if isinstance(v, str) else v for k, v in files.items()}


def run_check(a, b, counts_only=False):
    out = io.StringIO()
    n = cc.check(bytes_of(a), bytes_of(b), counts_only, out)
    return n, out.getvalue()


class Agreement(unittest.TestCase):
    def test_the_readers_agree_with_the_tool_on_the_made_up_project(self):
        n, text = run_check(V1, V2)
        self.assertEqual(n, 0, text)
        self.assertIn('every reader agrees', text)
        self.assertIn('files added, removed, changed, renamed', text)

    def test_they_agree_when_a_file_cannot_be_parsed_at_one_end(self):
        n, text = run_check({'a.py': 'def f():\n    return 1\n', 'b.py': 'x = 1\n'}, {'a.py': 'def f(:\n', 'b.py': 'x = 2\n'})
        self.assertEqual(n, 0, text)
        self.assertIn('paths not compared', text)
        self.assertIn('incomplete', text)

    def test_they_agree_when_a_class_name_is_used_twice_in_a_file(self):
        first = 'import sys\nif sys.platform == "a":\n    class K:\n        x = 1\nelse:\n    class K:\n        x = 2\n'
        n, text = run_check({'a.py': first}, {'a.py': first.replace('x = 2', 'x = 3') + '\nclass M:\n    pass\n'})
        self.assertEqual(n, 0, text)

    def test_they_agree_when_several_files_have_the_same_bytes(self):
        same = 'def f():\n    return 1\n'
        n, text = run_check({'a.py': same, 'b.py': same}, {'c.py': same, 'd.py': same})
        self.assertEqual(n, 0, text)
        self.assertIn('not paired', text)

    def test_they_agree_on_an_import_of_a_module_that_is_in_the_tree_and_cannot_be_parsed(self):
        n, text = run_check({'a.py': 'import broken\n'}, {'a.py': 'import broken\nimport other\n', 'broken.py': 'def (\n'})
        self.assertEqual(n, 0, text)


    def test_they_agree_when_a_module_is_named_by_a_string_that_is_written_in_the_call(self):
        first = 'import importlib\nimportlib.import_module("plugin_a")\n'
        second = first + 'from importlib import import_module\nimport_module("plugin_b")\n__import__("plugin_c")\nimport static_d\n'
        n, text = run_check({'a.py': first}, {'a.py': second})
        self.assertEqual(n, 0, text)
        self.assertIn('depend on a call that imports by a string', text)

    def test_a_definition_that_is_defined_twice_in_a_function_does_not_make_them_differ(self):
        body = 'def f():\n    class C:\n        x = %d\n    class C:\n        x = %d\n    return C\n'
        n, text = run_check({'a.py': body % (1, 2)}, {'a.py': body % (1, 3)})
        self.assertEqual(n, 0, text)
        self.assertIn('classes defined more than once', text)

class Renames(unittest.TestCase):
    def test_one_removed_and_one_added_file_with_the_same_bytes_are_a_rename(self):
        pairs, left = cc.renames_of({'a.py': b'x = 1\n', 'k.py': b'y\n'}, {'b.py': b'x = 1\n', 'k.py': b'y\n'})
        self.assertEqual((pairs, left), ([('a.py', 'b.py')], 0))

    def test_two_files_with_the_same_bytes_at_one_end_are_not_paired(self):
        pairs, left = cc.renames_of({'a.py': b'x\n', 'c.py': b'x\n'}, {'b.py': b'x\n'})
        self.assertEqual((pairs, left), ([], 3))

    def test_a_file_that_is_in_both_trees_is_not_a_rename(self):
        self.assertEqual(cc.renames_of({'a.py': b'x\n'}, {'a.py': b'x\n', 'b.py': b'x\n'}), ([], 0))


class Differences(unittest.TestCase):
    def broken(self, change):
        real = api.diff

        def diff(*args, **kw):
            report = real(*args, **kw)
            change(report)
            return report
        return mock.patch.object(cc.api, 'diff', diff)

    def test_a_file_that_is_left_out_of_the_report_is_found(self):
        def drop(report):
            report['files']['added'].pop()
        with self.broken(drop):
            n, text = run_check(V1, V2)
        self.assertGreater(n, 0)
        self.assertIn('DIFFERENCE files added', text)
        self.assertIn('only in the readers', text)

    def test_a_definition_that_is_not_in_the_report_is_found(self):
        def drop(report):
            report['definitions']['removed'].pop()
        with self.broken(drop):
            n, text = run_check(V1, V2)
        self.assertGreater(n, 0)
        self.assertIn('DIFFERENCE definitions removed', text)

    def test_an_external_name_that_is_added_to_the_report_is_found(self):
        def add(report):
            report['imports']['external']['added'].append({'name': 'invented', 'kinds': ['module']})
        with self.broken(add):
            n, text = run_check(V1, V2)
        self.assertGreater(n, 0)
        self.assertIn('only in the report', text)
        self.assertIn('invented', text)

    def test_a_wrong_count_of_unchanged_definitions_is_found(self):
        def bump(report):
            report['definitions']['unchanged'] += 1
        with self.broken(bump):
            n, text = run_check(V1, V2)
        self.assertGreater(n, 0)
        self.assertIn('DIFFERENCE definitions unchanged', text)

    def test_the_output_for_a_tree_that_is_not_public_holds_no_name(self):
        def drop(report):
            report['files']['added'].pop()
        with self.broken(drop):
            n, text = run_check(V1, V2, counts_only=True)
        self.assertGreater(n, 0)
        self.assertIn('DIFFERENCE files added: 1 only in the readers, 0 only in the report', text)
        for name in list(V1) + list(V2):
            self.assertNotIn(name, text)


class Reading(unittest.TestCase):
    def test_the_files_below_a_folder_are_read_without_the_folders_that_are_left_out_and_without_links(self):
        work = support.Work()
        self.addCleanup(work.close)
        for path, text in (('p/a.py', 'a'), ('p/__pycache__/b.py', 'b'), ('p/site-packages/c.py', 'c'), ('p/t/d.py', 'd'), ('p/e.txt', 'e'), ('f.py', 'f')):
            os.makedirs(os.path.dirname(work.path(*path.split('/'))), exist_ok=True)
            with open(work.path(*path.split('/')), 'w') as f:
                f.write(text)
        os.symlink(work.path('f.py'), work.path('p', 'link.py'))
        self.assertEqual(sorted(cc.collect(work.dir)), ['f.py', 'p/a.py', 'p/t/d.py'])
        self.assertEqual(sorted(cc.collect(work.dir, ['t'])), ['f.py', 'p/a.py'])

    def test_a_subfolder_of_two_revisions_is_read_with_git_archive(self):
        r = support.two_tags({'src/a.py': 'x = 1\n', 'src/n.txt': 'n', 'other/b.py': 'y = 1\n'}, {'src/a.py': 'x = 2\n', 'src/sub/c.py': 'z = 1\n'})
        self.addCleanup(r.close)
        self.assertEqual(cc.from_revision(r.dir, 'src', 'v1'), {'a.py': b'x = 1\n'})
        self.assertEqual(cc.from_revision(r.dir, 'src', 'v2'), {'a.py': b'x = 2\n', 'sub/c.py': b'z = 1\n'})
        self.assertEqual(sorted(cc.from_revision(r.dir, '', 'v1')), ['other/b.py', 'src/a.py'])

    def test_the_repository_that_is_read_is_not_changed(self):
        r = support.two_tags({'src/a.py': 'x = 1\n'}, {'src/a.py': 'x = 2\n'})
        self.addCleanup(r.close)
        before = support.tree_hash(r.gitdir)
        cc.from_revision(r.dir, 'src', 'v1')
        self.assertEqual(support.tree_hash(r.gitdir), before)

    def test_the_command_line_runs_the_check_and_returns_the_status(self):
        work = support.Work()
        self.addCleanup(work.close)
        for folder, files in (('one', {'a.py': 'def f():\n    return 1\n'}), ('two', {'a.py': 'def f():\n    return 2\n', 'b.py': 'import os\n'})):
            for path, text in files.items():
                os.makedirs(work.path(folder), exist_ok=True)
                with open(work.path(folder, path), 'w') as f:
                    f.write(text)
        out = io.StringIO()
        with redirect_stdout(out):
            status = cc.main([work.path('one'), work.path('two')])
        self.assertEqual(status, 0, out.getvalue())
        self.assertIn('every reader agrees', out.getvalue())


if __name__ == '__main__':
    unittest.main()
