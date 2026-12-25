"""
Compares the facts of two trees. Nothing here reads a repository or a folder except through the function that gives the text of a definition:
the two sides come as reports of code-facts with the list of what was not read, and the result is plain data. Every list is ordered by the UTF-8
bytes of the paths, so that the same two trees give the same bytes on every machine. MIT licence.
"""
import re

from . import report as rep

_LINE_BREAK = re.compile(rb'\r\n|\r|\n')


class Texts:
    """The text of the definitions of the files of one folder: the SHA-256 of the lines from the keyword to the last line, with line breaks read as LF."""

    def __init__(self, read):
        self.read = read
        self.current = None
        self.lines = None

    def sha256(self, path, line, end_line):
        if self.current != path:
            self.lines = _LINE_BREAK.split(self.read(path))
            self.current = path
        return rep.sha256_hex(b'\n'.join(self.lines[line - 1:end_line]))


def _pk(path):
    return rep.key(path)


def _state_maps(end):
    """For one end: the sha256 of every file that was read, the code of every file that did not parse, and the paths that were left unread."""
    facts = end['facts']
    sha = {f['path']: f['sha256'] for f in facts['files']}
    errors = {e['path']: e['code'] for e in facts['coverage']['parse_errors']}
    unread = {u['path'] for u in end['unread']}
    return sha, errors, unread


def state(path, sha, errors, unread):
    if path in sha:
        return 'unparsed' if path in errors else 'parsed'
    if path in unread:
        return 'unread'
    return 'absent'


def files_section(a, b):
    """The files added, removed, renamed and changed, the groups of equal bytes that were not paired, and the paths that are not compared."""
    sa, ea, ua = _state_maps(a)
    sb, eb, ub = _state_maps(b)
    removed = [p for p in sa if p not in sb and p not in ub]
    added = [p for p in sb if p not in sa and p not in ua]
    by_sha_removed, by_sha_added = {}, {}
    for p in removed:
        by_sha_removed.setdefault(sa[p], []).append(p)
    for p in added:
        by_sha_added.setdefault(sb[p], []).append(p)
    renamed, groups = [], []
    for digest in sorted(set(by_sha_removed) & set(by_sha_added)):
        old, new = sorted(by_sha_removed[digest], key=_pk), sorted(by_sha_added[digest], key=_pk)
        if len(old) == 1 and len(new) == 1:
            renamed.append({'from': old[0], 'to': new[0], 'sha256': digest})
        else:
            groups.append({'sha256': digest, 'removed': old, 'added': new})
    paired_from = {r['from'] for r in renamed}
    paired_to = {r['to'] for r in renamed}
    changed = [{'path': p, 'from_sha256': sa[p], 'to_sha256': sb[p]} for p in sa if p in sb and sa[p] != sb[p]]
    unchanged = sum(1 for p in sa if p in sb and sa[p] == sb[p])
    mapping = {r['from']: r['to'] for r in renamed}
    # the paths that are not compared, by the name that they have at the second tag
    inverse = {v: k for k, v in mapping.items()}
    names = set(mapping.get(p, p) for p in list(sa) + sorted(ua, key=_pk)) | set(sb) | ub
    not_compared = []
    for q in sorted(names, key=_pk):
        p = inverse.get(q, q)
        s1, s2 = state(p, sa, ea, ua), state(q, sb, eb, ub)
        if s1 != 'absent' and s2 != 'absent' and not (s1 == 'parsed' and s2 == 'parsed'):
            row = {'path': q, 'from': s1, 'to': s2}
            if p != q:
                row['from_path'] = p
            if s1 == 'unparsed':
                row['from_code'] = ea[p]
            if s2 == 'unparsed':
                row['to_code'] = eb[q]
            not_compared.append(row)
    return {
        'added': [{'path': p, 'sha256': sb[p]} for p in sorted((p for p in added if p not in paired_to), key=_pk)],
        'removed': [{'path': p, 'sha256': sa[p]} for p in sorted((p for p in removed if p not in paired_from), key=_pk)],
        'renamed': sorted(renamed, key=lambda r: _pk(r['to'])),
        'same_bytes_not_paired': groups,
        'changed': sorted(changed, key=lambda r: _pk(r['path'])),
        'unchanged': unchanged,
    }, mapping, {r['path'] for r in not_compared}, not_compared


