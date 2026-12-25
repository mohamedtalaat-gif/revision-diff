"""
Reading a repository through git: which folders are repositories, which names are tags, and what is refused instead of repaired (an unknown
tag, a tag that does not lead to a commit, a repository that lacks the objects, a git that is missing or too old). MIT licence.
"""
import os
import shutil
import tempfile
import time
import unittest
import zlib
from unittest import mock

from revision_diff import gitread, rules
from tests import support
from tests.support import Repo, V1, V2

SMALL = {'a.py': 'def f():\n    return 1\n'}


def code(fn, *args, **kw):
    e = support.refusal(fn, *args, **kw)
    return None if e is None else e.code


class Base(unittest.TestCase):
    def setUp(self):
        self.repo = Repo()
        self.addCleanup(self.repo.close)
        self.work = support.Work()
        self.addCleanup(self.work.close)

    def open(self, path=None, git='git'):
        return gitread.open_repository(self.repo.dir if path is None else path, git, self.work.path('home'))

    def commits(self):
        c1 = self.repo.snapshot(SMALL)
        c2 = self.repo.snapshot({'a.py': 'def f():\n    return 2\n'}, c1)
        return c1, c2

    def diff(self, a, b, **kw):
        return support.diff(self.repo, a, b, **kw)


class Folders(Base):
    def setUp(self):
        super().setUp()
        os.makedirs(self.work.path('home'))

    def test_the_top_of_a_repository_is_one(self):
        c1, _ = self.commits()
        self.repo.tag('v1', c1)
        self.assertEqual(self.open().tag('v1')['commit'], c1)

    def test_a_git_folder_is_one(self):
        c1, _ = self.commits()
        self.repo.tag('v1', c1)
        self.assertEqual(self.open(self.repo.gitdir).tag('v1')['commit'], c1)

    def test_a_bare_repository_is_one(self):
        bare = Repo(bare=True)
        self.addCleanup(bare.close)
        c = bare.snapshot(SMALL)
        bare.tag('v1', c)
        self.assertEqual(self.open(bare.dir).tag('v1')['commit'], c)

    def test_a_folder_inside_a_repository_is_not_one(self):
        os.makedirs(os.path.join(self.repo.dir, 'sub'))
        self.assertEqual(code(self.open, os.path.join(self.repo.dir, 'sub')), 'not-a-repository')

    def test_a_folder_that_is_not_a_repository_is_refused(self):
        self.assertEqual(code(self.open, self.work.dir), 'not-a-repository')

    def test_a_missing_path_a_file_and_an_empty_name_are_refused(self):
        self.work.write('file', 'x')
        for path in (self.work.path('missing'), self.work.path('file'), '', 'a\x00b'):
            self.assertEqual(code(self.open, path), 'not-a-repository', path)

    def test_a_git_folder_that_is_empty_is_refused(self):
        os.makedirs(self.work.path('fake', '.git'))
        self.assertEqual(code(self.open, self.work.path('fake')), 'not-a-repository')

    def test_a_working_tree_that_holds_a_link_to_the_git_folder_is_read(self):
        c1, _ = self.commits()
        self.repo.tag('v1', c1)
        self.repo.git('worktree', 'add', '-q', '--detach', self.work.path('wt'), c1)
        self.assertTrue(os.path.isfile(self.work.path('wt', '.git')))
        self.assertEqual(self.open(self.work.path('wt')).tag('v1')['commit'], c1)

    def test_a_repository_with_a_promisor_remote_is_refused(self):
        self.repo.git('config', 'remote.origin.promisor', 'true')
        self.assertEqual(code(self.open), 'partial-clone')

    def test_a_repository_with_the_extension_of_a_partial_clone_is_refused(self):
        self.repo.git('config', 'core.repositoryformatversion', '1')
        self.repo.git('config', 'extensions.partialclone', 'origin')
        self.assertEqual(code(self.open), 'partial-clone')

    def test_a_repository_with_a_filter_for_the_objects_is_refused(self):
        self.repo.git('config', 'remote.origin.partialclonefilter', 'blob:none')
        self.assertEqual(code(self.open), 'partial-clone')

    def test_a_clone_made_with_a_filter_is_refused(self):
        c1, _ = self.commits()
        self.repo.tag('v1', c1)
        self.repo.git('config', 'uploadpack.allowFilter', 'true')
        self.repo.git('update-ref', 'refs/heads/main', c1)
        dest = self.work.path('partial')
        p = self.repo.git('clone', '-q', '--no-checkout', '--filter=blob:none', 'file://' + self.repo.dir, dest, check=False)
        if p.returncode != 0:
            self.skipTest('this git cannot make a partial clone here')
        self.assertEqual(code(self.open, dest), 'partial-clone')


