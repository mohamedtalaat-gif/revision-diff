"""
The fixed values of revision-diff: the version, the limits, the definition of every number that a report holds, the closed lists of
reasons and of codes, and the lines that every report says it does not check. Everything here that decides what a report holds is
part of the hash of the rules that every report carries. MIT licence.
"""

VERSION = '1.0.0'

TOOL = 'revision-diff'

# The version of code-facts that reads each tree. A report made with another version is refused, because the facts of another version
# are not the facts that these definitions were written and tested against.
FACTS_VERSION = '1.0.1'

# The oldest git that I tested the commands with. An older one is refused and not tried.
GIT_MINIMUM = (2, 30, 0)

QUANTITY = {
    'revision': (
        'The commit that a tag names. Only a name under refs/tags/ is a tag here, never a branch and never a hash. A lightweight tag names '
        'the commit itself; an annotated tag names a tag object, which is followed through any number of tag objects to what they '
        'point at, and that has to be a commit. The files of a revision are those of the tree of that commit, read from the object '
        'store as they are stored: nothing is checked out, no attribute, filter or line-ending conversion is applied, no replacement '
        'object is used, and nothing in the tree is run.'),
    'file': (
        'An entry of the tree whose name ends in .py, found by the rules of code-facts for a folder (a folder named in its list of '
        'folders that are never entered, a folder that holds an entry named pyvenv.cfg and anything that matches an --exclude pattern '
        'is left out and counted), applied to the tree and not to a checkout. A file that is read has the SHA-256 of its bytes. An entry '
        'that cannot be read is listed with its reason and makes the verdict incomplete.'),
    'unread': (
        'An entry that the rules of a file name and that was not read: a link named like a Python file or a link to a folder of the '
        'tree (symlink), a submodule (submodule), a file larger than --max-bytes (too-large), a name that is not text (name-not-text), '
        'two names that a case-insensitive file system with normalised names would make one (name-collision), a name longer than 255 '
        'bytes or a path longer than 700 bytes (name-too-long). A file that was read and does not parse is listed with the code of '
        'code-facts. A link is never followed, a submodule is never fetched and nothing is repaired.'),
    'comparison': (
        'The two trees are compared, not the commits between them. A path is compared only when it is read and parsed at both ends, or '
        'when it is read at one end and has no entry at the other. A path that has an entry at both ends and is not parsed at both is '
        'not compared, and every row that names it (as holder, importer, caller, target or member of a cycle) is left out of the '
        'comparison and counted.'),
    'rename': (
        'A file that is read at the first tag and has no entry at the second, and a file that is read at the second tag and has no entry '
        'at the first, with the same SHA-256, when exactly one file of each kind has these bytes. A file that moved and changed is a '
        'file removed and a file added. Several files with the same bytes on either side are listed as a group and not paired. The '
        'definitions, imports and calls of a renamed file are compared under its new path, as if it had not moved.'),
    'definition': (
        'A function or a class of code-facts. It is matched across the two revisions by its path, its kind, its qualified name and its '
        'number among the definitions of that path, kind and name in the order of their lines (so that a property and its setter, which '
        'have one name, are matched one to one). Nothing is matched by likeness. Present at one end only: added or removed. Present at '
        'both: changed when its complexity, nesting, decorators (as code-facts lists them), async flag (functions), bases (classes) or text differ. '
        'The text of a definition is its lines from the line of its def or class keyword to its last line, with line breaks read as '
        'LF, and the SHA-256 of that; the decorators are not part of it.'),
    'move': (
        'A definition removed from one path and a definition added to another with the same kind, the same qualified name and the same '
        'text, when exactly one of each has that kind, name and text. Renamed within a file, or moved with a changed text, it is one '
        'removed and one added.'),
    'edge': (
        'An edge of code-facts: a pair of importing and imported file. Edges are matched by that pair (with the first path read under '
        'its new name when the file was renamed). Present at one end only: added or removed. Present at both: changed when the set of '
        'kinds of the statements that make it, or its relation (explicit or implicit), differs. The number of statements is not a '
        'change.'),
    'external': (
        'The first part of the module named by an import of level 0, or by a call of __import__ or importlib.import_module whose first argument is a string written in the call (as code-facts counts them), when no file of the tree has a module name that starts with it. '
        'Whether it belongs to the standard library or is installed is not decided. Added or removed when a name is outside at one end '
        'and not named at all at the other; changed when the kinds of the imports that name it differ.'),
    'call': (
        'The calls of code-facts, grouped by the path of the caller, the qualified name of the caller and the text of the callee. The '
        'outcome of a call is the tier and the definition it was resolved to, or the one reason it was left open. A group is added or '
        'removed when it is at one end only, and changed when its outcomes, counted by outcome, differ. The line of a call is not part '
        'of the group.'),
    'cycle': (
        'A set of two or more files in which every file reaches every other through edges that have a statement of kind module, '
        '(strongly connected component of that graph). Cycles are matched by the exact set of their files, the first set read under '
        'the new names of renamed files. A cycle that has a file of a path that is not compared is left out and counted.'),
    'verdict': (
        'complete when every file of both trees was read and parsed and every path that has an entry at both ends is compared; '
        'incomplete when anything was not read, did not parse or was not compared. The comparison is made either way.'),
}

