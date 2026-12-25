"""
What the tests share: a maker of git repositories in temporary folders whose commits and tags have the same ids on every machine (the identity, the dates,
the messages and the trees are fixed, and the objects are written with the plumbing commands), a runner of the command line, and the made-up projects whose
changes between two tags are known. MIT licence.
"""
import hashlib
import io
import os
import shutil
import stat
import subprocess
import tempfile
import zlib
from contextlib import redirect_stderr, redirect_stdout

from revision_diff import api, cli

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
FIXTURES = os.path.join(HERE, 'fixtures')

# the address of the commits of the made-up repositories is written in two parts, so that no file of the repository holds an e-mail address
ADDRESS = 'tester' + chr(64) + 'example.org'
FIXED = {
    'GIT_AUTHOR_NAME': 'Tester', 'GIT_AUTHOR_EMAIL': ADDRESS, 'GIT_COMMITTER_NAME': 'Tester', 'GIT_COMMITTER_EMAIL': ADDRESS,
    'GIT_AUTHOR_DATE': '2001-02-03T04:05:06+0000', 'GIT_COMMITTER_DATE': '2001-02-03T04:05:06+0000',
}


class Exec(bytes):
    """A file with the mode 100755."""


class Link:
    """A symbolic link with this target."""

    def __init__(self, target):
        self.target = target if isinstance(target, bytes) else target.encode('utf-8')


class Gitlink:
    """A submodule: a commit of another repository."""

    def __init__(self, oid):
        self.oid = oid


def sha(data):
    return hashlib.sha256(data).hexdigest()


def file_bytes(path):
    with open(path, 'rb') as f:
        return f.read()


def environment(home):
    env = {'PATH': os.environ.get('PATH', ''), 'HOME': home, 'GIT_CONFIG_NOSYSTEM': '1', 'GIT_CONFIG_GLOBAL': os.devnull, 'LC_ALL': 'C',
           'GIT_TERMINAL_PROMPT': '0'}
    env.update(FIXED)
    return env


def nest(files):
    """A flat {path: content} as the nested folders that Repo.tree takes."""
    out = {}
    for path, content in files.items():
        node = out
        parts = path.split('/')
        for p in parts[:-1]:
            node = node.setdefault(p, {})
        node[parts[-1]] = content
    return out