def _definition_rows(end, mapping, skip):
    """The definitions of one end by key: (path under the name at the second tag, kind, qualified name, number among those of that key). Rows in `skip` are counted and left out."""
    facts = end['facts']
    rows = [('function', r) for r in facts['functions']] + [('class', r) for r in facts['classes']]
    rows.sort(key=lambda t: (_pk(t[1]['file']), t[1]['line'], t[0], t[1]['qualname']))
    out, seen, left_out = {}, {}, 0
    for kind, r in rows:
        path = mapping.get(r['file'], r['file'])
        if path in skip:
            left_out += 1
            continue
        base = (path, kind, r['qualname'])
        n = seen.get(base, 0)
        seen[base] = n + 1
        out[base + (n,)] = r
    return out, left_out


def _definition_row(key, r):
    row = {'file': key[0], 'kind': key[1], 'qualname': key[2], 'line': r['line'], 'end_line': r['end_line']}
    if key[1] == 'function':
        row['complexity'] = r['complexity']
        row['nesting'] = r['nesting']
    return row


def _base_texts(r):
    return [b['text'] for b in r['bases']]


def _key_order(key):
    return (_pk(key[0]), key[2].encode('utf-8', 'surrogateescape'), key[1], key[3])


def definitions_section(a, b, mapping, skip, files_a, files_b, texts_a, texts_b):
    """The definitions added, removed, moved and changed. `files_*` give the SHA-256 of the files by path, so that a file with the same bytes at both ends is not read for its text."""
    ra, left_a = _definition_rows(a, mapping, skip)
    rb, left_b = _definition_rows(b, {}, skip)
    only_a = [k for k in ra if k not in rb]
    only_b = [k for k in rb if k not in ra]
    # a definition moved: the same kind, name and text, removed from one path and added to another, one of each
    wanted = {(k[1], k[2]) for k in only_a} & {(k[1], k[2]) for k in only_b}

    def text(side, key):
        r = (ra if side == 'a' else rb)[key]
        # the file of the first tree is read under the name it has there
        return (texts_a if side == 'a' else texts_b).sha256(r['file'], r['line'], r['end_line'])

    removed_by, added_by = {}, {}
    for k in only_a:
        if (k[1], k[2]) in wanted:
            removed_by.setdefault((k[1], k[2], text('a', k)), []).append(k)
    for k in only_b:
        if (k[1], k[2]) in wanted:
            added_by.setdefault((k[1], k[2], text('b', k)), []).append(k)
    moved, gone = [], set()
    for t in sorted(set(removed_by) & set(added_by), key=lambda t: (t[0], t[1].encode('utf-8', 'surrogateescape'), t[2])):
        old, new = removed_by[t], added_by[t]
        if len(old) == 1 and len(new) == 1 and old[0][0] != new[0][0]:
            r = ra[old[0]]
            moved.append({'kind': t[0], 'qualname': t[1], 'from_file': old[0][0], 'to_file': new[0][0], 'text_sha256': t[2],
                          'line': [r['line'], rb[new[0]]['line']]})
            gone.update(old + new)
    changed = []
    for k in sorted((k for k in ra if k in rb), key=_key_order):
        x, y = ra[k], rb[k]
        what = {}
        if k[1] == 'function':
            for f in ('complexity', 'nesting', 'decorators', 'async'):
                if x[f] != y[f]:
                    what[f] = [x[f], y[f]]
        else:
            if x['decorators'] != y['decorators']:
                what['decorators'] = [x['decorators'], y['decorators']]
            if _base_texts(x) != _base_texts(y):
                what['bases'] = [_base_texts(x), _base_texts(y)]
        # a file with the same bytes at both ends holds the same text, and is not read
        if files_a.get(x['file']) != files_b.get(y['file']):
            tx, ty = texts_a.sha256(x['file'], x['line'], x['end_line']), texts_b.sha256(y['file'], y['line'], y['end_line'])
            if tx != ty:
                what['text'] = [tx, ty]
        if what:
            changed.append({'file': k[0], 'kind': k[1], 'qualname': k[2], 'changes': what})
    return {
        'added': [_definition_row(k, rb[k]) for k in sorted((k for k in only_b if k not in gone), key=_key_order)],
        'removed': [_definition_row(k, ra[k]) for k in sorted((k for k in only_a if k not in gone), key=_key_order)],
        'moved': sorted(moved, key=lambda m: (_pk(m['to_file']), m['qualname'].encode('utf-8', 'surrogateescape'), m['kind'])),
        'changed': changed,
        'unchanged': sum(1 for k in ra if k in rb) - len(changed),
    }, left_a + left_b


