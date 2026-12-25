"""
Puts one fault at a time into a copy of the package and runs the tests on the copy. A fault that the tests do not catch (the run of the tests ends with status 0)
is reported as SURVIVED, and each of them is answered either by a test that I add, or by an entry of EQUIVALENT below that names the test that holds why the
change cannot be seen. The faults are of two kinds. The first kind is made by this script from the source at every place where one of its operators occurs: a
comparison turned round (== and !=, < and <=, > and >=, in and not in, is and is not), and and or exchanged, a not taken out, the test of an if, an
elif, a while or a conditional expression inverted, a whole number one larger, True and False exchanged, + and - exchanged, a continue or a break replaced by
pass. Every place is listed in the same order every time and every STRIDE-th one is taken, so that the same source gives the same faults. The second kind is
HAND: changes that I wrote by hand in one place each, of the kind that a slip in the source would be: a name taken from the other end, a sort order
changed, a step left out. Each copy writes its own hash of the rules before the tests run, so that a stored hash that no longer matches is not counted as a catch.

    python scripts/fault_exercise.py --check             lists the faults and looks that every place is found, once, and that the new text differs
    python scripts/fault_exercise.py RESULT.json [N ...] runs all faults, or the numbered ones, and writes the verdicts to RESULT.json

The tests of the budgets, of the README and of this script are left out of the copy: the first depend on the speed of the machine while copies run side by
side, and the others compare texts that the faults change on purpose. At most three copies run at once. MIT licence.
"""
import ast
import collections
import concurrent.futures
import json
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PACKAGE = 'revision_diff'
FILES = ('api.py', 'cli.py', 'compare.py', 'errors.py', 'gitread.py', 'report.py', 'rules.py', 'tree.py')
LEFT_OUT = ('test_budget.py', 'test_readme.py', 'test_faults.py')
WORKERS = 3
STRIDE = 3
TIMEOUT = 900
# The test files that are quick or that see most faults run first, so that a fault that they see ends the run of its copy early. The others follow by name.
FIRST = ('test_rules', 'test_acceptance', 'test_compare', 'test_cli', 'test_tree', 'test_cross_check', 'test_gitread', 'test_hostile', 'test_reference',
         'test_invariance', 'test_fuzz')

COMPARE = {'Eq': ('==', '!='), 'NotEq': ('!=', '=='), 'Lt': ('<', '<='), 'LtE': ('<=', '<'), 'Gt': ('>', '>='), 'GtE': ('>=', '>'),
           'In': ('in', 'not in'), 'NotIn': ('not in', 'in'), 'Is': ('is', 'is not'), 'IsNot': ('is not', 'is')}

