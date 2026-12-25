"""
The fixed values: what the hash of the rules covers, that the closed list of codes is closed on both sides (every code that is raised is in the list and every
code in the list is raised somewhere and is asserted by a test), and that what I wrote here again from code-facts is still what code-facts has. MIT licence.
"""
import ast
import copy
import glob
import os
import re
import unittest

import code_facts
import code_facts.rules as facts_rules

from revision_diff import report as rep
from revision_diff import rules
from revision_diff.errors import Refusal
from tests import support

PACKAGE = os.path.join(support.ROOT, 'revision_diff')


def raised_codes():
    """The codes that the source raises, by a walk of its syntax trees: the first argument of every call of Refusal that is a string."""
    found = {}
    for path in sorted(glob.glob(os.path.join(PACKAGE, '*.py'))):
        with open(path, encoding='utf-8') as f:
            tree = ast.parse(f.read())
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == 'Refusal' and node.args and isinstance(node.args[0], ast.Constant):
                found.setdefault(node.args[0].value, []).append(os.path.basename(path))
    return found


class Hash(unittest.TestCase):
    def test_the_hash_of_the_rules_is_the_recorded_one(self):
        with open(os.path.join(support.HERE, 'rules_sha256.txt'), encoding='ascii') as f:
            recorded = f.read().strip()
        self.assertEqual(rep.rules_sha256(), recorded, 'the rules changed: record the new hash in tests/rules_sha256.txt and say why in the README')

    def test_each_value_that_decides_what_a_report_holds_is_in_the_hash(self):
        base = rep.rules_sha256()
        for name in ('QUANTITY', 'LIMITS', 'DEFAULTS', 'MODES', 'CODES'):
            table = getattr(rules, name)
            saved = copy.deepcopy(table)
            key = next(iter(table))
            try:
                table[key] = 'changed' if not isinstance(saved[key], int) else saved[key] + 1
                self.assertNotEqual(rep.rules_sha256(), base, name)
            finally:
                table.clear()
                table.update(saved)
        saved = copy.deepcopy(rules.NOT_CHECKED)
        try:
            rules.NOT_CHECKED.append({'item': 'x', 'status': 'y'})
            self.assertNotEqual(rep.rules_sha256(), base, 'NOT_CHECKED')
        finally:
            rules.NOT_CHECKED[:] = saved
        self.assertEqual(rep.rules_sha256(), base)

    def test_each_tuple_and_number_of_the_rules_is_in_the_hash(self):
        base = rep.rules_sha256()
        for name in ('FACTS_VERSION', 'GIT_MINIMUM', 'EXCLUDED_DIRS', 'EXCLUDE_REASONS', 'UNREAD_REASONS', 'STATES', 'DEFINITION_FIELDS', 'TAG_KINDS', 'VERDICTS'):
            saved = getattr(rules, name)
            try:
                setattr(rules, name, saved + ('x',) if isinstance(saved, tuple) else saved + 'x')
                self.assertNotEqual(rep.rules_sha256(), base, name)
            finally:
                setattr(rules, name, saved)
        self.assertEqual(rep.rules_sha256(), base)

    def test_the_hash_is_a_sha256(self):
        self.assertRegex(rep.rules_sha256(), r'^[0-9a-f]{64}$')

    def test_the_version_is_the_same_in_the_package_the_command_and_the_report(self):
        import revision_diff
        self.assertEqual(revision_diff.__version__, rules.VERSION)
        self.assertEqual(rules.VERSION, '1.0.0')
        self.assertEqual(support.run(['--version'])[1].strip(), 'revision-diff ' + rules.VERSION)


class Values(unittest.TestCase):
    def test_each_limit_and_default_has_the_value_that_i_chose_for_it(self):
        self.assertEqual(rules.LIMITS, {
            'max_files': 50000, 'max_total_bytes': 1000000000, 'max_entries': 2000000, 'max_tag_bytes': 255, 'max_source_roots': 8, 'max_excludes': 64,
            'max_pattern_length': 200, 'min_file_bytes': 1000, 'max_file_bytes': 50000000, 'max_component_bytes': 255, 'max_path_bytes': 700,
            'max_link_bytes': 4096, 'max_batch_bytes': 32000000, 'max_path_depth': 400})
        self.assertEqual(rules.DEFAULTS, {'source_roots': ['.'], 'exclude': [], 'max_bytes': 5000000})
        self.assertEqual(rules.GIT_MINIMUM, (2, 30, 0))