def totals(end):
    """What one end holds, all of it, including what is not compared."""
    facts = end['facts']
    best = None
    for r in sorted(facts['functions'], key=lambda r: (_pk(r['file']), r['line'])):
        if best is None or r['complexity'] > best['complexity']:
            best = r
    s = facts['summary']
    out = {'files': s['files'], 'parsed': s['parsed'], 'functions': s['functions'], 'classes': s['classes'],
           'complexity': sum(r['complexity'] for r in facts['functions']),
           'max_complexity': None if best is None else {'value': best['complexity'], 'file': best['file'], 'qualname': best['qualname']},
           'imports': s['imports'], 'imports_by_kind': s['imports_by_kind'], 'imports_unresolved': s['imports_unresolved'],
           'edges': s['edges'], 'calls': s['calls']}
    return out


def _edge_rows(end, mapping, skip):
    out, left_out = {}, 0
    for e in end['facts']['edges']:
        a, b = mapping.get(e['from'], e['from']), mapping.get(e['to'], e['to'])
        if a in skip or b in skip:
            left_out += 1
            continue
        out[(a, b)] = e
    return out, left_out


def edges_section(a, b, mapping, skip):
    ea, left_a = _edge_rows(a, mapping, skip)
    eb, left_b = _edge_rows(b, {}, skip)

    def row(k, e):
        return {'from': k[0], 'to': k[1], 'relation': e['relation'], 'kinds': e['kinds'], 'statements': e['statements']}

    changed = []
    for k in sorted((k for k in ea if k in eb), key=lambda k: (_pk(k[0]), _pk(k[1]))):
        x, y = ea[k], eb[k]
        what = {}
        if x['relation'] != y['relation']:
            what['relation'] = [x['relation'], y['relation']]
        if x['kinds'] != y['kinds']:
            what['kinds'] = [x['kinds'], y['kinds']]
        if what:
            changed.append({'from': k[0], 'to': k[1], 'changes': what})
    return {
        'added': [row(k, eb[k]) for k in sorted((k for k in eb if k not in ea), key=lambda k: (_pk(k[0]), _pk(k[1])))],
        'removed': [row(k, ea[k]) for k in sorted((k for k in ea if k not in eb), key=lambda k: (_pk(k[0]), _pk(k[1])))],
        'changed': changed,
        'unchanged': sum(1 for k in ea if k in eb) - len(changed),
    }, left_a + left_b


def externals(end, mapping, skip):
    """The first parts of the modules that the imports of level 0 name and no file of the tree has, with the kinds of the imports that name them."""
    facts = end['facts']
    inside = {f['module'].split('.')[0] for f in facts['files'] if f['module']}
    found = {}
    for r in facts['imports']:
        if r['level'] != 0 or mapping.get(r['file'], r['file']) in skip:
            continue
        if r['form'] == 'import':
            names = [n['name'] for n in r['names']]
        else:
            names = [r['module']] if r['module'] else []
        for name in names:
            top = name.split('.')[0]
            if top and top not in inside:
                found.setdefault(top, set()).add(r['kind'])
    return {k: sorted(v) for k, v in found.items()}


def externals_section(a, b, mapping, skip):
    xa, xb = externals(a, mapping, skip), externals(b, {}, skip)
    names = sorted(set(xa) | set(xb), key=rep.key)
    return {
        'added': [{'name': n, 'kinds': xb[n]} for n in names if n in xb and n not in xa],
        'removed': [{'name': n, 'kinds': xa[n]} for n in names if n in xa and n not in xb],
        'changed': [{'name': n, 'kinds': [xa[n], xb[n]]} for n in names if n in xa and n in xb and xa[n] != xb[n]],
        'unchanged': sum(1 for n in names if n in xa and n in xb and xa[n] == xb[n]),
    }


def _outcome(r, mapping):
    if r['tier'] is not None:
        t = r['target']
        return ('resolved', r['tier'], mapping.get(t['file'], t['file']), t['qualname'])
    return ('open', r['reason'], None, None)


def _call_groups(end, mapping, skip):
    out, left_out = {}, 0
    for r in end['facts']['calls']:
        path = mapping.get(r['file'], r['file'])
        o = _outcome(r, mapping)
        if path in skip or (o[0] == 'resolved' and o[2] in skip):
            left_out += 1
            continue
        g = out.setdefault((path, r['caller'], r['callee']), {})
        g[o] = g.get(o, 0) + 1
    return out, left_out


def _outcome_rows(group):
    rows = []
    for o in sorted(group, key=lambda o: (o[0], o[1], rep.key(o[2] or ''), o[3] or '')):
        if o[0] == 'resolved':
            rows.append({'tier': o[1], 'target': {'file': o[2], 'qualname': o[3]}, 'reason': None, 'count': group[o]})
        else:
            rows.append({'tier': None, 'target': None, 'reason': o[1], 'count': group[o]})
    return rows