# (file of the package, the text to change, the text to put in its place, what the fault is); the text to change is found exactly once in the file
HAND = [
    # compare.py: files
    ('compare.py', "return 'unparsed' if path in errors else 'parsed'", "return 'parsed' if path in errors else 'unparsed'", 'a file that did not parse is called parsed and one that did is called unparsed'),
    ("compare.py", "        return 'unread'\n    return 'absent'", "        return 'absent'\n    return 'absent'", 'a path that was left unread at one end is called absent'),
    ('compare.py', "removed = [p for p in sa if p not in sb and p not in ub]", "removed = [p for p in sa if p not in sb]", 'a file that is unread at the second tag counts as removed'),
    ('compare.py', "added = [p for p in sb if p not in sa and p not in ua]", "added = [p for p in sb if p not in sa]", 'a file that is unread at the first tag counts as added'),
    ('compare.py', "if len(old) == 1 and len(new) == 1:\n            renamed", "if len(old) == 1:\n            renamed", 'one removed file and any number of added files with the same bytes are a rename'),
    ('compare.py', "renamed.append({'from': old[0], 'to': new[0], 'sha256': digest})", "renamed.append({'from': new[0], 'to': old[0], 'sha256': digest})", 'the two names of a rename are exchanged'),
    ('compare.py', "'from_sha256': sa[p], 'to_sha256': sb[p]}", "'from_sha256': sb[p], 'to_sha256': sa[p]}", 'the two hashes of a changed file are exchanged'),
    ('compare.py', "mapping = {r['from']: r['to'] for r in renamed}", "mapping = {r['to']: r['from'] for r in renamed}", 'the map of renamed files goes from the new name to the old one'),
    ('compare.py', "inverse = {v: k for k, v in mapping.items()}", "inverse = {k: v for k, v in mapping.items()}", 'the inverse of the map of renamed files is the map itself'),
    ('compare.py', "'renamed': sorted(renamed, key=lambda r: _pk(r['to'])),", "'renamed': sorted(renamed, key=lambda r: _pk(r['from'])),", 'renamed files are listed by their old name'),
    ('compare.py', "sorted((p for p in added if p not in paired_to), key=_pk)", "sorted((p for p in added if p not in paired_from), key=_pk)", 'a renamed file is left out of the added files by its old name'),
    ('compare.py', "'unchanged': unchanged,\n    }, mapping", "'unchanged': unchanged + len(renamed),\n    }, mapping", 'a renamed file is counted as unchanged'),
    ('compare.py', "row['from_code'] = ea[p]", "row['from_code'] = eb[q]", 'the code of the parse error at the first tag is taken from the second'),
    # compare.py: definitions
    ('compare.py', "    for kind, r in rows:\n        path = mapping.get(r['file'], r['file'])", "    for kind, r in rows:\n        path = r['file']", 'a definition of a renamed file is kept under its old path'),
    ('compare.py', "t[1]['line'], t[0], t[1]['qualname']))", "-t[1]['line'], t[0], t[1]['qualname']))", 'the definitions of one name are numbered from the last line to the first'),
    ('compare.py', "row['complexity'] = r['complexity']", "row['complexity'] = r['nesting']", 'the complexity of a definition is given as its nesting'),
    ('compare.py', "wanted = {(k[1], k[2]) for k in only_a} & {(k[1], k[2]) for k in only_b}", "wanted = {(k[1], k[2]) for k in only_a} | {(k[1], k[2]) for k in only_b}", 'a definition is looked at as moved when it is removed or added'),
    ('compare.py', "'line': [r['line'], rb[new[0]]['line']]})", "'line': [rb[new[0]]['line'], r['line']]})", 'the two lines of a moved definition are exchanged'),
    ('compare.py', "for f in ('complexity', 'nesting', 'decorators', 'async'):", "for f in ('complexity', 'decorators', 'async'):", 'a change of the nesting of a function is not looked at'),
    ('compare.py', "for f in ('complexity', 'nesting', 'decorators', 'async'):", "for f in ('complexity', 'nesting', 'decorators'):", 'a change of the async flag of a function is not looked at'),
    ('compare.py', "'unchanged': sum(1 for k in ra if k in rb) - len(changed),\n    }, left_a + left_b\n\n\ndef totals", "'unchanged': sum(1 for k in ra if k in rb),\n    }, left_a + left_b\n\n\ndef totals", 'a changed definition is also counted as unchanged'),
    ('compare.py', "if _base_texts(x) != _base_texts(y):\n                what['bases'] = [_base_texts(x), _base_texts(y)]", "if _base_texts(x) != _base_texts(y):\n                what['bases'] = [_base_texts(y), _base_texts(x)]", 'the bases of a class are given in the other order'),
    ('compare.py', "            if x['decorators'] != y['decorators']:\n                what['decorators'] = [x['decorators'], y['decorators']]\n            if _base_texts", "            if _base_texts", 'a change of the decorators of a class is not looked at'),
    # compare.py: totals, edges, calls, cycles
    ('compare.py', "'complexity': sum(r['complexity'] for r in facts['functions']),", "'complexity': len(facts['functions']),", 'the complexity of a tree is the number of its functions'),
    ('compare.py', "a, b = mapping.get(e['from'], e['from']), mapping.get(e['to'], e['to'])\n        if a in skip", "a, b = e['from'], e['to']\n        if a in skip", 'an edge of a renamed file is kept under the old name'),
    ('compare.py', "what['kinds'] = [x['kinds'], y['kinds']]", "what['kinds'] = [y['kinds'], x['kinds']]", 'the kinds of a changed edge are given in the other order'),
    ('compare.py', "    for e in end['facts']['edges']:\n        if 'module' in e['kinds']:", "    for e in end['facts']['edges']:\n        if e['kinds']:", 'a cycle is looked for in every edge and not in the module edges'),
    ('compare.py', "'unchanged': sum(1 for k in ga if k in gb) - len(changed),", "'unchanged': sum(1 for k in ga if k in gb),", 'a changed group of calls is also counted as unchanged'),
    ('compare.py', "if ga[k] != gb[k]:", "if sorted(ga[k].values()) != sorted(gb[k].values()):", 'a group of calls is changed only when its counts differ and not its outcomes'),
    ('compare.py', "'unchanged': len(sa & sb),", "'unchanged': len(sa | sb),", 'the cycles that are at either end are counted as unchanged'),
    ('compare.py', "if any(p in skip for p in c):", "if all(p in skip for p in c):", 'a cycle is left out only when all its files are not compared'),
    ('compare.py', "if r['level'] != 0 or mapping.get(r['file'], r['file']) in skip:", "if mapping.get(r['file'], r['file']) in skip:", 'a relative import counts as a module outside the tree'),
    ('compare.py', "r['kind']", "r['form']", 'the kind of an import is read from its form') if False else ('compare.py', "found.setdefault(top, set()).add(r['kind'])", "found.setdefault(top, set()).add(r['form'])", 'the kind of an import of a module outside the tree is read from its form'),
    ('compare.py', "if top and top not in inside:", "if top:", 'a module of the tree is called outside the tree'),
    ('compare.py', "o[1], rep.key(o[2] or ''), o[3] or '')):", "o[1], rep.key(o[3] or ''), o[2] or '')):", 'the outcomes of a call are listed with the file and the name exchanged'),
    # gitread.py
    ('gitread.py', "'GIT_CONFIG_NOSYSTEM': '1', ", "", 'the system configuration of git is read'),
    ('gitread.py', "'GIT_CONFIG_GLOBAL': os.devnull,", "'GIT_CONFIG_GLOBAL': home,", 'the global configuration of git is a folder'),
    ('gitread.py', "'LC_ALL': 'C', ", "", 'git is run in the language of the user'),
    ('gitread.py', "'GIT_NO_LAZY_FETCH': '1', ", "", 'git may fetch a missing object'),
    ('gitread.py', "'GIT_TERMINAL_PROMPT': '0'}", "'GIT_TERMINAL_PROMPT': '1'}", 'git may ask a question at the terminal'),
    ('gitread.py', "'GIT_ATTR_NOSYSTEM': '1', ", "", 'the system attributes of git are read'),
    ('gitread.py', "'GIT_OPTIONAL_LOCKS': '0', ", "", 'git may take the optional locks'),
    ('gitread.py', "'HOME': home, 'XDG_CONFIG_HOME': home, ", "", 'git reads the home folder of the user'),
    ('gitread.py', "commit = self.rev(oid + '^{}', oid)", "commit = self.rev(oid + '^{commit}', oid)", 'an annotated tag is followed to a commit and not to what it names'),
    ('gitread.py', "return {'tag': name, 'kind': how, 'object': oid, 'commit': commit, 'tree': tree}", "return {'tag': name, 'kind': how, 'object': oid, 'commit': oid, 'tree': tree}", 'the commit of an annotated tag is the object of the tag'),
    ('gitread.py', " or head[1] != b'blob'", "", 'a tree entry that names a tree where a blob is read is taken'),
    ('gitread.py', " or int(head[2]) != size", "", 'a blob of another size than the tree names is taken'),
    ('gitread.py', "or not head[2].isdigit()", "", 'a size that is not a number is not refused'),
    ('gitread.py', "'-r', '-z', '-l', '--full-tree', tree]", "'-z', '-l', '--full-tree', tree]", 'the tree is listed one level deep'),
    ('gitread.py', "'-r', '-z', '-l', '--full-tree', tree]", "'-r', '-l', '--full-tree', tree]", 'the entries of the list are not ended by a zero byte'),
    ('gitread.py', "'-r', '-z', '-l', '--full-tree', tree]", "'-r', '-z', '--full-tree', tree]", 'the list does not give the sizes'),
    ('gitread.py', "_HEX = re.compile(r'[0-9a-f]{40}|[0-9a-f]{64}')", "_HEX = re.compile(r'[0-9a-f]{40}')", 'an object id of 64 digits is not read'),
    ('gitread.py', "r'^(extensions\\.partialclone|remote\\..*\\.(promisor|partialclonefilter))$'", "r'^(remote\\..*\\.(promisor|partialclonefilter))$'", 'a repository with the setting of a partial clone is read'),
    ('gitread.py', "r'^(extensions\\.partialclone|remote\\..*\\.(promisor|partialclonefilter))$'", "r'^(extensions\\.partialclone|remote\\..*\\.(partialclonefilter))$'", 'a remote that is marked promisor is read'),
    ('gitread.py', "r'^(extensions\\.partialclone|remote\\..*\\.(promisor|partialclonefilter))$'", "r'^(extensions\\.partialclone|remote\\..*\\.(promisor))$'", 'a remote with a filter of a partial clone is read'),
    ('gitread.py', "inner = os.path.join(path, '.git')\n        gitdir = inner if os.path.lexists(inner) else path", "inner = os.path.join(path, '.git')\n        gitdir = inner if os.path.isdir(inner) else path", 'a .git file that points to the folder of git is not followed') if False else ('gitread.py', "gitdir = inner if os.path.lexists(inner) else path", "gitdir = inner if os.path.isdir(inner) else path", 'a .git that is a file is taken for a bare repository'),
    ('gitread.py', "if rc != 0:\n            if b'not a valid ref' in err or not err.strip():", "if rc != 0:\n            if b'not a valid ref' in err:", 'show-ref that fails without a word is not an unknown tag'),
    ('gitread.py', "raise Refusal('bad-tag-name', tag=str(name)[:40])", "raise Refusal('tag-unknown', tag=str(name)[:40])", 'a bad tag name is called an unknown tag'),
    ('gitread.py', "if total >= rules.LIMITS['max_batch_bytes']:", "if total >= rules.LIMITS['max_batch_bytes'] * 1000:", 'the blobs are asked for in one batch'),
    ('gitread.py', "if version < rules.GIT_MINIMUM:", "if version > rules.GIT_MINIMUM:", 'a git that is newer than the oldest tested is refused') if False else ('gitread.py', "version = tuple(int(x) if x else 0 for x in m.groups())", "version = tuple(int(x) if x else 99 for x in m.groups())", 'a git version without a patch number counts as 99'),
    # tree.py
    ('tree.py', "elif '/' in p:\n            if fnmatch.fnmatchcase(rel, p):", "elif '/' in p:\n            if fnmatch.fnmatchcase(base, p):", 'a pattern with a slash is matched against the name alone'),
    ('tree.py', "if fnmatch.fnmatchcase(rel, p[1:]):", "if fnmatch.fnmatchcase(rel, p):", 'a pattern that starts with a slash keeps its slash'),
    ('tree.py', "return unicodedata.normalize('NFD', part).casefold()", "return part.casefold()", 'two names are the same when they differ only in the form of their letters') if False else ('tree.py', "return unicodedata.normalize('NFD', part).casefold()", "return part", 'two names that differ only in case or in the form of their letters are different'),
    ('tree.py', "return unicodedata.normalize('NFD', part).casefold()", "return unicodedata.normalize('NFD', part)", 'two names that differ only in case are different'),
    ('tree.py', "return unicodedata.normalize('NFD', part).casefold()", "return part.casefold()", 'two names that differ only in the form of their letters are different'),
    ('tree.py', "if target.startswith('/') or target == '':", "if target == '':", 'a link with an absolute target is followed'),
    ('tree.py', "if joined == '..' or joined.startswith('../'):", "if joined.startswith('../'):", 'a link that leads to the parent of the tree by name is followed'),
    ('tree.py', "if joined not in links:\n            return False\n        path = joined", "if joined not in links:\n            return False\n        path = path", 'a chain of links is followed by its first link again'),
    ('tree.py', "if data is None or b'\\0' in data:", "if data is None:", 'the target of a link with a zero byte is followed'),
    ('tree.py', "while seen < 8:", "while seen < 1:", 'a link is followed one step only'),
    ('tree.py', "all_folders = folders | submodules", "all_folders = folders", 'a submodule is not a folder'),
    ('tree.py', "if path.rpartition('/')[2] == 'pyvenv.cfg':", "if path.rpartition('/')[2] == 'pyvenv.cfg' and False:", 'a virtual environment is not recognised'),
    ('tree.py', "venv.add(path.rpartition('/')[0])", "venv.add(path)", 'the folder of a virtual environment is taken to be the file that marks it'),
    ('tree.py', "unread.append({'path': path, 'reason': 'submodule'})", "unread.append({'path': path, 'reason': 'symlink'})", 'a submodule is called a link'),
    ('tree.py', "unread.append({'path': folder, 'reason': 'path-too-deep'})", "unread.append({'path': folder, 'reason': 'name-too-long'})", 'a folder that is too deep is called too long'),
    ('tree.py', "unread.append({'path': path, 'reason': 'too-large'})", "unread.append({'path': path, 'reason': 'name-too-long'})", 'a file that is too large is called too long'),
    ('tree.py', "excluded['user-pattern'] += 1\n            ok = False", "excluded['named-folder'] += 1\n            ok = False", 'a folder left out by a pattern is counted as a named folder'),
    ('tree.py', "excluded['virtual-environment'] += 1", "excluded['user-pattern'] += 1", 'a virtual environment is counted as left out by a pattern'),
    ('tree.py', "if is_py or _link_leads_to_folder(path, targets, links, all_folders):", "if is_py:", 'a link to a folder is not counted'),
    ('tree.py', "unread.sort(key=lambda u: (rep.key(u['path']), u['reason']))", "unread.sort(key=lambda u: (u['reason'], rep.key(u['path'])))", 'what is unread is listed by reason first'),
    ('tree.py', "parts = [p for p in r.replace('\\\\', '/').split('/') if p not in ('', '.')]", "parts = [p for p in r.split('/') if p not in ('', '.')]", 'a backslash in a source root is a letter'),
    ('tree.py', "with open(target, 'xb') as f:", "with open(target, 'wb') as f:", 'a file is written over what is there'),
    ('tree.py', "raise Refusal('source-root-not-folder', source_root=r[:80], end=end, kind=kinds[r])", "raise Refusal('source-root-missing', source_root=r[:80], end=end)", 'a source root that is a file is called missing'),
    # api.py
    ('api.py', "end_b = end_a if first['tree'] == second['tree'] else _read_end(", "end_b = _read_end(", 'the same tree is read twice when two tags name it') if False else ('api.py', "'same_tree': first['tree'] == second['tree']}", "'same_tree': first['commit'] == second['commit']}", 'two tags are the same tree when they are the same commit'),
    ('api.py', "'input_sha256': rep.sha256_hex(rep.canonical([cov_a['input_sha256'], cov_b['input_sha256']])),", "'input_sha256': rep.sha256_hex(rep.canonical([cov_b['input_sha256'], cov_a['input_sha256']])),", 'the hash of the input does not depend on which tag is first'),
    ('api.py', "unread.append({'path': s['path'], 'reason': s['reason']})", "unread.append({'path': s['path'], 'reason': 'symlink'})", 'a file that code-facts skipped is called a link'),
    ('api.py', "excluded[k] = excluded.get(k, 0) + v", "excluded[k] = v", 'what code-facts left out is not added to what the tool left out'),
    ('api.py', "raise Refusal('facts-version', found=str(code_facts.__version__)[:20], needed=rules.FACTS_VERSION)", "raise Refusal('facts-version', found=rules.FACTS_VERSION, needed=rules.FACTS_VERSION)", 'the version of code-facts that is found is given as the one that is needed'),
    ('api.py', "if isinstance(max_bytes, bool) or not isinstance(max_bytes, int)", "if not isinstance(max_bytes, int)", 'True is taken as a limit of size'),
    ('api.py', "return clean, sorted(set(patterns)), max_bytes", "return clean, patterns, max_bytes", 'the patterns are not sorted and not made one each'),
    ('api.py', "calls='all')", "calls='resolved')", 'code-facts is asked for the resolved calls only') if False else ('api.py', "exclude=patterns, max_bytes=max_bytes, calls='all')", "exclude=patterns, calls='all')", 'the limit of size is not handed to code-facts'),
    ('api.py', "if first['tree'] == second['tree'] else _read_end(repo, facts_module, second, 'to'", "if first['commit'] == second['commit'] else _read_end(repo, facts_module, second, 'to'", 'the second tree is read again when two commits differ and name the same tree') if False else ('api.py', "os.path.realpath(workdir).startswith(os.path.realpath(repository).rstrip(os.sep) + os.sep)", "os.path.realpath(workdir) == os.path.realpath(repository)", 'a folder for temporary files inside the repository is allowed'),
    # cli.py
    ('cli.py', "return EXIT_OK if report['verdict'] == 'complete' else EXIT_INCOMPLETE", "return EXIT_OK", 'an incomplete report ends with status 0'),
    ('cli.py', "        _refused(name, e, err)\n        return EXIT_USAGE", "        _refused(name, e, err)\n        return EXIT_INCOMPLETE", 'a refusal ends with status 1'),
    ('cli.py', "if args.out:\n            _write(args.out, canonical(report) + b'\\n', args.repository)", "if args.out:\n            _write(args.out, canonical(report), args.repository)", 'the file of the report does not end with a line break'),
    ('cli.py', "out.write(json.dumps(report, sort_keys=True, indent=2, ensure_ascii=True) + '\\n')", "out.write(json.dumps(report, indent=2, ensure_ascii=True) + '\\n')", 'the keys of the printed JSON are not sorted'),
    ('cli.py', "out.write(json.dumps(report, sort_keys=True, indent=2, ensure_ascii=True) + '\\n')", "out.write(json.dumps(report, sort_keys=True, indent=2, ensure_ascii=False) + '\\n')", 'the printed JSON holds characters that are not ASCII'),
    ('cli.py', "plain = str(text).encode('ascii', 'backslashreplace').decode('ascii')", "plain = str(text)", 'a name with characters that are not ASCII is printed as it is'),
    ('cli.py', "return ''.join(c if ' ' <= c < '\\x7f' else '\\\\x%02x' % ord(c) for c in plain)", "return plain", 'a control character of a name is printed as it is'),
    ('cli.py', "if _inside_git_folder(path, repository):", "if False:", 'the report may be written inside the git folder of the repository'),
    ('cli.py', "return 0 if e.code in (0, None) else EXIT_USAGE", "return 0", 'a wrong option ends with status 0'),
    # report.py and rules.py
    ('report.py', "separators=(',', ':'), ensure_ascii=True", "separators=(', ', ': '), ensure_ascii=True", 'the bytes of a report hold spaces'),
    ('report.py', "return text.encode('utf-8', 'surrogateescape')", "return text.casefold().encode('utf-8', 'surrogateescape')", 'the order of the lists of a report ignores case'),
    ('report.py', "return '%d %s' % (n, word if n == 1 else many or word + 's')", "return '%d %s' % (n, word if n == 1 else word + 's')", 'a plural that is not word and s is written with an s'),
    ('rules.py', "GIT_MINIMUM = (2, 30, 0)", "GIT_MINIMUM = (2, 31, 0)", 'git 2.30 is refused as too old'),
    ('rules.py', "FACTS_VERSION = '1.0.1'", "FACTS_VERSION = '1.0.0'", 'the version of code-facts that is needed is 1.0.0'),
]


