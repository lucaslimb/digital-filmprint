import unittest
from src.release_data import theatrical_date


class TheatricalDateTests(unittest.TestCase):
    def test_earliest_theatrical_release(self):
        payload = {"results": [{"release_dates": [
            {"type": 1, "release_date": "2020-01-01T00:00:00Z"},
            {"type": 3, "release_date": "2020-03-10T00:00:00Z"},
            {"type": 2, "release_date": "2020-02-01T00:00:00Z"},
            {"type": 4, "release_date": "2019-01-01T00:00:00Z"},
        ]}]}
        self.assertEqual(theatrical_date(payload), "2020-02-01")

    def test_missing_and_invalid_dates(self):
        self.assertIsNone(theatrical_date({"results": [{"release_dates": [
            {"type": 3, "release_date": ""}, {"type": 2, "release_date": None}
        ]}]}))


if __name__ == "__main__":
    unittest.main()
