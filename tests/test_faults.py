"""
The script that puts faults into a copy of the package: that its list is the same every time, that every fault is a real change of the source that still is
Python, that the answers to the faults that were not caught name tests that exist, and that the stored results of the three interpreters are those of the source
that is here. The run of the faults itself is not made by a test; it takes some hours. MIT licence.
"""
import ast
import collections
import hashlib
import importlib.util
import json
import os
import unittest

from tests import support

ROOT = os.path.dirname(support.HERE)
INTERPRETERS = ('3.10', '3.12', '3.13')


def script():
    spec = importlib.util.spec_from_file_location('fault_exercise', os.path.join(ROOT, 'scripts', 'fault_exercise.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def stored():
    with open(os.path.join(support.HERE, 'reference', 'faults.json'), encoding='utf-8') as f:
        return json.load(f)


def known_test_ids():
    """The dotted names of every test of the test files, read from the source."""
    out = set()
    for name in sorted(os.listdir(support.HERE)):
        if name.startswith('test_') and name.endswith('.py'):
            with open(os.path.join(support.HERE, name), encoding='utf-8') as f:
                tree = ast.parse(f.read())
            for node in tree.body:
                if isinstance(node, ast.ClassDef):
                    for item in node.body:
                        if isinstance(item, ast.FunctionDef) and item.name.startswith('test'):
                            out.add('tests.%s.%s.%s' % (name[:-3], node.name, item.name))
    return out


class List(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fe = script()
        cls.faults = cls.fe.build()

    def test_the_list_is_the_same_every_time_and_has_about_three_hundred_faults(self):
        again = script().build()
        self.assertEqual(self.faults, again)
        self.assertGreaterEqual(len(self.faults), 300)
        self.assertLessEqual(len(self.faults), 450)

    def test_every_fault_changes_its_file_once_and_leaves_it_python(self):
        self.assertEqual(self.fe.check_places(self.faults), 0)

    def test_the_faults_are_of_every_operator_and_in_every_file_of_the_package(self):
        kinds = collections.Counter()
        files = collections.Counter(f[0] for f in self.faults)
        for f in self.faults:
            if f[1] is not None:
                kinds[f[5].rsplit('(', 1)[1].split(',')[0]] += 1
        self.assertEqual(sorted(kinds), ['arithmetic', 'bool', 'boolean', 'compare', 'inverted test', 'jump', 'not', 'number'])
        self.assertEqual(sorted(files), sorted(self.fe.FILES))
        self.assertGreaterEqual(sum(1 for f in self.faults if f[1] is None), 50)

    def test_a_fault_is_not_made_where_the_old_text_is_not_found(self):
        name, line, col, old, new, what = self.faults[0]
        with open(os.path.join(ROOT, 'revision_diff', name), encoding='utf-8') as f:
            text = f.read()
        self.assertIsNone(self.fe.apply((name, line, col + 1, old, new, what), text) if line is not None and text.split('\n')[line][col + 1:col + 1 + len(old)] != old else None)
        self.assertIsNone(self.fe.apply((name, None, None, 'text that is nowhere in the file \x00', 'x', 'w'), text))
        twice = 'x = 1\nx = 1\n'
        self.assertIsNone(self.fe.apply((name, None, None, 'x = 1', 'x = 2', 'w'), twice))
        self.assertEqual(self.fe.apply((name, None, None, 'x = 1\nx = 1', 'x = 2', 'w'), twice), 'x = 2\n')

    def test_the_places_of_a_made_up_source_are_found_by_the_rules_of_the_operators(self):
        src = 'def f(a, b):\n    if a == b and not b:\n        return a + 1\n    while a in b:\n        continue\n    return True\n'
        old_root = self.fe.ROOT
        work = support.Work()
        self.addCleanup(work.close)
        os.makedirs(work.path('revision_diff'))
        with open(work.path('revision_diff', 'x.py'), 'w') as f:
            f.write(src)
        self.fe.ROOT = work.dir
        try:
            found = [(old, new, kind) for _, _, old, new, kind in self.fe.places('x.py')]
        finally:
            self.fe.ROOT = old_root
        self.assertEqual(sorted(found), sorted([
            ('==', '!=', 'compare'), ('and', 'or', 'boolean'), ('not ', '', 'not'), ('a == b and not b', 'not (a == b and not b)', 'inverted test'),
            ('+', '-', 'arithmetic'), ('1', '2', 'number'), ('in', 'not in', 'compare'), ('a in b', 'not (a in b)', 'inverted test'), ('continue', 'pass', 'jump'),
            ('True', 'False', 'bool')]))


class Answers(unittest.TestCase):
    def test_every_fault_that_is_not_caught_is_answered_by_a_test_that_exists(self):
        fe = script()
        ids = known_test_ids()
        whats = {f[5] for f in script().build()}
        for what, test in fe.EQUIVALENT.items():
            self.assertIn(what, whats)
            self.assertIn(test, ids, what)

    def test_the_answers_name_no_test_of_this_file_or_of_the_readme(self):
        for what, test in script().EQUIVALENT.items():
            self.assertNotIn('test_faults', test)
            self.assertNotIn('test_readme', test)


class Stored(unittest.TestCase):
    def test_the_stored_results_are_those_of_this_source_for_three_interpreters(self):
        fe = script()
        data = stored()
        self.assertEqual(sorted(data), sorted(INTERPRETERS))
        faults = fe.build()
        hashes = fe.source_hashes()
        for key in INTERPRETERS:
            r = data[key]
            self.assertEqual(r['sources'], hashes, key)
            self.assertFalse(r['partial'], key)
            self.assertEqual(r['faults'], len(faults), key)
            self.assertEqual(sorted(r['results'], key=int), [str(i) for i in range(len(faults))], key)
            for i, fault in enumerate(faults):
                said = r['results'][str(i)][1]
                self.assertTrue(said == fault[5] or said.startswith(fault[5] + ' | '), (key, i))

    def test_no_fault_survived_without_an_answer_and_none_ran_out_of_time_or_missed_its_place(self):
        for key, r in stored().items():
            counts = collections.Counter(v[0] for v in r['results'].values())
            self.assertEqual(set(counts) - {'caught', 'EQUIVALENT', 'TIMEOUT'}, set(), key)
            self.assertEqual(counts['TIMEOUT'] + counts['caught'] + counts['EQUIVALENT'], len(r['results']), key)

    def test_the_faults_that_are_equivalent_are_the_same_for_every_interpreter(self):
        sets = []
        for key, r in stored().items():
            sets.append({v[1] for v in r['results'].values() if v[0] == 'EQUIVALENT'})
        self.assertEqual(sets[0], sets[1])
        self.assertEqual(sets[1], sets[2])
        self.assertEqual(sets[0], set(script().EQUIVALENT))

    def test_the_hash_of_the_source_is_that_of_the_files(self):
        h = hashlib.sha256()
        with open(os.path.join(ROOT, 'revision_diff', 'api.py'), 'rb') as f:
            h.update(f.read())
        self.assertEqual(script().source_hashes()['api.py'], h.hexdigest())


if __name__ == '__main__':
    unittest.main()
