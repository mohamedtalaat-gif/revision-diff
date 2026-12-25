"""
Works out, from the entries of a tree, which files code-facts would read in a checkout of it, which entries it would leave out by rule and
which it could not read, and writes the files that are read into a folder. The rules of code-facts for a folder are applied here to the list
of the tree, so that nothing is checked out and no link of the tree is ever created. MIT licence.
"""
import fnmatch
import os
import posixpath
import unicodedata

from . import report as rep
from . import rules
from .errors import Refusal

_FILE, _LINK, _SUBMODULE = 'file', 'link', 'submodule'


def matches(patterns, rel):
    """A pattern that starts with / is matched against the whole path from the root, one that holds a / against the whole path
    too, and any other against the name alone. * also matches /."""
    base = rel.rpartition('/')[2]
    for p in patterns:
        if p.startswith('/'):
            if fnmatch.fnmatchcase(rel, p[1:]):
                return True
        elif '/' in p:
            if fnmatch.fnmatchcase(rel, p):
                return True
        elif fnmatch.fnmatchcase(base, p):
            return True
    return False


def structure(entries):
    """Checks the list of the tree and returns the set of its folders. A path with a part that is empty, a point or two points, a mode that git does not
    write, a path twice and a name that is both a file and a folder are refused: none of them is repaired."""
    paths = set()
    for path, mode, oid, size in entries:
        if mode not in rules.MODES:
            raise Refusal('tree-malformed', problem='a mode that git does not write', mode=mode[:12])
        if any(part in ('', '.', '..') for part in path.split('/')):
            raise Refusal('path-leaves-tree', path=path.encode('ascii', 'backslashreplace').decode('ascii')[:80])
        if path in paths:
            raise Refusal('tree-malformed', problem='a path that is listed twice', path=path.encode('ascii', 'backslashreplace').decode('ascii')[:80])
        paths.add(path)
    dirs = set()
    for path in paths:
        parent = path.rpartition('/')[0]
        while parent and parent not in dirs:
            dirs.add(parent)
            parent = parent.rpartition('/')[0]
    both = paths & dirs
    if both:
        raise Refusal('tree-malformed', problem='a name that is both a file and a folder', path=min(both, key=rep.key).encode('ascii', 'backslashreplace').decode('ascii')[:80])
    return dirs


def link_oids(entries):
    """The links whose targets have to be read: those that are not named like a Python file (they are skipped without a look) and are short."""
    out = {}
    for path, mode, oid, size in entries:
        if rules.MODES[mode] == _LINK and not path.endswith('.py') and size <= rules.LIMITS['max_link_bytes']:
            out[oid] = size
    return sorted(out.items())


def _normal(part):
    return unicodedata.normalize('NFD', part).casefold()


def _is_text(path):
    try:
        path.encode('utf-8')
    except UnicodeEncodeError:
        return False
    return True


def _link_leads_to_folder(path, targets, links, folders):
    """True when the link at `path` names, by the text of its target alone, a folder of the tree. A target that is absolute or leaves the tree is not."""
    seen = 0
    while seen < 8:
        data = targets.get(links.get(path))
        if data is None or b'\0' in data:
            return False
        target = data.decode('utf-8', 'surrogateescape')
        if target.startswith('/') or target == '':
            return False
        joined = posixpath.normpath(posixpath.join(posixpath.dirname(path), target))
        if joined == '..' or joined.startswith('../'):
            return False
        if joined == '.' or joined in folders:
            return True
        if joined not in links:
            return False
        path = joined
        seen += 1
    return False


