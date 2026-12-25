"""
What the README states as a number, a list, a table or an example is what the code, the stored measurements and the commands give. The timings, the fault
exercise and the cross checks of the long comparisons cannot be repeated by a test; the README states the numbers that are stored in tests/reference, and the test
checks that. MIT licence.
"""
import contextlib
import importlib.util
import io
import json
import os
import re
import unittest

from revision_diff import cli, rules
from tests import support, test_budget

ROOT = os.path.dirname(support.HERE)
TITLES = {'revision': 'Revision', 'file': 'File', 'unread': 'Unread', 'comparison': 'Comparison', 'rename': 'Rename', 'definition': 'Definition', 'move': 'Move',
          'edge': 'Edge', 'external': 'External name', 'call': 'Call', 'cycle': 'Cycle', 'verdict': 'Verdict'}


def readme():
    with open(os.path.join(ROOT, 'README.md'), encoding='utf-8') as f:
        return f.read()


def measured():
    with open(os.path.join(support.HERE, 'reference', 'measured.json'), encoding='utf-8') as f:
        return json.load(f)


def script(name):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, 'scripts', name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def table(text, header):
    """The rows of the table whose header row starts with `header`, as lists of cells without the backticks."""
    out, on = [], False
    for line in text.split('\n'):
        if line.strip().startswith('| ' + header):
            on = True
            continue
        if on:
            if not line.strip().startswith('|'):
                break
            cells = [c.strip().replace('`', '') for c in line.strip().strip('|').split('|')]
            if set(cells[0]) <= set('- '):
                continue
            out.append(cells)
    return out


def blocks(text):
    """[(language, content)] of the fenced blocks."""
    return [(g[1], g[2]) for g in re.findall(r'^( *)```(\w*)\n(.*?)^\1```', text, re.S | re.M)]


class Tables(unittest.TestCase):
    def test_the_table_of_codes_is_the_closed_list_with_its_meanings(self):
        rows = table(readme(), 'code |')
        self.assertEqual({r[0]: r[1] for r in rows}, rules.CODES)
        self.assertEqual(len(rows), len(rules.CODES))

    def test_the_table_of_reasons_that_a_file_is_not_read_is_the_closed_list(self):
        rows = table(readme(), 'reason |')
        self.assertEqual([r[0] for r in rows], list(rules.UNREAD_REASONS))
        for r in rows:
            self.assertGreater(len(r[1]), 10, r)

    def test_each_definition_of_what_the_numbers_are_is_the_text_of_the_rules(self):
        text = readme()
        self.assertEqual(sorted(TITLES), sorted(rules.QUANTITY))
        for key, body in rules.QUANTITY.items():
            self.assertIn('**%s.** %s' % (TITLES[key], body), text, key)

    def test_the_limits_that_the_text_states_are_the_limits_of_the_rules(self):
        rows = table(readme(), 'limit |')
        self.assertEqual({r[0]: int(r[1].replace(',', '')) for r in rows}, rules.LIMITS)
        self.assertIn(str(rules.DEFAULTS['max_bytes']), readme())

    def test_the_options_of_the_table_are_those_of_the_parser(self):
        rows = table(readme(), 'option |')
        stated = {r[0].split()[0] for r in rows}
        parser = cli._parser()
        actual = {s for a in parser._actions for s in a.option_strings if s.startswith('--') and s != '--help'}
        self.assertEqual(stated, actual)

    def test_the_exit_statuses_of_the_text_are_those_of_the_commands(self):
        rows = {r[0]: r[1] for r in table(readme(), 'status |')}
        self.assertEqual(sorted(rows), ['0', '1', '2'])
        self.assertEqual((cli.EXIT_OK, cli.EXIT_INCOMPLETE, cli.EXIT_USAGE), (0, 1, 2))
        repo = support.two_tags(support.V1, support.V2)
        try:
            self.assertEqual(support.run([repo.dir, 'v1', 'v2'])[0], 0)
            self.assertEqual(support.run([repo.dir, 'v1', 'nothing'])[0], 2)
        finally:
            repo.close()

    def test_the_versions_that_the_text_states_are_those_of_the_rules_and_the_package(self):
        text = readme()
        self.assertIn('git %d.%d' % rules.GIT_MINIMUM[:2], text)
        self.assertIn('code-facts %s' % rules.FACTS_VERSION, text)
        self.assertIn('revision-diff@%s' % rules.VERSION, text)
        with open(os.path.join(ROOT, 'pyproject.toml'), encoding='utf-8') as f:
            project = f.read()
        self.assertIn('version = "%s"' % rules.VERSION, project)
        self.assertIn('code-facts@%s"' % rules.FACTS_VERSION, project)
        with open(os.path.join(ROOT, '.github', 'workflows', 'test.yml'), encoding='utf-8') as f:
            self.assertIn('code-facts@%s"' % rules.FACTS_VERSION, f.read())


