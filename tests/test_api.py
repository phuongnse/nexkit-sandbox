import inspect
import unittest

import stats


class ApiTests(unittest.TestCase):
    def public_functions(self):
        return {
            name
            for name, func in inspect.getmembers(stats, inspect.isfunction)
            if not name.startswith("_") and func.__module__ == stats.__name__
        }

    def test_all_lists_every_public_function(self):
        missing = self.public_functions() - set(stats.__all__)
        self.assertFalse(missing, f"missing from __all__: {sorted(missing)}")

    def test_all_names_only_public_functions(self):
        extra = set(stats.__all__) - self.public_functions()
        self.assertFalse(extra, f"not public functions of stats: {sorted(extra)}")

    def test_all_has_no_duplicates(self):
        self.assertEqual(len(stats.__all__), len(set(stats.__all__)))


if __name__ == "__main__":
    unittest.main()
