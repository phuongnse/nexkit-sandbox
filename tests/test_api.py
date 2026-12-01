import inspect
import unittest

import stats


class ApiTests(unittest.TestCase):
    def test_all_matches_public_functions(self):
        public = {
            name
            for name, obj in inspect.getmembers(stats, inspect.isfunction)
            if obj.__module__ == stats.__name__ and not name.startswith("_")
        }
        listed = set(stats.__all__)
        self.assertEqual(public - listed, set(), msg="public functions missing from __all__")
        self.assertEqual(listed - public, set(), msg="__all__ names that are not public functions")
        self.assertEqual(len(stats.__all__), len(listed), msg="__all__ has duplicates")


if __name__ == "__main__":
    unittest.main()
