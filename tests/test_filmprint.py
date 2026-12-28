import json
import re
import unittest
from unittest.mock import patch

import pandas as pd

from src.filmprint import build_journal, generate_journal


class JournalTests(unittest.TestCase):
    def setUp(self):
        films = pd.DataFrame([
            {"Name": "A", "Year": 1995, "Letterboxd URI": "a"},
            {"Name": "B", "Year": 2001, "Letterboxd URI": "b"},
        ])
        diary = pd.DataFrame([
            {"Name": "A", "Year": 1995, "Letterboxd URI": "a", "Watched Date": "2025-01-01", "Rating": 4, "Rewatch": "No", "Tags": " Noir"},
            {"Name": "A", "Year": 1995, "Letterboxd URI": "a", "Watched Date": "2026-02-02", "Rating": 5, "Rewatch": "Yes", "Tags": "Noir"},
            {"Name": "B", "Year": 2001, "Letterboxd URI": "b", "Watched Date": "2026-02-03", "Rating": None, "Rewatch": "No", "Tags": ""},
        ])
        diary["Letterboxd URI"] = ["entry-1", "entry-2", "entry-3"]
        self.data = {
            "watched": films,
            "ratings": films.assign(Rating=[4.5, None]),
            "diary": diary,
            "profile": pd.DataFrame([{"Username": "tester", "Favorite Films": "a", "Date Joined": "2020-01-01"}]),
            "reviews": pd.DataFrame([
                {"Date": "2026-02-03", "Name": "B", "Year": 2001, "Rating": 4, "Review": "<p>A good film.</p>"}
            ]),
            "liked_films": pd.DataFrame(columns=["Date"]),
            "watchlist": pd.DataFrame(columns=["Date"]),
        }
        self.cache = {
            "A|||1995": {"genres": ["Drama"], "directors": ["Director"], "cast": ["Actor"], "runtime": 100, "poster_path": "/a.jpg", "countries": ["France"], "original_language": "fr", "cast_genders": [1], "crew_roles": {"music": [{"name": "Composer", "gender": 2}], "writers": [{"name": "Writer", "gender": 0}]}},
            "B|||2001": {"genres": ["Drama"], "runtime": 35},
        }

    def test_periods_and_measures(self):
        with patch("src.filmprint.analyzer.get_tmdb_api_key", return_value=""), \
             patch("src.filmprint.analyzer._load_cache"), \
             patch("src.filmprint.analyzer._cache", self.cache):
            journal = build_journal(self.data)
        all_time = journal["periods"]["all"]
        year = journal["periods"]["2026"]
        self.assertEqual(all_time["count"], 2)
        self.assertEqual(year["logs"], 2)
        self.assertEqual(year["count"], 2)
        self.assertEqual(year["profile_details"]["runtime_known"], 2)
        self.assertEqual(year["rewatches"], 1)
        self.assertEqual(year["charts"]["genres"][0]["count"], 2)
        self.assertEqual(year["charts"]["genres"][0]["rating"], 4.5)
        self.assertEqual(year["charts"]["month"][0]["label"], "February")
        self.assertEqual(all_time["charts"]["decade"][0]["label"], "1990s")
        self.assertTrue(journal["favorites"][0]["poster"])
        details = year["profile_details"]
        self.assertEqual(details["director"]["name"], "Director")
        self.assertEqual(details["actor"]["count"], 1)
        self.assertEqual((details["features"], details["shorts"]), (1, 1))
        self.assertEqual(details["review"]["text"], "A good film.")
        self.assertIsNone(journal["periods"]["2025"]["profile_details"]["review"])
        self.assertIn("genres-decade", year["charts"])
        self.assertEqual(year["charts"]["rw-year"][0]["label"], "1995")
        self.assertEqual(sum(r["count"] for r in year["charts"]["rw-year"]), 1)
        self.assertEqual(year["charts"]["rw-directors"][0]["label"], "Director")
        self.assertEqual(year["charts"]["rw-film"][0]["label"], "A · 1995")
        self.assertEqual(year["charts"]["rw-film"][0]["count"], 1)
        self.assertEqual(year["charts"]["countries"][0]["country"], "France")
        self.assertEqual(year["charts"]["language"][0]["label"], "French")
        self.assertEqual(year["charts"]["country-language"][0]["country"], "France")
        self.assertIn("France", journal["geography"]["places"])
        self.assertEqual(year["cast_gender"]["Feminine"], 1)
        self.assertEqual(year["charts"]["music"][0]["label"], "Composer")
        self.assertEqual(year["charts"]["writers"][0]["label"], "Writer")
        self.assertEqual(year["charts"]["music"][0]["films"][0]["name"], "A")

    def test_embedded_data_does_not_close_script(self):
        with patch("src.filmprint.build_journal", return_value={"name": "</script>&"}):
            html = generate_journal(None)
        encoded = re.search(r"const DATA = (.*);", html).group(1)
        self.assertNotIn("<", encoded)
        self.assertEqual(json.loads(encoded)["name"], "</script>&")


if __name__ == "__main__":
    unittest.main()
