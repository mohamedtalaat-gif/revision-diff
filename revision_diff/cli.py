"""
The command line: revision-diff REPOSITORY FROM-TAG TO-TAG. The exit status is 0 when the report is complete, 1 when it is incomplete (something was
not read, did not parse or was not compared), and 2 when the run is refused or the command is wrong. MIT licence.
"""
import argparse
import json
import os
import sys

from . import rules
from .errors import Refusal
from .report import canonical, count

EXIT_OK, EXIT_INCOMPLETE, EXIT_USAGE = 0, 1, 2
SHOWN = 20


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError(message)


def _parser():
    p = _Parser(prog=rules.TOOL, description='Reports what changed between two tags of a git repository: files added, removed and renamed, definitions with '
                'their complexity, imports, calls, cycles, and what could not be read. The tags are read from the object store and nothing is checked out.')
    p.add_argument('--version', action='store_true')
    p.add_argument('repository', nargs='?', help='the top of a repository, a bare repository or a .git folder')
    p.add_argument('first', nargs='?', metavar='FROM_TAG', help='the older tag (a name under refs/tags/)')
    p.add_argument('second', nargs='?', metavar='TO_TAG', help='the newer tag')
    p.add_argument('--source-root', action='append', default=None, metavar='DIR',
                   help='a folder of the tree from which imports are written, repeatable; the default is the top of the tree')
    p.add_argument('--exclude', action='append', default=None, metavar='PATTERN', help='leave out the files and folders that match (as code-facts does), repeatable')
    p.add_argument('--max-bytes', type=int, default=None, help='a Python file larger than this is not read (default %d)' % rules.DEFAULTS['max_bytes'])
    p.add_argument('--git', default='git', metavar='PROGRAM', help='the git program (default git)')
    p.add_argument('--out', metavar='FILE', help='write the report here as JSON')
    p.add_argument('--json', action='store_true', help='print the report as JSON')
    return p


def _safe(text):
    """A string that can be printed whatever it holds: characters that are not ASCII, and control characters that a terminal would act on, are written as escapes."""
    plain = str(text).encode('ascii', 'backslashreplace').decode('ascii')
    return ''.join(c if ' ' <= c < '\x7f' else '\\x%02x' % ord(c) for c in plain)


def _refused(name, e, err):
    err.write('%s: refused, %s: %s\n' % (_safe(name), e.code, rules.CODES[e.code]))
    for k, v in sorted(e.detail.items()):
        err.write('  %s: %s\n' % (k, _safe(v)))


def _pair(x):
    return '%s -> %s' % (_safe(x[0]), _safe(x[1]))


def _lines(out, label, rows, text):
    for r in rows[:SHOWN]:
        out.write('  %s: %s\n' % (label, text(r)))
    if len(rows) > SHOWN:
        out.write('  %s: %d more\n' % (label, len(rows) - SHOWN))


def _changes(c):
    return ', '.join('text' if k == 'text' else '%s %s' % (k, _pair(v) if not isinstance(v[0], list) else 'changed') for k, v in sorted(c.items()))