class Programs(Base):
    def setUp(self):
        super().setUp()
        os.makedirs(self.work.path('home'))

    def test_a_git_that_is_not_there_is_refused(self):
        self.assertEqual(code(self.open, git='no-such-program-of-git'), 'git-missing')
        self.assertEqual(code(self.open, git=self.work.path('nowhere', 'git')), 'git-missing')

    def test_a_program_that_cannot_be_run_is_refused(self):
        self.work.write('plain', 'not a program')
        self.assertEqual(code(self.open, git=self.work.path('plain')), 'git-missing')

    def test_a_git_older_than_the_oldest_tested_is_refused(self):
        path = support.script(self.work, 'old/git', '#!/bin/sh\necho "git version 2.29.9"\n')
        e = support.refusal(self.open, git=path)
        self.assertEqual((e.code, e.detail), ('git-too-old', {'found': '2.29.9', 'needed': '2.30.0'}))

    def fake(self, version):
        """A program that answers --version with this line and every other command with the refusal of a folder that is not a repository."""
        return support.script(self.work, 'fake/git', '#!/bin/sh\ncase "$1" in\n--version) echo "%s";;\n*) echo "fatal: not a git repository" >&2; exit 128;;\nesac\n' % version)

    def test_the_oldest_git_that_is_tested_is_not_refused_for_its_age(self):
        # it is not too old; it then fails at the next command, which is another refusal
        self.assertEqual(code(self.open, git=self.fake('git version 2.30.0')), 'not-a-repository')

    def test_a_version_without_a_patch_number_is_read_with_a_patch_number_of_0(self):
        e = support.refusal(self.open, git=self.fake('git version 2.29'))
        self.assertEqual((e.code, e.detail), ('git-too-old', {'found': '2.29.0', 'needed': '2.30.0'}))
        self.assertEqual(code(self.open, git=self.fake('git version 2.30')), 'not-a-repository')

    def test_the_version_of_an_apple_or_a_windows_build_is_read(self):
        for text in ('git version 2.39.5 (Apple Git-154)', 'git version 2.43.0.windows.1', 'git version 3.0'):
            self.assertEqual(code(self.open, git=self.fake(text)), 'not-a-repository', text)

    def test_an_answer_that_is_not_a_version_is_refused(self):
        path = support.script(self.work, 'odd/git', '#!/bin/sh\necho "hello"\n')
        self.assertEqual(code(self.open, git=path), 'git-failed')

    def test_a_git_that_fails_its_version_command_is_refused(self):
        path = support.script(self.work, 'bad/git', '#!/bin/sh\necho "git version 2.40.0"\nexit 1\n')
        self.assertEqual(code(self.open, git=path), 'git-failed')

    def test_a_git_in_the_working_folder_is_not_run(self):
        marker = self.work.path('ran')
        support.script(self.work, 'cwd/git', '#!/bin/sh\ntouch "%s"\necho "git version 2.50.0"\n' % marker)
        old = os.getcwd()
        os.chdir(self.work.path('cwd'))
        try:
            c1, _ = self.commits()
            self.repo.tag('v1', c1)
            self.open()
        finally:
            os.chdir(old)
        self.assertFalse(os.path.exists(marker))

    def test_the_commands_that_are_run_only_read(self):
        # a program in place of git that writes down what it was asked and runs the real one
        real = shutil.which('git')
        log = self.work.path('log')
        wrapper = support.script(self.work, 'w/git', '#!/bin/sh\nprintf "ARGS %%s\\n" "$*" >> "%s"\nexec "%s" "$@"\n' % (log, real))
        c1 = self.repo.snapshot(V1)
        c2 = self.repo.snapshot(V2, c1)
        self.repo.tag('v1', c1)
        self.repo.tag('v2', c2, annotated=True)
        report = support.diff(self.repo, 'v1', 'v2', git=wrapper)
        self.assertEqual(report['verdict'], 'complete')
        verbs = set()
        for line in support.file_bytes(log).decode().splitlines():
            words = [w for w in line.split()[1:] if not w.startswith('--') or w == '--version']
            verbs.add(words[0])
        self.assertEqual(verbs, {'--version', 'rev-parse', 'config', 'show-ref', 'cat-file', 'ls-tree'})

    def test_git_is_run_with_an_environment_that_holds_none_of_the_settings_of_the_user(self):
        log = self.work.path('env')
        wrapper = support.script(self.work, 'w/git', '#!/bin/sh\nenv | sort > "%s"\nexec "%s" "$@"\n' % (log, shutil.which('git')))
        c1, _ = self.commits()
        self.repo.tag('v1', c1)
        saved = dict(os.environ)
        os.environ.update({'GIT_DIR': '/nonexistent', 'GIT_WORK_TREE': '/nonexistent', 'GIT_INDEX_FILE': '/nonexistent', 'GIT_OBJECT_DIRECTORY': '/nonexistent',
                           'GIT_ALTERNATE_OBJECT_DIRECTORIES': '/nonexistent', 'GIT_EXTERNAL_DIFF': '/bin/false', 'GIT_PAGER': '/bin/false', 'GIT_CONFIG_COUNT': '1',
                           'GIT_CONFIG_KEY_0': 'core.pager', 'GIT_CONFIG_VALUE_0': '/bin/false', 'GIT_TRACE': '1'})
        try:
            self.assertEqual(self.open(git=wrapper).tag('v1')['commit'], c1)
        finally:
            os.environ.clear()
            os.environ.update(saved)
        env = dict(ln.split('=', 1) for ln in support.file_bytes(log).decode().splitlines() if '=' in ln)
        self.assertEqual(sorted(k for k in env if k.startswith('GIT_')), ['GIT_ATTR_NOSYSTEM', 'GIT_CONFIG_GLOBAL', 'GIT_CONFIG_NOSYSTEM', 'GIT_NO_LAZY_FETCH',
                                                                         'GIT_NO_REPLACE_OBJECTS', 'GIT_OPTIONAL_LOCKS', 'GIT_TERMINAL_PROMPT'])
        self.assertEqual((env['GIT_NO_REPLACE_OBJECTS'], env['GIT_CONFIG_NOSYSTEM'], env['GIT_NO_LAZY_FETCH'], env['GIT_OPTIONAL_LOCKS']), ('1', '1', '1', '0'))
        self.assertEqual((env['GIT_TERMINAL_PROMPT'], env['GIT_ATTR_NOSYSTEM'], env['LC_ALL'], env['XDG_CONFIG_HOME']), ('0', '1', 'C', self.work.path('home')))
        self.assertEqual(env['HOME'], self.work.path('home'))
        self.assertEqual(env['GIT_CONFIG_GLOBAL'], os.devnull)
        self.assertNotIn(os.environ.get('HOME', 'unset'), env.values())

    def test_a_global_configuration_of_the_user_is_not_read(self):
        marker = self.work.path('ran')
        self.work.write('home/.gitconfig', '[core]\n\tfsmonitor = touch "%s"\n\tpager = touch "%s"\n[alias]\n\tcat-file = !touch "%s"\n' % (marker, marker, marker))
        c1, _ = self.commits()
        self.repo.tag('v1', c1)
        self.assertEqual(self.open().tag('v1')['commit'], c1)
        self.assertFalse(os.path.exists(marker))


