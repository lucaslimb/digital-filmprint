"""Additional TMDB credits for the second Cast slide."""
from concurrent.futures import ThreadPoolExecutor

import pandas as pd

from . import analyzer

ROLES = {
    "music": {"Original Music Composer", "Music", "Music Composer", "Music Supervisor", "Soundtrack"},
    "writers": {"Writer", "Screenplay", "Story", "Teleplay", "Adaptation"},
    "producers": {"Producer", "Executive Producer", "Co-Producer", "Associate Producer"},
    "cinematography": {"Director of Photography", "Cinematography"},
    "editing": {"Editor"},
    "art-direction": {"Art Direction", "Art Director"},
    "original-writer": {"Original Writer", "Original Story", "Novel", "Book"},
}


def fill_credits(watched, metas, api_key):
    """Enrich cached films once. Failed requests remain eligible for retry."""
    pending = [(row, meta) for (_, row), meta in zip(watched.iterrows(), metas)
               if isinstance(meta, dict) and meta.get("crew_version") != 2]
    if not api_key or not pending:
        return

    def get(path, params=None):
        analyzer._wait_for_tmdb_slot()
        response = analyzer.requests.get(
            f"{analyzer.TMDB_BASE}{path}",
            params={"api_key": api_key, **(params or {})}, timeout=8,
        )
        response.raise_for_status()
        return response.json()

    def fetch(item):
        row, meta = item
        name, year = str(row["Name"]), row.get("Year")
        params = {"query": name, "language": "en-US"}
        movie_params = {**params, **({"year": int(year)} if pd.notna(year) else {})}
        found = get("/search/movie", movie_params).get("results", [])
        kind = "movie"
        if not found:
            kind = "tv"
            tv_params = {**params, **({"first_air_date_year": int(year)} if pd.notna(year) else {})}
            found = get("/search/tv", tv_params).get("results", [])
        if not found:
            # A cached film may have required a year-less search.
            kind = "movie"
            found = get("/search/movie", params).get("results", [])
            if found and pd.notna(year):
                try:
                    if abs(int(found[0].get("release_date", "")[:4]) - int(year)) > 1:
                        found = []
                except ValueError:
                    found = []
        detail = get(f"/{kind}/{found[0]['id']}", {"append_to_response": "credits"}) if found else {}
        crew = detail.get("credits", {}).get("crew", [])
        companies = [c["name"] for c in detail.get("production_companies", []) if c.get("name")]
        roles = {}
        for key, jobs in ROLES.items():
            people = {}
            for person in crew:
                if person.get("job") in jobs and person.get("name"):
                    people[person["name"]] = person.get("gender", 0)
            roles[key] = [{"name": n, "gender": g} for n, g in people.items()]
        return meta, roles, companies

    try:
        meta, roles, companies = fetch(pending[0])
    except (analyzer.requests.RequestException, ValueError, KeyError):
        return
    meta["crew_roles"] = roles
    meta["production_companies"] = companies
    meta["crew_version"] = 2
    with ThreadPoolExecutor(max_workers=12) as pool:
        futures = [pool.submit(fetch, item) for item in pending[1:]]
        for future in futures:
            try:
                meta, roles, companies = future.result()
                meta["crew_roles"] = roles
                meta["production_companies"] = companies
                meta["crew_version"] = 2
            except (analyzer.requests.RequestException, ValueError, KeyError):
                continue
    analyzer._save_cache()
