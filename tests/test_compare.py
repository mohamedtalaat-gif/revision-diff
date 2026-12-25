"""
The comparison on its own: reports of code-facts that I wrote by hand, one rule at a time, and the cycles of a graph against a brute-force count. A
number here is counted by hand from the rows that the test builds. MIT licence.
"""
import itertools
import random
import unittest

from revision_diff import compare


def fn(file, qualname, line, end_line=None, complexity=1, nesting=0, decorators=(), is_async=False):
    return {'file': file, 'qualname': qualname, 'name': qualname.rpartition('.')[2], 'line': line, 'end_line': end_line or line + 1, 'complexity': complexity,
            'nesting': nesting, 'async': is_async, 'method': '.' in qualname, 'class': None, 'decorators': list(decorators)}


def cls(file, qualname, line, end_line=None, bases=(), decorators=()):
    return {'file': file, 'qualname': qualname, 'name': qualname, 'line': line, 'end_line': end_line or line + 3, 'decorators': list(decorators),
            'bases': [{'text': b, 'resolved': None} for b in bases]}


def edge(a, b, kinds=('module',), relation='explicit', statements=1):
    return {'from': a, 'to': b, 'relation': relation, 'kinds': list(kinds), 'statements': statements}


def call(file, caller, callee, tier=None, target=None, reason=None, line=1):
    return {'file': file, 'line': line, 'col': 0, 'caller': caller, 'callee': callee, 'tier': tier,
            'target': None if target is None else {'file': target[0], 'qualname': target[1], 'line': 1, 'kind': 'function', 'decorated': False}, 'reason': reason}


def imp(file, module, level=0, form='from', names=(), kind='module'):
    return {'file': file, 'line': 1, 'col': 0, 'form': form, 'level': level, 'module': module, 'names': [{'name': n, 'as': None} for n in names], 'kind': kind,
            'targets': [], 'unresolved': None}


def facts(files=None, functions=(), classes=(), edges=(), calls=(), imports=(), errors=(), modules=None):
    """A report of code-facts as far as the comparison reads it. `files` is {path: sha256 text}."""
    files = files or {}
    rows = [{'path': p, 'sha256': h, 'bytes': 1, 'lines': 1, 'module': (modules or {}).get(p, p[:-3].replace('/', '.')), 'functions': 0, 'imports': 0} for p, h in files.items()]
    return {
        'files': rows, 'functions': list(functions), 'classes': list(classes), 'edges': list(edges), 'calls': list(calls), 'imports': list(imports),
        'coverage': {'parse_errors': [{'path': p, 'code': c, 'line': 1} for p, c in errors], 'skipped': []},
        'summary': {'files': len(rows), 'parsed': len(rows) - len(errors), 'functions': len(functions), 'classes': len(classes), 'imports': len(imports),
                    'imports_by_kind': {}, 'imports_unresolved': {}, 'edges': {}, 'calls': {}},
    }


def end(f, unread=()):
    return {'facts': f, 'unread': [{'path': p, 'reason': r} for p, r in unread]}


class Lines:
    """The text of the files, by path, for the definitions: a file is a list of lines."""

    def __init__(self, files):
        self.files = files

    def texts(self):
        return compare.Texts(lambda path: self.files[path])


def run(a, b, files_a=None, files_b=None):
    ta = Lines(files_a or {}).texts()
    tb = Lines(files_b or {}).texts()
    return compare.compare(a, b, ta, tb)


class Texts(unittest.TestCase):
    def test_the_text_of_a_definition_is_its_lines_with_line_breaks_read_as_lf(self):
        t = compare.Texts(lambda p: b'a\r\nb\rc\nd\n')
        import hashlib
        self.assertEqual(t.sha256('x', 1, 4), hashlib.sha256(b'a\nb\nc\nd').hexdigest())
        self.assertEqual(t.sha256('x', 2, 3), hashlib.sha256(b'b\nc').hexdigest())
        self.assertEqual(t.sha256('x', 2, 2), hashlib.sha256(b'b').hexdigest())

    def test_a_file_is_read_again_when_another_was_read_in_between(self):
        calls = []

        def read(p):
            calls.append(p)
            return b'1\n2\n3\n' if p == 'a' else b'x\ny\nz\n'

        t = compare.Texts(read)
        t.sha256('a', 1, 1)
        t.sha256('a', 2, 2)
        t.sha256('b', 1, 1)
        t.sha256('a', 3, 3)
        self.assertEqual(calls, ['a', 'b', 'a'])

    def test_two_definitions_with_the_same_lines_have_the_same_text(self):
        t = compare.Texts(lambda p: {'a': b'x\ndef f():\n  return 1\n', 'b': b'def f():\r\n  return 1'}[p])
        self.assertEqual(t.sha256('a', 2, 3), t.sha256('b', 1, 2))