class Tags(Base):
    def setUp(self):
        super().setUp()
        os.makedirs(self.work.path('home'))
        self.c1, self.c2 = self.commits()
        self.git = self.open

    def tag(self, name):
        return self.open().tag(name)

    def test_a_lightweight_tag_names_the_commit(self):
        self.repo.tag('v1', self.c1)
        t = self.tag('v1')
        self.assertEqual((t['kind'], t['object'], t['commit']), ('lightweight', self.c1, self.c1))
        self.assertEqual(t['tree'], self.repo.git('rev-parse', self.c1 + '^{tree}').decode().strip())

    def test_an_annotated_tag_is_followed_to_the_commit(self):
        oid = self.repo.tag('v1', self.c1, annotated=True)
        t = self.tag('v1')
        self.assertEqual((t['kind'], t['object'], t['commit']), ('annotated', oid, self.c1))
        self.assertNotEqual(oid, self.c1)

    def test_a_tag_of_a_tag_is_followed_to_the_commit(self):
        self.repo.tag('inner', self.c1, annotated=True)
        self.repo.git('tag', '-a', '-m', 'outer', 'outer', 'inner', check=True)
        t = self.tag('outer')
        self.assertEqual((t['kind'], t['commit']), ('annotated', self.c1))

    def test_a_tag_that_is_not_there_is_unknown(self):
        self.assertEqual(code(self.tag, 'nope'), 'tag-unknown')

    def test_a_branch_is_not_a_tag(self):
        self.repo.git('update-ref', 'refs/heads/dev', self.c1)
        self.assertEqual(code(self.tag, 'dev'), 'tag-unknown')
        self.assertEqual(code(self.tag, 'main'), 'tag-unknown')
        self.assertEqual(code(self.tag, 'refs/heads/dev'), 'tag-unknown')

    def test_a_hash_is_not_a_tag(self):
        self.assertEqual(code(self.tag, self.c1), 'tag-unknown')
        self.assertEqual(code(self.tag, self.c1[:8]), 'tag-unknown')

    def test_head_is_not_a_tag_unless_a_tag_has_that_name(self):
        self.assertEqual(code(self.tag, 'HEAD'), 'tag-unknown')

    def test_a_name_that_asks_for_an_ancestor_is_not_a_tag(self):
        self.repo.tag('v2', self.c2)
        for name in ('v2~1', 'v2^', 'v2^{tree}', 'v2:a.py', 'v2@{0}', 'v2^{}', 'v2..v2', 'v 2', 'v2*', 'v2?', 'v[2]'):
            self.assertEqual(code(self.tag, name), 'tag-unknown', name)

    def test_a_name_with_a_slash_or_a_letter_that_is_not_ascii_is_read(self):
        self.repo.tag('release/1.0', self.c1)
        self.repo.tag('v1-\u00e9', self.c2)
        self.assertEqual(self.tag('release/1.0')['commit'], self.c1)
        self.assertEqual(self.tag('v1-\u00e9')['commit'], self.c2)

    def test_a_name_of_a_folder_of_tags_is_unknown(self):
        self.repo.tag('release/1.0', self.c1)
        self.assertEqual(code(self.tag, 'release'), 'tag-unknown')

    def test_a_name_that_is_empty_too_long_or_holds_a_control_character_is_refused(self):
        for name in ('', 'a' * 256, 'v\n1', 'v\t1', 'v\x00', 'v\x7f', 'v\x1b[0m', None, 5):
            e = support.refusal(self.tag, name)
            self.assertEqual(e.code if e else None, 'bad-tag-name', repr(name))

    def test_a_name_of_the_longest_length_is_asked_for(self):
        self.assertEqual(code(self.tag, 'a' * 255), 'tag-unknown')

    def test_a_name_that_starts_with_a_dash_is_a_name(self):
        self.repo.tag('-v1', self.c1)
        self.assertEqual(self.tag('-v1')['commit'], self.c1)
        self.assertEqual(code(self.tag, '--all'), 'tag-unknown')

    def test_a_lightweight_tag_of_a_tree_is_refused(self):
        tree = self.repo.git('rev-parse', self.c1 + '^{tree}').decode().strip()
        self.repo.git('update-ref', 'refs/tags/t', tree)
        e = support.refusal(self.tag, 't')
        self.assertEqual((e.code, e.detail['type']), ('tag-not-commit', 'tree'))

    def test_a_lightweight_tag_of_a_blob_is_refused(self):
        blob = self.repo.blob(b'text')
        self.repo.git('update-ref', 'refs/tags/b', blob)
        e = support.refusal(self.tag, 'b')
        self.assertEqual((e.code, e.detail['type']), ('tag-not-commit', 'blob'))

    def test_an_annotated_tag_of_a_tree_is_refused(self):
        tree = self.repo.git('rev-parse', self.c1 + '^{tree}').decode().strip()
        self.repo.git('tag', '-a', '-m', 'of a tree', 'tt', tree)
        e = support.refusal(self.tag, 'tt')
        self.assertEqual((e.code, e.detail['type']), ('tag-not-commit', 'tree'))

    def test_an_annotated_tag_of_a_blob_is_refused(self):
        blob = self.repo.blob(b'text')
        self.repo.git('tag', '-a', '-m', 'of a blob', 'tb', blob)
        e = support.refusal(self.tag, 'tb')
        self.assertEqual((e.code, e.detail['type']), ('tag-not-commit', 'blob'))

    def test_a_tag_of_a_tag_of_a_tree_is_refused(self):
        tree = self.repo.git('rev-parse', self.c1 + '^{tree}').decode().strip()
        self.repo.git('tag', '-a', '-m', 'inner', 'inner', tree)
        self.repo.git('tag', '-a', '-m', 'outer', 'outer', 'inner')
        self.assertEqual(code(self.tag, 'outer'), 'tag-not-commit')

    def test_a_tag_whose_commit_is_not_in_the_repository_is_refused(self):
        os.makedirs(os.path.join(self.repo.gitdir, 'refs', 'tags'), exist_ok=True)
        with open(os.path.join(self.repo.gitdir, 'refs', 'tags', 'gone'), 'w') as f:
            f.write('1' * 40 + '\n')
        self.assertEqual(code(self.tag, 'gone'), 'object-missing')

    def test_a_tag_object_whose_target_is_not_in_the_repository_is_refused(self):
        tag_oid = self.repo.tag('v2', self.c2, annotated=True)
        self.remove_object(self.c2)
        self.assertIn(code(self.tag, 'v2'), ('object-missing',))
        self.assertEqual(tag_oid, self.repo.git('rev-parse', 'refs/tags/v2').decode().strip())

    def test_a_commit_whose_tree_is_not_in_the_repository_is_refused(self):
        self.repo.tag('v1', self.c1)
        tree = self.repo.git('rev-parse', self.c1 + '^{tree}').decode().strip()
        self.remove_object(tree)
        self.assertEqual(code(self.tag, 'v1'), 'object-missing')

    def remove_object(self, oid):
        path = os.path.join(self.repo.gitdir, 'objects', oid[:2], oid[2:])
        os.chmod(path, 0o644)
        os.remove(path)

    def test_the_tags_of_packed_references_are_read_like_the_others(self):
        self.repo.tag('v1', self.c1)
        self.repo.tag('v2', self.c2, annotated=True)
        before = [self.tag('v1'), self.tag('v2')]
        self.repo.git('pack-refs', '--all')
        self.assertFalse(os.path.exists(os.path.join(self.repo.gitdir, 'refs', 'tags', 'v1')))
        self.assertEqual([self.tag('v1'), self.tag('v2')], before)

    def test_an_object_that_replaces_another_is_not_used(self):
        self.repo.tag('v1', self.c1)
        self.repo.tag('v2', self.c2)
        before = self.tag('v1')
        # a replacement of the first commit by the second: git would read the second commit and its tree under the first name
        self.repo.git('replace', self.c1, self.c2)
        self.assertEqual(self.repo.git('rev-parse', 'refs/tags/v1^{tree}').decode().strip(), self.tag('v2')['tree'])
        self.assertEqual(self.tag('v1'), before)
        self.assertNotEqual(self.tag('v1')['tree'], self.tag('v2')['tree'])

    def test_a_tag_is_read_from_a_clone_with_a_short_history(self):
        self.repo.tag('v1', self.c1)
        self.repo.tag('v2', self.c2, annotated=True)
        self.repo.git('update-ref', 'refs/heads/main', self.c2)
        dest = self.work.path('shallow')
        p = self.repo.git('clone', '-q', '--depth', '1', '--no-local', 'file://' + self.repo.dir, dest, check=False)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertTrue(os.path.isfile(os.path.join(dest, '.git', 'shallow')))
        r = self.open(dest)
        self.assertEqual(r.tag('v2')['commit'], self.c2)
        self.assertEqual(code(r.tag, 'v1'), 'tag-unknown')

    def test_a_tag_whose_commit_is_cut_off_by_a_shallow_clone_is_refused(self):
        self.repo.tag('v2', self.c2, annotated=True)
        self.repo.git('update-ref', 'refs/heads/main', self.c2)
        dest = self.work.path('shallow')
        self.repo.git('clone', '-q', '--depth', '1', '--no-local', 'file://' + self.repo.dir, dest)
        with open(os.path.join(dest, '.git', 'refs', 'tags', 'cut'), 'w') as f:
            f.write(self.c1 + '\n')
        self.assertEqual(code(self.open(dest).tag, 'cut'), 'object-missing')

    def test_a_repository_with_the_object_format_sha256_is_read(self):
        r = Repo(object_format='sha256')
        self.addCleanup(r.close)
        c = r.snapshot(SMALL)
        r.tag('v1', c)
        t = self.open(r.dir).tag('v1')
        self.assertEqual(len(t['commit']), 64)
        self.assertEqual(t['commit'], c)


