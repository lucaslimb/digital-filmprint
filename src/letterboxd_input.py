"""Normalize Letterboxd files and scraper responses for the journal."""
from concurrent.futures import ThreadPoolExecutor
from itertools import batched
from math import isfinite
from pathlib import Path
import re

import pandas as pd
import requests

from .analyzer import load_data

FILM = ["Date", "Name", "Year", "Letterboxd URI"]
DIARY = FILM + ["Rating", "Rewatch", "Tags", "Watched Date"]
COLUMNS = {
    "watched": FILM,
    "ratings": FILM + ["Rating"],
    "diary": DIARY,
    "reviews": DIARY + ["Review"],
    "watchlist": FILM,
    "liked_films": FILM,
    "profile": ["Username", "Given Name", "Bio", "Location", "Website", "Favorite Films"],
}


def load_export(file, filename, *, max_csv_size=None):
    """Use the original ZIP loader or make a journal from one film CSV."""
    suffix = Path(filename).suffix.lower()
    if suffix == ".zip":
        return load_data(file, max_csv_size=max_csv_size)
    if suffix != ".csv":
        raise ValueError("Choose a Letterboxd .csv file or export .zip.")

    rows = pd.read_csv(file)
    if not {"Name", "Year", "Letterboxd URI"}.issubset(rows.columns):
        raise ValueError("Choose a Letterboxd film CSV with Name, Year and Letterboxd URI columns.")
    if rows[["Name", "Letterboxd URI"]].isna().any().any():
        raise ValueError("Each film needs a Name and Letterboxd URI.")
    stem = Path(filename).stem.lower()
    if stem in {"watchlist", "films", "liked_films"}:
        kind = "watchlist" if stem == "watchlist" else "liked_films"
    else:
        kind = next((k for col, k in (
            ("Review", "reviews"), ("Watched Date", "diary"), ("Rating", "ratings"),
        ) if col in rows), "watched")
    for col in ("Year", "Rating"):
        if col in rows:
            rows[col] = pd.to_numeric(rows[col], errors="raise")
    if not rows["Year"].dropna().map(lambda year: isfinite(year) and year == int(year)).all():
        raise ValueError("Film years must be whole numbers.")
    if "Rating" in rows and not rows["Rating"].dropna().between(0.5, 5).all():
        raise ValueError("Ratings must be between 0.5 and 5 stars.")
    data = {key: pd.DataFrame(columns=cols) for key, cols in COLUMNS.items()}
    data[kind] = rows.reindex(columns=COLUMNS[kind])
    data["profile"] = pd.DataFrame([{"Username": ""}])
    if kind in {"ratings", "diary", "reviews"}:
        # Diary and review URLs identify individual logs, so deduplicate by film.
        rows = rows.sort_values("Date", kind="stable", na_position="first") if "Date" in rows else rows
        unique = rows.drop_duplicates(["Name", "Year"], keep="last")
        data["watched"] = unique.reindex(columns=FILM)
        if kind in {"diary", "reviews"}:
            data["diary"] = rows.reindex(columns=DIARY)
            rated = rows.reindex(columns=COLUMNS["ratings"]).dropna(subset=["Rating"])
            rated = rated.drop_duplicates(["Name", "Year"], keep="last")
            data["ratings"] = rated.reindex(columns=COLUMNS["ratings"])
            # Match ratings to the representative film URI used by the journal.
            data["ratings"] = data["ratings"].drop(columns="Letterboxd URI").merge(
                unique[["Name", "Year", "Letterboxd URI"]], on=["Name", "Year"], how="left"
            )
    return data


class ScraperError(ValueError):
    """A public profile could not be loaded through the scraper API."""


class UnsupportedScraperOptions(ScraperError):
    """An older scraper rejected the optional import parameters."""


def _get(base_url, endpoint, *, missing_ok=False, optional=None, **params):
    if not base_url:
        from .letterboxd_scraper import client

        try:
            return client.read(endpoint, **params, **(optional or {}))
        except client.LetterboxdUnavailable as exc:
            if missing_ok:
                return {}
            raise ScraperError(str(exc)) from exc
        except client.LetterboxdError as exc:
            raise ScraperError(str(exc)) from exc

    try:
        response = requests.get(f"{base_url.rstrip('/')}/{endpoint}",
                                params={**params, **(optional or {})}, timeout=(5, 90))
        if response.status_code == 404:
            if missing_ok:
                return {}
            raise ScraperError(f"Letterboxd data is missing or private ({endpoint}).")
        if response.status_code == 400 and optional:
            errors = response.json().get("errors", {})
            if errors and errors.keys() <= optional.keys() and all(
                messages == ["Unknown field."] for messages in errors.values()
            ):
                raise UnsupportedScraperOptions(endpoint)
        response.raise_for_status()
        payload = response.json()
    except requests.ConnectionError as exc:
        raise ScraperError("Could not reach the Letterboxd Scraper API. Start it and check the API URL.") from exc
    except ScraperError:
        raise
    except (requests.RequestException, ValueError) as exc:
        raise ScraperError(f"The Letterboxd Scraper API failed at {endpoint}. Try again or use an export.") from exc
    if not isinstance(payload, dict):
        raise ScraperError(f"Unexpected response from {endpoint}. Check the scraper API URL.")
    return payload


