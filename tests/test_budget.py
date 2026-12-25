"""The budgets of time, size, memory and git processes. The numbers were measured with scripts/measure_budget.py on the machine that I work on (a Mac with Python 3.10,
3.12 and 3.13) and are stored in tests/reference/measured.json. A run is made in a new process each time. The limits here are about ten times the time (and not less than
one second), half again the size of the report, about four times the peak memory, and a few more than the number of git processes, which does not grow with the number of
files because the files are read in batches. A slow runner does not fail a correct tool, and a change that makes it ten times slower or its report half again as large does.
MIT licence."""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'scripts'))
import measure_budget as mb  # noqa: E402

LIMITS = {
    'small.seconds': 2.0, 'small.bytes': 12500, 'small.rss': 100e6, 'small.git_processes': 20,
    'stdlib_slice.seconds': 10.0, 'stdlib_slice.bytes_per_file': 4000, 'stdlib_slice.rss': 300e6, 'stdlib_slice.git_processes': 20,
    'many_files.seconds': 6.0, 'many_files.bytes': 100000, 'many_files.rss': 100e6, 'many_files.git_processes': 20,
    'large_files.seconds': 14.0, 'large_files.bytes': 12000, 'large_files.rss': 500e6, 'large_files.git_processes': 20,
    'largest_file.seconds': 4.0, 'largest_file.bytes': 8500, 'largest_file.rss': 250e6, 'largest_file.git_processes': 20,
}


def measured():
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'reference', 'measured.json')) as f:
        return json.load(f)


def within(test, case, row, per_file=False):
    for field in ('seconds', 'rss', 'git_processes'):
        test.assertLess(row[field], LIMITS[case + '.' + field], (case, field))
    if per_file:
        test.assertLess(row['bytes'] / row['files'], LIMITS[case + '.bytes_per_file'], case)
    else:
        test.assertLess(row['bytes'], LIMITS[case + '.bytes'], case)


class Budget(unittest.TestCase):
    def test_the_made_up_project_is_read_within_the_time_the_size_and_the_memory(self):
        r = mb.small()
        self.assertEqual((r['verdict'], r['files'], r['functions']), ('complete', 8, 11))
        within(self, 'small', r)

    def test_a_slice_of_the_standard_library_is_read_within_the_budget(self):
        r = mb.stdlib_slice()
        if r is None:
            self.skipTest('the standard library of this Python is not on disk')
        self.assertEqual(r['verdict'], 'complete')
        self.assertGreater(r['files'], 90)
        within(self, 'stdlib_slice', r, per_file=True)

    def test_six_hundred_small_files_at_each_end_are_read_within_the_budget(self):
        r = mb.many_files()
        self.assertEqual((r['verdict'], r['files'], r['functions']), ('complete', 600, 1400))
        within(self, 'many_files', r)

    def test_thirty_files_of_a_megabyte_at_each_end_are_read_within_the_budget(self):
        r = mb.large_files()
        self.assertEqual((r['verdict'], r['files']), ('complete', 30))
        self.assertGreater(r['bytes_per_end'], 29000000)
        within(self, 'large_files', r)
        # the memory is a few times what one batch of the files takes and not the sum of both ends
        self.assertLess(r['rss'], 3 * r['bytes_per_end'] + 100e6)

    def test_a_file_of_the_largest_size_that_is_read_is_read_within_the_budget(self):
        r = mb.largest_file()
        self.assertEqual((r['verdict'], r['files']), ('complete', 2))
        within(self, 'largest_file', r)

    def test_the_number_of_git_processes_does_not_depend_on_the_number_of_files(self):
        counts = {mb.small()['git_processes'], mb.many_files(n=60)['git_processes'], mb.many_files(n=300)['git_processes']}
        self.assertEqual(len(counts), 1)


class Stored(unittest.TestCase):
    def test_the_stored_numbers_are_inside_the_limits_that_are_tested(self):
        b = measured()['budget']
        for key, limit in LIMITS.items():
            case, field = key.split('.')
            if field == 'bytes_per_file':
                for version, size in b[case + '.bytes'].items():
                    self.assertLess(size / b[case + '.files'][version], limit, (key, version))
                continue
            for version, value in b[key].items():
                self.assertLess(value, limit, (key, version))

    def test_the_limits_are_not_far_above_the_numbers_so_that_they_would_catch_a_change(self):
        b = measured()['budget']
        for case in ('small', 'many_files', 'large_files', 'largest_file'):
            self.assertLess(LIMITS[case + '.bytes'] / max(b[case + '.bytes'].values()), 2.0, case)
        worst = max(size / b['stdlib_slice.files'][v] for v, size in b['stdlib_slice.bytes'].items())
        self.assertLess(LIMITS['stdlib_slice.bytes_per_file'] / worst, 2.0)
        for key, limit in LIMITS.items():
            if key.endswith('.rss'):
                self.assertLess(limit / max(b[key].values()), 6.0, key)
            if key.endswith('.git_processes'):
                self.assertLessEqual(limit - max(b[key].values()), 4, key)

    def test_the_numbers_were_measured_for_three_versions_of_python(self):
        for key, by_version in measured()['budget'].items():
            self.assertEqual(sorted(by_version), ['3.10', '3.12', '3.13'], key)


if __name__ == '__main__':
    unittest.main()