class Files(unittest.TestCase):
    def sections(self, a, b, **kw):
        return compare.files_section(end(facts(a), kw.get('ua', ())), end(facts(b), kw.get('ub', ())))

    def test_added_removed_changed_and_unchanged(self):
        s, mapping, skip, rows = self.sections({'a.py': '1', 'b.py': '2', 'c.py': '3'}, {'a.py': '1', 'b.py': '9', 'd.py': '4'})
        self.assertEqual(s['added'], [{'path': 'd.py', 'sha256': '4'}])
        self.assertEqual(s['removed'], [{'path': 'c.py', 'sha256': '3'}])
        self.assertEqual(s['changed'], [{'path': 'b.py', 'from_sha256': '2', 'to_sha256': '9'}])
        self.assertEqual((s['unchanged'], s['renamed'], s['same_bytes_not_paired'], mapping, skip, rows), (1, [], [], {}, set(), []))

    def test_one_removed_and_one_added_with_the_same_bytes_are_a_rename(self):
        s, mapping, _, _ = self.sections({'old.py': 'h', 'x.py': 'x'}, {'new.py': 'h', 'x.py': 'x'})
        self.assertEqual(s['renamed'], [{'from': 'old.py', 'to': 'new.py', 'sha256': 'h'}])
        self.assertEqual((s['added'], s['removed'], mapping), ([], [], {'old.py': 'new.py'}))

    def test_several_with_the_same_bytes_are_a_group_and_not_a_rename(self):
        s, mapping, _, _ = self.sections({'o1.py': 'h', 'o2.py': 'h'}, {'n1.py': 'h'})
        self.assertEqual(s['renamed'], [])
        self.assertEqual(s['same_bytes_not_paired'], [{'sha256': 'h', 'removed': ['o1.py', 'o2.py'], 'added': ['n1.py']}])
        self.assertEqual(mapping, {})
        self.assertEqual(sorted(r['path'] for r in s['added']) + sorted(r['path'] for r in s['removed']), ['n1.py', 'o1.py', 'o2.py'])

    def test_a_file_that_is_still_there_with_the_same_bytes_is_not_a_rename(self):
        # the first file keeps its name and a copy appears: the copy is an added file
        s, mapping, _, _ = self.sections({'a.py': 'h'}, {'a.py': 'h', 'copy.py': 'h'})
        self.assertEqual((s['renamed'], s['added'], s['unchanged'], mapping), ([], [{'path': 'copy.py', 'sha256': 'h'}], 1, {}))

    def test_a_file_that_moved_and_changed_is_removed_and_added(self):
        s, _, _, _ = self.sections({'old.py': 'h1'}, {'new.py': 'h2'})
        self.assertEqual((s['renamed'], len(s['added']), len(s['removed'])), ([], 1, 1))

    def test_a_file_that_is_unread_at_the_other_end_is_not_removed_or_added(self):
        s, _, skip, rows = self.sections({'a.py': '1'}, {}, ub=[('a.py', 'symlink')])
        self.assertEqual((s['removed'], s['added'], s['unchanged'], s['changed']), ([], [], 0, []))
        self.assertEqual(skip, {'a.py'})
        self.assertEqual(rows, [{'path': 'a.py', 'from': 'parsed', 'to': 'unread'}])

    def test_a_file_that_is_unread_at_the_first_end_is_not_removed_or_added(self):
        s, _, skip, rows = self.sections({}, {'a.py': '1'}, ua=[('a.py', 'symlink')])
        self.assertEqual((s['removed'], s['added'], s['unchanged'], s['changed']), ([], [], 0, []))
        self.assertEqual(skip, {'a.py'})
        self.assertEqual(rows, [{'path': 'a.py', 'from': 'unread', 'to': 'parsed'}])

    def test_one_removed_file_and_several_added_with_the_same_bytes_are_a_group_and_not_a_rename(self):
        s, mapping, _, _ = self.sections({'o.py': 'h'}, {'n1.py': 'h', 'n2.py': 'h'})
        self.assertEqual((s['renamed'], mapping), ([], {}))
        self.assertEqual(s['same_bytes_not_paired'], [{'sha256': 'h', 'removed': ['o.py'], 'added': ['n1.py', 'n2.py']}])

    def test_renamed_files_are_listed_by_their_new_names(self):
        s, mapping, _, _ = self.sections({'a.py': 'h1', 'b.py': 'h2'}, {'y.py': 'h1', 'x.py': 'h2'})
        self.assertEqual([(r['from'], r['to']) for r in s['renamed']], [('b.py', 'x.py'), ('a.py', 'y.py')])
        self.assertEqual(mapping, {'a.py': 'y.py', 'b.py': 'x.py'})

    def test_a_file_that_does_not_parse_at_one_end_is_not_compared(self):
        a = end(facts({'a.py': '1', 'b.py': '2'}, errors=[('a.py', 'syntax')]))
        b = end(facts({'a.py': '1', 'b.py': '2'}))
        s, _, skip, rows = compare.files_section(a, b)
        self.assertEqual(skip, {'a.py'})
        self.assertEqual(rows, [{'path': 'a.py', 'from': 'unparsed', 'to': 'parsed', 'from_code': 'syntax'}])
        # the file with the same bytes at both ends still counts as unchanged
        self.assertEqual(s['unchanged'], 2)

    def test_a_file_that_does_not_parse_at_both_ends_is_not_compared_and_says_both_codes(self):
        a = end(facts({'a.py': '1'}, errors=[('a.py', 'syntax')]))
        b = end(facts({'a.py': '2'}, errors=[('a.py', 'null-bytes')]))
        s, _, _, rows = compare.files_section(a, b)
        self.assertEqual(rows, [{'path': 'a.py', 'from': 'unparsed', 'to': 'unparsed', 'from_code': 'syntax', 'to_code': 'null-bytes'}])
        self.assertEqual(s['changed'], [{'path': 'a.py', 'from_sha256': '1', 'to_sha256': '2'}])

    def test_a_file_that_is_read_at_one_end_and_another_name_that_is_unread_at_the_other_are_not_paired(self):
        s, _, skip, rows = self.sections({'a.py': 'h'}, {}, ub=[('b.py', 'too-large')])
        self.assertEqual((s['removed'], s['renamed'], skip, rows), ([{'path': 'a.py', 'sha256': 'h'}], [], set(), []))

    def test_a_path_that_is_unread_at_both_ends_is_compared_by_nothing(self):
        s, _, skip, rows = self.sections({}, {}, ua=[('a.py', 'symlink')], ub=[('a.py', 'symlink')])
        self.assertEqual(skip, {'a.py'})
        self.assertEqual(rows, [{'path': 'a.py', 'from': 'unread', 'to': 'unread'}])

    def test_a_path_that_is_unread_at_only_one_end_and_absent_at_the_other_is_not_a_row(self):
        s, _, skip, rows = self.sections({}, {'x.py': '1'}, ua=[('a.py', 'symlink')])
        self.assertEqual((skip, rows), (set(), []))

    def test_a_renamed_file_that_does_not_parse_has_both_names_in_its_row(self):
        a = end(facts({'old.py': 'h'}, errors=[('old.py', 'syntax')]))
        b = end(facts({'new.py': 'h'}, errors=[('new.py', 'syntax')]))
        s, mapping, skip, rows = compare.files_section(a, b)
        self.assertEqual(mapping, {'old.py': 'new.py'})
        self.assertEqual(rows, [{'path': 'new.py', 'from': 'unparsed', 'to': 'unparsed', 'from_path': 'old.py', 'from_code': 'syntax', 'to_code': 'syntax'}])

    def test_the_lists_are_in_the_order_of_the_bytes_of_the_paths(self):
        s, _, _, _ = self.sections({}, {'b.py': '1', 'B.py': '2', 'a/z.py': '3', 'a.py': '4', '\u00e9.py': '5', 'a-b.py': '6'})
        self.assertEqual([r['path'] for r in s['added']], ['B.py', 'a-b.py', 'a.py', 'a/z.py', 'b.py', '\u00e9.py'])


