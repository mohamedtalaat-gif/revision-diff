"""
What must not change the report: where the repository lies, the folder the program runs in, how git stores the objects (loose, packed, in a clone), the
settings of the user, the environment, the locale, the order of the work, the number of threads and processes, the seed of the hash of Python, and the identity
and the dates of the commits. What must change it, and only in the files and not in the definitions: a change of the line breaks. MIT licence.
"""
import concurrent.futures
import os
import shutil
import subprocess
import sys
import unittest

from revision_diff import api
from revision_diff import report as rep
from tests import support
from tests.support import Repo, V1, V2
from tests.test_cli import program_env


def sections(report):
    """The report without the ids of the commits and of the tags, which are not what the trees hold."""
    out = dict(report)
    del out['revisions']
    return out


class Invariance(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.repo = support.two_tags(V1, V2)
        cls.base = rep.canonical(support.diff(cls.repo))
        cls.work = support.Work()

    @classmethod
    def tearDownClass(cls):
        cls.repo.close()
        cls.work.close()

    def same(self, repo, a='v1', b='v2', **kw):
        self.assertEqual(rep.canonical(support.diff(repo, a, b, **kw)), self.base)

    def test_the_folder_of_the_repository_does_not_matter(self):
        for depth in ('x', 'a b/c d', 'caf\u00e9/\u00fcber'):
            home = self.work.path(*depth.split('/'))
            os.makedirs(home)
            moved = shutil.copytree(self.repo.dir, os.path.join(home, 'repo'), symlinks=True)
            try:
                self.assertEqual(rep.canonical(api.diff(moved, 'v1', 'v2')), self.base, depth)
            finally:
                shutil.rmtree(home, ignore_errors=True)

    def test_the_folder_the_program_runs_in_does_not_matter(self):
        old = os.getcwd()
        try:
            for folder in (self.work.dir, os.path.join(self.repo.dir, '.git'), self.repo.dir, os.path.dirname(self.repo.dir)):
                os.chdir(folder)
                self.same(self.repo)
        finally:
            os.chdir(old)

    def test_the_folder_for_temporary_files_does_not_matter(self):
        import tempfile
        old = tempfile.tempdir
        scratch = self.work.path('scratch with spaces')
        os.makedirs(scratch)
        tempfile.tempdir = scratch
        try:
            self.same(self.repo)
        finally:
            tempfile.tempdir = old

    def test_a_relative_path_to_the_repository_gives_the_same_report(self):
        old = os.getcwd()
        parent = os.path.dirname(self.repo.dir)
        try:
            os.chdir(parent)
            self.assertEqual(rep.canonical(api.diff(os.path.basename(self.repo.dir), 'v1', 'v2')), self.base)
        finally:
            os.chdir(old)

    def test_objects_that_are_packed_give_the_same_report(self):
        clone = support.Repo()
        try:
            shutil.rmtree(clone.dir)
            shutil.copytree(self.repo.dir, clone.dir, symlinks=True)
            clone.git('repack', '-a', '-d', '-q')
            clone.git('prune-packed')
            clone.git('pack-refs', '--all')
            loose = [n for n in os.listdir(os.path.join(clone.gitdir, 'objects')) if len(n) == 2]
            self.assertEqual([n for n in loose if os.listdir(os.path.join(clone.gitdir, 'objects', n))], [])
            self.same(clone)
            clone.git('gc', '--aggressive', '--prune=now', '-q')
            self.same(clone)
        finally:
            clone.close()

    def test_a_clone_gives_the_same_report(self):
        for name, extra in (('plain', []), ('bare', ['--bare']), ('network', ['--no-local'])):
            dest = self.work.path('clone-' + name)
            source = 'file://' + self.repo.dir if name == 'network' else self.repo.dir
            self.repo.git('clone', '-q', *(extra + [source, dest]))
            self.assertEqual(rep.canonical(api.diff(dest, 'v1', 'v2')), self.base, name)
            # the first tag is the same object in the clone, and so is the second
            self.assertEqual(api.diff(dest, 'v2', 'v2')['revisions']['to']['commit'], support.diff(self.repo)['revisions']['to']['commit'])

    def test_the_settings_of_the_user_and_of_the_repository_do_not_matter(self):
        r = support.two_tags(V1, V2)
        try:
            for key, value in (('core.autocrlf', 'true'), ('core.eol', 'crlf'), ('core.quotepath', 'false'), ('core.precomposeunicode', 'true'), ('core.ignorecase', 'true'),
                               ('core.symlinks', 'false'), ('core.fileMode', 'false'), ('i18n.logOutputEncoding', 'latin1'), ('core.safecrlf', 'true'),
                               ('core.sparseCheckout', 'true'), ('core.bigFileThreshold', '1'), ('core.compression', '0'), ('core.pager', 'false'), ('core.attributesFile', '/dev/null'),
                               ('gc.auto', '1'), ('protocol.version', '0'), ('transfer.fsckObjects', 'true')):
                r.git('config', key, value)
            os.makedirs(os.path.join(r.gitdir, 'info'), exist_ok=True)
            with open(os.path.join(r.gitdir, 'info', 'attributes'), 'w') as f:
                f.write('* text eol=crlf filter=evil export-ignore -diff\n')
            self.same(r)
        finally:
            r.close()

    def test_the_environment_does_not_matter(self):
        saved = dict(os.environ)
        os.environ.update({'LC_ALL': 'tr_TR.ISO-8859-9', 'LANG': 'ja_JP.eucJP', 'LANGUAGE': 'de', 'TZ': 'Pacific/Kiritimati', 'GIT_DIR': '/nonexistent', 'GIT_WORK_TREE': '/nonexistent',
                           'GIT_INDEX_FILE': '/nonexistent', 'GIT_OBJECT_DIRECTORY': '/nonexistent', 'GIT_NAMESPACE': 'x', 'GIT_CEILING_DIRECTORIES': '/', 'GIT_DISCOVERY_ACROSS_FILESYSTEM': '1',
                           'GIT_CONFIG_GLOBAL': '/nonexistent', 'GIT_CONFIG_COUNT': '1', 'GIT_CONFIG_KEY_0': 'core.autocrlf', 'GIT_CONFIG_VALUE_0': 'true', 'GIT_TRACE': '2', 'GIT_TRACE2': '1',
                           'GIT_REPLACE_REF_BASE': 'refs/x/', 'GIT_ATTR_SOURCE': 'HEAD', 'GIT_EXTERNAL_DIFF': '/bin/false', 'GIT_PAGER': '/bin/false', 'PAGER': '/bin/false', 'HOME': self.work.dir,
                           'XDG_CONFIG_HOME': self.work.dir, 'PYTHONHASHSEED': '7', 'PYTHONIOENCODING': 'latin-1', 'NO_COLOR': '1'})
        try:
            self.same(self.repo)
        finally:
            os.environ.clear()
            os.environ.update(saved)

    def test_the_commits_may_have_another_author_other_dates_and_other_messages(self):
        r = Repo()
        try:
            c1 = r.commit(r.tree(support.nest(V1)), message='a very different message\n\nwith a body')
            r.tag('v1', c1, annotated=True, message='other tag message')
            c2 = r.commit(r.tree(support.nest(V2)), c1, message='second')
            r.tag('v2', c2)
            report = support.diff(r)
            self.assertNotEqual(report['revisions'], support.diff(self.repo)['revisions'])
            self.assertEqual(rep.canonical(sections(report)), rep.canonical(sections(support.diff(self.repo))))
        finally:
            r.close()

    def test_the_kind_of_the_tag_does_not_matter_to_what_the_trees_hold(self):
        r = Repo()
        try:
            c1 = r.snapshot(V1)
            c2 = r.snapshot(V2, c1)
            r.tag('v1', c1, annotated=True)
            r.tag('v2', c2, annotated=True)
            report = support.diff(r)
            self.assertEqual((report['revisions']['from']['kind'], report['revisions']['to']['kind']), ('annotated', 'annotated'))
            self.assertEqual(rep.canonical(sections(report)), rep.canonical(sections(support.diff(self.repo))))
        finally:
            r.close()

    def test_a_history_with_other_commits_between_the_tags_gives_the_same_report(self):
        r = Repo()
        try:
            c = r.snapshot(V1)
            r.tag('v1', c)
            for i in range(5):
                c = r.snapshot(dict(V1, **{'noise%d.py' % i: 'x = %d\n' % i}), c, message='noise %d' % i)
            c = r.snapshot(V2, c)
            r.tag('v2', c)
            self.assertEqual(rep.canonical(sections(support.diff(r))), rep.canonical(sections(support.diff(self.repo))))
        finally:
            r.close()

    def test_a_repository_of_the_other_object_format_gives_the_same_sections(self):
        r = Repo(object_format='sha256')
        try:
            c1 = r.snapshot(V1)
            c2 = r.snapshot(V2, c1)
            r.tag('v1', c1)
            r.tag('v2', c2, annotated=True)
            report = support.diff(r)
            self.assertEqual(len(report['revisions']['to']['tree']), 64)
            self.assertEqual(rep.canonical(sections(report)), rep.canonical(sections(support.diff(self.repo))))
        finally:
            r.close()

    def test_the_hash_of_the_input_depends_on_what_the_trees_hold_and_not_on_the_ids(self):
        report = support.diff(self.repo)
        again = support.diff(self.repo, 'v1', 'v2')
        self.assertEqual(report['provenance'], again['provenance'])
        other = support.diff(self.repo, 'v2', 'v1')
        self.assertNotEqual(report['provenance']['input_sha256'], other['provenance']['input_sha256'])

    def test_four_threads_that_read_the_same_repository_give_the_same_bytes(self):
        with concurrent.futures.ThreadPoolExecutor(4) as pool:
            results = list(pool.map(lambda _: rep.canonical(support.diff(self.repo)), range(8)))
        self.assertEqual(set(results), {self.base})

    def test_processes_that_run_at_once_give_the_same_bytes(self):
        env = program_env()
        procs = [subprocess.Popen([sys.executable, '-m', 'revision_diff', self.repo.dir, 'v1', 'v2', '--json'], stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, cwd=self.work.dir)
                 for _ in range(4)]
        outs = [p.communicate() for p in procs]
        self.assertEqual([p.returncode for p in procs], [0, 0, 0, 0])
        import json
        self.assertEqual({rep.canonical(json.loads(o)) for o, _ in outs}, {self.base})

    def test_the_seed_of_the_hash_of_python_does_not_matter(self):
        import json
        seen = set()
        for seed in ('0', '1', '4242', 'random'):
            env = dict(program_env(), PYTHONHASHSEED=seed)
            p = subprocess.run([sys.executable, '-m', 'revision_diff', self.repo.dir, 'v1', 'v2', '--json'], capture_output=True, env=env, cwd=self.work.dir, check=True)
            seen.add(rep.canonical(json.loads(p.stdout)))
        self.assertEqual(seen, {self.base})

    def test_the_locale_of_the_program_does_not_matter(self):
        import json
        seen = set()
        for loc in ('C', 'C.UTF-8', 'en_' + 'US.UTF-8', 'tr_TR.ISO-8859-9', 'POSIX'):
            env = dict(program_env(), LC_ALL=loc, LANG=loc)
            p = subprocess.run([sys.executable, '-m', 'revision_diff', self.repo.dir, 'v1', 'v2', '--json'], capture_output=True, env=env, cwd=self.work.dir, check=True)
            seen.add(rep.canonical(json.loads(p.stdout)))
        self.assertEqual(seen, {self.base})

    def test_the_order_in_which_the_files_were_made_does_not_matter(self):
        files = [(k, V1[k]) for k in V1]
        others = [(k, V2[k]) for k in V2]
        for rot in range(1, len(files)):
            r = Repo()
            try:
                c1 = r.snapshot(dict(files[rot:] + files[:rot]))
                c2 = r.snapshot(dict(others[rot % len(others):] + others[:rot % len(others)]), c1)
                r.tag('v1', c1)
                r.tag('v2', c2, annotated=True)
                self.same(r)
            finally:
                r.close()


class LineBreaks(unittest.TestCase):
    def test_a_change_of_the_line_breaks_alone_changes_every_file_and_no_definition(self):
        crlf = {k: v.replace('\n', '\r\n') for k, v in V1.items()}
        r = support.two_tags(V1, crlf)
        try:
            report = support.diff(r)
        finally:
            r.close()
        self.assertEqual(len(report['files']['changed']), len(V1) - 1)
        self.assertEqual(report['files']['unchanged'], 1)
        d = report['definitions']
        self.assertEqual([len(d[k]) for k in ('added', 'removed', 'moved', 'changed')], [0, 0, 0, 0])
        self.assertEqual(report['imports']['edges']['added'] + report['imports']['edges']['removed'] + report['imports']['edges']['changed'], [])
        self.assertEqual((report['calls']['added'], report['calls']['removed'], report['calls']['changed']), ([], [], []))
        self.assertEqual(report['verdict'], 'complete')

    def test_the_old_mac_line_breaks_are_read_like_the_others(self):
        cr = {k: v.replace('\n', '\r') for k, v in V1.items()}
        r = support.two_tags(V1, cr)
        try:
            report = support.diff(r)
        finally:
            r.close()
        self.assertEqual([len(report['definitions'][k]) for k in ('added', 'removed', 'moved', 'changed')], [0, 0, 0, 0])


if __name__ == '__main__':
    unittest.main()