# The faults that no test can see, each with the test that holds why. The key is the `what` of the fault.
EQUIVALENT = {
    # A removed and an added row of one kind and one name are never in the same file: the rows of one name in one file are numbered from 0 at both ends, so one end has the rows that the other lacks and not both ends. The paths therefore always differ.
    'compare.py: if len(old) == 1 and len(new) == 1 and old[0][0] != new[0][0]: | 0 -> 1 (number, no. 2)':
        'tests.test_compare.Definitions.test_a_definition_moved_to_another_file_is_a_move_when_its_text_is_the_same',
    # Same as the fault before: the paths of the removed and of the added row always differ, so the comparison of the two cannot be false.
    'compare.py: if len(old) == 1 and len(new) == 1 and old[0][0] != new[0][0]: | 0 -> 1 (number, no. 4)':
        'tests.test_compare.Definitions.test_a_definition_moved_to_another_file_is_a_move_when_its_text_is_the_same',
    # The numbers that mark the order in which the files were first reached are only compared with each other, so any step that grows gives the same cycles.
    'compare.py: counter += 1 | 1 -> 2 (number, no. 1)':
        'tests.test_compare.Components.test_known_graphs',
    # Same as the fault before, for the second place where the counter grows.
    'compare.py: counter += 1 | 1 -> 2 (number, no. 2)':
        'tests.test_compare.Components.test_known_graphs',
    # A path with a zero byte is not a folder (os.path.isdir answers False for it), so it is refused by the last test of the line with or without the test for the zero byte.
    "gitread.py: if not isinstance(path, str) or path == '' or '\\x00' in path or not os.path.isdir(path): | or -> and (boolean, no. 3)":
        'tests.test_gitread.Folders.test_a_missing_path_a_file_and_an_empty_name_are_refused',
    # A target that leaves the tree is also not a folder and not a link of the tree, so the later tests of the same function end with False for it.
    "tree.py: if joined == '..' or joined.startswith('../'): | or -> and (boolean, no. 1)":
        'tests.test_tree.Links.test_a_link_that_leaves_the_tree_or_is_absolute_is_not_counted',
    # An absolute target is not a path of the tree, so the later tests of the same function end with False for it.
    'a link with an absolute target is followed':
        'tests.test_tree.Links.test_a_link_that_leaves_the_tree_or_is_absolute_is_not_counted',
    # A target that is '..' leaves the tree and is not a folder or a link of the tree, so the later tests of the same function end with False for it.
    'a link that leads to the parent of the tree by name is followed':
        'tests.test_tree.Links.test_a_link_that_leaves_the_tree_or_is_absolute_is_not_counted',
    # A target with a zero byte is not a path of the tree, so the later tests of the same function end with False for it.
    'the target of a link with a zero byte is followed':
        'tests.test_tree.Links.test_a_link_with_a_target_that_holds_a_nul_or_is_too_long_to_have_been_read_is_not_counted',
    # True is the integer 1, which is below the smallest size limit, so the range test refuses it with or without the test for a truth value.
    'True is taken as a limit of size':
        'tests.test_cli.Options.test_the_smallest_and_the_largest_size_limit_are_read_and_the_values_beside_them_are_refused',
}


