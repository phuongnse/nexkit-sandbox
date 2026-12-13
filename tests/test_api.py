import inspect
import unittest

import stats


def public_functions():
    return {
        n
        for n, f in inspect.getmembers(stats, inspect.isfunction)
        if not n.startswith("_") and f.__module__ == stats.__name__
    }


class ApiTests(unittest.TestCase):
    def test_all_public_functions_listed(self):
        missing = public_functions() - set(stats.__all__)
        self.assertEqual(sorted(missing), [], "public functions missing from __all__")

    def test_all_lists_only_public_functions(self):
        extra = set(stats.__all__) - public_functions()
        self.assertEqual(sorted(extra), [], "__all__ entries that are not public functions")

    def test_all_has_no_duplicates(self):
        self.assertEqual(len(stats.__all__), len(set(stats.__all__)))