class Examples(unittest.TestCase):
    def test_the_example_output_is_what_the_command_writes_for_the_made_up_project(self):
        repo = support.two_tags(support.V1, support.V2)
        try:
            status, out, err = support.run([repo.dir, 'v1', 'v2'])
        finally:
            repo.close()
        self.assertEqual((status, err), (0, ''))
        shown = [b for lang, b in blocks(readme()) if lang == 'text' and b.startswith('v1..v2: complete')]
        self.assertEqual(len(shown), 1)
        lines = shown[0].rstrip('\n').split('\n')
        self.assertEqual(lines[0], 'v1..v2: complete')
        # the example holds every line of the output but the lines of what is not checked, which are named by one line
        wanted = [ln for ln in out.rstrip('\n').split('\n') if not ln.startswith('  not checked: ')]
        self.assertEqual(lines[:len(wanted)], wanted)
        self.assertEqual(lines[len(wanted):], ['  not checked: %d lines, as in the list of what the diff does not say' % len(rules.NOT_CHECKED)])

    def test_the_python_example_runs_and_gives_what_the_text_says(self):
        code = [b for lang, b in blocks(readme()) if lang == 'python']
        self.assertEqual(len(code), 1)
        repo = support.two_tags(support.V1, support.V2)
        try:
            source = code[0].replace('PATH/TO/REPOSITORY', repo.dir)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                exec(compile(source, 'README.md', 'exec'), {})
        finally:
            repo.close()
        self.assertEqual(out.getvalue().split('\n')[:2], ['complete', '1 renamed, 3 changed'])

    def test_the_command_of_the_readme_uses_the_names_of_the_program(self):
        text = readme()
        self.assertIn('revision-diff PATH/TO/REPOSITORY FROM-TAG TO-TAG', text)
        self.assertIn('python -m revision_diff', text)