def _skip_docstrings(tree):
    """The ids of the nodes that are docstrings."""
    ids = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str):
                ids.add(id(first.value))
    return ids


def _between(lines, left, right):
    """(line index, column of the start, text) between the end of one node and the start of another, when they are on one line."""
    if left.end_lineno != right.lineno:
        return None
    return left.end_lineno - 1, left.end_col_offset, lines[left.end_lineno - 1][left.end_col_offset:right.col_offset]


def _token(seg, token):
    """The index of a word or a symbol in a short text, a word only when it stands alone."""
    import re
    pattern = r'(?<![A-Za-z_])%s(?![A-Za-z_])' % re.escape(token) if token[0].isalpha() else re.escape(token)
    m = re.search(pattern, seg)
    return None if m is None else m.start()


def places(name):
    """Every place of the file where an operator of the exercise occurs: (line, column, old text, new text, kind), in the order of the file."""
    with open(os.path.join(ROOT, PACKAGE, name), encoding='utf-8') as f:
        src = f.read()
    assert src.isascii(), name
    lines = src.split('\n')
    tree = ast.parse(src)
    docs = _skip_docstrings(tree)
    found = []

    def add(line, col, old, new, kind):
        if lines[line][col:col + len(old)] == old and old != new:
            found.append((line, col, old, new, kind))

    for node in ast.walk(tree):
        if isinstance(node, ast.Compare):
            for i, op in enumerate(node.ops):
                left = node.left if i == 0 else node.comparators[i - 1]
                got = _between(lines, left, node.comparators[i])
                if got:
                    old, new = COMPARE[type(op).__name__]
                    at = _token(got[2], old)
                    if at is not None:
                        add(got[0], got[1] + at, old, new, 'compare')
        elif isinstance(node, ast.BoolOp):
            old, new = ('and', 'or') if isinstance(node.op, ast.And) else ('or', 'and')
            for a, b in zip(node.values, node.values[1:]):
                got = _between(lines, a, b)
                if got:
                    at = _token(got[2], old)
                    if at is not None:
                        add(got[0], got[1] + at, old, new, 'boolean')
        elif isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            add(node.lineno - 1, node.col_offset, 'not ', '', 'not')
        elif isinstance(node, (ast.If, ast.While, ast.IfExp)):
            t = node.test
            if t.lineno == t.end_lineno:
                seg = lines[t.lineno - 1][t.col_offset:t.end_col_offset]
                add(t.lineno - 1, t.col_offset, seg, 'not (%s)' % seg, 'inverted test')
        elif isinstance(node, ast.Constant) and id(node) not in docs:
            if isinstance(node.value, bool):
                add(node.lineno - 1, node.col_offset, str(node.value), str(not node.value), 'bool')
            elif isinstance(node.value, int) and node.lineno == node.end_lineno:
                seg = lines[node.lineno - 1][node.col_offset:node.end_col_offset]
                if seg == str(node.value):
                    add(node.lineno - 1, node.col_offset, seg, str(node.value + 1), 'number')
        elif isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub)):
            def texty(x):
                return isinstance(x, (ast.JoinedStr, ast.List, ast.Tuple)) or (isinstance(x, ast.Constant) and isinstance(x.value, (str, bytes)))
            if not texty(node.left) and not texty(node.right):
                old, new = ('+', '-') if isinstance(node.op, ast.Add) else ('-', '+')
                got = _between(lines, node.left, node.right)
                if got:
                    at = _token(got[2], old)
                    if at is not None:
                        add(got[0], got[1] + at, old, new, 'arithmetic')
        elif isinstance(node, (ast.Continue, ast.Break)):
            add(node.lineno - 1, node.col_offset, 'continue' if isinstance(node, ast.Continue) else 'break', 'pass', 'jump')
    found.sort()
    seen, unique = set(), []
    for p in found:
        if p[:2] not in seen:
            seen.add(p[:2])
            unique.append(p)
    return unique


