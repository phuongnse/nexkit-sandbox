import inspect
import unittest

import stats


class TestPublicApi(unittest.TestCase):
    def public_functions(self):
        return {
            name
            for name, func in inspect.getmembers(stats, inspect.isfunction)
            if not name.startswith("_") and func.__module__ == stats.__name__
        }

    def test_no_duplicates(self):
        dupes = sorted({n for n in stats.__all__ if stats.__all__.count(n) > 1})
        self.assertEqual(dupes, [], f"duplicate entries in __all__: {dupes}")

    def test_public_functions_are_in_all(self):
        missing = sorted(self.public_functions() - set(stats.__all__))
        self.assertEqual(missing, [], f"missing from __all__: {missing}")

    def test_all_names_only_public_functions(self):
        extra = sorted(set(stats.__all__) - self.public_functions())
        self.assertEqual(extra, [], f"not public functions of stats: {extra}")


if __name__ == "__main__":
    unittest.main()