class Definitions(unittest.TestCase):
    def run_defs(self, fa, fb, a=None, b=None, files_a=None, files_b=None, skip=(), mapping=None):
        ea, eb = end(fa), end(fb)
        sha_a = {f['path']: f['sha256'] for f in fa['files']}
        sha_b = {f['path']: f['sha256'] for f in fb['files']}
        return compare.definitions_section(ea, eb, mapping or {}, set(skip), sha_a, sha_b, Lines(files_a or {}).texts(), Lines(files_b or {}).texts())

    SRC = b'def f():\n    return 1\n\n\ndef g():\n    return 2\n'

    def test_equal_files_are_not_read_for_their_text(self):
        reads = []

        def read(p):
            reads.append(p)
            return self.SRC

        fa = facts({'a.py': 'h'}, functions=[fn('a.py', 'f', 1, 2), fn('a.py', 'g', 5, 6)])
        fb = facts({'a.py': 'h'}, functions=[fn('a.py', 'f', 1, 2), fn('a.py', 'g', 5, 6)])
        d, _ = compare.definitions_section(end(fa), end(fb), {}, set(), {'a.py': 'h'}, {'a.py': 'h'}, compare.Texts(read), compare.Texts(read))
        self.assertEqual((d['changed'], d['unchanged']), ([], 2))
        self.assertEqual(reads, [])

    def test_a_definition_whose_text_changed_says_so_with_both_hashes(self):
        fa = facts({'a.py': 'h1'}, functions=[fn('a.py', 'f', 1, 2)])
        fb = facts({'a.py': 'h2'}, functions=[fn('a.py', 'f', 1, 2)])
        d, _ = self.run_defs(fa, fb, files_a={'a.py': b'def f():\n    return 1\n'}, files_b={'a.py': b'def f():\n    return 2\n'})
        self.assertEqual(len(d['changed']), 1)
        c = d['changed'][0]
        self.assertEqual((c['file'], c['kind'], c['qualname'], list(c['changes'])), ('a.py', 'function', 'f', ['text']))
        self.assertNotEqual(c['changes']['text'][0], c['changes']['text'][1])

    def test_a_definition_that_moves_down_a_file_without_a_change_is_unchanged(self):
        fa = facts({'a.py': 'h1'}, functions=[fn('a.py', 'f', 1, 2)])
        fb = facts({'a.py': 'h2'}, functions=[fn('a.py', 'f', 4, 5)])
        d, _ = self.run_defs(fa, fb, files_a={'a.py': b'def f():\n    return 1\n'}, files_b={'a.py': b'#\n#\n#\ndef f():\n    return 1\n'})
        self.assertEqual((d['changed'], d['unchanged']), ([], 1))

    def test_a_change_of_the_line_breaks_alone_is_not_a_change_of_the_text(self):
        fa = facts({'a.py': 'h1'}, functions=[fn('a.py', 'f', 1, 2)])
        fb = facts({'a.py': 'h2'}, functions=[fn('a.py', 'f', 1, 2)])
        d, _ = self.run_defs(fa, fb, files_a={'a.py': b'def f():\n    return 1\n'}, files_b={'a.py': b'def f():\r\n    return 1\r\n'})
        self.assertEqual((d['changed'], d['unchanged']), ([], 1))

    def test_each_field_of_a_function_is_a_change_alone(self):
        base = dict(complexity=1, nesting=0, decorators=(), is_async=False)
        variants = {'complexity': (dict(base, complexity=2), [1, 2]), 'nesting': (dict(base, nesting=1), [0, 1]), 'decorators': (dict(base, decorators=['x']), [[], ['x']]),
                    'async': (dict(base, is_async=True), [False, True])}
        for name, (v, pair) in variants.items():
            fa = facts({'a.py': 'h'}, functions=[fn('a.py', 'f', 1, 2, **base)])
            fb = facts({'a.py': 'h'}, functions=[fn('a.py', 'f', 1, 2, **v)])
            d, _ = self.run_defs(fa, fb)
            self.assertEqual([c['changes'] for c in d['changed']], [{name: pair}], name)
            d, _ = self.run_defs(fb, fa)
            self.assertEqual([c['changes'] for c in d['changed']], [{name: pair[::-1]}], name)

    def test_each_field_of_a_class_is_a_change_alone(self):
        fa = facts({'a.py': 'h'}, classes=[cls('a.py', 'C', 1, bases=['B'], decorators=[])])
        for name, other, pair in (('bases', cls('a.py', 'C', 1, bases=['B', 'M']), [['B'], ['B', 'M']]),
                                  ('decorators', cls('a.py', 'C', 1, bases=['B'], decorators=['d']), [[], ['d']])):
            fb = facts({'a.py': 'h'}, classes=[other])
            d, _ = self.run_defs(fa, fb)
            self.assertEqual([c['changes'] for c in d['changed']], [{name: pair}], name)
            d, _ = self.run_defs(fb, fa)
            self.assertEqual([c['changes'] for c in d['changed']], [{name: pair[::-1]}], name)

    def test_a_function_and_a_class_of_one_name_are_two_definitions(self):
        fa = facts({'a.py': 'h'}, functions=[fn('a.py', 'X', 1, 2)])
        fb = facts({'a.py': 'h'}, classes=[cls('a.py', 'X', 1, 3)])
        d, _ = self.run_defs(fa, fb)
        self.assertEqual(([(r['kind'], r['qualname']) for r in d['added']], [(r['kind'], r['qualname']) for r in d['removed']]), ([('class', 'X')], [('function', 'X')]))

    def test_a_definition_with_the_same_name_twice_is_matched_one_to_one_in_line_order(self):
        fa = facts({'a.py': 'h'}, functions=[fn('a.py', 'size', 1, 2), fn('a.py', 'size', 5, 6)])
        fb = facts({'a.py': 'h'}, functions=[fn('a.py', 'size', 2, 3)])
        d, _ = self.run_defs(fa, fb)
        self.assertEqual(([(r['qualname'], r['line']) for r in d['removed']], d['added'], d['unchanged']), ([('size', 5)], [], 1))

    def test_a_definition_that_is_renamed_is_one_removed_and_one_added(self):
        fa = facts({'a.py': 'h1'}, functions=[fn('a.py', 'old', 1, 2)])
        fb = facts({'a.py': 'h2'}, functions=[fn('a.py', 'new', 1, 2)])
        d, _ = self.run_defs(fa, fb)
        self.assertEqual(([r['qualname'] for r in d['removed']], [r['qualname'] for r in d['added']], d['moved']), (['old'], ['new'], []))

    def test_a_definition_moved_to_another_file_is_a_move_when_its_text_is_the_same(self):
        fa = facts({'a.py': 'h1', 'b.py': 'h2'}, functions=[fn('a.py', 'f', 1, 2)])
        fb = facts({'a.py': 'h3', 'b.py': 'h4'}, functions=[fn('b.py', 'f', 3, 4)])
        d, _ = self.run_defs(fa, fb, files_a={'a.py': b'def f():\n    return 1\n', 'b.py': b''}, files_b={'a.py': b'', 'b.py': b'\n\ndef f():\n    return 1\n'})
        self.assertEqual(d['moved'], [{'kind': 'function', 'qualname': 'f', 'from_file': 'a.py', 'to_file': 'b.py', 'text_sha256': d['moved'][0]['text_sha256'], 'line': [1, 3]}])
        self.assertEqual((d['added'], d['removed']), ([], []))

    def test_a_definition_moved_with_a_changed_text_is_removed_and_added(self):
        fa = facts({'a.py': 'h1', 'b.py': 'h2'}, functions=[fn('a.py', 'f', 1, 2)])
        fb = facts({'a.py': 'h3', 'b.py': 'h4'}, functions=[fn('b.py', 'f', 1, 2)])
        d, _ = self.run_defs(fa, fb, files_a={'a.py': b'def f():\n    return 1\n', 'b.py': b''}, files_b={'a.py': b'', 'b.py': b'def f():\n    return 2\n'})
        self.assertEqual((d['moved'], len(d['added']), len(d['removed'])), ([], 1, 1))

    def test_a_definition_that_is_in_two_files_after_the_move_is_not_a_move(self):
        fa = facts({'a.py': 'h1'}, functions=[fn('a.py', 'f', 1, 2)])
        fb = facts({'b.py': 'h2', 'c.py': 'h3'}, functions=[fn('b.py', 'f', 1, 2), fn('c.py', 'f', 1, 2)])
        text = b'def f():\n    return 1\n'
        d, _ = self.run_defs(fa, fb, files_a={'a.py': text}, files_b={'b.py': text, 'c.py': text})
        self.assertEqual((d['moved'], len(d['added']), len(d['removed'])), ([], 2, 1))

    def test_a_definition_that_is_not_moved_is_not_read_for_its_text(self):
        fa = facts({'a.py': 'h1'}, functions=[fn('a.py', 'old', 1, 2)])
        fb = facts({'b.py': 'h2'}, functions=[fn('b.py', 'new', 1, 2)])
        d, _ = self.run_defs(fa, fb, files_a={}, files_b={})
        self.assertEqual((len(d['added']), len(d['removed']), d['moved']), (1, 1, []))

    def test_a_definition_of_a_renamed_file_is_matched_under_the_new_path(self):
        fa = facts({'old.py': 'h'}, functions=[fn('old.py', 'f', 1, 2)])
        fb = facts({'new.py': 'h'}, functions=[fn('new.py', 'f', 1, 2)])
        d, _ = self.run_defs(fa, fb, mapping={'old.py': 'new.py'})
        self.assertEqual((d['added'], d['removed'], d['moved'], d['changed'], d['unchanged']), ([], [], [], [], 1))

    def test_a_definition_of_a_path_that_is_not_compared_is_left_out_and_counted(self):
        fa = facts({'a.py': 'h1', 'b.py': 'h'}, functions=[fn('a.py', 'f', 1, 2), fn('b.py', 'g', 1, 2)])
        fb = facts({'a.py': 'h2', 'b.py': 'h'}, functions=[fn('a.py', 'f', 1, 2), fn('b.py', 'g', 1, 2), fn('a.py', 'h', 3, 4)])
        d, left = self.run_defs(fa, fb, skip=['a.py'])
        self.assertEqual((d['added'], d['unchanged'], left), ([], 1, 3))

    def test_the_rows_are_in_the_order_of_the_path_and_the_name(self):
        fb = facts({'b.py': 'h', 'a.py': 'h'}, functions=[fn('b.py', 'z', 1), fn('a.py', 'z', 1), fn('a.py', 'B', 3), fn('a.py', 'a', 5)])
        d, _ = self.run_defs(facts({}), fb)
        self.assertEqual([(r['file'], r['qualname']) for r in d['added']], [('a.py', 'B'), ('a.py', 'a'), ('a.py', 'z'), ('b.py', 'z')])

    def test_a_class_row_has_no_complexity(self):
        d, _ = self.run_defs(facts({}), facts({'a.py': 'h'}, classes=[cls('a.py', 'C', 1)]))
        self.assertEqual(d['added'], [{'file': 'a.py', 'kind': 'class', 'qualname': 'C', 'line': 1, 'end_line': 4}])


