"""
The run: resolve two tags of a repository, read each tree out of the object store into a folder of its own, read the two folders with code-facts, and
compare the two reports. Nothing is checked out, nothing of the repository is written, and nothing that is read from it is run. A run that cannot be carried
out is refused with a code; a file that cannot be read or parsed is listed and the verdict says the report is incomplete. MIT licence.
"""
import os
import shutil
import tempfile

from . import compare, gitread, rules, tree
from . import report as rep
from .errors import Refusal


def _facts():
    """The code-facts that reads the trees, when it is the version that these definitions were written against."""
    try:
        import code_facts
    except ImportError:
        raise Refusal('facts-version', found=None, needed=rules.FACTS_VERSION)
    if code_facts.__version__ != rules.FACTS_VERSION:
        raise Refusal('facts-version', found=str(code_facts.__version__)[:20], needed=rules.FACTS_VERSION)
    return code_facts


def options(source_roots, exclude, max_bytes):
    """The options as they are used: the source roots written inside the tree, the patterns without repeats, and the size limit."""
    lim = rules.LIMITS
    roots = list(rules.DEFAULTS['source_roots'] if source_roots is None else source_roots)
    patterns = list(rules.DEFAULTS['exclude'] if exclude is None else exclude)
    max_bytes = rules.DEFAULTS['max_bytes'] if max_bytes is None else max_bytes
    if len(roots) > lim['max_source_roots'] or len(patterns) > lim['max_excludes']:
        raise Refusal('too-many-options', source_roots=len(roots), patterns=len(patterns))
    if not roots:
        raise Refusal('bad-option', option='source_roots', problem='at least one source root is needed')
    clean = tree.source_roots(roots)
    for p in patterns:
        if not isinstance(p, str) or p == '' or len(p) > lim['max_pattern_length'] or '\x00' in p:
            raise Refusal('bad-option', option='exclude', problem='a pattern is empty or longer than %d characters' % lim['max_pattern_length'])
    if isinstance(max_bytes, bool) or not isinstance(max_bytes, int) or not lim['min_file_bytes'] <= max_bytes <= lim['max_file_bytes']:
        raise Refusal('bad-option', option='max_bytes', problem='an integer from %d to %d' % (lim['min_file_bytes'], lim['max_file_bytes']))
    return clean, sorted(set(patterns)), max_bytes


def _read_end(git, facts_module, revision, name, workdir, roots, patterns, max_bytes):
    """One tree, read into the folder `workdir/name` and analysed. Returns the end as the comparison takes it."""
    entries = git.entries(revision['tree'])
    folders = tree.structure(entries)
    tree.check_source_roots(roots, entries, folders, name)
    targets = dict(git.blobs(tree.link_oids(entries)))
    plan = tree.plan(entries, folders, patterns, max_bytes, targets)
    if not plan['read']:
        raise Refusal('no-python-files', end=name, unread=len(plan['unread']))
    dest = os.path.join(workdir, name)
    try:
        os.mkdir(dest)
    except OSError as e:
        raise Refusal('workdir-failed', problem=type(e).__name__)
    wanted = sorted({oid: size for path, oid, size in plan['read']}.items())
    tree.write(dest, plan['read'], git.blobs(wanted))
    tree.make_roots(dest, roots)
    try:
        facts = facts_module.analyze(dest, source_roots=roots, exclude=patterns, max_bytes=max_bytes, calls='all')
    except facts_module.Refusal as e:
        raise Refusal('facts-refused', end=name, facts_code=e.code)
    unread = list(plan['unread'])
    for s in facts['coverage']['skipped']:
        unread.append({'path': s['path'], 'reason': s['reason']})
    unread.sort(key=lambda u: (rep.key(u['path']), u['reason']))
    excluded = dict(plan['excluded'])
    for k, v in facts['coverage']['excluded'].items():
        excluded[k] = excluded.get(k, 0) + v

    def read(path):
        with open(os.path.join(dest, *path.split('/')), 'rb') as f:
            return f.read()

    return {'facts': facts, 'unread': unread, 'excluded': excluded, 'revision': revision, 'texts': compare.Texts(read)}


def _end_report(end):
    facts = end['facts']
    cov = facts['coverage']
    entries = sorted([[f['path'], f['sha256'], None] for f in facts['files']] + [[u['path'], None, u['reason']] for u in end['unread']], key=lambda e: (rep.key(e[0]), e[2] or ''))
    return {
        'read': cov['read'], 'parsed': cov['parsed'], 'excluded': end['excluded'], 'unread': end['unread'], 'parse_errors': cov['parse_errors'],
        'input_sha256': rep.sha256_hex(rep.canonical(entries)),
    }


