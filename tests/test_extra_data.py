import unittest
from src.extra_data import build_extras


def film(name, year, countries=(), directors=(), composers=(), rating=None):
    return {"name": name, "year": year, "countries": list(countries),
            "directors": list(directors), "crew_roles": {"music": [{"name": c} for c in composers]},
            "rating": rating, "poster": None}


class ExtraDataTests(unittest.TestCase):
    def test_dates_network_and_pairs(self):
        films = [film("Old", 1920, ["France", "Japan"], ["D"], ["C"]),
                 film("Recent", 2015, ["France", "Japan"], ["D"], ["C"])]
        events = [
            {"name": "Old", "year": 1920, "date": "2020-01-01", "tags": ["A", "B"]},
            {"name": "Recent", "year": 2015, "date": "2021-01-02", "tags": ["B", "A"]},
            {"name": "Recent", "year": 2015, "date": "2021-01-03", "tags": []},
        ]
        watches = {("Old", 1920): {"first": "2020-01-01"},
                   ("Recent", 2015): {"first": "2021-01-02", "rewatch": "2021-01-03"}}
        data = build_extras(films, events, watches, "all", "2020-01-01")
        self.assertEqual(data["delay_extremes"]["fastest"], [])
        self.assertEqual(data["streaks"][0]["days"], 2)
        self.assertEqual(data["gaps"][0]["days"], 366)
        self.assertEqual(data["composer_pairs"][0]["count"], 2)
        self.assertEqual(data["coproductions"][0]["count"], 2)
        self.assertEqual(data["tag_pairs"][0]["count"], 2)
        self.assertEqual(data["rewatch_delays"][0]["days"], 1)

    def test_diary_milestones_and_calendar(self):
        events = [
            {"name": "New", "year": 2022, "date": "2023-01-02", "runtime": 80, "tags": []},
            {"name": "Old", "year": 1990, "date": "2023-01-01", "runtime": 120, "tags": []},
            {"name": "New", "year": 2022, "date": "2023-01-02", "runtime": 80, "tags": []},
        ]
        data = build_extras([], events, {}, "all")
        m = data["milestones"]
        self.assertEqual(m["first"]["name"], "Old")
        self.assertEqual(m["last"]["name"], "New")
        self.assertEqual(m["oldest"]["name"], "Old")
        self.assertEqual(m["newest"]["name"], "New")
        self.assertEqual(m["shortest"]["runtime"], 80)
        self.assertEqual(m["longest"]["runtime"], 120)
        self.assertEqual(len(data["calendar"]["2023-01-02"]), 2)

    def test_release_ranking_uses_selected_year(self):
        films = [film("A", 2020, rating=4), film("B", 2021, rating=5)]
        data = build_extras(films, [], {}, "2020", "2020-01-01")
        self.assertEqual(data["current_year"], 2020)
        self.assertEqual([f["name"] for f in data["current_releases"]], ["A"])

    def test_popularity_ranks_distinct_diary_films(self):
        events = [{"name": name, "year": 2020, "date": "2021-01-01", "tags": [],
                   "popularity": score} for name, score in
                  [("A", 1.0), ("A", 1.0), ("B", 50.0), ("Missing", None)]]
        data = build_extras([], events, {}, "all", "2021-01-01")["popularity_extremes"]
        self.assertEqual([r["name"] for r in data["obscure"]], ["A", "B"])
        self.assertEqual([r["name"] for r in data["famous"]], ["B", "A"])

    def test_before_release(self):
        films = [dict(film("Preview", 2021), theatrical_date="2021-06-10")]
        watches = {("Preview", 2021): {"first": "2021-06-07"}}
        data = build_extras(films, [], watches, "all", "2020-01-01")
        self.assertEqual(data["before_release"][0]["days"], 3)
        self.assertEqual(data["delay_extremes"]["fastest"], [])

    def test_major_delay_and_period_rewatch(self):
        events = [{"name": "Film", "year": 2010, "date": "2020-01-01", "tags": []}]
        watches = {("Film", 2010): {"first": "2020-01-01", "rewatch": "2021-01-01"}}
        films = [dict(film("Film", 2010), theatrical_date="2010-01-01"),
                 dict(film("Old", 1920), theatrical_date="1920-01-01")]
        data = build_extras(films, events, watches, "2020", "2000-01-01")
        self.assertEqual(data["delay_extremes"]["fastest"][0]["days"], 3652)
        self.assertEqual(data["rewatch_delays"], [])


if __name__ == "__main__":
    unittest.main()
