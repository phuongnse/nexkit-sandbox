import inspect
import unittest

import stats


def public_functions():
    return {
        name
        for name, func in inspect.getmembers(stats, inspect.isfunction)
        if not name.startswith("_") and func.__module__ == stats.__name__
    }


class PublicApiTests(unittest.TestCase):
    def test_no_public_function_missing_from_all(self):
        missing = public_functions() - set(stats.__all__)
        self.assertFalse(missing, f"missing from __all__: {sorted(missing)}")

    def test_all_names_only_public_functions(self):
        extra = set(stats.__all__) - public_functions()
        self.assertFalse(extra, f"not public functions: {sorted(extra)}")

    def test_all_has_no_duplicates(self):
        self.assertEqual(len(set(stats.__all__)), len(stats.__all__))
