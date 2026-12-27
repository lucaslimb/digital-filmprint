"""Production-country geography and TMDB original-language metadata."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path

import pandas as pd

from . import analyzer

HERE = Path(__file__).parent


def geography():
    return json.loads((HERE / "geography.json").read_text())


def language_names():
    path = HERE / "languages.json"
    return json.loads(path.read_text()) if path.exists() else {}


def fill_languages(watched, metas, api_key):
    """Add original-language codes to existing cached TMDB film metadata."""
    if not api_key:
        return
    pending = [(row, meta) for (_, row), meta in zip(watched.iterrows(), metas)
               if isinstance(meta, dict) and "original_language" not in meta]
    if not pending:
        return

    def fetch(item):
        row, meta = item
        params = {"api_key": api_key, "query": str(row["Name"]), "language": "en-US"}
        year = row.get("Year")
        if pd.notna(year):
            params["year"] = int(year)
        analyzer._wait_for_tmdb_slot()
        response = analyzer.requests.get(f"{analyzer.TMDB_BASE}/search/movie", params=params, timeout=8)
        response.raise_for_status()
        results = response.json().get("results", [])
        if not results:
            tv = {"api_key": api_key, "query": str(row["Name"]), "language": "en-US"}
            if pd.notna(year):
                tv["first_air_date_year"] = int(year)
            analyzer._wait_for_tmdb_slot()
            response = analyzer.requests.get(f"{analyzer.TMDB_BASE}/search/tv", params=tv, timeout=8)
            response.raise_for_status()
            results = response.json().get("results", [])
        return meta, results[0].get("original_language") if results else None

    # Avoid issuing a batch of requests when the API is unavailable.
    try:
        meta, code = fetch(pending[0])
    except (analyzer.requests.RequestException, ValueError):
        return
    meta["original_language"] = code
    with ThreadPoolExecutor(max_workers=12) as pool:
        futures = [pool.submit(fetch, item) for item in pending[1:]]
        for future in futures:
            try:
                meta, code = future.result()
                meta["original_language"] = code
            except (analyzer.requests.RequestException, ValueError):
                continue
    analyzer._save_cache()