def label(name, line, col, old, new, kind, lines):
    """The `what` of a fault that the script makes: the file, the line as it is written, and the change; the number of the occurrence of the same line and change in the file
    keeps like ones apart, and does not depend on the numbers of the lines."""
    text = lines[line].strip()
    before = sum(1 for p in places_in(name) if (p[0], p[1]) < (line, col) and p[2] == old and p[3] == new and lines[p[0]].strip() == text)
    return '%s: %s | %s -> %s (%s, no. %d)' % (name, text, old, new, kind, before + 1)


_CACHE = {}


def places_in(name):
    if name not in _CACHE:
        _CACHE[name] = places(name)
    return _CACHE[name]


def build():
    """All faults: (file, line, col, old, new, what) for the ones that the script makes, (file, None, None, old, new, what) for the hand-made ones."""
    out = []
    for name in FILES:
        with open(os.path.join(ROOT, PACKAGE, name), encoding='utf-8') as f:
            lines = f.read().split('\n')
        every = places_in(name)
        for k, (line, col, old, new, kind) in enumerate(every):
            if k % STRIDE == 0:
                out.append((name, line, col, old, new, label(name, line, col, old, new, kind, lines)))
    for name, old, new, what in HAND:
        out.append((name, None, None, old, new, what))
    return out