class Measured(unittest.TestCase):
    def test_the_number_of_tests_is_the_number_that_the_files_declare_and_the_floor_of_the_workflow_is_close_to_it(self):
        counter = script('check_test_count')
        n = counter.declared(support.HERE)
        self.assertIn('%d tests' % n, readme())
        with open(os.path.join(ROOT, '.github', 'workflows', 'test.yml'), encoding='utf-8') as f:
            floor = int(re.search(r'--min (\d+)', f.read()).group(1))
        self.assertLessEqual(floor, n)
        self.assertGreaterEqual(floor, n - 10)

    def test_the_faults_that_the_readme_counts_are_those_of_the_script_and_the_stored_result(self):
        fe = script('fault_exercise')
        faults = fe.build()
        made = sum(1 for f in faults if f[1] is not None)
        text = readme()
        self.assertIn('%d faults' % len(faults), text)
        self.assertIn('%d made by a script from %d operators' % (made, 8), text)
        self.assertIn('%d written by hand' % (len(faults) - made), text)
        with open(os.path.join(support.HERE, 'reference', 'faults.json'), encoding='utf-8') as f:
            stored = json.load(f)
        rows = {r[0]: r[1:] for r in table(text, 'python |')}
        self.assertEqual(sorted(rows), ['3.10', '3.12', '3.13'])
        for key, row in rows.items():
            counts = {}
            for verdict, _ in stored[key]['results'].values():
                counts[verdict] = counts.get(verdict, 0) + 1
            self.assertEqual([int(x) for x in row], [counts.get('caught', 0), counts.get('TIMEOUT', 0), counts.get('EQUIVALENT', 0), 0], key)

    def test_the_cross_check_numbers_are_the_stored_ones(self):
        stored = measured()['cross_check']
        self.assertEqual(sorted(stored), ['first_private_tree', 'python_org_3_11_and_3_14', 'second_private_tree'])
        text = readme()
        for key, entry in stored.items():
            self.assertTrue(entry['agree'], key)
            for label, value in entry['rows']:
                self.assertIn('| %s | %s |' % (label, value), text, (key, label))

    def test_the_budget_table_states_the_measured_numbers_and_the_limits_of_the_test(self):
        rows = {r[0]: r[1:] for r in table(readme(), 'case |')}
        b = measured()['budget']
        limits = test_budget.LIMITS
        self.assertEqual(sorted(rows), ['large_files', 'largest_file', 'many_files', 'small', 'stdlib_slice'])
        for case, row in rows.items():
            seconds = [b[case + '.seconds'][v] for v in ('3.10', '3.12', '3.13')]
            self.assertEqual(row[0], '%.2f to %.2f' % (min(seconds), max(seconds)), case)
            self.assertEqual(row[1], '%g' % limits[case + '.seconds'], case)
            rss = [b[case + '.rss'][v] for v in ('3.10', '3.12', '3.13')]
            self.assertEqual(row[2], '%d to %d' % (min(rss) // 10 ** 6, max(rss) // 10 ** 6), case)
            self.assertEqual(row[3], '%d' % (limits[case + '.rss'] // 10 ** 6), case)

    def test_a_limit_of_time_is_at_least_five_times_the_measured_time_and_a_limit_of_memory_at_least_twice_the_peak(self):
        b = measured()['budget']
        for case in ('small', 'many_files', 'large_files', 'largest_file', 'stdlib_slice'):
            self.assertGreaterEqual(test_budget.LIMITS[case + '.seconds'] / max(b[case + '.seconds'].values()), 5, case)
            self.assertGreaterEqual(test_budget.LIMITS[case + '.rss'] / max(b[case + '.rss'].values()), 2, case)

    def test_the_random_projects_that_the_text_counts_are_those_of_the_test(self):
        from tests import test_fuzz
        self.assertIn('%d random projects' % test_fuzz.SEEDS, readme())


class Words(unittest.TestCase):
    FILES = ('README.md', 'LICENSE', 'pyproject.toml', '.gitignore')

    def tracked(self):
        out = []
        for base, dirs, names in os.walk(ROOT):
            dirs[:] = sorted(d for d in dirs if d not in ('.git', '__pycache__', 'dist', 'build') and not d.endswith('.egg-info'))
            for n in sorted(names):
                if n != '.DS_Store' and not n.endswith('.pyc'):
                    out.append(os.path.join(base, n))
        return out

    def test_no_file_has_a_long_dash_a_local_path_a_name_of_a_tool_an_address_or_a_group_word(self):
        names = [''.join(p) for p in (('cla', 'ude'), ('anth', 'ropic'), ('open', 'ai'), ('copi', 'lot'), ('chat', 'gpt'), ('son', 'net'), ('op', 'us'), ('gem', 'ini'))]
        groups = [''.join(p) for p in (('w', 'e'), ('o', 'ur'), ('o', 'urs'), ('u', 's'), ('maint', 'ainers'), ('contrib', 'utors'), ('ow', 'ner'), ('ow', 'ners'))]
        stock = [''.join(p) for p in (('A', 'I'), ('L', 'LM'), ('assist', 'ant'), ('ag', 'ent'), ('prom', 'pt'), ('gener', 'ated'))]
        places = ['/Us' + 'ers/', '/Vol' + 'umes/', '/priv' + 'ate/', 'mini' + 'forge', '.cla' + 'ude']
        for path in self.tracked():
            with open(path, encoding='utf-8') as f:
                text = f.read()
            rel = os.path.relpath(path, ROOT)
            for dash in ('\u2013', '\u2014'):
                self.assertNotIn(dash, text, rel)
            lower = text.lower()
            for name in names:
                self.assertNotIn(name, lower, rel)
            for place in places:
                self.assertNotIn(place, text, rel)
            self.assertIsNone(re.search(r'[\w.+-]+@[\w-]+\.[A-Za-z]{2,}', text), rel)
            self.assertIsNone(re.search(r'(?<![\w])[A-Za-z]:\\[A-Za-z]{2,}', text), rel)
            words = set(re.findall(r"[a-z']+", lower))
            for word in groups:
                self.assertNotIn(word, words, rel)
            plain = set(re.findall(r"[A-Za-z']+", text))
            for word in stock:
                self.assertNotIn(word, plain, rel)

    def test_the_readme_does_not_say_who_wrote_the_code_or_what_the_history_is(self):
        lower = readme().lower()
        for bad in ('i wrote', 'took no code', 'no code was copied', 'previous version', 'earlier version', 'now supports', 'rewritten', 'second version'):
            self.assertNotIn(bad, lower)
        self.assertIsNone(re.search(r'\bused to\b', lower))
        for stock in ('seamless', 'robust', 'leverage', 'delve', 'comprehensive'):
            self.assertNotIn(stock, lower)

    def test_the_readme_links_only_to_the_public_repositories_of_the_tool_and_of_code_facts(self):
        links = sorted({link.split('@')[0] for link in re.findall(r'https?://[^\s)>\]"]+', readme())})
        self.assertEqual(links, ['https://github.com/mohamedtalaat-gif/code-facts', 'https://github.com/mohamedtalaat-gif/revision-diff'])

    def test_the_readme_gives_counts_only_for_the_two_trees_that_are_not_public(self):
        text = readme()
        self.assertIn('first tree', text)
        self.assertIn('second tree', text)
        for bad in ('src/', 'cypmode', 'CYPMode', 'v1.0.0'):
            self.assertNotIn(bad, text)

    def test_the_readme_says_that_git_is_needed_at_run_time(self):
        text = readme()
        self.assertIn('git-missing', text)
        self.assertIn('git-too-old', text)
        self.assertIn('at run time', text)


if __name__ == '__main__':
    unittest.main()