def _text(name, r, out):
    s = r['summary']
    f, d, e, x, c, y = s['files'], s['definitions'], s['edges'], s['external'], s['calls'], s['cycles']
    rev = r['revisions']
    out.write('%s: %s\n' % (_safe(name), r['verdict']))
    for end in ('from', 'to'):
        v = rev[end]
        out.write('  %s %s (%s tag, commit %s, tree %s)\n' % (end, _safe(v['tag']), v['kind'], v['commit'][:12], v['tree'][:12]))
    if rev['same_tree']:
        out.write('  the two tags name trees with the same files\n')
    out.write('  files: %d added, %d removed, %d renamed, %d changed, %d unchanged\n' % (f['added'], f['removed'], f['renamed'], f['changed'], f['unchanged']))
    out.write('  definitions: %d added, %d removed, %d moved, %d changed, %d unchanged\n' % (d['added'], d['removed'], d['moved'], d['changed'], d['unchanged']))
    out.write('  edges between files: %d added, %d removed, %d changed, %d unchanged\n' % (e['added'], e['removed'], e['changed'], e['unchanged']))
    out.write('  modules outside the tree: %d added, %d removed, %d changed\n' % (x['added'], x['removed'], x['changed']))
    out.write('  calls: %d groups added, %d removed, %d changed, %d unchanged\n' % (c['added'], c['removed'], c['changed'], c['unchanged']))
    out.write('  cycles at module scope: %d before, %d after, %d introduced, %d resolved\n' % (y['from'], y['to'], y['introduced'], y['resolved']))
    for end in ('from', 'to'):
        t = s['totals'][end]
        out.write('  %s: %s, %s, complexity %d in all, %s, %s\n' % (end, count(t['files'], 'file'), count(t['functions'], 'function'), t['complexity'],
                                                                  count(t['classes'], 'class', 'classes'), count(t['imports'], 'import')))
    _lines(out, 'renamed', r['files']['renamed'], lambda q: _pair((q['from'], q['to'])))
    _lines(out, 'added file', r['files']['added'], lambda q: _safe(q['path']))
    _lines(out, 'removed file', r['files']['removed'], lambda q: _safe(q['path']))
    _lines(out, 'same bytes, not paired', r['files']['same_bytes_not_paired'], lambda q: '%s: %d removed, %d added' % (q['sha256'][:12], len(q['removed']), len(q['added'])))
    _lines(out, 'added', r['definitions']['added'], lambda q: '%s %s %s' % (q['kind'], _safe(q['file']), _safe(q['qualname'])))
    _lines(out, 'removed', r['definitions']['removed'], lambda q: '%s %s %s' % (q['kind'], _safe(q['file']), _safe(q['qualname'])))
    _lines(out, 'moved', r['definitions']['moved'], lambda q: '%s %s: %s' % (q['kind'], _safe(q['qualname']), _pair((q['from_file'], q['to_file']))))
    _lines(out, 'changed', r['definitions']['changed'], lambda q: '%s %s %s: %s' % (q['kind'], _safe(q['file']), _safe(q['qualname']), _safe(_changes(q['changes']))))
    _lines(out, 'edge added', r['imports']['edges']['added'], lambda q: '%s kinds %s' % (_pair((q['from'], q['to'])), ','.join(q['kinds'])))
    _lines(out, 'edge removed', r['imports']['edges']['removed'], lambda q: '%s kinds %s' % (_pair((q['from'], q['to'])), ','.join(q['kinds'])))
    _lines(out, 'edge changed', r['imports']['edges']['changed'], lambda q: '%s: %s' % (_pair((q['from'], q['to'])), _safe(_changes(q['changes']))))
    _lines(out, 'outside added', r['imports']['external']['added'], lambda q: '%s (%s)' % (_safe(q['name']), ','.join(q['kinds'])))
    _lines(out, 'outside removed', r['imports']['external']['removed'], lambda q: '%s (%s)' % (_safe(q['name']), ','.join(q['kinds'])))
    _lines(out, 'cycle introduced', r['cycles']['introduced'], lambda q: _safe(', '.join(q)))
    _lines(out, 'cycle resolved', r['cycles']['resolved'], lambda q: _safe(', '.join(q)))
    for end in ('from', 'to'):
        cov = r['coverage'][end]
        _lines(out, 'not read at %s' % end, cov['unread'], lambda q: '%s: %s' % (_safe(q['path']), q['reason']))
        _lines(out, 'not parsed at %s' % end, cov['parse_errors'], lambda q: '%s: %s%s' % (_safe(q['path']), q['code'], '' if q['line'] is None else ', line %d' % q['line']))
    _lines(out, 'not compared', r['not_compared']['paths'], lambda q: '%s: %s at the first tag, %s at the second' % (_safe(q['path']), q['from'], q['to']))
    left = r['not_compared']['left_out']
    if any(left.values()):
        out.write('  rows left out of the comparison: %s\n' % ', '.join('%s %d' % (k, v) for k, v in sorted(left.items()) if v))
    out.write('  input %s\n' % r['provenance']['input_sha256'])
    for n in rules.NOT_CHECKED:
        out.write('  not checked: %s: %s\n' % (n['item'], n['status']))


def _inside_git_folder(out, repository):
    """True when the output file would be written inside the git folder of the repository."""
    here = os.path.realpath(os.path.dirname(os.path.abspath(out)))
    for g in (os.path.join(repository, '.git'), repository if os.path.isfile(os.path.join(repository, 'HEAD')) and os.path.isdir(os.path.join(repository, 'objects')) else None):
        if g is None:
            continue
        g = os.path.realpath(g)
        if os.path.isdir(g) and (here == g or here.startswith(g.rstrip(os.sep) + os.sep)):
            return True
    return False


def _write(path, data, repository):
    if _inside_git_folder(path, repository):
        raise Refusal('output-unwritable', path=os.path.basename(path)[:80], problem='inside the git folder of the repository')
    try:
        with open(path, 'wb') as f:
            f.write(data)
    except OSError as e:
        raise Refusal('output-unwritable', path=os.path.basename(path)[:80], problem=type(e).__name__)


def main(argv=None, stdout=None, stderr=None):
    out = stdout or sys.stdout
    err = stderr or sys.stderr
    try:
        args = _parser().parse_args(argv)
    except ValueError as e:
        err.write('%s\n' % e)
        return EXIT_USAGE
    except SystemExit as e:
        return 0 if e.code in (0, None) else EXIT_USAGE
    if args.version:
        out.write('%s %s\n' % (rules.TOOL, rules.VERSION))
        return EXIT_OK
    if args.repository is None or args.first is None or args.second is None:
        err.write('give a repository and two tags\n')
        return EXIT_USAGE
    name = '%s..%s' % (args.first, args.second)
    try:
        from .api import diff
        report = diff(args.repository, args.first, args.second, args.source_root, args.exclude, args.max_bytes, args.git)
        if args.out:
            _write(args.out, canonical(report) + b'\n', args.repository)
    except Refusal as e:
        _refused(name, e, err)
        return EXIT_USAGE
    if args.json:
        out.write(json.dumps(report, sort_keys=True, indent=2, ensure_ascii=True) + '\n')
    else:
        _text(name, report, out)
    return EXIT_OK if report['verdict'] == 'complete' else EXIT_INCOMPLETE