def apply(fault, text):
    """The text of the file with the fault in it, or None when the place is not found exactly once."""
    name, line, col, old, new, what = fault
    if line is None:
        return text.replace(old, new, 1) if text.count(old) == 1 and old != new else None
    lines = text.split('\n')
    if lines[line][col:col + len(old)] != old:
        return None
    lines[line] = lines[line][:col] + new + lines[line][col + len(old):]
    return '\n'.join(lines)


def check_places(faults):
    """Looks that every fault changes its file, and that the whats are all different and every EQUIVALENT is a fault."""
    bad = 0
    for i, fault in enumerate(faults):
        with open(os.path.join(ROOT, PACKAGE, fault[0]), encoding='utf-8') as f:
            text = f.read()
        changed = apply(fault, text)
        if changed is None or changed == text:
            print(i, 'NOMATCH', '|', fault[5])
            bad += 1
        elif fault[1] is not None:
            try:
                ast.parse(changed)
            except SyntaxError:
                print(i, 'NOT PYTHON', '|', fault[5])
                bad += 1
    whats = [f[5] for f in faults]
    for what, n in collections.Counter(whats).items():
        if n > 1:
            print('two faults with the same what:', what)
            bad += 1
    for k in EQUIVALENT:
        if k not in whats:
            print('not a fault:', k)
            bad += 1
    print('%d faults (%d made by the script, %d by hand), %d with a problem' % (len(faults), sum(1 for f in faults if f[1] is not None), len(HAND), bad))
    return bad


