import inspect
import unittest

import stats


class ApiTests(unittest.TestCase):
    def public_functions(self):
        return {
            name
            for name, f in inspect.getmembers(stats, inspect.isfunction)
            if not name.startswith("_") and f.__module__ == stats.__name__
        }

    def test_public_functions_are_in_all(self):
        missing = sorted(self.public_functions() - set(stats.__all__))
        self.assertEqual(missing, [], f"missing from __all__: {missing}")

    def test_all_names_only_public_functions(self):
        extra = sorted(set(stats.__all__) - self.public_functions())
        self.assertEqual(extra, [], f"not public functions: {extra}")


if __name__ == "__main__":
    unittest.main()
