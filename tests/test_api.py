import inspect
import unittest

import stats


class ApiTests(unittest.TestCase):
    def test_all_matches_public_functions(self):
        public = {
            n
            for n, o in vars(stats).items()
            if inspect.isfunction(o)
            and o.__module__ == stats.__name__
            and not n.startswith("_")
        }
        listed = set(stats.__all__)
        self.assertEqual(sorted(public - listed), [], "public functions missing from __all__")
        self.assertEqual(sorted(listed - public), [], "__all__ names that are not public functions")

    def test_all_has_no_duplicates(self):
        self.assertEqual(len(stats.__all__), len(set(stats.__all__)))


if __name__ == "__main__":
    unittest.main()
