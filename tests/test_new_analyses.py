import unittest
import pandas as pd
from src import extra_data, filmography_data


class NewAnalysisTests(unittest.TestCase):
    def test_surprises(self):
        rows = [{"name": "A", "rating": 5, "tmdb_rating": 6},
                {"name": "B", "rating": 1, "tmdb_rating": 8}]
        result = extra_data.rating_surprises(rows)
        self.assertEqual(result["higher"][0]["difference"], 2)
        self.assertEqual(result["lower"][0]["difference"], -3)

    def test_rating_changes(self):
        history = {("A", 2000): [{"date": "2020-01-01", "rating": 3, "rewatch": False},
                                 {"date": "2021-01-01", "rating": 4, "rewatch": True}],
                   ("B", 2001): [{"date": "2020-01-01", "rating": 3, "rewatch": False},
                                 {"date": "2021-01-01", "rating": 3, "rewatch": True}]}
        self.assertEqual([r["name"] for r in extra_data.rating_changes(history, "2021")], ["A", "B"])
        history[("C", 2002)] = [{"date": "2021-01-01", "rating": None, "rewatch": True},
                               {"date": "2021-02-01", "rating": None, "rewatch": True}]
        self.assertEqual(extra_data.rating_changes(history, "2021")[0]["name"], "C")

    def test_completion(self):
        films = [{"name": "A", "year": 2000, "directors": ["D"]}]
        cache = {"filmography|||D": [{"title": "A", "release": "2000-01-01"},
                                     {"title": "B", "release": "2001-01-01"}]}
        self.assertEqual(filmography_data.completion(films, cache, "2020-01-01")[0]["percent"], 50)

    def test_watchlist_cutoff(self):
        rows = pd.DataFrame([{"Name": "A", "Date": "2020-01-01"},
                             {"Name": "B", "Date": "2022-01-01"}])
        self.assertEqual([r["name"] for r in extra_data.watchlist_aging(rows, "2020")], ["A"])