def plan(entries, folders, exclude, max_bytes, targets):
    """
    What a read of the tree is. Returns {'read': [(path, object id, size)], 'unread': [{'path', 'reason'}], 'excluded': {reason: n},
    'listed': the paths of the entries that name a Python file or a folder that was left unread}. `targets` holds the bytes of the targets
    of the links by object id.
    """
    lim = rules.LIMITS
    kinds = {path: (rules.MODES[mode], oid, size) for path, mode, oid, size in entries}
    submodules = {path for path, v in kinds.items() if v[0] == _SUBMODULE}
    links = {path: v[1] for path, v in kinds.items() if v[0] == _LINK}
    all_folders = folders | submodules
    venv = set()
    for path in list(kinds) + list(folders):
        if path.rpartition('/')[2] == 'pyvenv.cfg':
            venv.add(path.rpartition('/')[0])
    excluded = {r: 0 for r in rules.EXCLUDE_REASONS}
    unread = []
    entered = {'': True}

    def is_entered(folder):
        """Whether a walk of a checkout enters the folder: every folder above it is entered and none is left out by rule or too deep. Counts a folder that is left out once."""
        if folder in entered:
            return entered[folder]
        parent = folder.rpartition('/')[0]
        if not is_entered(parent):
            entered[folder] = False
            return False
        name = folder.rpartition('/')[2]
        if name in rules.EXCLUDED_DIRS:
            excluded['named-folder'] += 1
            ok = False
        elif matches(exclude, folder):
            excluded['user-pattern'] += 1
            ok = False
        elif folder in venv:
            excluded['virtual-environment'] += 1
            ok = False
        elif len(folder.split('/')) > lim['max_path_depth']:
            unread.append({'path': folder, 'reason': 'path-too-deep'})
            ok = False
        else:
            ok = True
        entered[folder] = ok
        return ok

    # Folders are visited in a fixed order, so that what is counted does not depend on the order of the list.
    for folder in sorted(all_folders, key=rep.key):
        is_entered(folder)
    for path in sorted(submodules, key=rep.key):
        if entered[path]:
            unread.append({'path': path, 'reason': 'submodule'})
    candidates = []
    total = 0
    count = 0
    for path in sorted(kinds, key=rep.key):
        kind, oid, size = kinds[path]
        if kind == _SUBMODULE:
            continue
        folder = path.rpartition('/')[0]
        if not is_entered(folder):
            continue
        is_py = path.endswith('.py')
        if kind == _LINK:
            if is_py or _link_leads_to_folder(path, targets, links, all_folders):
                unread.append({'path': path, 'reason': 'symlink'})
            continue
        if not is_py:
            continue
        if matches(exclude, path):
            excluded['user-pattern'] += 1
            continue
        if size > max_bytes:
            unread.append({'path': path, 'reason': 'too-large'})
            continue
        total += size
        count += 1
        if count > lim['max_files']:
            raise Refusal('too-many-files', limit=lim['max_files'])
        if total > lim['max_total_bytes']:
            raise Refusal('tree-too-large', limit=lim['max_total_bytes'], what='bytes')
        candidates.append((path, oid, size))
    good = []
    for path, oid, size in candidates:
        parts = path.split('/')
        if not _is_text(path):
            unread.append({'path': path, 'reason': 'name-not-text'})
        elif len(path.encode('utf-8')) > lim['max_path_bytes'] or any(len(p.encode('utf-8')) > lim['max_component_bytes'] for p in parts):
            unread.append({'path': path, 'reason': 'name-too-long'})
        else:
            good.append((path, oid, size))
    spelling = {}
    for path, oid, size in good:
        parts = path.split('/')
        for i in range(1, len(parts) + 1):
            real = '/'.join(parts[:i])
            spelling.setdefault('/'.join(_normal(p) for p in parts[:i]), set()).add(real)
    read = []
    for path, oid, size in good:
        parts = path.split('/')
        clash = any(len(spelling['/'.join(_normal(p) for p in parts[:i])]) > 1 for i in range(1, len(parts) + 1))
        if clash:
            unread.append({'path': path, 'reason': 'name-collision'})
        else:
            read.append((path, oid, size))
    unread.sort(key=lambda u: (rep.key(u['path']), u['reason']))
    return {'read': read, 'unread': unread, 'excluded': excluded}


def source_roots(roots):
    """The source roots as written inside the tree (parts joined with /, '.' for the whole tree). Refuses a root that is absolute or leaves the tree."""
    clean = []
    for r in roots:
        if not isinstance(r, str) or r == '' or os.path.isabs(r) or '\x00' in r:
            raise Refusal('source-root-outside', source_root=str(r)[:80])
        parts = [p for p in r.replace('\\', '/').split('/') if p not in ('', '.')]
        if '..' in parts:
            raise Refusal('source-root-outside', source_root=r[:80])
        norm = '/'.join(parts) or '.'
        if norm not in clean:
            clean.append(norm)
    return clean


def check_source_roots(roots, entries, folders, end):
    """Refuses a source root that is not a folder of the tree at this end: a file, a link or a submodule, or nothing."""
    kinds = {path: rules.MODES[mode] for path, mode, oid, size in entries}
    for r in roots:
        if r == '.':
            continue
        if r in folders:
            continue
        if kinds.get(r) is None:
            raise Refusal('source-root-missing', source_root=r[:80], end=end)
        raise Refusal('source-root-not-folder', source_root=r[:80], end=end, kind=kinds[r])


def write(destination, files, blobs):
    """Writes the files that were read below `destination`. `blobs` yields (object id, bytes) for the object ids of `files`, each once. A name is made from
    parts that were checked, and nothing but a regular file is created."""
    by_oid = {}
    for path, oid, size in files:
        by_oid.setdefault(oid, []).append(path)
    for oid, data in blobs:
        for path in by_oid[oid]:
            target = os.path.join(destination, *path.split('/'))
            try:
                os.makedirs(os.path.dirname(target), exist_ok=True)
                with open(target, 'xb') as f:
                    f.write(data)
            except OSError as e:
                raise Refusal('workdir-failed', problem=type(e).__name__)


def make_roots(destination, roots):
    """The folders that the source roots name, made when no file of them was written, so that code-facts finds them."""
    for r in roots:
        if r != '.':
            try:
                os.makedirs(os.path.join(destination, *r.split('/')), exist_ok=True)
            except OSError as e:
                raise Refusal('workdir-failed', problem=type(e).__name__)