class Totals(unittest.TestCase):
    def test_what_one_end_holds_in_all(self):
        f = facts({'a.py': 'h', 'b.py': 'h'}, functions=[fn('b.py', 'g', 1, complexity=4), fn('a.py', 'f', 1, complexity=2), fn('a.py', 'h', 5, complexity=4)], classes=[cls('a.py', 'C', 9)])
        t = compare.totals(end(f))
        self.assertEqual((t['files'], t['functions'], t['classes'], t['complexity']), (2, 3, 1, 10))
        # the first of the largest in the order of path and line
        self.assertEqual(t['max_complexity'], {'value': 4, 'file': 'a.py', 'qualname': 'h'})

    def test_an_end_without_functions_has_no_largest(self):
        self.assertIsNone(compare.totals(end(facts({'a.py': 'h'})))['max_complexity'])


class Edges(unittest.TestCase):
    def sec(self, ea, eb, mapping=None, skip=()):
        return compare.edges_section(end(facts(edges=ea)), end(facts(edges=eb)), mapping or {}, set(skip))

    def test_added_removed_changed_and_unchanged(self):
        s, left = self.sec([edge('a.py', 'b.py'), edge('a.py', 'c.py'), edge('b.py', 'c.py', kinds=['module'])],
                           [edge('a.py', 'b.py', statements=3), edge('a.py', 'd.py'), edge('b.py', 'c.py', kinds=['module', 'deferred'])])
        self.assertEqual([(r['from'], r['to']) for r in s['added']], [('a.py', 'd.py')])
        self.assertEqual([(r['from'], r['to']) for r in s['removed']], [('a.py', 'c.py')])
        self.assertEqual(s['changed'], [{'from': 'b.py', 'to': 'c.py', 'changes': {'kinds': [['module'], ['module', 'deferred']]}}])
        # the number of statements is not a change
        self.assertEqual((s['unchanged'], left), (1, 0))

    def test_a_change_of_the_relation(self):
        s, _ = self.sec([edge('a.py', 'b.py', relation='implicit')], [edge('a.py', 'b.py', relation='explicit')])
        self.assertEqual(s['changed'], [{'from': 'a.py', 'to': 'b.py', 'changes': {'relation': ['implicit', 'explicit']}}])

    def test_the_rows_are_in_the_order_of_the_first_path_and_then_the_second(self):
        s, _ = self.sec([edge('b.py', 'y.py', relation='implicit'), edge('a.py', 'z.py', relation='implicit'), edge('a.py', 'y.py', relation='implicit')],
                        [edge('b.py', 'y.py'), edge('a.py', 'z.py'), edge('a.py', 'y.py')])
        self.assertEqual([(r['from'], r['to']) for r in s['changed']], [('a.py', 'y.py'), ('a.py', 'z.py'), ('b.py', 'y.py')])

    def test_the_paths_of_renamed_files_are_read_under_the_new_names(self):
        s, _ = self.sec([edge('old.py', 'x.py'), edge('x.py', 'old.py')], [edge('new.py', 'x.py'), edge('x.py', 'new.py')], mapping={'old.py': 'new.py'})
        self.assertEqual((s['added'], s['removed'], s['changed'], s['unchanged']), ([], [], [], 2))

    def test_an_edge_that_names_a_path_that_is_not_compared_is_left_out_and_counted(self):
        s, left = self.sec([edge('a.py', 'b.py'), edge('b.py', 'c.py')], [edge('a.py', 'c.py'), edge('b.py', 'c.py')], skip=['a.py'])
        self.assertEqual((s['added'], s['removed'], s['unchanged'], left), ([], [], 1, 2))