LIMITS = {
    'max_files': 50000,
    'max_total_bytes': 1000000000,
    'max_entries': 2000000,
    'max_tag_bytes': 255,
    'max_source_roots': 8,
    'max_excludes': 64,
    'max_pattern_length': 200,
    'min_file_bytes': 1000,
    'max_file_bytes': 50000000,
    'max_component_bytes': 255,
    'max_path_bytes': 700,
    'max_link_bytes': 4096,
    'max_batch_bytes': 32000000,
    'max_path_depth': 400,
}

DEFAULTS = {
    'source_roots': ['.'],
    'exclude': [],
    'max_bytes': 5000000,
}

# The folders that code-facts never enters, and the reasons for which it leaves something out. They are written here again, and the
# tests hold them against code-facts, because the tree is read by these rules here before code-facts sees a folder.
EXCLUDED_DIRS = ('.git', '.hg', '.svn', '__pycache__', '.mypy_cache', '.pytest_cache', '.ruff_cache', '.tox', '.nox', '.eggs',
                 '.ipynb_checkpoints', 'node_modules')
EXCLUDE_REASONS = ('named-folder', 'virtual-environment', 'user-pattern')

# Why an entry was not read at an end. The first six are found here, the others are the reasons of code-facts for a file that it could
# not open. Any of them makes the verdict incomplete.
UNREAD_REASONS = ('symlink', 'submodule', 'too-large', 'name-not-text', 'name-collision', 'name-too-long', 'not-regular', 'unreadable',
                  'unreadable-folder', 'path-too-deep')

# The modes of an entry of a tree that git writes.
MODES = {'100644': 'file', '100755': 'file', '120000': 'link', '160000': 'submodule'}

STATES = ('parsed', 'unparsed', 'unread', 'absent')

DEFINITION_FIELDS = ('complexity', 'nesting', 'decorators', 'async', 'bases', 'text')

TAG_KINDS = ('lightweight', 'annotated')

VERDICTS = ('complete', 'incomplete')

# The closed list of the codes with which a run is refused.
CODES = {
    'git-missing': 'git could not be started',
    'git-too-old': 'the git that was found is older than the oldest that was tested',
    'git-failed': 'git ended with an error that no other code names',
    'not-a-repository': 'the folder is not the top of a repository, a bare repository or a .git folder',
    'partial-clone': 'the repository is a partial clone: objects may be missing, and nothing is fetched',
    'bad-tag-name': 'a tag name is empty, too long or holds a control character',
    'tag-unknown': 'there is no tag of that name under refs/tags/',
    'tag-not-commit': 'the tag does not lead to a commit',
    'object-missing': 'an object that the tag leads to is not in the repository (a shallow or partial clone, or a damaged one)',
    'object-corrupt': 'the bytes of an object are not the object that its name says',
    'tree-malformed': 'the tree has an entry that git does not write or cannot read: a mode that is not known, a path twice, a name that is both a file and a folder, or a name that is empty',
    'path-leaves-tree': 'the tree has an entry whose path has a part that is empty, a point or two points',
    'too-many-files': 'the tree has more files than the limit',
    'tree-too-large': 'the tree has more entries or more bytes of files than the limit',
    'no-python-files': 'no Python file was read at one end',
    'facts-version': 'the code-facts that is installed is not the version that this tool was written against',
    'facts-refused': 'code-facts refused to read a tree; its code is given',
    'bad-option': 'an option has a value that is not allowed',
    'too-many-options': 'more source roots or patterns than the limit',
    'source-root-outside': 'a source root is absolute or leaves the tree',
    'source-root-missing': 'a source root is not a folder of the tree at one end',
    'source-root-not-folder': 'a source root is a submodule, a link or a file at one end',
    'workdir-failed': 'a temporary folder or a file in it could not be written',
    'output-unwritable': 'the output file cannot be written or lies inside the git folder of the repository',
}

NOT_CHECKED = [
    {'item': 'the commits between the two tags', 'status': 'not read; the two trees are compared and the history that leads from one to the other is not looked at'},
    {'item': 'a file that moved and changed, a copy, a split of a file', 'status': 'not matched; reported as files removed and added, whatever the likeness of their text'},
    {'item': 'a definition renamed in its file, or moved with a changed text', 'status': 'not matched; reported as one removed and one added'},
    {'item': 'a class defined more than once under one qualified name in a file (in both branches of a conditional, for example)', 'status': 'one row, as code-facts lists it, and which of the definitions it is, is the choice of code-facts; the others are not compared. A function defined more than once under one name is listed each time and matched by its place among them in the file'},
    {'item': 'a claims file', 'status': 'not read at either tag; claims-ledger checks one revision at a time'},
    {'item': 'what code-facts does not check, for each of the two trees', 'status': 'carried over unchanged; its own list for the version in the provenance holds here'},
    {'item': 'attributes, filters, line-ending conversion, large-file pointers, and files whose name does not end in .py', 'status': 'not applied and not read; the blobs are taken as stored'},
    {'item': 'a link whose target is not a folder of the tree', 'status': 'not followed and not counted, because what it points to is not in the tree'},
    {'item': 'the signature of a tag', 'status': 'not verified; a signed tag is read as any annotated tag'},
    {'item': 'that a tag marks what was released', 'status': 'not checked; the tool compares the trees that the tags name'},
]
