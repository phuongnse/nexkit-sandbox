import unittest

from stats import mean_of_seventh_powers


class SeventhPowersTests(unittest.TestCase):
    def test_values(self):
        self.assertEqual(mean_of_seventh_powers([1, 2]), 64.5)
        self.assertEqual(mean_of_seventh_powers(v for v in [-1, 1]), 0)

    def test_empty(self):
        with self.assertRaises(ValueError):
            mean_of_seventh_powers([])


if __name__ == "__main__":
    unittest.main()