class Repo:
    """A repository in a folder of its own, written with the plumbing commands, so that the same input gives the same ids on every machine."""

    def __init__(self, path=None, object_format=None, bare=False):
        self.dir = path or tempfile.mkdtemp(prefix='revision-diff-test-')
        self.home = tempfile.mkdtemp(prefix='revision-diff-home-')
        self.env = environment(self.home)
        args = ['init', '-q', '-b', 'main']
        if object_format:
            args.append('--object-format=' + object_format)
        if bare:
            args.append('--bare')
        os.makedirs(self.dir, exist_ok=True)
        self.git(*args, self.dir, cwd=None)
        self.bare = bare
        self.algorithm = hashlib.sha256 if object_format == 'sha256' else hashlib.sha1

    @property
    def gitdir(self):
        return self.dir if self.bare else os.path.join(self.dir, '.git')

    def git(self, *args, input=None, cwd='repo', check=True):
        cmd = ['git'] + list(args)
        p = subprocess.run(cmd, input=input, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=self.env, cwd=self.dir if cwd == 'repo' else cwd, check=False)
        if check and p.returncode != 0:
            raise RuntimeError('git %s failed: %s' % (' '.join(args), p.stderr.decode('utf-8', 'replace')))
        return p.stdout if check else p

    def put(self, kind, data):
        """Writes one loose object as git does and returns its id. Written here and not by a git process, so that a made-up project of many files is quick to make."""
        body = kind.encode('ascii') + b' ' + str(len(data)).encode('ascii') + b'\0' + data
        oid = self.algorithm(body).hexdigest()
        folder = os.path.join(self.gitdir, 'objects', oid[:2])
        path = os.path.join(folder, oid[2:])
        if not os.path.exists(path):
            os.makedirs(folder, exist_ok=True)
            with open(path, 'wb') as f:
                f.write(zlib.compress(body))
            os.chmod(path, 0o444)
        return oid

    def blob(self, data):
        return self.put('blob', data)

    def raw_tree(self, entries):
        """A tree with exactly these entries in this order: (mode, name as bytes, object id). Anything can be written, a name twice or a name of two points."""
        out = b''
        for mode, name, oid in entries:
            out += mode.encode('ascii') + b' ' + name + b'\0' + bytes.fromhex(oid)
        return self.put('tree', out)

    def tree(self, spec):
        """The id of the tree that the nested {name: content} describes. Content is bytes, Exec, Link, Gitlink or a dict of the same."""
        entries = []
        for name in spec:
            v = spec[name]
            key = name.encode('utf-8', 'surrogateescape') if isinstance(name, str) else name
            if isinstance(v, dict):
                entries.append(('40000', key + b'/', key, self.tree(v)))
            elif isinstance(v, Link):
                entries.append(('120000', key, key, self.blob(v.target)))
            elif isinstance(v, Gitlink):
                entries.append(('160000', key, key, v.oid))
            elif isinstance(v, Exec):
                entries.append(('100755', key, key, self.blob(bytes(v))))
            else:
                entries.append(('100644', key, key, self.blob(v if isinstance(v, bytes) else v.encode('utf-8'))))
        entries.sort(key=lambda e: e[1])
        return self.raw_tree([(m, name, oid) for m, _, name, oid in entries])

    def raw_commit(self, tree, parent=None, message='commit'):
        """A commit object written as it is, whatever the tree is: git does not look at the tree when it reads the commit."""
        stamp = '%s <%s> 981173106 +0000' % (FIXED['GIT_AUTHOR_NAME'], FIXED['GIT_AUTHOR_EMAIL'])
        text = 'tree %s\n' % tree + ('parent %s\n' % parent if parent else '') + 'author %s\ncommitter %s\n\n%s\n' % (stamp, stamp, message)
        return self.put('commit', text.encode('ascii'))

    def commit(self, tree, parent=None, message='commit'):
        return self.raw_commit(tree, parent, message)

    def snapshot(self, files, parent=None, message='commit'):
        """A commit of the flat {path: content}."""
        return self.commit(self.tree(nest(files)), parent, message)

    def set_ref(self, name, oid):
        path = os.path.join(self.gitdir, *name.split('/'))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w') as f:
            f.write(oid + '\n')

    def tag(self, name, commit, annotated=False, message='release'):
        """A tag under refs/tags/: the commit itself, or a tag object of the commit when `annotated`."""
        if annotated:
            stamp = '%s <%s> 981173106 +0000' % (FIXED['GIT_COMMITTER_NAME'], FIXED['GIT_COMMITTER_EMAIL'])
            kind = self.git('cat-file', '-t', commit).decode('ascii').strip()
            text = 'object %s\ntype %s\ntag %s\ntagger %s\n\n%s\n' % (commit, kind, name, stamp, message)
            commit = self.put('tag', text.encode('utf-8'))
        self.set_ref('refs/tags/' + name, commit)
        return commit

    def close(self):
        shutil.rmtree(self.dir, ignore_errors=True)
        shutil.rmtree(self.home, ignore_errors=True)


def two_tags(first, second, **kw):
    """A repository with the tags v1 (lightweight) and v2 (annotated) on commits of the two flat trees."""
    r = Repo(**kw)
    c1 = r.snapshot(first)
    r.tag('v1', c1)
    c2 = r.snapshot(second, c1)
    r.tag('v2', c2, annotated=True)
    return r


def diff(r, a='v1', b='v2', **kw):
    return api.diff(r.dir, a, b, **kw)


def run(argv):
    """(status, stdout, stderr) of the command line."""
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = cli.main(argv, stdout=out, stderr=err)
    return code, out.getvalue(), err.getvalue()


