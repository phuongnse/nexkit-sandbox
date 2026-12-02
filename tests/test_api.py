import ast
import unittest
from pathlib import Path

import stats

SOURCE = Path(__file__).resolve().parent.parent / "stats.py"


def public_functions():
    tree = ast.parse(SOURCE.read_text())
    return {
        node.name
        for node in tree.body
        if isinstance(node, ast.FunctionDef) and not node.name.startswith("_")
    }


class ApiTests(unittest.TestCase):
    def test_public_functions_are_in_all(self):
        missing = public_functions() - set(stats.__all__)
        self.assertFalse(missing, f"missing from __all__: {sorted(missing)}")

    def test_all_names_only_public_functions(self):
        extra = set(stats.__all__) - public_functions()
        self.assertFalse(extra, f"in __all__ but not public functions: {sorted(extra)}")

    def test_all_has_no_duplicates(self):
        dupes = {n for n in stats.__all__ if stats.__all__.count(n) > 1}
        self.assertFalse(dupes, f"duplicated in __all__: {sorted(dupes)}")


if __name__ == "__main__":
    unittest.main()
