"""Cached TMDB directing filmographies."""
from concurrent.futures import ThreadPoolExecutor
from . import analyzer


def fill_filmographies(names, api_key):
    keys = ["filmography|||" + n for n in sorted(set(names))]
    pending = [k for k in keys if k not in analyzer._cache]
    if not api_key or not pending:
        return

    def get(path, **params):
        analyzer._wait_for_tmdb_slot()
        r = analyzer.requests.get(analyzer.TMDB_BASE + path,
                                  params={"api_key": api_key, **params}, timeout=8)
        r.raise_for_status()
        return r.json()

    def fetch(key):
        name = key.split("|||", 1)[1]
        matches = get("/search/person", query=name).get("results", [])
        person = next((p for p in matches if p.get("name", "").casefold() == name.casefold()), None)
        if not person:
            return key, None
        credits = get(f"/person/{person['id']}/movie_credits").get("crew", [])
        movies = {}
        for c in credits:
            if c.get("job") != "Director" or not c.get("id") or not c.get("release_date"):
                continue
            movies[c["id"]] = {"title": c.get("title"), "original": c.get("original_title"),
                               "release": c["release_date"]}
        return key, list(movies.values())

    # Probe once before starting concurrent requests.
    try:
        key, movies = fetch(pending[0])
        analyzer._cache[key] = movies
    except (analyzer.requests.RequestException, ValueError, KeyError):
        return
    with ThreadPoolExecutor(max_workers=12) as pool:
        for future in [pool.submit(fetch, k) for k in pending[1:]]:
            try:
                key, movies = future.result()
                analyzer._cache[key] = movies
            except (analyzer.requests.RequestException, ValueError, KeyError):
                continue
    analyzer._save_cache()


def completion(films, filmographies, cutoff):
    def normalized(s):
        return "".join(c for c in (s or "").casefold() if c.isalnum())

    watched = {}
    for f in films:
        for director in set(f.get("directors", [])):
            watched.setdefault(director, set()).add((normalized(f["name"]), f.get("year")))
    result = []
    for name, titles in watched.items():
        credits = filmographies.get("filmography|||" + name)
        if not credits:
            continue
        eligible = [c for c in credits if c.get("release") and c["release"] <= cutoff]
        if not eligible:
            continue
        matches = sum(any((normalized(c.get(t)), int(c["release"][:4])) in titles
                          for t in ("title", "original")) for c in eligible)
        if matches:
            result.append({"name": name, "watched": matches, "total": len(eligible),
                           "percent": round(100 * matches / len(eligible), 1)})
    return sorted(result, key=lambda r: (-r["percent"], -r["watched"], r["name"].casefold()))
