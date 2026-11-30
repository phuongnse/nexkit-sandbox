import inspect
import unittest

import stats


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.public = {
            n for n, f in inspect.getmembers(stats, inspect.isfunction)
            if not n.startswith('_') and f.__module__ == stats.__name__
        }

    def test_no_public_function_missing_from_all(self):
        missing = self.public - set(stats.__all__)
        self.assertEqual(sorted(missing), [], 'missing from __all__: %s' % sorted(missing))

    def test_all_names_only_public_functions(self):
        extra = set(stats.__all__) - self.public
        self.assertEqual(sorted(extra), [], 'not public functions of stats: %s' % sorted(extra))

    def test_all_has_no_duplicates(self):
        self.assertEqual(len(stats.__all__), len(set(stats.__all__)))


if __name__ == '__main__':
    unittest.main()