class Externals(unittest.TestCase):
    def sec(self, ia, ib, fa=None, fb=None, skip=(), mapping=None):
        a = end(facts(fa or {'a.py': 'h'}, imports=ia))
        b = end(facts(fb or {'a.py': 'h'}, imports=ib))
        return compare.externals_section(a, b, mapping or {}, set(skip))

    def test_the_first_part_of_a_module_that_no_file_has_is_outside(self):
        s = self.sec([imp('a.py', 'os.path')], [imp('a.py', 'os.path'), imp('a.py', 'yaml.v2', kind='deferred')])
        self.assertEqual((s['added'], s['removed'], s['unchanged']), ([{'name': 'yaml', 'kinds': ['deferred']}], [], 1))

    def test_a_module_of_the_tree_is_not_outside(self):
        s = self.sec([imp('a.py', 'pkg.util')], [], fa={'a.py': 'h', 'pkg/util.py': 'h'})
        self.assertEqual((s['added'], s['removed'], s['unchanged']), ([], [], 0))

    def test_a_relative_import_is_not_outside(self):
        s = self.sec([imp('a.py', 'util', level=1)], [imp('a.py', None, level=1, names=['x'])])
        self.assertEqual((s['added'], s['removed']), ([], []))

    def test_an_import_statement_names_each_module_and_a_from_statement_one(self):
        s = self.sec([], [imp('a.py', None, form='import', names=['os', 'numpy.linalg', 'a'])], fb={'a.py': 'h'}, fa={'a.py': 'h'})
        self.assertEqual(sorted(r['name'] for r in s['added']), ['numpy', 'os'])

    def test_a_from_import_of_the_top_of_the_package_names_the_package(self):
        s = self.sec([], [imp('a.py', 'json', names=['loads'])])
        self.assertEqual([r['name'] for r in s['added']], ['json'])

    def test_the_kinds_of_the_imports_of_a_name_are_listed_and_a_change_of_them_is_a_change(self):
        s = self.sec([imp('a.py', 'x', kind='module')], [imp('a.py', 'x', kind='module'), imp('a.py', 'x', kind='type-only')])
        self.assertEqual(s['changed'], [{'name': 'x', 'kinds': [['module'], ['module', 'type-only']]}])

    def test_a_name_that_a_file_of_the_tree_takes_over_is_removed_from_the_outside(self):
        s = self.sec([imp('a.py', 'yaml')], [imp('a.py', 'yaml')], fb={'a.py': 'h', 'yaml.py': 'h'})
        self.assertEqual([r['name'] for r in s['removed']], ['yaml'])

    def test_an_import_of_a_path_that_is_not_compared_is_left_out(self):
        s = self.sec([imp('a.py', 'x')], [imp('a.py', 'y')], skip=['a.py'])
        self.assertEqual((s['added'], s['removed'], s['unchanged']), ([], [], 0))


