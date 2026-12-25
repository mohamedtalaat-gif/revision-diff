# revision-diff

revision-diff says what changed in the Python code of a git repository between two tags. It reads the two trees out of the object store, reads each of them with [code-facts](https://github.com/mohamedtalaat-gif/code-facts) 1.0.1, and compares the two reports. It lists the files that were added, removed, renamed or changed; the functions and classes that were added, removed, moved or changed, with their complexity; the imports between files and from outside the tree; the calls, with the reason for each call that stays open; the cycles at module scope; and what could not be read at either end. Nothing is checked out, nothing is written into the repository, and nothing that the repository holds is run.

A report ends in one of two verdicts. `complete` means that every Python file of both trees was read and parsed and that every path that exists at both ends was compared. `incomplete` means that something was not read, did not parse or was not compared; the report still holds the comparison, and it counts and names what is missing. The command ends with status 0, 1 or 2 accordingly, and 2 means that the run was refused.

## What it needs

- Python 3.10 or later.
- git 2.30 or later, at run time. The tool starts the program `git` (or the program that `--git` names) and asks it for the objects of the repository. Without it, or with an older one, the run is refused with `git-missing` or `git-too-old` and nothing is tried. The tests need git too, and make their own commits with a fixed identity and fixed dates.
- code-facts 1.0.1, which is installed with the tool from its public repository. Another version is refused with `facts-version`, because the definitions below were written and tested against this one.

## Install and run

```bash
python -m pip install "revision-diff @ git+https://github.com/mohamedtalaat-gif/revision-diff@1.0.0"
revision-diff PATH/TO/REPOSITORY FROM-TAG TO-TAG
python -m revision_diff PATH/TO/REPOSITORY FROM-TAG TO-TAG --json
```

`PATH/TO/REPOSITORY` is the top of a repository, a bare repository or a `.git` folder. The two tags are names under `refs/tags/`; a branch name or a hash is not a tag and is refused. From Python:

```python
from revision_diff import api

report = api.diff("PATH/TO/REPOSITORY", "v1", "v2")
print(report["verdict"])
s = report["summary"]["files"]
print("%d renamed, %d changed" % (s["renamed"], s["changed"]))
```

| status | meaning |
| --- | --- |
| 0 | the report is complete |
| 1 | the report is incomplete: something was not read, did not parse or was not compared |
| 2 | the run was refused, or the command was wrong; nothing is written to the output file |

### An example

The example is a made-up repository of seven files with two tags, `v1` (lightweight) and `v2` (annotated), that the tests build with a fixed identity and fixed dates, so that the commit and tree ids below are the same on every machine. One file was renamed, one added, three changed, one function moved from one file to another, and an import cycle was introduced.

```text
v1..v2: complete
  from v1 (lightweight tag, commit d2b316b82cf8, tree ca45da22e782)
  to v2 (annotated tag, commit bd56d923e8a1, tree 5d0081a964f0)
  files: 1 added, 0 removed, 1 renamed, 3 changed, 3 unchanged
  definitions: 2 added, 2 removed, 1 moved, 4 changed, 5 unchanged
  edges between files: 1 added, 0 removed, 0 changed, 4 unchanged
  modules outside the tree: 1 added, 0 removed, 0 changed
  calls: 4 groups added, 1 removed, 0 changed, 4 unchanged
  cycles at module scope: 0 before, 1 after, 1 introduced, 0 resolved
  from: 7 files, 11 functions, complexity 15 in all, 1 class, 5 imports
  to: 8 files, 11 functions, complexity 14 in all, 1 class, 7 imports
  renamed: pkg/old.py -> pkg/legacy_mod.py
  added file: pkg/tools.py
  added: function pkg/core.py dump
  added: function pkg/util.py write
  removed: function pkg/core.py Store.size
  removed: function pkg/core.py save
  moved: function helper: pkg/util.py -> pkg/tools.py
  changed: class pkg/core.py Store: text
  changed: function pkg/core.py Store.get: text
  changed: function pkg/core.py load: complexity 2 -> 3, text
  changed: function pkg/cyc_b.py b: text
  edge added: pkg/cyc_b.py -> pkg/cyc_a.py kinds module
  outside added: yaml (module)
  cycle introduced: pkg/cyc_a.py, pkg/cyc_b.py
  input 9f7bae046dfae0f908b399dfc01492719313e83d140d72bed160d397d33af7c5
  not checked: 10 lines, as in the list of what the diff does not say
```

## What the numbers are

Every number of a report has a definition, and the definition is the text of `revision_diff/rules.py` that the report is hashed with. A test checks that the text below is that text.

**Revision.** The commit that a tag names. Only a name under refs/tags/ is a tag here, never a branch and never a hash. A lightweight tag names the commit itself; an annotated tag names a tag object, which is followed through any number of tag objects to what they point at, and that has to be a commit. The files of a revision are those of the tree of that commit, read from the object store as they are stored: nothing is checked out, no attribute, filter or line-ending conversion is applied, no replacement object is used, and nothing in the tree is run.

**File.** An entry of the tree whose name ends in .py, found by the rules of code-facts for a folder (a folder named in its list of folders that are never entered, a folder that holds an entry named pyvenv.cfg and anything that matches an --exclude pattern is left out and counted), applied to the tree and not to a checkout. A file that is read has the SHA-256 of its bytes. An entry that cannot be read is listed with its reason and makes the verdict incomplete.

**Unread.** An entry that the rules of a file name and that was not read: a link named like a Python file or a link to a folder of the tree (symlink), a submodule (submodule), a file larger than --max-bytes (too-large), a name that is not text (name-not-text), two names that a case-insensitive file system with normalised names would make one (name-collision), a name longer than 255 bytes or a path longer than 700 bytes (name-too-long). A file that was read and does not parse is listed with the code of code-facts. A link is never followed, a submodule is never fetched and nothing is repaired.

**Comparison.** The two trees are compared, not the commits between them. A path is compared only when it is read and parsed at both ends, or when it is read at one end and has no entry at the other. A path that has an entry at both ends and is not parsed at both is not compared, and every row that names it (as holder, importer, caller, target or member of a cycle) is left out of the comparison and counted.

**Rename.** A file that is read at the first tag and has no entry at the second, and a file that is read at the second tag and has no entry at the first, with the same SHA-256, when exactly one file of each kind has these bytes. A file that moved and changed is a file removed and a file added. Several files with the same bytes on either side are listed as a group and not paired. The definitions, imports and calls of a renamed file are compared under its new path, as if it had not moved.

**Definition.** A function or a class of code-facts. It is matched across the two revisions by its path, its kind, its qualified name and its number among the definitions of that path, kind and name in the order of their lines (so that a property and its setter, which have one name, are matched one to one). Nothing is matched by likeness. Present at one end only: added or removed. Present at both: changed when its complexity, nesting, decorators (as code-facts lists them), async flag (functions), bases (classes) or text differ. The text of a definition is its lines from the line of its def or class keyword to its last line, with line breaks read as LF, and the SHA-256 of that; the decorators are not part of it.

**Move.** A definition removed from one path and a definition added to another with the same kind, the same qualified name and the same text, when exactly one of each has that kind, name and text. Renamed within a file, or moved with a changed text, it is one removed and one added.

**Edge.** An edge of code-facts: a pair of importing and imported file. Edges are matched by that pair (with the first path read under its new name when the file was renamed). Present at one end only: added or removed. Present at both: changed when the set of kinds of the statements that make it, or its relation (explicit or implicit), differs. The number of statements is not a change.

**External name.** The first part of the module named by an import of level 0, or by a call of __import__ or importlib.import_module whose first argument is a string written in the call (as code-facts counts them), when no file of the tree has a module name that starts with it. Whether it belongs to the standard library or is installed is not decided. Added or removed when a name is outside at one end and not named at all at the other; changed when the kinds of the imports that name it differ.

**Call.** The calls of code-facts, grouped by the path of the caller, the qualified name of the caller and the text of the callee. The outcome of a call is the tier and the definition it was resolved to, or the one reason it was left open. A group is added or removed when it is at one end only, and changed when its outcomes, counted by outcome, differ. The line of a call is not part of the group.

**Cycle.** A set of two or more files in which every file reaches every other through edges that have a statement of kind module, (strongly connected component of that graph). Cycles are matched by the exact set of their files, the first set read under the new names of renamed files. A cycle that has a file of a path that is not compared is left out and counted.

**Verdict.** complete when every file of both trees was read and parsed and every path that has an entry at both ends is compared; incomplete when anything was not read, did not parse or was not compared. The comparison is made either way.

## Options

| option | meaning |
| --- | --- |
| `--source-root DIR` | a folder of the tree from which imports are written; repeatable, at most 8; the default is the top of the tree |
| `--exclude PATTERN` | leave out the files and folders that match, as code-facts does; repeatable, at most 64, each at most 200 characters |
| `--max-bytes N` | a Python file larger than this is not read (default 5000000, from 1000 to 50000000) |
| `--git PROGRAM` | the git program to run (default git) |
| `--out FILE` | write the report here as JSON, with a line break at the end; refused inside the git folder of the repository |
| `--json` | print the report as JSON instead of the text |
| `--version` | print the name and the version |

## What is refused

A run is refused, and not repaired, when it cannot be carried out as defined. The code is one of a closed list, the values that were found are printed with it, and the status is 2.

| code | meaning |
| --- | --- |
| `git-missing` | git could not be started |
| `git-too-old` | the git that was found is older than the oldest that was tested |
| `git-failed` | git ended with an error that no other code names |
| `not-a-repository` | the folder is not the top of a repository, a bare repository or a .git folder |
| `partial-clone` | the repository is a partial clone: objects may be missing, and nothing is fetched |
| `bad-tag-name` | a tag name is empty, too long or holds a control character |
| `tag-unknown` | there is no tag of that name under refs/tags/ |
| `tag-not-commit` | the tag does not lead to a commit |
| `object-missing` | an object that the tag leads to is not in the repository (a shallow or partial clone, or a damaged one) |
| `object-corrupt` | the bytes of an object are not the object that its name says |
| `tree-malformed` | the tree has an entry that git does not write or cannot read: a mode that is not known, a path twice, a name that is both a file and a folder, or a name that is empty |
| `path-leaves-tree` | the tree has an entry whose path has a part that is empty, a point or two points |
| `too-many-files` | the tree has more files than the limit |
| `tree-too-large` | the tree has more entries or more bytes of files than the limit |
| `no-python-files` | no Python file was read at one end |
| `facts-version` | the code-facts that is installed is not the version that this tool was written against |
| `facts-refused` | code-facts refused to read a tree; its code is given |
| `bad-option` | an option has a value that is not allowed |
| `too-many-options` | more source roots or patterns than the limit |
| `source-root-outside` | a source root is absolute or leaves the tree |
| `source-root-missing` | a source root is not a folder of the tree at one end |
| `source-root-not-folder` | a source root is a submodule, a link or a file at one end |
| `workdir-failed` | a temporary folder or a file in it could not be written |
| `output-unwritable` | the output file cannot be written or lies inside the git folder of the repository |

## What is not read

A file that is named by the rules and is not read is counted, listed with one of these reasons, and makes the verdict incomplete. A file that is read and does not parse is listed with the code of code-facts and its line, and has the same effect.

| reason | meaning |
| --- | --- |
| `symlink` | a link named like a Python file, or a link whose target text names a folder of the tree; it is not followed |
| `submodule` | a submodule: its commit is not in this repository and is never fetched |
| `too-large` | a Python file larger than --max-bytes |
| `name-not-text` | a name whose bytes are not UTF-8 |
| `name-collision` | two names that a case-insensitive file system with normalised names would make one; neither is read |
| `name-too-long` | a name longer than 255 bytes or a path longer than 700 bytes |
| `not-regular` | an entry that code-facts finds to be something other than a regular file |
| `unreadable` | a file that code-facts could not open |
| `unreadable-folder` | a folder that code-facts could not list |
| `path-too-deep` | a folder below the depth that code-facts enters |

A folder that is left out by rule (a folder that code-facts never enters, a folder with a `pyvenv.cfg`, or a match of `--exclude`) is counted by reason (`named-folder`, `virtual-environment`, `user-pattern`) and does not change the verdict.

## What the diff does not say

Every report carries this list in its `not_checked` field, and the text output prints it. In addition:

- The commits between the two tags: not read; the two trees are compared and the history that leads from one to the other is not looked at.
- A file that moved and changed, a copy, a split of a file: not matched; reported as files removed and added, whatever the likeness of their text.
- A definition renamed in its file, or moved with a changed text: not matched; reported as one removed and one added.
- A class defined more than once under one qualified name in a file (in both branches of a conditional, for example): one row, as code-facts lists it, and which of the definitions it is, is the choice of code-facts; the others are not compared. A function defined more than once under one name is listed each time and matched by its place among them in the file.
- A claims file: not read at either tag; claims-ledger checks one revision at a time.
- What code-facts does not check, for each of the two trees: carried over unchanged; its own list for the version in the provenance holds here.
- Attributes, filters, line-ending conversion, large-file pointers, and files whose name does not end in .py: not applied and not read; the blobs are taken as stored.
- A link whose target is not a folder of the tree: not followed and not counted, because what it points to is not in the tree.
- The signature of a tag: not verified; a signed tag is read as any annotated tag.
- That a tag marks what was released: not checked; the tool compares the trees that the tags name.
- It reads the trees and not the history. A file that was changed and changed back, the order of the commits and who made a change are not in the report.
- It does not judge a change. Complexity, nesting, edges and calls are the numbers of code-facts, and whether a change is wanted, safe or large is for the reader.
- It reads files whose name ends in `.py` and nothing else: no notebook, no other language, no configuration file.
- The grammar is the one of the Python that runs the tool, and the report names it. A file with newer syntax is listed as not parsed, and the verdict is incomplete; the same two tags can give another list under another interpreter.
- Calls are the calls that code-facts resolves, and the reasons for the others are its reasons. A call that code-facts leaves open is not resolved here.
- An import by a string counts only as code-facts counts it: a call of `__import__` or `importlib.import_module` whose first argument is a string written in the call.
- A shallow clone, a partial clone or a repository with a missing object is refused, and the tool does not fetch.

## Limits

A tree or an option beyond a limit is refused and not cut.

| limit | value | counts |
| --- | --- | --- |
| `max_files` | 50000 | Python files read at one end |
| `max_total_bytes` | 1000000000 | bytes of the Python files read at one end |
| `max_entries` | 2000000 | entries of a tree |
| `max_tag_bytes` | 255 | bytes of a tag name |
| `max_source_roots` | 8 | source roots |
| `max_excludes` | 64 | exclude patterns |
| `max_pattern_length` | 200 | characters of a pattern |
| `min_file_bytes` | 1000 | the smallest value of --max-bytes |
| `max_file_bytes` | 50000000 | the largest value of --max-bytes |
| `max_component_bytes` | 255 | bytes of one part of a path |
| `max_path_bytes` | 700 | bytes of a path |
| `max_link_bytes` | 4096 | bytes of the target of a link that is read |
| `max_batch_bytes` | 32000000 | bytes of blobs asked for in one call of git |
| `max_path_depth` | 400 | folders deep that code-facts enters |

## Provenance

Every report carries `provenance`: the version of the tool, the SHA-256 of its rules (everything above that decides what a report holds), the version of code-facts and the SHA-256 of its rules, the SHA-256 of the input, and the parameters. The input is the list of the files that were read at each end with the SHA-256 of their bytes, and the list of what was not read with its reasons. The date, the platform, the folder of the repository and the ids of the commits are left out of the hash on purpose, so that the same two trees give the same hash on any machine, whatever the dates and the authors of the commits are. The bytes of the JSON report are the same for the same input.

## Measured

### Tests

There are 468 tests. `scripts/check_test_count.py` counts the test functions in the source, runs them, and fails when the number declared, the number run and the number passed are not the same, when a test is skipped, or when the count is below a floor that I raise with the tests; the workflow runs it and prints the line "N tests declared, N run, N passed". The tests build their own repositories in temporary folders, with a fixed identity and fixed dates, and do not depend on the history of the checkout they run in.

- **Known changes.** Two made-up commits with a list of changes that was written by hand before the first run: the files, the definitions, the edges, the calls, the cycle and the totals have to be exactly that list.
- **Independent readers.** The files of each tag as `git archive` writes them, the changed files and the renames as `git diff-tree` finds them, and the definitions of every file by the `ast` module of the interpreter, with their lines and the hash of their text, are held against the report for the made-up projects, for twenty random projects and for a slice of the standard library of the running interpreter that is changed by a seeded list of edits (files removed, renamed, touched, definitions deleted and moved).
- **Invariance.** The same bytes come out when the repository is in another folder, when the program runs in another folder, with another folder for temporary files, with a relative path, with the objects packed, after `gc`, in a clone, a bare clone and a clone over `file://`, with other settings of git in the repository (`core.autocrlf`, attributes, a filter that is named and not run), with a different environment (locale, time zone, `GIT_*` variables, `PYTHONHASHSEED`), with other authors, dates and messages of the commits, with commits between the tags, in a repository of the other object format (SHA-256), from four threads and four processes at once, and when the files were made in another order. A change of line breaks alone changes every file and no definition.
- **Hostile repositories.** Links that point out of the tree, huge files (a blob of 60 MB that is never asked for), a tree of 50001 files, names that are not UTF-8, names that are empty or are `.` or `..`, names that look like options or hold control characters, names that differ only in case or in the form of their letters, names and paths at and over the limits, trees 400 folders deep, submodules, files that do not parse, a tree entry that names a blob as a folder, a corrupt object, a missing object, a shallow clone, a partial clone, replacement objects, and code that would write a file if it were run (it is never run).
- **Random projects.** 80 random projects built from a model that knows the answer (functions and classes added, removed, moved, renamed, edited, touched, files renamed), each held against the model, the reverse comparison and the same tag twice.

### Faults

To see whether the tests would notice a slip in the source, `scripts/fault_exercise.py` puts one fault at a time into a copy of the package and runs the tests on the copy. There are 372 faults: 266 made by a script from 8 operators (a comparison turned round, `and` and `or` exchanged, a `not` taken out, the test of an `if`, `elif`, `while` or conditional expression inverted, a whole number one larger, `True` and `False` exchanged, `+` and `-` exchanged, a `continue` or `break` replaced by `pass`) at every third place where one occurs, and 106 written by hand (a name taken from the other end, an order changed, a step left out, a limit moved). A fault that no test sees is either answered by a new test or listed in `EQUIVALENT` in the script with the test that holds why the change cannot be seen. A fault that makes a loop run for ever ends at the time limit of the script and is counted apart. The tests of the budgets, of this README and of the script itself are left out of the copies.

| python | caught | ended by the time limit | equivalent | survived |
| --- | --- | --- | --- | --- |
| 3.10 | 361 | 1 | 10 | 0 |
| 3.12 | 361 | 1 | 10 | 0 |
| 3.13 | 361 | 1 | 10 | 0 |

### Cross checks

`scripts/cross_check.py` writes two sets of Python files into a temporary repository as two commits with a tag each, lets the tool read the tags, and holds the report against readers that share no code with it: `git archive`, `git diff-tree`, the renames worked out again from their definition, the definitions of every file by `ast`, and the names of the modules that the import statements and the calls that import by a string name. It prints every difference. For the sets of files it takes the standard library of two interpreters, and for the two trees that are not public it takes two revisions of a folder, read with `git archive`, and prints numbers and no name of a file.

The standard libraries of Python 3.11 and Python 3.14 from python.org (every `.py` file below the library folder, test folders included, `site-packages` left out), as the first tag and the second, read under Python 3.14:

| quantity | count |
| --- | --- |
| files | 1824 at the first tag, 1851 at the second |
| files added, removed, changed, renamed | 428, 401, 888, 8 |
| files not parsed at the first tag, at the second | 12, 4 |
| paths not compared | 4 |
| definitions at the first tag (functions, classes) | 59289, 12945 |
| definitions added, removed, moved, text changed, unchanged | 18260, 8614, 4576, 8005, 50903 |
| classes defined more than once, left out of the text | 136 |
| external names added, removed (sure) | 34, 18 |
| external names that depend on a call that imports by a string | 13 added, 6 removed |
| verdict of the tool | incomplete |
| files in groups of the same bytes that are not paired | 27 |
| pairs that git finds and the tool leaves unpaired | 8 |

Every reader agrees with the report.

The first tree that is not public, two revisions of its source folder:

| quantity | count |
| --- | --- |
| files | 56 at the first tag, 58 at the second |
| files added, removed, changed, renamed | 2, 0, 44, 0 |
| files not parsed at the first tag, at the second | 0, 0 |
| paths not compared | 0 |
| definitions at the first tag (functions, classes) | 378, 65 |
| definitions added, removed, moved, text changed, unchanged | 63, 0, 0, 28, 415 |
| classes defined more than once, left out of the text | 0 |
| external names added, removed (sure) | 2, 0 |
| external names that depend on a call that imports by a string | 0 added, 0 removed |
| verdict of the tool | complete |
| files in groups of the same bytes that are not paired | 0 |
| pairs that git finds and the tool leaves unpaired | 0 |

Every reader agrees with the report.

The second tree that is not public, two revisions of its source folder:

| quantity | count |
| --- | --- |
| files | 7 at the first tag, 190 at the second |
| files added, removed, changed, renamed | 183, 0, 7, 0 |
| files not parsed at the first tag, at the second | 0, 0 |
| paths not compared | 0 |
| definitions at the first tag (functions, classes) | 13, 0 |
| definitions added, removed, moved, text changed, unchanged | 1488, 2, 0, 8, 3 |
| classes defined more than once, left out of the text | 0 |
| external names added, removed (sure) | 77, 0 |
| external names that depend on a call that imports by a string | 0 added, 0 removed |
| verdict of the tool | complete |
| files in groups of the same bytes that are not paired | 0 |
| pairs that git finds and the tool leaves unpaired | 0 |

Every reader agrees with the report.


### Budgets

Each run is made in a new process and the least time of three is kept. The numbers are measured by `scripts/measure_budget.py` on a Mac, for Python 3.10, 3.12 and 3.13, and stored in `tests/reference/measured.json`. `tests/test_budget.py` holds each run to the limit in the table, which is at least five times the measured time and at least twice the measured peak memory, so that a slower machine does not fail a correct tool and a change that makes it ten times slower does. The number of git processes of a run is 17 whatever the number of files, because the blobs are asked for in batches, and a test holds it.

| case | seconds | limit of seconds | peak memory, MB | limit of memory, MB |
| --- | --- | --- | --- | --- |
| small | 0.22 to 0.22 | 2 | 21 to 24 | 100 |
| stdlib_slice | 1.18 to 1.26 | 10 | 73 to 80 | 300 |
| many_files | 0.71 to 0.73 | 6 | 23 to 26 | 100 |
| large_files | 1.50 to 1.70 | 14 | 142 to 153 | 500 |
| largest_file | 0.43 to 0.47 | 4 | 69 to 76 | 250 |

The cases are: `small`, the made-up project, 8 files; `stdlib_slice`, a slice of the standard library, about 120 files and 1.9 MB, with a seeded list of edits; `many_files`, 600 small files at each end, a third of them changed; `large_files`, 30 files of a megabyte at each end; `largest_file`, a file of 4999999 bytes next to a small one.

## Licence

MIT. See `LICENSE`.
