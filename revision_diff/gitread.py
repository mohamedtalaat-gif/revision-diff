"""
Reads a repository through git with the commands that only read. Nothing is checked out: a tag is followed to its commit, the tree of the
commit is listed, and the blobs are taken from the object store as they are stored, with no filter and no conversion. The environment of
git is made here and holds none of the settings of the user or of the system. Nothing that git reads is run: the tool does not call a
hook, a filter or a program that a configuration names, and the object ids of what is read are worked out again from the bytes. MIT licence.
"""
import hashlib
import os
import re
import shutil
import subprocess
import tempfile

from . import rules
from .errors import Refusal

_HEX = re.compile(r'[0-9a-f]{40}|[0-9a-f]{64}')
_VERSION = re.compile(r'git version (\d+)\.(\d+)(?:\.(\d+))?')


def _safe(data, longest=200):
    """The first line of what git wrote, as ASCII, for a message."""
    text = data.decode('utf-8', 'replace').strip().splitlines()
    first = text[0] if text else ''
    return first.encode('ascii', 'backslashreplace').decode('ascii')[:longest]


def _environment(home):
    """The environment of every call of git: nothing of the settings of the user or the system, no replacement objects, no fetch of a missing object."""
    env = {'LC_ALL': 'C', 'HOME': home, 'XDG_CONFIG_HOME': home, 'GIT_CONFIG_NOSYSTEM': '1', 'GIT_CONFIG_GLOBAL': os.devnull,
           'GIT_ATTR_NOSYSTEM': '1', 'GIT_NO_REPLACE_OBJECTS': '1', 'GIT_NO_LAZY_FETCH': '1', 'GIT_OPTIONAL_LOCKS': '0', 'GIT_TERMINAL_PROMPT': '0'}
    path = os.environ.get('PATH')
    if path:
        env['PATH'] = path
    return env


def object_id(kind, data, length):
    """The id that git gives to an object: the hash of its kind, its size and its bytes. 40 hexadecimal digits are SHA-1 and 64 are SHA-256."""
    h = hashlib.sha1(usedforsecurity=False) if length == 40 else hashlib.sha256()
    h.update(('%s %d' % (kind, len(data))).encode('ascii') + b'\0')
    h.update(data)
    return h.hexdigest()