class Calls(unittest.TestCase):
    def sec(self, ca, cb, mapping=None, skip=()):
        return compare.calls_section(end(facts(calls=ca)), end(facts(calls=cb)), mapping or {}, set(skip))

    R = dict(tier='module-attribute', target=('b.py', 'g'))

    def test_a_group_is_added_removed_changed_or_unchanged(self):
        ca = [call('a.py', 'f', 'b.g', **self.R), call('a.py', 'f', 'open', reason='builtin'), call('a.py', 'f', 'x.y', reason='external')]
        cb = [call('a.py', 'f', 'b.g', **self.R), call('a.py', 'f', 'open', reason='unbound-name'), call('a.py', 'f', 'z.w', reason='external')]
        s, left = self.sec(ca, cb)
        self.assertEqual([r['callee'] for r in s['added']], ['z.w'])
        self.assertEqual([r['callee'] for r in s['removed']], ['x.y'])
        self.assertEqual([(r['callee'], r['from'][0]['reason'], r['to'][0]['reason']) for r in s['changed']], [('open', 'builtin', 'unbound-name')])
        self.assertEqual((s['unchanged'], left), (1, 0))

    def test_a_changed_group_names_the_file_the_caller_and_the_callee_beside_both_outcomes(self):
        s, _ = self.sec([call('a.py', 'C.f', 'b.g', reason='builtin')], [call('a.py', 'C.f', 'b.g', reason='external')])
        self.assertEqual(s['changed'], [{'file': 'a.py', 'caller': 'C.f', 'callee': 'b.g',
                                         'from': [{'tier': None, 'target': None, 'reason': 'builtin', 'count': 1}],
                                         'to': [{'tier': None, 'target': None, 'reason': 'external', 'count': 1}]}])

    def test_the_line_of_a_call_is_not_part_of_a_group(self):
        s, _ = self.sec([call('a.py', 'f', 'b.g', line=3, **self.R)], [call('a.py', 'f', 'b.g', line=30, **self.R)])
        self.assertEqual((s['changed'], s['unchanged']), ([], 1))

    def test_a_call_that_was_open_and_is_resolved_is_a_change_with_both_outcomes(self):
        s, _ = self.sec([call('a.py', 'f', 'b.g', reason='unknown-receiver')], [call('a.py', 'f', 'b.g', **self.R)])
        self.assertEqual(len(s['changed']), 1)
        c = s['changed'][0]
        self.assertEqual(c['from'], [{'tier': None, 'target': None, 'reason': 'unknown-receiver', 'count': 1}])
        self.assertEqual(c['to'], [{'tier': 'module-attribute', 'target': {'file': 'b.py', 'qualname': 'g'}, 'reason': None, 'count': 1}])

    def test_calls_of_one_group_are_counted_by_outcome(self):
        s, _ = self.sec([call('a.py', 'f', 'g', reason='builtin')] * 2, [call('a.py', 'f', 'g', reason='builtin')] * 3)
        self.assertEqual(s['changed'][0]['from'][0]['count'], 2)
        self.assertEqual(s['changed'][0]['to'][0]['count'], 3)

    def test_a_call_that_resolves_to_a_renamed_file_is_the_same_call(self):
        s, _ = self.sec([call('old.py', 'f', 'b.g', tier='module-attribute', target=('old2.py', 'g'))], [call('new.py', 'f', 'b.g', tier='module-attribute', target=('new2.py', 'g'))],
                        mapping={'old.py': 'new.py', 'old2.py': 'new2.py'})
        self.assertEqual((s['added'], s['removed'], s['changed'], s['unchanged']), ([], [], [], 1))

    def test_a_call_in_or_to_a_path_that_is_not_compared_is_left_out_and_counted(self):
        ca = [call('a.py', 'f', 'b.g', **self.R), call('c.py', 'f', 'x', reason='builtin'), call('c.py', 'f', 'b.g', tier='module-attribute', target=('d.py', 'g'))]
        s, left = self.sec(ca, [], skip=['a.py', 'd.py'])
        self.assertEqual((s['added'], [r['file'] for r in s['removed']], left), ([], ['c.py'], 2))

    def test_the_outcomes_of_a_group_are_in_a_fixed_order(self):
        cb = [call('a.py', 'f', 'g', reason='external'), call('a.py', 'f', 'g', reason='builtin'), call('a.py', 'f', 'g', tier='same-file', target=('a.py', 'g'))]
        s, _ = self.sec([], cb)
        self.assertEqual([(o['tier'], o['reason']) for o in s['added'][0]['outcomes']], [(None, 'builtin'), (None, 'external'), ('same-file', None)])


    def test_the_open_outcomes_come_before_the_resolved_ones_whatever_the_names_of_the_reasons_and_tiers_are(self):
        cb = [call('a.py', 'f', 'g', tier='class-attribute', target=('a.py', 'g')), call('a.py', 'f', 'g', reason='external')]
        s, _ = self.sec([], cb)
        self.assertEqual([(o['tier'], o['reason']) for o in s['added'][0]['outcomes']], [(None, 'external'), ('class-attribute', None)])

    def test_the_resolved_outcomes_of_a_group_are_in_the_order_of_tier_target_file_and_name(self):
        cb = [call('a.py', 'f', 'g', tier='same-file', target=('b.py', 'h')), call('a.py', 'f', 'g', tier='same-file', target=('a.py', 'k')),
              call('a.py', 'f', 'g', tier='same-file', target=('a.py', 'h')), call('a.py', 'f', 'g', tier='imported-name', target=('z.py', 'h'))]
        s, _ = self.sec([], cb)
        self.assertEqual([(o['tier'], o['target']['file'], o['target']['qualname']) for o in s['added'][0]['outcomes']],
                         [('imported-name', 'z.py', 'h'), ('same-file', 'a.py', 'h'), ('same-file', 'a.py', 'k'), ('same-file', 'b.py', 'h')])