def _pages(base_url, endpoint, key, username, label, progress, optional=None):
    page = 1
    while True:
        progress(f"Loading {label} · page {page}")
        try:
            payload = _get(base_url, endpoint, member=username, page=page, optional=optional)
        except UnsupportedScraperOptions:
            optional = None
            payload = _get(base_url, endpoint, member=username, page=page)
        rows = payload.get(key)
        if not isinstance(rows, list) or payload.get("current_page") != page:
            raise ScraperError(f"Unexpected page {page} from {endpoint}.")
        yield from rows
        if not payload.get("next"):
            return
        page += 1


def _film_row(film, date=None):
    return {
        "Date": date,
        "Name": film.get("name") or film.get("slug"),
        "Year": film.get("year"),
        "Letterboxd URI": film.get("link") or film.get("short_link") or f"film:{film['id']}",
    }


def _poster(film):
    url = (film.get("poster") or {}).get("link") or ""
    return url if url.startswith("https://") else None


def member_username(username):
    username = username.strip().removeprefix("@")
    if not re.fullmatch(r"[A-Za-z0-9_]{1,30}", username):
        raise ValueError("Enter a Letterboxd username, such as dave.")
    return username.lower()


def load_member(username, base_url=None, *, progress=print):
    """Read public member data through the bundled or external scraper."""
    username = member_username(username)
    progress(f"Loading profile for {username}")
    profile = _get(base_url, "members/details", member=username)
    if not profile.get("username"):
        raise ScraperError("The scraper did not return a public Letterboxd profile.")

    def pages(section, key, label, **options):
        return list(_pages(base_url, f"members/{section}", key, username, label, progress, options))

    films = pages("films", "films", "watched films")
    entries = pages("diary", "entries", "diary entries and tags", include_tags="true", include_posters="false")
    reviews = pages("reviews", "reviews", "reviews")
    watchlist = pages("watchlist", "films", "watchlist", include_posters="false")
    likes = pages("likes", "films", "liked films")
    favorites = profile.get("favorite_films") or []

    def diary_row(entry):
        film = entry.get("film")
        if not film:
            return None
        return {
            **_film_row(film),
            "Watched Date": entry.get("date"),
            "Rating": entry.get("rating"),
            "Rewatch": "Yes" if entry.get("is_rewatch") else "",
            "Tags": ", ".join(entry.get("tags") or []),
        }

    pending = [(entry, entry.get("link") or entry.get("review_link")) for entry in entries if entry.get("tags") is None]
    pending = [(entry, link) for entry, link in pending if link]
    if pending:
        progress(f"Loading remaining diary tags · 0 of {len(pending)}")

        def fetch_tags(item):
            entry, link = item
            member = {} if base_url else {"member": username}
            entry["tags"] = _get(base_url, "reviews/details", review=link, missing_ok=True, **member).get("tags")

        with ThreadPoolExecutor(max_workers=4) as pool:
            count = 0
            for batch in batched(pending, 12):
                for _ in pool.map(fetch_tags, batch):
                    count += 1
                progress(f"Loading remaining diary tags · {count} of {len(pending)}")
    diary = [row for entry in entries if (row := diary_row(entry)) is not None]

    # Film-grid ratings represent current ratings; diary ratings belong to each log.
    watched = {}
    ratings = {}
    for film in films:
        row = _film_row(film)
        key = row["Letterboxd URI"]
        watched[key] = row
        rating = film.get("member_rating") or film.get("owner_rating")
        if rating is not None:
            ratings[key] = {**row, "Rating": rating}

    rows = {
        "watched": watched.values(),
        "ratings": ratings.values(),
        "diary": diary,
        "reviews": [{**_film_row(r["film"], r.get("date")), "Rating": r.get("rating"),
                     "Review": r.get("html") or r.get("text")} for r in reviews if r.get("film")],
        "watchlist": [_film_row(f) for f in watchlist],
        "liked_films": [_film_row(f) for f in likes],
        "profile": [{
            "Username": profile["username"],
            "Given Name": profile.get("name") if profile.get("name") != profile["username"] else "",
            "Bio": profile.get("bio") or "",
            "Location": profile.get("location") or "",
            "Website": profile.get("website") or "",
            "Favorite Films": ", ".join(_film_row(f)["Letterboxd URI"] for f in favorites),
        }],
    }
    data = {key: pd.DataFrame(rows[key], columns=cols) for key, cols in COLUMNS.items()}
    data["scraper_films"] = pd.DataFrame([
        {**_film_row(f), "Poster": _poster(f)} for f in [*films, *favorites]
    ], columns=FILM + ["Poster"])
    return data