def calls_section(a, b, mapping, skip):
    ga, left_a = _call_groups(a, mapping, skip)
    gb, left_b = _call_groups(b, {}, skip)

    def order(k):
        return (_pk(k[0]), k[1].encode('utf-8', 'surrogateescape'), (k[2] or '').encode('utf-8', 'surrogateescape'))

    def row(k, g):
        return {'file': k[0], 'caller': k[1], 'callee': k[2], 'outcomes': _outcome_rows(g)}

    changed = []
    for k in sorted((k for k in ga if k in gb), key=order):
        if ga[k] != gb[k]:
            changed.append({'file': k[0], 'caller': k[1], 'callee': k[2], 'from': _outcome_rows(ga[k]), 'to': _outcome_rows(gb[k])})
    return {
        'added': [row(k, gb[k]) for k in sorted((k for k in gb if k not in ga), key=order)],
        'removed': [row(k, ga[k]) for k in sorted((k for k in ga if k not in gb), key=order)],
        'changed': changed,
        'unchanged': sum(1 for k in ga if k in gb) - len(changed),
    }, left_a + left_b


def components(adj):
    """The strongly connected components of two or more nodes of a graph given as {node: [neighbours]}, each as a sorted list, without recursion."""
    index, low, on_stack, stack, out = {}, {}, set(), [], []
    counter = 0
    for root in sorted(adj, key=rep.key):
        if root in index:
            continue
        index[root] = low[root] = counter
        counter += 1
        stack.append(root)
        on_stack.add(root)
        work = [(root, iter(adj.get(root, ())))]
        while work:
            v, it = work[-1]
            pushed = False
            for w in it:
                if w not in index:
                    index[w] = low[w] = counter
                    counter += 1
                    stack.append(w)
                    on_stack.add(w)
                    work.append((w, iter(adj.get(w, ()))))
                    pushed = True
                    break
                if w in on_stack:
                    low[v] = min(low[v], index[w])
            if pushed:
                continue
            work.pop()
            if work:
                parent = work[-1][0]
                low[parent] = min(low[parent], low[v])
            if low[v] == index[v]:
                comp = []
                while True:
                    w = stack.pop()
                    on_stack.discard(w)
                    comp.append(w)
                    if w == v:
                        break
                if len(comp) > 1:
                    out.append(sorted(comp, key=rep.key))
    out.sort(key=lambda c: [rep.key(x) for x in c])
    return out


def cycles_of(end, mapping):
    """The cycles of one end: the files that reach each other through edges that have a statement of kind module, under the names they have at the second tree."""
    adj = {}
    for e in end['facts']['edges']:
        if 'module' in e['kinds']:
            a, b = mapping.get(e['from'], e['from']), mapping.get(e['to'], e['to'])
            adj.setdefault(a, set()).add(b)
            adj.setdefault(b, set())
    return components({k: sorted(v, key=rep.key) for k, v in adj.items()})


def cycles_section(a, b, mapping, skip):
    ca, cb = cycles_of(a, mapping), cycles_of(b, {})
    left_out = 0
    keep_a, keep_b = [], []
    for side, keep in ((ca, keep_a), (cb, keep_b)):
        for c in side:
            if any(p in skip for p in c):
                left_out += 1
            else:
                keep.append(c)
    sa, sb = {tuple(c) for c in keep_a}, {tuple(c) for c in keep_b}
    order = lambda c: [rep.key(x) for x in c]  # noqa: E731
    return {
        'from': ca, 'to': cb,
        'introduced': sorted((list(c) for c in sb - sa), key=order),
        'resolved': sorted((list(c) for c in sa - sb), key=order),
        'unchanged': len(sa & sb),
    }, left_out


def compare(a, b, texts_a, texts_b):
    """The whole comparison of two ends. Each end is {'facts': the report of code-facts, 'unread': [{'path', 'reason'}]}. Returns the sections and the list of what was left out."""
    files, mapping, skip, not_compared = files_section(a, b)
    sha_a = {f['path']: f['sha256'] for f in a['facts']['files']}
    sha_b = {f['path']: f['sha256'] for f in b['facts']['files']}
    definitions, left_definitions = definitions_section(a, b, mapping, skip, sha_a, sha_b, texts_a, texts_b)
    edges, left_edges = edges_section(a, b, mapping, skip)
    calls, left_calls = calls_section(a, b, mapping, skip)
    cycles, left_cycles = cycles_section(a, b, mapping, skip)
    return {
        'files': files,
        'definitions': definitions,
        'imports': {'edges': edges, 'external': externals_section(a, b, mapping, skip)},
        'calls': calls,
        'cycles': cycles,
        'not_compared': {'paths': not_compared, 'left_out': {'definitions': left_definitions, 'edges': left_edges, 'calls': left_calls, 'cycles': left_cycles}},
    }