class SameAsCodeFacts(unittest.TestCase):
    def test_the_version_that_is_installed_is_the_version_that_the_definitions_were_written_against(self):
        self.assertEqual(code_facts.__version__, rules.FACTS_VERSION)

    def test_the_folders_that_are_left_out_are_those_of_code_facts(self):
        self.assertEqual(rules.EXCLUDED_DIRS, facts_rules.EXCLUDED_DIRS)
        self.assertEqual(rules.EXCLUDE_REASONS, facts_rules.EXCLUDE_REASONS)

    def test_the_limits_that_both_have_are_the_same(self):
        for k, v in rules.LIMITS.items():
            if k in facts_rules.LIMITS:
                self.assertEqual(v, facts_rules.LIMITS[k], k)

    def test_the_defaults_that_both_have_are_the_same(self):
        for k, v in rules.DEFAULTS.items():
            self.assertEqual(v, facts_rules.DEFAULTS[k], k)

    def test_every_reason_of_code_facts_for_an_entry_that_was_not_read_is_a_reason_here(self):
        self.assertLessEqual(set(facts_rules.SKIP_REASONS), set(rules.UNREAD_REASONS))

    def test_the_states_are_the_four_that_a_path_can_have_at_an_end(self):
        self.assertEqual(rules.STATES, ('parsed', 'unparsed', 'unread', 'absent'))

    def test_the_definition_fields_are_all_that_a_changed_definition_can_name(self):
        self.assertEqual(rules.DEFINITION_FIELDS, ('complexity', 'nesting', 'decorators', 'async', 'bases', 'text'))

    def test_the_modes_are_those_that_git_writes_for_a_file_a_link_and_a_submodule(self):
        self.assertEqual(sorted(rules.MODES), ['100644', '100755', '120000', '160000'])
        self.assertEqual(set(rules.MODES.values()), {'file', 'link', 'submodule'})


class Codes(unittest.TestCase):
    def test_a_code_that_is_not_in_the_list_is_a_mistake_in_the_source_and_not_a_refusal(self):
        with self.assertRaises(ValueError):
            Refusal('not-in-the-list')

    def test_every_code_that_the_source_raises_is_in_the_list(self):
        for code in raised_codes():
            self.assertIn(code, rules.CODES, code)

    def test_every_code_in_the_list_is_raised_somewhere_in_the_source(self):
        raised = set(raised_codes())
        self.assertEqual(sorted(set(rules.CODES) - raised), [])

    def test_every_code_has_one_plain_sentence_in_ascii_without_a_final_stop(self):
        for code, text in rules.CODES.items():
            self.assertRegex(code, r'^[a-z]+(-[a-z]+)*$')
            self.assertTrue(text and text.isascii() and not text.endswith('.') and '\n' not in text, code)

    def test_every_code_is_asserted_by_a_test_that_makes_it_happen(self):
        text = ''
        for path in sorted(glob.glob(os.path.join(support.HERE, 'test_*.py'))):
            if os.path.basename(path) in ('test_rules.py', 'test_readme.py', 'test_faults.py'):
                continue
            with open(path, encoding='utf-8') as f:
                text += f.read()
        for code in rules.CODES:
            self.assertRegex(text, r"""['"]%s['"]""" % re.escape(code), code)

    def test_the_detail_of_a_refusal_is_kept(self):
        e = Refusal('bad-option', option='x')
        self.assertEqual((e.code, e.detail), ('bad-option', {'option': 'x'}))
        self.assertEqual(str(e), 'bad-option')


class Words(unittest.TestCase):
    def test_every_text_of_the_rules_is_ascii_and_has_no_dash(self):
        texts = list(rules.QUANTITY.values()) + list(rules.CODES.values())
        for row in rules.NOT_CHECKED:
            texts += [row['item'], row['status']]
        for t in texts:
            self.assertTrue(t.isascii(), t)
            self.assertNotIn(' - ', t)

    def test_every_quantity_has_a_definition_and_the_list_is_the_one_that_the_report_uses(self):
        self.assertEqual(sorted(rules.QUANTITY), sorted(['revision', 'file', 'unread', 'comparison', 'rename', 'definition', 'move', 'edge', 'external', 'call', 'cycle', 'verdict']))
        for k, v in rules.QUANTITY.items():
            self.assertGreater(len(v), 80, k)


if __name__ == '__main__':
    unittest.main()