def refusal(fn, *args, **kw):
    """The Refusal that fn raises, or None."""
    from revision_diff.errors import Refusal
    try:
        fn(*args, **kw)
    except Refusal as e:
        return e
    return None


class Work:
    """A work folder that is removed again."""

    def __init__(self):
        self.dir = tempfile.mkdtemp(prefix='revision-diff-work-')

    def path(self, *parts):
        return os.path.join(self.dir, *parts)

    def write(self, name, data):
        path = self.path(*name.split('/'))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'wb') as f:
            f.write(data if isinstance(data, bytes) else data.encode('utf-8'))
        return path

    def close(self):
        shutil.rmtree(self.dir, ignore_errors=True)


def script(work, name, text):
    """An executable shell script in the work folder, for a git that is not git."""
    path = work.write(name, text)
    os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)
    return path


def tree_hash(folder):
    """One hash of every folder, file name and file content below `folder`, for the test that a run changes nothing in a repository."""
    h = hashlib.sha256()
    for base, dirs, names in os.walk(folder):
        dirs.sort()
        for n in sorted(names):
            p = os.path.join(base, n)
            h.update(os.path.relpath(p, folder).encode('utf-8', 'surrogateescape') + b'\0')
            if os.path.islink(p):
                h.update(os.readlink(p).encode('utf-8', 'surrogateescape'))
            else:
                h.update(file_bytes(p))
        for d in dirs:
            h.update(b'dir:' + os.path.relpath(os.path.join(base, d), folder).encode('utf-8', 'surrogateescape') + b'\0')
    return h.hexdigest()


# --- the made-up project with a known list of changes -----------------------------------------------------------------------------

V1 = {
    'pkg/__init__.py': '',
    'pkg/core.py': ('import os\nfrom pkg import util\n\n\n'
                    'def load(path):\n    if path:\n        return util.read(path)\n    return None\n\n\n'
                    'def save(path, data):\n    for x in data:\n        if x:\n            pass\n    return len(data)\n\n\n'
                    'class Store:\n    def get(self, k):\n        return k\n\n'
                    '    @property\n    def size(self):\n        return 0\n\n'
                    '    @size.setter\n    def size(self, v):\n        pass\n'),
    'pkg/util.py': ('import json\n\n\n'
                    'def read(path):\n    return json.loads(path)\n\n\n'
                    'def helper(a, b):\n    return a and b\n'),
    'pkg/old.py': 'def legacy():\n    return 1\n',
    'pkg/cyc_a.py': 'from pkg import cyc_b\n\n\ndef a():\n    return cyc_b.b()\n',
    'pkg/cyc_b.py': 'def b():\n    return 1\n',
    'scripts/run.py': 'from pkg import core\n\n\ndef main():\n    return core.load("x")\n',
}

V2 = {
    'pkg/__init__.py': '',
    'pkg/core.py': ('import os\nimport yaml\nfrom pkg import util\n\n\n'
                    'def load(path):\n    if path and os.path.exists(path):\n        return util.read(path)\n    return None\n\n\n'
                    'def dump(path, data):\n    return util.write(path, data)\n\n\n'
                    'class Store:\n    def get(self, k):\n        return k + 1\n\n'
                    '    @property\n    def size(self):\n        return 0\n'),
    'pkg/util.py': ('import json\n\n\n'
                    'def read(path):\n    return json.loads(path)\n\n\n'
                    'def write(path, data):\n    return json.dumps(data)\n'),
    'pkg/legacy_mod.py': 'def legacy():\n    return 1\n',
    'pkg/tools.py': 'def helper(a, b):\n    return a and b\n',
    'pkg/cyc_a.py': 'from pkg import cyc_b\n\n\ndef a():\n    return cyc_b.b()\n',
    'pkg/cyc_b.py': 'from pkg import cyc_a\n\n\ndef b():\n    return cyc_a.a()\n',
    'scripts/run.py': 'from pkg import core\n\n\ndef main():\n    return core.load("x")\n',
}