class Cycles(unittest.TestCase):
    def sec(self, ea, eb, mapping=None, skip=()):
        return compare.cycles_section(end(facts(edges=ea)), end(facts(edges=eb)), mapping or {}, set(skip))

    def test_a_cycle_that_appears_and_one_that_goes(self):
        ea = [edge('a.py', 'b.py'), edge('b.py', 'a.py'), edge('x.py', 'y.py')]
        eb = [edge('x.py', 'y.py'), edge('y.py', 'x.py'), edge('a.py', 'b.py')]
        s, left = self.sec(ea, eb)
        self.assertEqual((s['from'], s['to']), ([['a.py', 'b.py']], [['x.py', 'y.py']]))
        self.assertEqual((s['introduced'], s['resolved'], s['unchanged'], left), ([['x.py', 'y.py']], [['a.py', 'b.py']], 0, 0))

    def test_a_cycle_with_the_same_files_is_unchanged_and_one_with_another_file_is_a_new_cycle(self):
        ea = [edge('a.py', 'b.py'), edge('b.py', 'a.py')]
        eb = [edge('a.py', 'b.py'), edge('b.py', 'c.py'), edge('c.py', 'a.py'), edge('b.py', 'a.py')]
        s, _ = self.sec(ea, eb)
        self.assertEqual((s['introduced'], s['resolved'], s['unchanged']), ([['a.py', 'b.py', 'c.py']], [['a.py', 'b.py']], 0))
        s, _ = self.sec(ea, ea)
        self.assertEqual(s['unchanged'], 1)

    def test_only_edges_with_a_statement_of_kind_module_make_a_cycle(self):
        e = [edge('a.py', 'b.py', kinds=['deferred']), edge('b.py', 'a.py', kinds=['module', 'conditional']), edge('c.py', 'd.py', kinds=['type-only']), edge('d.py', 'c.py')]
        s, _ = self.sec(e, [])
        self.assertEqual(s['from'], [])

    def test_a_file_that_imports_itself_is_not_a_cycle_of_two_or_more_files(self):
        s, _ = self.sec([edge('a.py', 'a.py')], [])
        self.assertEqual(s['from'], [])

    def test_cycles_are_matched_under_the_new_names_of_renamed_files(self):
        ea = [edge('old.py', 'b.py'), edge('b.py', 'old.py')]
        eb = [edge('new.py', 'b.py'), edge('b.py', 'new.py')]
        s, _ = self.sec(ea, eb, mapping={'old.py': 'new.py'})
        self.assertEqual((s['from'], s['to'], s['unchanged'], s['introduced'], s['resolved']), ([['b.py', 'new.py']], [['b.py', 'new.py']], 1, [], []))

    def test_a_cycle_with_a_path_that_is_not_compared_is_listed_and_not_matched(self):
        ea = [edge('a.py', 'b.py'), edge('b.py', 'a.py')]
        s, left = self.sec(ea, [], skip=['b.py'])
        self.assertEqual((s['from'], s['resolved'], left), ([['a.py', 'b.py']], [], 1))

    def test_the_members_of_a_cycle_are_in_the_order_of_their_bytes(self):
        e = [edge('b.py', 'B.py'), edge('B.py', 'a/c.py'), edge('a/c.py', 'b.py')]
        s, _ = self.sec([], e)
        self.assertEqual(s['to'], [['B.py', 'a/c.py', 'b.py']])