class Git:
    """One repository, read through one git program."""

    def __init__(self, exe, gitdir, home):
        self.exe = exe
        self.gitdir = gitdir
        self.env = _environment(home)

    def command(self, args):
        return [self.exe, '--no-pager', '--git-dir=' + self.gitdir, '--no-replace-objects', '--no-optional-locks'] + list(args)

    def run(self, args, data=None):
        """(status, stdout, stderr) of one call."""
        with tempfile.TemporaryFile() as errors:
            try:
                p = subprocess.run(self.command(args), input=data if data is not None else b'', stdout=subprocess.PIPE, stderr=errors,
                                   env=self.env, check=False)
            except OSError as e:
                raise Refusal('git-missing', problem=type(e).__name__)
            errors.seek(0)
            return p.returncode, p.stdout, errors.read(100000)

    def failed(self, command, err):
        return Refusal('git-failed', command=command, message=_safe(err))

    def type_of(self, oid):
        """'commit', 'tag', 'tree' or 'blob', or a refusal when the object is not in the repository."""
        rc, out, err = self.run(['cat-file', '-t', oid])
        if rc != 0:
            raise Refusal('object-missing', object=oid)
        return out.decode('ascii', 'replace').strip()

    def rev(self, spec, original):
        rc, out, err = self.run(['rev-parse', '--verify', '--quiet', spec])
        text = out.decode('ascii', 'replace').strip()
        if rc != 0 or not _HEX.fullmatch(text):
            raise Refusal('object-missing', object=original)
        return text

    def tree_problem(self, tree, err):
        """The refusal for a tree that git could not list. What git says is not enough to tell a missing tree from one that is not a tree, so the object is asked for."""
        low = err.lower()
        if any(w in low for w in (b'corrupt', b'inflate', b'hash mismatch', b'is empty', b'unable to unpack')):
            return Refusal('object-corrupt', object=tree, problem=_safe(err))
        if b'error: object' in low and b'not a tree' in low:
            return Refusal('object-corrupt', object=tree, problem='an entry of a tree names an object that is not a tree')
        if any(w in low for w in (b'too-short tree', b'malformed mode', b'empty filename', b'tree entry')):
            return Refusal('tree-malformed', problem=_safe(err))
        rc, out, _ = self.run(['cat-file', '-t', tree])
        if rc != 0:
            return Refusal('object-missing', object=tree)
        if out.strip() != b'tree':
            return Refusal('object-corrupt', object=tree, problem='the object is not a tree')
        return self.failed('ls-tree', err)

    def tag(self, name):
        """The tag `name` as {'tag', 'kind', 'object', 'commit', 'tree'}: the object that the tag names, the commit it leads to and the tree of the commit."""
        if (not isinstance(name, str) or name == '' or len(name.encode('utf-8', 'surrogateescape')) > rules.LIMITS['max_tag_bytes']
                or any(ord(c) < 32 or ord(c) == 127 for c in name)):
            raise Refusal('bad-tag-name', tag=str(name)[:40])
        rc, out, err = self.run(['show-ref', '--verify', '--', 'refs/tags/' + name])
        words = out.decode('ascii', 'replace').split()
        if rc != 0:
            if b'not a valid ref' in err or not err.strip():
                raise Refusal('tag-unknown', tag=name)
            if b'bad ref' in err or b'missing' in err:
                raise Refusal('object-missing', tag=name)
            raise self.failed('show-ref', err)
        if not words or not _HEX.fullmatch(words[0]):
            raise Refusal('git-failed', command='show-ref', message='the answer is not an object id')
        oid = words[0]
        kind = self.type_of(oid)
        if kind == 'commit':
            commit, how = oid, 'lightweight'
        elif kind == 'tag':
            commit = self.rev(oid + '^{}', oid)
            final = self.type_of(commit)
            if final != 'commit':
                raise Refusal('tag-not-commit', tag=name, type=final)
            how = 'annotated'
        else:
            raise Refusal('tag-not-commit', tag=name, type=kind)
        tree = self.rev(commit + '^{tree}', commit)
        if self.type_of(tree) != 'tree':
            raise Refusal('object-missing', object=tree)
        return {'tag': name, 'kind': how, 'object': oid, 'commit': commit, 'tree': tree}

    def entries(self, tree):
        """The entries of the tree and of every folder below it, as (path, mode, object id, size) with the path as text (a name that is not UTF-8
        keeps its bytes as escapes) and the size of a file or None. A tree with more entries than the limit is refused and not cut."""
        out = []
        with tempfile.TemporaryFile() as errors:
            try:
                p = subprocess.Popen(self.command(['ls-tree', '-r', '-z', '-l', '--full-tree', tree]), stdout=subprocess.PIPE, stderr=errors,
                                     stdin=subprocess.DEVNULL, env=self.env)
            except OSError as e:
                raise Refusal('git-missing', problem=type(e).__name__)
            rest = b''
            try:
                while True:
                    chunk = p.stdout.read(1 << 20)
                    if not chunk:
                        break
                    parts = (rest + chunk).split(b'\0')
                    rest = parts.pop()
                    for rec in parts:
                        out.append(_entry(rec))
                    if len(out) > rules.LIMITS['max_entries']:
                        raise Refusal('tree-too-large', limit=rules.LIMITS['max_entries'], what='entries')
            finally:
                if p.poll() is None:
                    p.kill()
                p.stdout.close()
                p.wait()
            if p.returncode != 0:
                errors.seek(0)
                raise self.tree_problem(tree, errors.read(100000))
        if rest:
            raise Refusal('git-failed', command='ls-tree', message='the list does not end with a separator')
        return out

    def blobs(self, wanted):
        """Yields (object id, bytes) for each (object id, size) of `wanted`, in that order, from the object store as they are stored. The id is worked out
        again from the bytes. A blob that is not there is a refusal, and so is one whose bytes are not the object."""
        batch, total = [], 0
        for item in wanted:
            batch.append(item)
            total += item[1]
            if total >= rules.LIMITS['max_batch_bytes']:
                yield from self._batch(batch)
                batch, total = [], 0
        if batch:
            yield from self._batch(batch)

    def _batch(self, batch):
        rc, out, err = self.run(['cat-file', '--batch'], ''.join(oid + '\n' for oid, _ in batch).encode('ascii'))
        if rc != 0:
            raise self.failed('cat-file', err)
        pos = 0
        for oid, size in batch:
            end = out.find(b'\n', pos)
            if end < 0:
                raise Refusal('git-failed', command='cat-file', message='the answer ended early')
            head = out[pos:end].split()
            if len(head) == 2 and head[1] == b'missing':
                raise Refusal('object-missing', object=oid)
            if len(head) != 3 or head[0].decode('ascii', 'replace') != oid or head[1] != b'blob' or not head[2].isdigit() or int(head[2]) != size:
                raise Refusal('object-corrupt', object=oid, problem='the kind or the size is not the one the tree names')
            data = out[end + 1:end + 1 + size]
            if len(data) != size or out[end + 1 + size:end + 2 + size] != b'\n':
                raise Refusal('git-failed', command='cat-file', message='the answer ended early')
            if object_id('blob', data, len(oid)) != oid:
                raise Refusal('object-corrupt', object=oid, problem='the bytes are not the object')
            pos = end + 2 + size
            yield oid, data


