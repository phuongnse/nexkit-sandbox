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
        for name in sorted(public_functions()):
            with self.subTest(name=name):
                self.assertIn(name, stats.__all__, f"{name} is missing from __all__")

    def test_all_names_are_public_functions(self):
        public = public_functions()
        for name in stats.__all__:
            with self.subTest(name=name):
                self.assertTrue(hasattr(stats, name), f"{name} in __all__ does not exist")
                self.assertIn(name, public, f"{name} in __all__ is not a public function")

    def test_all_has_no_duplicates(self):
        self.assertEqual(len(stats.__all__), len(set(stats.__all__)))


if __name__ == "__main__":
    unittest.main()
