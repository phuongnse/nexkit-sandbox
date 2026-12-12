import inspect
import unittest

import stats


class PublicApiTest(unittest.TestCase):
    def public_functions(self):
        return {
            name
            for name, func in inspect.getmembers(stats, inspect.isfunction)
            if not name.startswith("_") and func.__module__ == "stats"
        }

    def test_all_has_no_duplicates(self):
        self.assertEqual(len(stats.__all__), len(set(stats.__all__)))

    def test_public_functions_are_in_all(self):
        missing = self.public_functions() - set(stats.__all__)
        self.assertEqual(
            sorted(missing), [], f"public functions missing from __all__: {sorted(missing)}"
        )

    def test_all_names_only_public_functions(self):
        extra = set(stats.__all__) - self.public_functions()
        self.assertEqual(
            sorted(extra), [], f"__all__ names that are not public functions: {sorted(extra)}"
        )


if __name__ == "__main__":
    unittest.main()
