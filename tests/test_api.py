import inspect
import unittest

import stats


class TestPublicApi(unittest.TestCase):
    def test_all_matches_public_functions(self):
        public = {
            name
            for name, func in inspect.getmembers(stats, inspect.isfunction)
            if not name.startswith("_") and func.__module__ == stats.__name__
        }
        listed = set(stats.__all__)
        missing = sorted(public - listed)
        extra = sorted(listed - public)
        self.assertEqual(missing, [], f"public functions missing from __all__: {missing}")
        self.assertEqual(extra, [], f"__all__ names that are not public functions: {extra}")

    def test_all_has_no_duplicates(self):
        self.assertEqual(len(stats.__all__), len(set(stats.__all__)))


if __name__ == "__main__":
    unittest.main()