def _revision(r):
    return {'tag': r['tag'], 'kind': r['kind'], 'object': r['object'], 'commit': r['commit'], 'tree': r['tree']}


def _summary(sections, totals_a, totals_b, cov_a, cov_b):
    f, d, e, x, c, y = sections['files'], sections['definitions'], sections['imports']['edges'], sections['imports']['external'], sections['calls'], sections['cycles']
    left = sections['not_compared']['left_out']
    return {
        'files': {'added': len(f['added']), 'removed': len(f['removed']), 'renamed': len(f['renamed']), 'changed': len(f['changed']), 'unchanged': f['unchanged'],
                  'same_bytes_not_paired': len(f['same_bytes_not_paired'])},
        'definitions': {'added': len(d['added']), 'removed': len(d['removed']), 'moved': len(d['moved']), 'changed': len(d['changed']), 'unchanged': d['unchanged']},
        'edges': {'added': len(e['added']), 'removed': len(e['removed']), 'changed': len(e['changed']), 'unchanged': e['unchanged']},
        'external': {'added': len(x['added']), 'removed': len(x['removed']), 'changed': len(x['changed']), 'unchanged': x['unchanged']},
        'calls': {'added': len(c['added']), 'removed': len(c['removed']), 'changed': len(c['changed']), 'unchanged': c['unchanged']},
        'cycles': {'from': len(y['from']), 'to': len(y['to']), 'introduced': len(y['introduced']), 'resolved': len(y['resolved']), 'unchanged': y['unchanged']},
        'not_compared': {'paths': len(sections['not_compared']['paths']), 'rows': sum(left.values())},
        'unread': {'from': len(cov_a['unread']), 'to': len(cov_b['unread'])},
        'parse_errors': {'from': len(cov_a['parse_errors']), 'to': len(cov_b['parse_errors'])},
        'totals': {'from': totals_a, 'to': totals_b},
    }


def diff(repository, from_tag, to_tag, source_roots=None, exclude=None, max_bytes=None, git='git'):
    """The report of the changes between two tags of the repository at `repository`. Raises Refusal when the run cannot be carried out."""
    roots, patterns, max_bytes = options(source_roots, exclude, max_bytes)
    facts_module = _facts()
    workdir = tempfile.mkdtemp(prefix='revision-diff-')
    try:
        if isinstance(repository, str) and os.path.realpath(workdir).startswith(os.path.realpath(repository).rstrip(os.sep) + os.sep):
            raise Refusal('workdir-failed', problem='the folder for temporary files is inside the repository')
        home = os.path.join(workdir, 'home')
        try:
            os.mkdir(home)
        except OSError as e:
            raise Refusal('workdir-failed', problem=type(e).__name__)
        repo = gitread.open_repository(repository, git, home)
        first, second = repo.tag(from_tag), repo.tag(to_tag)
        end_a = _read_end(repo, facts_module, first, 'from', workdir, roots, patterns, max_bytes)
        end_b = end_a if first['tree'] == second['tree'] else _read_end(repo, facts_module, second, 'to', workdir, roots, patterns, max_bytes)
        sections = compare.compare(end_a, end_b, end_a['texts'], end_b['texts'])
    finally:
        shutil.rmtree(workdir, ignore_errors=True)
    cov_a, cov_b = _end_report(end_a), _end_report(end_b)
    complete = (not cov_a['unread'] and not cov_b['unread'] and not cov_a['parse_errors'] and not cov_b['parse_errors']
                and not sections['not_compared']['paths'])
    facts_a = end_a['facts']
    return {
        'tool': rules.TOOL,
        'version': rules.VERSION,
        'verdict': 'complete' if complete else 'incomplete',
        'provenance': {
            'tool_version': rules.VERSION, 'rules_sha256': rep.rules_sha256(), 'facts_version': facts_a['version'],
            'facts_rules_sha256': facts_a['provenance']['rules_sha256'],
            'input_sha256': rep.sha256_hex(rep.canonical([cov_a['input_sha256'], cov_b['input_sha256']])),
            'parameters': {'source_roots': roots, 'exclude': patterns, 'max_bytes': max_bytes},
        },
        'revisions': {'from': _revision(first), 'to': _revision(second), 'same_tree': first['tree'] == second['tree']},
        'coverage': {'grammar': facts_a['coverage']['grammar'], 'from': cov_a, 'to': cov_b},
        'files': sections['files'],
        'definitions': sections['definitions'],
        'imports': sections['imports'],
        'calls': sections['calls'],
        'cycles': sections['cycles'],
        'not_compared': sections['not_compared'],
        'summary': _summary(sections, compare.totals(end_a), compare.totals(end_b), cov_a, cov_b),
        'not_checked': rules.NOT_CHECKED,
    }