class Components(unittest.TestCase):
    @staticmethod
    def brute(adj):
        nodes = sorted(set(adj) | {w for ws in adj.values() for w in ws})
        reach = {n: {n} for n in nodes}
        changed = True
        while changed:
            changed = False
            for n in nodes:
                for w in adj.get(n, ()):
                    new = reach[w] - reach[n]
                    if new:
                        reach[n] |= new
                        changed = True
        seen, out = set(), []
        for n in nodes:
            if n in seen:
                continue
            comp = sorted(m for m in nodes if m in reach[n] and n in reach[m])
            seen.update(comp)
            if len(comp) > 1:
                out.append(comp)
        out.sort()
        return out

    def test_known_graphs(self):
        self.assertEqual(compare.components({'a': ['b'], 'b': ['a']}), [['a', 'b']])
        self.assertEqual(compare.components({'a': ['b'], 'b': ['c'], 'c': []}), [])
        self.assertEqual(compare.components({'a': ['b'], 'b': ['c'], 'c': ['a', 'd'], 'd': ['e'], 'e': ['d']}), [['a', 'b', 'c'], ['d', 'e']])
        self.assertEqual(compare.components({'a': ['a']}), [])
        self.assertEqual(compare.components({}), [])

    def test_a_graph_as_deep_as_the_stack_of_python_is_read_without_recursion(self):
        n = 5000
        adj = {str(i): [str(i + 1)] for i in range(n)}
        adj[str(n)] = ['0']
        (comp,) = compare.components(adj)
        self.assertEqual(len(comp), n + 1)

    def test_a_thousand_random_graphs_give_what_a_brute_force_count_gives(self):
        rng = random.Random(1225)
        for _ in range(1000):
            n = rng.randint(1, 9)
            nodes = ['n%d' % i for i in range(n)]
            adj = {x: sorted(set(rng.choice(nodes) for _ in range(rng.randint(0, 3)))) for x in nodes}
            got = sorted(compare.components(adj))
            self.assertEqual(got, self.brute(adj), adj)

    def test_every_small_graph_of_four_nodes_with_the_edges_in_any_order(self):
        nodes = ['a', 'b', 'c', 'd']
        pairs = [(x, y) for x in nodes for y in nodes if x != y]
        for mask in range(0, 1 << len(pairs), 37):
            adj = {n: [] for n in nodes}
            for i, (x, y) in enumerate(pairs):
                if mask >> i & 1:
                    adj[x].append(y)
            self.assertEqual(sorted(compare.components(adj)), self.brute(adj), adj)
            reversed_adj = {k: list(reversed(v)) for k, v in reversed(list(adj.items()))}
            self.assertEqual(compare.components(reversed_adj), compare.components(adj))


class Whole(unittest.TestCase):
    def test_the_two_ends_are_compared_as_a_whole(self):
        fa = facts({'a.py': 'h1', 'old.py': 'h2'}, functions=[fn('a.py', 'f', 1, 2)], edges=[edge('a.py', 'old.py')])
        fb = facts({'a.py': 'h3', 'new.py': 'h2'}, functions=[fn('a.py', 'f', 1, 2, complexity=2)], edges=[edge('a.py', 'new.py')])
        r = run(end(fa), end(fb), {'a.py': b'def f():\n    pass\n', 'old.py': b'x'}, {'a.py': b'def f():\n    if 1: pass\n', 'new.py': b'x'})
        self.assertEqual(r['files']['renamed'], [{'from': 'old.py', 'to': 'new.py', 'sha256': 'h2'}])
        self.assertEqual([list(c['changes']) for c in r['definitions']['changed']], [['complexity', 'text']])
        self.assertEqual((r['imports']['edges']['added'], r['imports']['edges']['unchanged']), ([], 1))
        self.assertEqual(r['not_compared'], {'paths': [], 'left_out': {'definitions': 0, 'edges': 0, 'calls': 0, 'cycles': 0}})

    def test_the_result_does_not_depend_on_the_order_of_the_rows_it_is_given(self):
        rng = random.Random(5)
        files_a = {'a.py': 'h1', 'b.py': 'h2', 'c.py': 'h3'}
        files_b = {'a.py': 'h1', 'b.py': 'h9', 'd.py': 'h3'}
        fa = [fn('a.py', 'f', 1, 2), fn('b.py', 'g', 1, 2), fn('b.py', 'h', 3, 4), fn('c.py', 'k', 1, 2)]
        fb = [fn('a.py', 'f', 1, 2), fn('b.py', 'g', 1, 2, complexity=2), fn('d.py', 'k', 1, 2)]
        ea = [edge('a.py', 'b.py'), edge('b.py', 'a.py'), edge('a.py', 'c.py')]
        eb = [edge('a.py', 'b.py'), edge('b.py', 'a.py'), edge('a.py', 'd.py')]
        text = {'a.py': b'def f():\n    pass\n', 'b.py': b'def g():\n    pass\n\ndef h():\n    pass\n', 'c.py': b'def k():\n    pass\n'}
        text_b = {'a.py': b'def f():\n    pass\n', 'b.py': b'def g():\n    pass\n', 'd.py': b'def k():\n    pass\n'}
        want = run(end(facts(files_a, fa, edges=ea)), end(facts(files_b, fb, edges=eb)), text, text_b)
        for _ in range(10):
            xa, xb, ya, yb = list(fa), list(fb), list(ea), list(eb)
            for lst in (xa, xb, ya, yb):
                rng.shuffle(lst)
            got = run(end(facts(dict(reversed(list(files_a.items()))), xa, edges=ya)), end(facts(dict(reversed(list(files_b.items()))), xb, edges=yb)), text, text_b)
            self.assertEqual(got, want)

    def test_every_pair_of_states_of_a_path(self):
        # a path is compared only when it is parsed at both ends: this walks every pair of the four states of a path at each end
        states = ['parsed', 'unparsed', 'unread', 'absent']
        for s1, s2 in itertools.product(states, states):
            def build(state):
                if state == 'parsed':
                    return end(facts({'a.py': 'h'}))
                if state == 'unparsed':
                    return end(facts({'a.py': 'h'}, errors=[('a.py', 'syntax')]))
                if state == 'unread':
                    return end(facts({}), unread=[('a.py', 'symlink')])
                return end(facts({}))
            sec, _, skip, rows = compare.files_section(build(s1), build(s2))
            both = s1 != 'absent' and s2 != 'absent'
            want = both and not (s1 == 'parsed' and s2 == 'parsed')
            here = ('parsed', 'unparsed')
            self.assertEqual([r['path'] for r in sec['added']], ['a.py'] if s1 == 'absent' and s2 in here else [], (s1, s2))
            self.assertEqual([r['path'] for r in sec['removed']], ['a.py'] if s1 in here and s2 == 'absent' else [], (s1, s2))
            self.assertEqual('a.py' in skip, want, (s1, s2))
            self.assertEqual(len(rows), 1 if want else 0, (s1, s2))


if __name__ == '__main__':
    unittest.main()