def run_one(args):
    i, fault = args
    work = tempfile.mkdtemp(prefix='fault')
    try:
        copy = os.path.join(work, 'copy')
        shutil.copytree(ROOT, copy, ignore=shutil.ignore_patterns('.git', '__pycache__', '*.egg-info', 'dist', 'build', '.DS_Store'))
        path = os.path.join(copy, PACKAGE, fault[0])
        with open(path, encoding='utf-8') as f:
            text = f.read()
        changed = apply(fault, text)
        if changed is None:
            return i, 'NOMATCH', fault[5]
        with open(path, 'w', encoding='utf-8') as f:
            f.write(changed)
        env = dict(os.environ)
        env['PYTHONPATH'] = os.pathsep.join([copy] + [p for p in env.get('PYTHONPATH', '').split(os.pathsep) if p and p != ROOT and p != '.'])
        env['PYTHONDONTWRITEBYTECODE'] = '1'
        # The copy writes its own hash of the rules from the changed code. When the changed code cannot do that, the stored file stays as it is.
        subprocess.run([sys.executable, '-c', "from revision_diff import report as r; open('tests/rules_sha256.txt', 'w').write(r.rules_sha256() + '\\n')"],
                       cwd=copy, env=env, capture_output=True, text=True, timeout=120)
        names = sorted(n[:-3] for n in os.listdir(os.path.join(copy, 'tests')) if n.startswith('test_') and n.endswith('.py') and n not in LEFT_OUT)
        tests = ['tests.' + n for n in FIRST if n in names] + ['tests.' + n for n in names if n not in FIRST]
        try:
            p = subprocess.run([sys.executable, '-m', 'unittest', '-f'] + tests, cwd=copy, env=env, capture_output=True, text=True, timeout=TIMEOUT)
        except subprocess.TimeoutExpired:
            return i, 'TIMEOUT', fault[5]
        if p.returncode == 0:
            return i, 'SURVIVED', fault[5]
        first = [line for line in p.stderr.splitlines() if line.startswith(('FAIL:', 'ERROR:'))][:1]
        return i, 'caught', fault[5] + ' | ' + (first[0][:140] if first else (p.stderr.strip().splitlines() or ['no output'])[-1][:100])
    finally:
        shutil.rmtree(work, ignore_errors=True)


