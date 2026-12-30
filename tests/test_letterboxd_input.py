import json
import re
import unittest
from io import BytesIO
from unittest.mock import patch

from requests import Response

from src.filmprint import generate_journal
from src.letterboxd_input import _pages, load_export, load_member
from src.letterboxd_scraper import client


def journal_payload(data):
    with patch("src.analyzer.get_tmdb_api_key", return_value=""):
        html = generate_journal(data)
    return json.loads(re.search(r"const DATA = (.*);", html).group(1))


class LetterboxdInputTests(unittest.TestCase):
    def test_bundled_member_import_uses_watchlist_pages_without_posters(self):
        poster = """<div class="react-component" data-component-class="LazyPoster"
          data-item-full-display-name="Example (2020)" data-item-link="/film/example/"
          data-postered-identifier='{"uid":"film:14"}'></div>"""
        film = f'<li class="posteritem" data-owner-rating="8">{poster}</li>'
        second = film.replace('Example', 'Second Film').replace('/example/', '/second/').replace('film:14', 'film:15')
        diary = f"""<table><tr class="diary-entry-row" data-viewing-id="7">
          <td>{poster}<a class="daydate" href="/tester/diary/for/2025/2/1/">1</a></td>
          <td class="col-rating"><span class="rating rated-8"></span></td>
          </tr></table>"""
        next_page = '<div class="pagination"><a class="next" href="/tester/watchlist/page/2/">Next</a></div>'
        content = {
            "/tester/": '<div class="profile-header"></div>',
            "/tester/films/": film,
            "/film/example/poster/std/500/": {"url": "https://a.ltrbxd.com/example.jpg"},
            "/tester/diary/films/": diary,
            "/viewing/7/json/": {"viewingId": 7, "tags": ["cinema"]},
            "/tester/reviews/films/": "",
            "/tester/watchlist/": film + next_page,
            "/tester/watchlist/page/2/": second,
            "/tester/likes/films/": film,
        }

        def request(path, **kwargs):
            return content[path]

        client._poster.cache_clear()
        self.addCleanup(client._poster.cache_clear)
        with patch("src.letterboxd_scraper.client._request", side_effect=request) as get:
            data = load_member("tester", progress=lambda _: None)
        self.assertEqual(data["watchlist"]["Name"].tolist(), ["Example", "Second Film"])
        self.assertTrue(data["watchlist"]["Date"].isna().all())
        self.assertEqual(data["diary"]["Tags"].tolist(), ["cinema"])
        self.assertEqual([c.args[0] for c in get.call_args_list if "/poster/" in c.args[0]],
                         ["/film/example/poster/std/500/"])
        report = journal_payload(data)
        self.assertEqual(report["periods"]["all"]["watchlist"], 2)

    def test_diary_csv_preserves_rewatches_and_uses_latest_rating(self):
        diary = BytesIO(
            b"Date,Name,Year,Letterboxd URI,Rating,Rewatch,Tags,Watched Date\n"
            b"2025-01-01,Film,2001,entry-1,4,,Noir,2025-01-01\n"
            b"2025-02-05,Film,2001,entry-2,5,Yes,Noir,2025-02-05\n"
        )
        report = journal_payload(load_export(diary, "diary.csv"))
        totals = report["periods"]["all"]
        self.assertEqual((totals["count"], totals["logs"], totals["rewatches"], totals["average"]), (1, 2, 1, 5))

    def test_public_profile_pagination_tags_and_missing_dates(self):
        film = {"name": "First Film", "year": 2001, "link": "https://letterboxd.com/film/first/",
                "member_rating": 4, "poster": {"link": "https://a.ltrbxd.com/first.jpg"}}
        second = {"name": "Second Film", "year": 2011, "link": "https://letterboxd.com/film/second/",
                  "owner_rating": 5}

        def get(_url, endpoint, **params):
            page = params.get("page", 1)
            routes = {
                "members/details": {"username": "tester", "favorite_films": [film, second]},
                "members/films": {"films": [film if page == 1 else second], "next": "2" if page == 1 else None},
                "members/diary": {"entries": [
                    {"film": film, "date": "2025-02-01", "rating": 4,
                     "link": "https://letterboxd.com/tester/film/first/"},
                    {"film": film, "date": "2025-06-01", "rating": 5, "is_rewatch": True, "tags": ["cinema"]},
                ]},
                "members/reviews": {"reviews": [{"film": film, "date": "2025-02-01", "text": "A review"}]},
                "members/watchlist": {"films": [second]},
                "members/likes": {"films": [film]},
                "reviews/details": {"tags": ["noir"]},
            }
            return {"current_page": page, "next": None, **routes[endpoint]}

        with patch("src.letterboxd_input._get", side_effect=get):
            messages = []
            report = journal_payload(load_member("tester", progress=messages.append))

        all_time = report["periods"]["all"]
        year = report["periods"]["2025"]
        self.assertEqual((all_time["count"], all_time["logs"], all_time["rewatches"], all_time["average"]), (2, 2, 1, 4.5))
        self.assertEqual((all_time["reviews"], all_time["likes"], all_time["watchlist"]), (1, 1, 1))
        self.assertEqual({row["label"] for row in year["charts"]["tags"]}, {"noir", "cinema"})
        self.assertIn("Loading remaining diary tags · 1 of 1", messages)
        self.assertIsNone(year["watchlist"])
        self.assertIsNone(year["likes"])
        self.assertEqual(report["favorites"][0]["poster"], film["poster"]["link"])
        self.assertIsNone(report["favorites"][1]["poster"])

    def test_older_scraper_retries_without_optional_parameters(self):
        def response(status, payload):
            result = Response()
            result.status_code = status
            result._content = json.dumps(payload).encode()
            return result

        responses = [
            response(400, {"errors": {"include_tags": ["Unknown field."]}}),
            response(200, {"current_page": 1, "next": "2", "entries": [{"id": 1}]}),
            response(200, {"current_page": 2, "next": None, "entries": [{"id": 2}]}),
        ]
        with patch("src.letterboxd_input.requests.get", side_effect=responses) as get:
            entries = list(_pages("http://localhost:8000", "members/diary", "entries", "tester", "diary",
                                  lambda _: None, {"include_tags": "true"}))
        self.assertEqual(entries, [{"id": 1}, {"id": 2}])
        self.assertEqual([call.kwargs["params"] for call in get.call_args_list], [
            {"member": "tester", "page": 1, "include_tags": "true"},
            {"member": "tester", "page": 1},
            {"member": "tester", "page": 2},
        ])
