"""Theatrical release dates from TMDB, cached with film metadata."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date

import pandas as pd

from . import analyzer


def theatrical_date(payload):
    """Earliest documented limited or wide theatrical release worldwide."""
    dates = []
    for country in payload.get("results", []):
        for release in country.get("release_dates", []):
            if release.get("type") not in (2, 3):
                continue
            try:
                dates.append(date.fromisoformat(release["release_date"][:10]).isoformat())
            except (KeyError, TypeError, ValueError):
                continue
    return min(dates) if dates else None


def fill_theatrical_dates(watched, metas, api_key):
    pending = [(row, meta) for (_, row), meta in zip(watched.iterrows(), metas)
               if isinstance(meta, dict) and "theatrical_version" not in meta]
    if not api_key or not pending:
        return

    def get(path, params=None):
        analyzer._wait_for_tmdb_slot()
        response = analyzer.requests.get(f"{analyzer.TMDB_BASE}{path}",
                                         params={"api_key": api_key, **(params or {})}, timeout=8)
        response.raise_for_status()
        return response.json()

    def fetch(item):
        row, meta = item
        year = row.get("Year")
        params = {"query": str(row["Name"]), "language": "en-US"}
        if pd.notna(year):
            params["year"] = int(year)
        results = get("/search/movie", params).get("results", [])
        if not results:
            return meta, None
        match = results[0]
        if pd.notna(year):
            try:
                if abs(int(match["release_date"][:4]) - int(year)) > 1:
                    return meta, None
            except (KeyError, TypeError, ValueError):
                return meta, None
        payload = get(f"/movie/{match['id']}/release_dates")
        return meta, theatrical_date(payload)

    def save(result):
        meta, release = result
        meta["theatrical_date"] = release
        meta["theatrical_version"] = 1

    # Avoid issuing hundreds of requests when the service is unavailable.
    try:
        save(fetch(pending[0]))
    except (analyzer.requests.RequestException, ValueError, KeyError):
        return
    with ThreadPoolExecutor(max_workers=12) as pool:
        for future in [pool.submit(fetch, item) for item in pending[1:]]:
            try:
                save(future.result())
            except (analyzer.requests.RequestException, ValueError, KeyError):
                continue
    analyzer._save_cache()