def source_hashes():
    """The SHA-256 of every file of the package, so that a stored result says which source it was made from."""
    import hashlib
    out = {}
    for name in FILES + ('__init__.py', '__main__.py'):
        with open(os.path.join(ROOT, PACKAGE, name), 'rb') as f:
            out[name] = hashlib.sha256(f.read()).hexdigest()
    return out


def main(argv):
    faults = build()
    if argv[1:] == ['--check']:
        return 1 if check_places(faults) else 0
    out = argv[1]
    only = [int(a) for a in argv[2:]] or range(len(faults))
    results = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=WORKERS) as pool:
        for i, verdict, what in pool.map(run_one, [(i, faults[i]) for i in only]):
            if verdict == 'SURVIVED' and faults[i][5] in EQUIVALENT:
                verdict = 'EQUIVALENT'
            results[i] = (verdict, what)
            print(i, verdict, '|', what, flush=True)
    stored = {}
    if os.path.exists(out):
        with open(out, encoding='utf-8') as f:
            stored = json.load(f)
    key = '%d.%d' % sys.version_info[:2]
    stored[key] = {'sources': source_hashes(), 'faults': len(faults), 'partial': len(results) != len(faults),
                   'results': {str(k): list(v) for k, v in sorted(results.items())}}
    with open(out, 'w', encoding='utf-8') as f:
        json.dump(stored, f, indent=1, sort_keys=True)
        f.write('\n')
    print(dict(collections.Counter(v for v, _ in results.values())), 'of', len(results))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
