import inspect
import unittest

import stats


def public_functions():
    return {
        name
        for name, obj in vars(stats).items()
        if inspect.isfunction(obj)
        and obj.__module__ == stats.__name__
        and not name.startswith("_")
    }


class ApiTests(unittest.TestCase):
    def test_public_functions_are_in_all(self):
        missing = public_functions() - set(stats.__all__)
        self.assertEqual(missing, set(), f"missing from __all__: {sorted(missing)}")

    def test_all_names_only_public_functions(self):
        extra = set(stats.__all__) - public_functions()
        self.assertEqual(extra, set(), f"not public functions: {sorted(extra)}")

    def test_all_has_no_duplicates(self):
        self.assertEqual(len(stats.__all__), len(set(stats.__all__)))


if __name__ == "__main__":
    unittest.main()
