"""Read public member pages through the bundled scraper."""
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
import re
from urllib.parse import urljoin, urlsplit

from curl_cffi import requests

from . import parsers

# Paths and page sizes from the corresponding upstream /members endpoints.
COLLECTIONS = {
    "films": ("films", "films", 72),
    "diary": ("diary/films", "entries", 50),
    "reviews": ("reviews/films", "reviews", 12),
    "watchlist": ("watchlist", "films", 28),
    "likes": ("likes/films", "films", 72),
}
HOSTS = {"letterboxd.com", "www.letterboxd.com"}
REDIRECTS = {301, 302, 303, 307, 308}


class LetterboxdError(ValueError):
    """Letterboxd could not serve public member data."""


class LetterboxdUnavailable(LetterboxdError):
    """The requested page is unavailable or private."""


class LetterboxdAccessError(LetterboxdError):
    """Letterboxd declined the request."""


def _request(path, *, params=None, json=False, ajax=False):
    url = urljoin(parsers.SITE, path)
    headers = {"Accept-Language": "en-US,en;q=0.9"}
    if json or ajax:
        headers.update({"X-Requested-With": "XMLHttpRequest", "Referer": parsers.SITE + "/"})
    if json:
        headers["Accept"] = "application/json"
    with requests.Session(impersonate="chrome") as session:
        for _ in range(4):
            target = urlsplit(url)
            if target.scheme != "https" or target.netloc not in HOSTS:
                raise LetterboxdError("Letterboxd returned an invalid page address.")
            try:
                response = session.get(url, params=params, headers=headers, timeout=15,
                                       allow_redirects=False)
            except requests.RequestsError as exc:
                raise LetterboxdError("Could not reach Letterboxd. Try again or use an export.") from exc
            if response.status_code in REDIRECTS and response.headers.get("Location"):
                url = urljoin(url, response.headers["Location"])
                params = None
                continue
            if response.status_code == 404:
                raise LetterboxdUnavailable("The Letterboxd page is missing or private.")
            if response.status_code in {401, 403, 429}:
                raise LetterboxdAccessError(
                    f"Letterboxd declined the request (HTTP {response.status_code}). Try again later or use an export."
                )
            if response.status_code != 200:
                raise LetterboxdError(f"Letterboxd returned HTTP {response.status_code}. Try again or use an export.")
            if not json:
                return response.text
            try:
                payload = response.json()
            except ValueError as exc:
                raise LetterboxdError("Letterboxd returned an unreadable response.") from exc
            if isinstance(payload, dict):
                return payload
            raise LetterboxdError("Letterboxd returned an unexpected response.")
    raise LetterboxdError("The Letterboxd page redirected too many times.")


def _optional(func, *args, **kwargs):
    try:
        return func(*args, **kwargs)
    except LetterboxdError:
        return None


@lru_cache(maxsize=4096)
def _poster(path, cache_key):
    payload = _request(f"{path.rstrip('/')}/poster/std/500/", params={"k": cache_key} if cache_key else None,
                       json=True)
    return {"link": payload["url"]} if payload.get("url") else None


def _attach_posters(films):
    def poster(film):
        _, path, key = film["_poster"]
        return _optional(_poster, path, key) if path else None

    with ThreadPoolExecutor(max_workers=8) as pool:
        for film, artwork in zip(films, pool.map(poster, films)):
            film["poster"] = artwork


def _entry_tags(entry):
    if not entry.get("id"):
        return None
    try:
        payload = _request(f"/viewing/{entry['id']}/json/", json=True)
    except LetterboxdAccessError:
        raise
    except LetterboxdError:
        return None
    if payload.get("viewingId"):
        return [tag for tag in payload.get("tags") or [] if isinstance(tag, str)]
    return None


def _review_tags(path, username):
    if not re.fullmatch(rf"/{re.escape(username)}/film/[a-z0-9-]+/(?:\d+/)?", path):
        return {}
    doc = parsers.soup(_request(path))
    return {"tags": [text for item in doc.select("ul.tags a[href]") if (text := parsers.clean(item))]}


def _profile(username):
    doc = parsers.soup(_request(f"/{username}/"))
    if not doc.select_one(".profile-header"):
        raise LetterboxdUnavailable("Letterboxd did not return a public member profile.")
    profile = parsers.profile(doc, username)
    if detail_path := profile.get("_bio_full_text"):
        if markup := _optional(_request, detail_path, ajax=True):
            profile["bio"], profile["bio_html"] = parsers.full_text(markup)
    _attach_posters(profile["favorite_films"])
    return profile


def _review_text(review):
    if path := review.get("_full_text"):
        if markup := _optional(_request, path, ajax=True):
            review["text"], review["html"] = parsers.full_text(markup)


def read(endpoint, *, member, page=1, review=None, include_tags="false", include_posters="true"):
    """Return the same member and pagination fields used by the external API."""
    username = member.lower()
    section = endpoint.split("/")[-1]
    if endpoint == "members/details":
        return _profile(username)
    if endpoint == "reviews/details":
        return _review_tags(urlsplit(review).path, username)
    path, key, items_per_page = COLLECTIONS[section]
    suffix = f"page/{page}/" if page > 1 else ""
    try:
        doc = parsers.soup(_request(f"/{username}/{path}/{suffix}"))
    except LetterboxdUnavailable:
        if page == 1:
            raise
        return {key: [], "current_page": page, "next": False}
    if section == "diary":
        rows = parsers.diary_rows(doc)
        if include_tags == "true":
            with ThreadPoolExecutor(max_workers=8) as pool:
                for row, tags in zip(rows, pool.map(_entry_tags, rows)):
                    row["tags"] = tags
    elif section == "reviews":
        rows = parsers.review_items(doc)
        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(_review_text, rows))
    else:
        rows = parsers.grid_films(doc)
        if section == "films" or (section == "watchlist" and include_posters == "true"):
            _attach_posters(rows)

    more = parsers.has_next(doc) or page < (parsers.pages_total(doc) or page)
    if section == "watchlist":
        total = parsers.count(parsers.clean(doc.select_one(".js-watchlist-count, .watchlist-count")))
        more = more or (total is not None and page * items_per_page < total)
    return {key: rows, "current_page": page, "next": bool(rows and more)}