class Reading(Base):
    def setUp(self):
        super().setUp()
        os.makedirs(self.work.path('home'))
        self.c1 = self.repo.snapshot(V1)
        self.repo.tag('v1', self.c1)
        self.g = self.open()
        self.rev = self.g.tag('v1')

    def test_the_entries_of_a_tree_are_its_files_with_modes_ids_and_sizes(self):
        entries = self.g.entries(self.rev['tree'])
        self.assertEqual(sorted(e[0] for e in entries), sorted(V1))
        by = {e[0]: e for e in entries}
        self.assertEqual(by['pkg/__init__.py'][1:], ('100644', gitread.object_id('blob', b'', 40), 0))
        data = V1['pkg/util.py'].encode()
        self.assertEqual(by['pkg/util.py'][1:], ('100644', gitread.object_id('blob', data, 40), len(data)))

    def test_a_link_an_executable_and_a_submodule_have_their_modes_and_no_size_for_the_submodule(self):
        c = self.repo.snapshot({'x/run.py': support.Exec(b'#!/usr/bin/env python\n'), 'x/l.py': support.Link('run.py'), 'sub': support.Gitlink('2' * 40)})
        tree = self.repo.git('rev-parse', c + '^{tree}').decode().strip()
        by = {e[0]: e for e in self.g.entries(tree)}
        self.assertEqual((by['x/run.py'][1], by['x/l.py'][1], by['sub'][1]), ('100755', '120000', '160000'))
        self.assertEqual((by['x/l.py'][3], by['sub'][3]), (6, None))

    def test_a_name_that_is_not_utf_8_keeps_its_bytes_as_escapes(self):
        tree = self.repo.raw_tree([('100644', b'caf\xe9.py', self.repo.blob(b'x = 1\n'))])
        (entry,) = self.g.entries(tree)
        self.assertEqual(entry[0].encode('utf-8', 'surrogateescape'), b'caf\xe9.py')

    def test_a_name_with_a_new_line_in_it_is_one_name(self):
        tree = self.repo.raw_tree([('100644', b'a\nb.py', self.repo.blob(b'x = 1\n'))])
        self.assertEqual([e[0] for e in self.g.entries(tree)], ['a\nb.py'])

    def test_blobs_come_back_in_the_order_asked_for_and_are_the_bytes_that_were_stored(self):
        entries = self.g.entries(self.rev['tree'])
        wanted = [(e[2], e[3]) for e in entries]
        got = list(self.g.blobs(wanted))
        self.assertEqual([oid for oid, _ in got], [oid for oid, _ in wanted])
        by = {e[2]: e[0] for e in entries}
        for oid, data in got:
            self.assertEqual(data, V1[by[oid]].encode())

    def test_blobs_are_read_in_batches_of_the_limit(self):
        old = rules.LIMITS['max_batch_bytes']
        rules.LIMITS['max_batch_bytes'] = 1
        try:
            entries = self.g.entries(self.rev['tree'])
            got = list(self.g.blobs([(e[2], e[3]) for e in entries]))
        finally:
            rules.LIMITS['max_batch_bytes'] = old
        self.assertEqual(len(got), len(entries))

    def test_a_blob_that_is_not_in_the_repository_is_refused(self):
        entries = self.g.entries(self.rev['tree'])
        victim = entries[1]
        path = os.path.join(self.repo.gitdir, 'objects', victim[2][:2], victim[2][2:])
        os.chmod(path, 0o644)
        os.remove(path)
        self.assertEqual(code(lambda: list(self.g.blobs([(e[2], e[3]) for e in entries]))), 'object-missing')

    def test_a_blob_whose_bytes_are_not_the_object_is_refused(self):
        victim = [e for e in self.g.entries(self.rev['tree']) if e[0] == 'pkg/util.py'][0]
        path = os.path.join(self.repo.gitdir, 'objects', victim[2][:2], victim[2][2:])
        other = b'blob %d\x00' % len(V1['pkg/util.py']) + b'x' * len(V1['pkg/util.py'])
        os.chmod(path, 0o644)
        with open(path, 'wb') as f:
            f.write(zlib.compress(other))
        e = support.refusal(lambda: list(self.g.blobs([(victim[2], victim[3])])))
        self.assertEqual((e.code, e.detail['problem']), ('object-corrupt', 'the bytes are not the object'))

    def test_a_blob_that_is_not_the_size_that_the_tree_names_is_refused(self):
        victim = [e for e in self.g.entries(self.rev['tree']) if e[0] == 'pkg/util.py'][0]
        self.assertEqual(code(lambda: list(self.g.blobs([(victim[2], victim[3] + 1)]))), 'object-corrupt')

    def test_a_tree_that_is_not_in_the_repository_is_refused(self):
        self.assertEqual(code(self.g.entries, '3' * 40), 'object-missing')

    def test_an_id_that_names_a_blob_where_a_tree_is_expected_is_refused(self):
        blob = self.repo.blob(b'x')
        e = support.refusal(self.g.entries, blob)
        self.assertEqual((e.code, e.detail['problem']), ('object-corrupt', 'the object is not a tree'))

    def test_a_tree_that_git_cannot_read_is_refused_by_what_is_wrong_with_it(self):
        blob = self.repo.blob(b'x = 1\n')

        def put(data):
            return self.repo.git('hash-object', '-t', 'tree', '--literally', '-w', '--stdin', input=data).decode().strip()

        for data in (b'100644 a.py\0short', b'10x644 a.py\0' + bytes.fromhex(blob), b'100644 a.py' + bytes.fromhex(blob), b'100644 \0' + bytes.fromhex(blob)):
            self.assertEqual(code(self.g.entries, put(data)), 'tree-malformed', data)

    def test_a_tree_whose_object_file_is_damaged_is_refused(self):
        tree = self.repo.raw_tree([('100644', b'a.py', self.repo.blob(b'x = 1\n'))])
        path = os.path.join(self.repo.gitdir, 'objects', tree[:2], tree[2:])
        original = support.file_bytes(path)
        os.chmod(path, 0o644)
        for data in (b'not zlib at all', original[:len(original) // 2], b'', zlib.compress(b'blob 3\0abc')):
            with open(path, 'wb') as f:
                f.write(data)
            self.assertEqual(code(self.g.entries, tree), 'object-corrupt', data[:10])

    def test_a_tree_with_more_entries_than_the_limit_is_refused_and_not_cut(self):
        old = rules.LIMITS['max_entries']
        rules.LIMITS['max_entries'] = len(V1) - 1
        try:
            self.assertEqual(code(self.g.entries, self.rev['tree']), 'tree-too-large')
        finally:
            rules.LIMITS['max_entries'] = old
        rules.LIMITS['max_entries'] = len(V1)
        try:
            self.assertEqual(len(self.g.entries(self.rev['tree'])), len(V1))
        finally:
            rules.LIMITS['max_entries'] = old

    def test_the_id_of_an_object_is_the_hash_of_its_kind_size_and_bytes(self):
        self.assertEqual(gitread.object_id('blob', b'', 40), 'e69de29bb2d1d6434b8b29ae775ad8c2e48c5391')
        self.assertEqual(gitread.object_id('blob', b'hello\n', 40), 'ce013625030ba8dba906f756967f9e9ca394464a')
        self.assertEqual(gitread.object_id('blob', b'', 64), '473a0f4c3be8a93681a267e3b1e9a7dcda1185436fe141f7749120a303721813')

    def test_what_git_wrote_is_shown_as_a_short_line_of_ascii(self):
        self.assertEqual(gitread._safe(b'fatal: caf\xc3\xa9\nsecond'), 'fatal: caf\\xe9')
        self.assertEqual(len(gitread._safe(b'x' * 500)), 200)
        self.assertEqual(gitread._safe(b''), '')


class Untouched(Base):
    def test_a_run_changes_nothing_in_the_repository(self):
        self.repo.git('config', 'core.fsmonitor', 'false')
        c1 = self.repo.snapshot(V1)
        c2 = self.repo.snapshot(V2, c1)
        self.repo.tag('v1', c1)
        self.repo.tag('v2', c2, annotated=True)
        before = support.tree_hash(self.repo.dir)
        support.diff(self.repo)
        self.assertEqual(support.tree_hash(self.repo.dir), before)
        self.assertEqual(support.refusal(support.diff, self.repo, 'v1', 'nope').code, 'tag-unknown')
        self.assertEqual(support.tree_hash(self.repo.dir), before)

    def test_nothing_that_a_tree_holds_is_run_and_no_filter_or_attribute_is_applied(self):
        marker = self.work.path('ran')
        self.repo.git('config', 'filter.evil.smudge', 'touch "%s"; cat' % marker)
        self.repo.git('config', 'filter.evil.clean', 'touch "%s"; cat' % marker)
        self.repo.git('config', 'core.fsmonitor', 'touch "%s"' % marker)
        self.repo.git('config', 'core.pager', 'touch "%s"' % marker)
        self.repo.git('config', 'diff.external', 'touch "%s"' % marker)
        self.repo.git('config', 'core.autocrlf', 'true')
        self.repo.git('config', 'core.hooksPath', self.work.path('hooks'))
        self.work.write('hooks/post-checkout', '#!/bin/sh\ntouch "%s"\n' % marker)
        files = {'.gitattributes': '*.py filter=evil text eol=crlf export-subst\n', 'a.py': b'x = 1\ny = 2\n', 'conftest.py': 'import os\nopen("%s", "w").write("ran")\n' % marker}
        c1 = self.repo.snapshot(files)
        c2 = self.repo.snapshot(dict(files, **{'a.py': b'x = 1\ny = 3\n'}), c1)
        self.repo.tag('v1', c1)
        self.repo.tag('v2', c2)
        report = support.diff(self.repo)
        self.assertEqual(report['verdict'], 'complete')
        by = {f['path']: f for f in report['files']['changed']}
        self.assertEqual(by['a.py']['to_sha256'], support.sha(b'x = 1\ny = 3\n'))
        self.assertFalse(os.path.exists(marker))

    def test_a_repository_with_alternates_that_point_elsewhere_is_read_for_what_it_names(self):
        c1 = self.repo.snapshot(SMALL)
        self.repo.tag('v1', c1)
        report = support.diff(self.repo, 'v1', 'v1')
        self.assertEqual(report['verdict'], 'complete')


class Folder(Base):
    def test_the_folder_for_temporary_files_is_made_and_removed_again(self):
        c1, c2 = self.commits()
        self.repo.tag('v1', c1)
        self.repo.tag('v2', c2)
        scratch = tempfile.mkdtemp(prefix='revision-diff-tmp-')
        self.addCleanup(shutil.rmtree, scratch, True)
        old = tempfile.tempdir
        tempfile.tempdir = scratch
        try:
            support.diff(self.repo)
            support.refusal(support.diff, self.repo, 'v1', 'nope')
            support.refusal(support.diff, self.repo, 'v1', 'v2', source_roots=['missing'])
        finally:
            tempfile.tempdir = old
        self.assertEqual(os.listdir(scratch), [])

    def test_a_folder_for_temporary_files_inside_the_repository_is_refused(self):
        c1, c2 = self.commits()
        self.repo.tag('v1', c1)
        self.repo.tag('v2', c2)
        inside = os.path.join(self.repo.dir, 'tmp')
        os.makedirs(inside)
        old = tempfile.tempdir
        tempfile.tempdir = inside
        try:
            e = support.refusal(support.diff, self.repo)
        finally:
            tempfile.tempdir = old
        self.assertEqual(e.code, 'workdir-failed')
        self.assertEqual(os.listdir(inside), [])


class Answers(Base):
    """A program in place of git that gives one answer that git does not give, and runs the real git for everything else."""

    def setUp(self):
        super().setUp()
        os.makedirs(self.work.path('home'))
        self.c1, _ = self.commits()
        self.repo.tag('v1', self.c1)

    def wrapper(self, verb, body):
        return support.script(self.work, 'w/git', '#!/bin/sh\ncase "$*" in\n*"%s"*) %s;;\nesac\nexec "%s" "$@"\n' % (verb, body, shutil.which('git')))

    def test_the_path_is_passed_on_when_there_is_one_and_not_made_up_when_there_is_none(self):
        saved = dict(os.environ)
        try:
            os.environ['PATH'] = '/one:/two'
            self.assertEqual(gitread._environment('h')['PATH'], '/one:/two')
            del os.environ['PATH']
            self.assertNotIn('PATH', gitread._environment('h'))
        finally:
            os.environ.clear()
            os.environ.update(saved)

    def test_a_tag_whose_answer_is_not_an_object_id_or_is_empty_is_refused_as_a_failure_of_git(self):
        for body in ('exit 0', 'echo "zzzz refs/tags/v1"; exit 0', 'echo "   "; exit 0'):
            e = support.refusal(self.open(git=self.wrapper('show-ref', body)).tag, 'v1')
            self.assertEqual((e.code, e.detail), ('git-failed', {'command': 'show-ref', 'message': 'the answer is not an object id'}), body)

    def test_no_more_than_100000_bytes_of_what_git_wrote_to_the_error_stream_are_kept(self):
        git = self.open(git=self.wrapper('ls-tree', "head -c 150000 /dev/zero | tr '\\0' e >&2; exit 1"))
        rc, out, err = git.run(['ls-tree', 'x'])
        self.assertEqual((rc, len(err)), (1, 100000))

    def test_what_git_wrote_after_100000_bytes_is_not_read_when_the_listing_of_a_tree_fails(self):
        tree = self.open().tag('v1')['tree']
        word = 'corrupt'
        body = "head -c %d /dev/zero | tr '\\0' x >&2; printf %s >&2; exit 1" % (100001 - len(word), word)
        e = support.refusal(self.open(git=self.wrapper('ls-tree', body)).entries, tree)
        self.assertEqual(e.code, 'git-failed')
        body = "head -c %d /dev/zero | tr '\\0' x >&2; printf %s >&2; exit 1" % (100000 - len(word), word)
        e = support.refusal(self.open(git=self.wrapper('ls-tree', body)).entries, tree)
        self.assertEqual(e.code, 'object-corrupt')

    def test_a_listing_that_is_refused_for_its_size_does_not_wait_for_git_to_end(self):
        tree = self.open().tag('v1')['tree']
        rows = b''.join(b'100644 blob ' + b'a' * 40 + b' %7d\tf%d.py\0' % (1, i) for i in range(20000))
        self.assertGreater(len(rows), 1 << 20)
        data = self.work.path('rows')
        self.work.write('rows', rows)
        git = self.open(git=self.wrapper('ls-tree', 'cat "%s"; exec sleep 40' % data))
        started = time.monotonic()
        with mock.patch.dict(rules.LIMITS, {'max_entries': 100}):
            e = support.refusal(git.entries, tree)
        self.assertEqual((e.code, e.detail), ('tree-too-large', {'limit': 100, 'what': 'entries'}))
        self.assertLess(time.monotonic() - started, 20)

    def test_a_tag_that_git_cannot_find_and_says_nothing_about_is_an_unknown_tag(self):
        e = support.refusal(self.open(git=self.wrapper('show-ref', 'exit 1')).tag, 'v1')
        self.assertEqual((e.code, e.detail), ('tag-unknown', {'tag': 'v1'}))
        e = support.refusal(self.open(git=self.wrapper('show-ref', 'echo "something else" >&2; exit 1')).tag, 'v1')
        self.assertEqual(e.code, 'git-failed')

    def answer(self, head, tail=b'\n'):
        """The refusal for a blob that git answers with this header, for the one blob of SMALL and its true bytes."""
        git = self.open(git=self.wrapper('cat-file --batch', 'cat >/dev/null; cat "%s"; exit 0' % self.work.path('answer')))
        oid, size = [(e[2], e[3]) for e in self.open().entries(self.open().tag('v1')['tree'])][0]
        data = SMALL['a.py'].encode()
        self.work.write('answer', head.replace(b'OID', oid.encode()).replace(b'SIZE', b'%d' % size) + b'\n' + data + tail)
        return support.refusal(lambda: list(git.blobs([(oid, size)])))

    def test_an_answer_that_names_another_kind_a_size_that_is_not_a_number_or_another_size_is_a_blob_that_is_not_the_one_asked_for(self):
        for head in (b'OID tree SIZE', b'OID blob x', b'OID blob -1', b'OID blob 99', b'OID blob SIZE extra'):
            e = self.answer(head)
            self.assertEqual((e.code, e.detail['problem']), ('object-corrupt', 'the kind or the size is not the one the tree names'), head)
        e = self.answer(b'0123456789012345678901234567890123456789 blob SIZE')
        self.assertEqual((e.code, e.detail['problem']), ('object-corrupt', 'the kind or the size is not the one the tree names'))
        self.assertIsNone(self.answer(b'OID blob SIZE'))

    def test_a_batch_ends_when_the_sizes_reach_the_limit_and_not_before(self):
        c = self.repo.snapshot({'a.py': 'x = 1\n' * 10, 'b.py': 'y = 2\n' * 10, 'c.py': 'z = 3\n' * 10})
        self.repo.tag('v2', c)
        log = self.work.path('log')
        git = self.open(git=self.wrapper('cat-file --batch', 'echo batch >> "%s"' % log))
        entries = git.entries(git.tag('v2')['tree'])
        wanted = [(e[2], e[3]) for e in entries]
        self.assertEqual([size for _, size in wanted], [60, 60, 60])
        for limit, batches in ((60, 3), (100, 2), (120, 2), (121, 1)):
            if os.path.exists(log):
                os.remove(log)
            with mock.patch.dict(rules.LIMITS, {'max_batch_bytes': limit}):
                got = list(git.blobs(wanted))
            self.assertEqual([oid for oid, _ in got], [oid for oid, _ in wanted], limit)
            self.assertEqual(len(support.file_bytes(log).split()), batches, limit)

    def test_an_answer_that_begins_with_an_empty_line_is_a_blob_that_is_not_the_one_asked_for(self):
        git = self.open(git=self.wrapper('cat-file --batch', 'cat >/dev/null; printf "\\n"; exit 0'))
        entries = git.entries(git.tag('v1')['tree'])
        e = support.refusal(lambda: list(git.blobs([(entries[0][2], entries[0][3])])))
        self.assertEqual(e.code, 'object-corrupt')

    def test_an_answer_whose_bytes_are_not_followed_by_a_line_break_ended_early(self):
        git = self.open(git=self.wrapper('cat-file --batch', 'cat >/dev/null; cat "%s"; exit 0' % self.work.path('answer')))
        oid, size = [(e[2], e[3]) for e in self.open().entries(self.open().tag('v1')['tree'])][0]
        data = SMALL['a.py'].encode()
        self.assertEqual(size, len(data))
        head = ('%s blob %d\n' % (oid, size)).encode('ascii')
        for tail, good in ((b'\n', True), (b'', False), (b'X', False)):
            self.work.write('answer', head + data + tail)
            e = support.refusal(lambda: list(git.blobs([(oid, size)])))
            if good:
                self.assertIsNone(e)
            else:
                self.assertEqual((e.code, e.detail['message']), ('git-failed', 'the answer ended early'), tail)


class LongNames(Base):
    """What a refusal says about a name is cut after a number of characters."""

    def setUp(self):
        super().setUp()
        os.makedirs(self.work.path('home'))

    def test_a_folder_that_is_not_a_repository_is_named_in_80_characters(self):
        name = 'd' * 100
        for made in (False, True):
            if made:
                os.makedirs(self.work.path(name))
            e = support.refusal(self.open, self.work.path(name))
            self.assertEqual((e.code, e.detail), ('not-a-repository', {'path': 'd' * 80}), made)

    def test_a_partial_clone_is_named_in_80_characters(self):
        self.repo.git('config', 'remote.origin.promisor', 'true')
        shutil.copytree(self.repo.dir, self.work.path('p' * 100))
        e = support.refusal(self.open, self.work.path('p' * 100))
        self.assertEqual((e.code, e.detail), ('partial-clone', {'path': 'p' * 80}))

    def test_a_git_that_cannot_be_started_is_named_in_80_characters(self):
        e = support.refusal(self.open, None, '/no/such/folder/' + 'g' * 100)
        self.assertEqual((e.code, e.detail), ('git-missing', {'program': 'g' * 80, 'problem': 'FileNotFoundError'}))

    def test_a_tag_that_is_refused_is_named_in_40_characters(self):
        e = support.refusal(self.open().tag, 'x' * 100 + '\x01')
        self.assertEqual((e.code, e.detail), ('bad-tag-name', {'tag': 'x' * 40}))


class FindGit(unittest.TestCase):
    def test_a_name_with_a_separator_is_the_path_as_it_is_and_a_plain_name_is_looked_up(self):
        self.assertEqual(gitread.find_git('/no/such/folder/git'), '/no/such/folder/git')
        self.assertEqual(gitread.find_git('git'), shutil.which('git'))

    def test_a_plain_name_that_is_not_found_is_refused_and_its_name_is_cut_after_80_characters(self):
        e = support.refusal(gitread.find_git, 'x' * 100)
        self.assertEqual((e.code, e.detail), ('git-missing', {'program': 'x' * 80}))

    def test_the_other_separator_of_a_system_that_has_one_makes_a_path_too(self):
        with mock.patch.object(os, 'altsep', '\\'):
            self.assertEqual(gitread.find_git('sub\\git'), 'sub\\git')


if __name__ == '__main__':
    unittest.main()