def _entry(rec):
    head, tab, path = rec.partition(b'\t')
    fields = head.split()
    if not tab or len(fields) != 4 or not _HEX.fullmatch(fields[2].decode('ascii', 'replace')):
        raise Refusal('git-failed', command='ls-tree', message='an entry that the list cannot be read as')
    size = None if fields[3] == b'-' else int(fields[3]) if fields[3].isdigit() else -1
    if size == -1:
        raise Refusal('git-failed', command='ls-tree', message='an entry with a size that is not a number')
    return (path.decode('utf-8', 'surrogateescape'), fields[0].decode('ascii', 'replace'), fields[2].decode('ascii'), size)


def find_git(name):
    """The path of the git program: `name` as it is when it holds a separator, otherwise the first of that name on the path."""
    if os.sep in name or (os.altsep and os.altsep in name):
        return name
    found = shutil.which(name)
    if found is None:
        raise Refusal('git-missing', program=name[:80])
    return found


def check_version(exe, home):
    """The version of git as a tuple, or a refusal when git cannot be started or is older than the oldest that was tested."""
    try:
        p = subprocess.run([exe, '--version'], stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=_environment(home), check=False)
    except OSError as e:
        raise Refusal('git-missing', program=os.path.basename(exe)[:80], problem=type(e).__name__)
    m = _VERSION.match(p.stdout.decode('ascii', 'replace'))
    if p.returncode != 0 or not m:
        raise Refusal('git-failed', command='--version', message=_safe(p.stdout + p.stderr))
    version = tuple(int(x) if x else 0 for x in m.groups())
    if version < rules.GIT_MINIMUM:
        raise Refusal('git-too-old', found='.'.join(str(x) for x in version), needed='.'.join(str(x) for x in rules.GIT_MINIMUM))
    return version


def open_repository(path, git, home):
    """The Git for the repository at `path`: the top of a repository with a .git folder or file, a bare repository or a .git folder itself."""
    exe = find_git(git)
    check_version(exe, home)
    if not isinstance(path, str) or path == '' or '\x00' in path or not os.path.isdir(path):
        raise Refusal('not-a-repository', path=os.path.basename(str(path))[:80])
    inner = os.path.join(path, '.git')
    gitdir = inner if os.path.lexists(inner) else path
    repo = Git(exe, os.path.abspath(gitdir), home)
    rc, out, err = repo.run(['rev-parse', '--git-dir'])
    if rc != 0:
        raise Refusal('not-a-repository', path=os.path.basename(os.path.abspath(path))[:80])
    rc, out, err = repo.run(['config', '--local', '--get-regexp', r'^(extensions\.partialclone|remote\..*\.(promisor|partialclonefilter))$'])
    if rc == 0:
        raise Refusal('partial-clone', path=os.path.basename(os.path.abspath(path))[:80])
    if rc != 1:
        raise repo.failed('config', err)
    return repo
