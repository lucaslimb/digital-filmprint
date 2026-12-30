"""Build the editorial film journal from a Letterboxd export."""
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from html import unescape
import re
import json
from pathlib import Path

import pandas as pd

from . import analyzer, country_data, crew_data, extra_data, release_data, filmography_data


def _number(value):
    return float(value) if pd.notna(value) else None


def _key(row):
    return str(row.get("Letterboxd URI", ""))


def _identity(row):
    year = row.get("Year")
    return (str(row.get("Name", "")).strip().casefold(), int(year) if pd.notna(year) else None)


def _poster(meta):
    path = (meta or {}).get("poster_path")
    return f"https://image.tmdb.org/t/p/w500{path}" if path else None


def _aggregate(items, dimension, ordered=False):
    buckets = defaultdict(list)
    for item in items:
        labels = dimension(item)
        for label in labels:
            if label is not None and str(label):
                buckets[str(label)].append(item)
    result = []
    for label, rows in buckets.items():
        ratings = [r["rating"] for r in rows if r.get("rating") is not None]
        featured = next((r for r in sorted(rows, key=lambda r: r.get("rating") or 0, reverse=True) if r.get("poster")), None)
        result.append({
            "label": label, "count": len(rows),
            "rating": round(sum(ratings) / len(ratings), 2) if ratings else None,
            "rated": len(ratings),
            "film": {k: featured.get(k) for k in ("name", "year", "poster")} if featured else None,
        })
    if ordered:
        return sorted(result, key=lambda r: int(r["label"]))
    return sorted(result, key=lambda r: (-r["count"], r["label"].casefold()))


def _person_portraits(names, api_key):
    """Resolve person portraits once, keeping successful lookups in the shared cache."""
    missing = sorted(name for name in names if "person|||" + name not in analyzer._cache)
    if not api_key or not missing:
        return

    def fetch(name):
        analyzer._wait_for_tmdb_slot()
        response = analyzer.requests.get(
            f"{analyzer.TMDB_BASE}/search/person",
            params={"api_key": api_key, "query": name, "language": "en-US"},
            timeout=5,
        )
        response.raise_for_status()
        results = response.json().get("results", [])
        return name, results[0].get("profile_path") if results else None

    # A failed initial lookup usually means the API is unavailable.
    try:
        name, path = fetch(missing[0])
    except (analyzer.requests.RequestException, ValueError):
        return
    analyzer._cache["person|||" + name] = path
    with ThreadPoolExecutor(max_workers=12) as pool:
        futures = [pool.submit(fetch, name) for name in missing[1:]]
        for future in futures:
            try:
                name, path = future.result()
            except (analyzer.requests.RequestException, ValueError):
                continue
            analyzer._cache["person|||" + name] = path
    analyzer._save_cache()


def build_journal(data, *, progress=None):
    """Aggregate once per period; quality is the mean of available personal ratings."""
    profile = analyzer.get_profile_info(data)
    public_profile = "scraper_films" in data
    watched = data["watched"].reset_index(drop=True)
    analyzer._load_cache()
    api_key = analyzer.get_tmdb_api_key()
    if api_key:
        metas = analyzer._enrich(watched, api_key, progress=progress or print)
    else:
        metas = []
        for _, row in watched.iterrows():
            year = int(row["Year"]) if pd.notna(row.get("Year")) else None
            metas.append(analyzer._cache.get(f"{row['Name']}|||{year}") or {})
    if progress:
        progress("Loading film credits and release dates…")
    crew_data.fill_credits(watched, metas, api_key)
    release_data.fill_theatrical_dates(watched, metas, api_key)
    ratings = {_key(r): _number(r.get("Rating")) for _, r in data["ratings"].iterrows()}
    scraper_films = {_key(r): r for _, r in data.get("scraper_films", pd.DataFrame()).iterrows()}
    films = {}
    for (_, row), meta in zip(watched.iterrows(), metas):
        meta = meta or {}
        year = int(row["Year"]) if pd.notna(row.get("Year")) else None
        runtime = meta.get("runtime")
        scraper_poster = scraper_films.get(_key(row), {}).get("Poster")
        films[_key(row)] = {
            "name": str(row["Name"]), "year": year, "rating": ratings.get(_key(row)),
            "poster": _poster(meta) or (scraper_poster if pd.notna(scraper_poster) else None), "popularity": meta.get("popularity"), "tmdb_rating": meta.get("vote_average") if (meta.get("vote_count") or 0) > 0 else None, "theatrical_date": meta.get("theatrical_date"), "directors": meta.get("directors") or [],
            "cast": meta.get("cast") or [], "genres": meta.get("genres") or [],
            "countries": meta.get("countries") or [], "runtime": runtime,
            "cast_genders": meta.get("cast_genders") or [], "crew_roles": meta.get("crew_roles") or {},
            "companies": meta.get("production_companies") or [],
        }
    country_data.fill_languages(watched, metas, api_key)
    languages = country_data.language_names()
    for (_, row), meta in zip(watched.iterrows(), metas):
        if meta:
            code = meta.get("original_language")
            films[_key(row)]["language"] = languages.get(code, code) if code and code != "xx" else None
    if progress:
        progress("Loading people and filmographies…")
    _person_portraits({name for film in films.values() for name in film["directors"]}, api_key)
    filmography_data.fill_filmographies({name for film in films.values() for name in film["directors"]}, api_key)
    films_by_identity = {_identity(film_to_row): films[_key(film_to_row)]
                         for _, film_to_row in watched.iterrows()}
    diary = data["diary"].copy()
    diary["_date"] = pd.to_datetime(diary["Watched Date"], errors="coerce")
    years = sorted({int(d.year) for d in diary["_date"].dropna()}, reverse=True)
    favorite_raw = str(data["profile"].iloc[0].get("Favorite Films", ""))
    favorites = []
    for uri in (u.strip() for u in favorite_raw.split(",")):
        if uri in films:
            favorites.append(films[uri])
        elif uri in scraper_films:
            row = scraper_films[uri]
            favorites.append({"name": row["Name"], "year": int(row["Year"]) if pd.notna(row["Year"]) else None,
                              "poster": row["Poster"] if pd.notna(row["Poster"]) else None})
    if not favorites:
        favorites = sorted((f for f in films.values() if f["poster"]), key=lambda f: f["rating"] or 0, reverse=True)[:4]
    groups = [
        {"id": "film-years", "title": "Film Habits", "description": "The films, dates and rhythms of your diary.", "options": [
            ["year", "Year"], ["decade", "Decade"], ["century", "Century"]]},
        {"id": "film-years-extra", "title": "Film years", "description": "", "options": []},
        {"id": "diary-milestones", "title": "Diary milestones", "description": "", "options": []},
        {"id": "diary-calendar", "title": "Diary calendar", "description": "", "options": []},
        {"id": "viewing", "title": "Viewing patterns", "description": "When you spend time with films.", "options": [
            ["view-year", "Year"], ["month", "Month"], ["weekday", "Weekday"]]},
        {"id": "viewing-extra", "title": "Viewing habits", "description": "", "options": []},
        {"id": "watchlist-aging", "title": "Watchlist aging", "description": "", "options": []},
        {"id": "rating-surprises", "title": "Rating surprises", "description": "", "options": []},
        {"id": "genres", "title": "Genres", "description": "The kinds of stories in your collection.", "options": [["genres", "Genre"], ["genres-decade", "Genre · decade"]]},
        {"id": "directors", "title": "Cast & crew", "description": "The people and companies behind your films.", "options": [["directors", "Director"]]},
        {"id": "cast-overview", "title": "Cast overview", "description": "", "options": []},
        {"id": "credits", "title": "Cast analysis", "description": "", "options": [["music", "Music"], ["cast", "Actors"], ["writers", "Writers"], ["producers", "Producers"], ["cinematography", "Cinematography"], ["editing", "Editing"], ["art-direction", "Art director"], ["original-writer", "Original writer"]]},
        {"id": "career", "title": "Career exploration", "description": "", "options": []},
        {"id": "countries", "title": "Countries", "description": "Where your films were produced.", "options": [["countries", "Country"], ["language", "Language"], ["country-language", "Country · language"], ["coproduction", "Co-production network"]]},
        {"id": "rewatches", "title": "Rewatches", "description": "Explore films logged as rewatches.", "options": [
            ["rw-film", "Film"], ["rw-year", "Year"], ["rw-decade", "Decade"], ["rw-century", "Century"],
            ["rw-genres", "Genre"], ["rw-directors", "Director"], ["rw-cast", "Actor"]]},
        {"id": "rewatch-analysis", "title": "Rewatch analysis", "description": "", "options": []},
        {"id": "tags", "title": "Diary tags", "description": "The labels you use to organize your diary.", "options": [["tags", "Tag"]]},
        {"id": "tag-analysis", "title": "Tag combinations", "description": "", "options": []},
    ]
    first_watches = {}
    for _, row in diary.sort_values("_date").iterrows():
        if pd.isna(row["_date"]):
            continue
        film = films.get(_key(row)) or films_by_identity.get(_identity(row), {})
        if not film.get("name"):
            continue
        key = (film["name"], film["year"])
        record = first_watches.setdefault(key, {"poster": film.get("poster")})
        watched_date = row["_date"].date().isoformat()
        if str(row.get("Rewatch", "")).strip().lower() == "yes":
            record.setdefault("rewatch", watched_date)
        else:
            record.setdefault("first", watched_date)
    rating_history = {}
    for _, row in diary.sort_values("_date").iterrows():
        if pd.isna(row["_date"]):
            continue
        film = films.get(_key(row)) or films_by_identity.get(_identity(row), {})
        if film.get("name"):
            key = (film["name"], film["year"])
            rating_history.setdefault(key, []).append({"date": row["_date"].date().isoformat(),
                "rating": _number(row.get("Rating")), "rewatch": str(row.get("Rewatch", "")).strip().lower() == "yes"})
    periods = {}
    portraits = {}
    cast_portrait_names = set()

    def favorite_person(selected, field):
        counts = Counter(name for film in selected for name in set(film[field]))
        if not counts:
            return None
        name, count = sorted(counts.items(), key=lambda item: (-item[1], item[0].casefold()))[0]
        if name not in portraits:
            path = analyzer._cache.get("person|||" + name)
            if "person|||" + name not in analyzer._cache and api_key:
                analyzer._fetch_person_image(name, api_key)
                path = analyzer._cache.get("person|||" + name)
            portraits[name] = f"{analyzer.TMDB_IMG_BASE}w500{path}" if isinstance(path, str) and path.startswith("/") else None
        return {"name": name, "count": count, "image": portraits[name]}

    reviews = data["reviews"].copy()
    reviews["_date"] = pd.to_datetime(reviews["Date"], errors="coerce")
    months = ["January","February","March","April","May","June","July","August","September","October","November","December"]
    weekdays = ["Monday","Tuesday","Wednesday","Thursday","Friday","Saturday","Sunday"]
    for period in ["all"] + [str(y) for y in years]:
        d = diary if period == "all" else diary[diary["_date"].dt.year == int(period)]
        keys = {_identity(row) for _, row in d.iterrows()}
        selected = list(films.values()) if period == "all" else [
            film for identity, film in films_by_identity.items() if identity in keys
        ]
        events = []
        rewatches = []
        for _, row in d.iterrows():
            date = row["_date"]
            if pd.isna(date):
                continue
            film = films.get(_key(row)) or films_by_identity.get(_identity(row), {})
            event = dict(film)
            event.update({"rating": _number(row.get("Rating")) if pd.notna(row.get("Rating")) else film.get("rating"),
                          "view_year": date.year, "month": date.month, "weekday": date.weekday(), "date": date.date().isoformat(),
                          "tags": [t.strip() for t in str(row.get("Tags", "")).split(",") if t.strip() and t.strip() != "nan"]})
            events.append(event)
            if str(row.get("Rewatch", "")).strip().lower() == "yes":
                rewatches.append(event)
        def year_label(f):
            return [f["year"]] if f.get("year") else []
        def decade(f):
            return [f'{f["year"] // 10 * 10}s'] if f.get("year") else []
        def century(f):
            return [f'{(f["year"] - 1) // 100 + 1:02d}'] if f.get("year") else []
        charts = {
            "year": _aggregate(selected, year_label, True),
            "decade": _aggregate(selected, decade),
            "century": _aggregate(selected, century, True),
            "view-year": _aggregate(events, lambda f: [f["view_year"]], True),
            "month": _aggregate(events, lambda f: [f'{f["month"]:02d} {months[f["month"]-1]}']),
            "weekday": _aggregate(events, lambda f: [f'{f["weekday"]} {weekdays[f["weekday"]]}']),
            "genres": _aggregate(selected, lambda f: f["genres"]),
            "directors": _aggregate(selected, lambda f: sorted(set(f["directors"]))),
            "cast": _aggregate(selected, lambda f: sorted(set(f["cast"]))),
            "countries": _aggregate(selected, lambda f: f["countries"]),
            "tags": _aggregate(events, lambda f: f["tags"]),
            "rw-year": _aggregate(rewatches, year_label, True),
            "rw-decade": _aggregate(rewatches, decade),
            "rw-century": _aggregate(rewatches, century, True),
            "rw-film": _aggregate(rewatches, lambda f: [
                f"{f['name']} · {f['year']}" if f.get("year") else f["name"]
            ] if f.get("name") else []),
            "rw-genres": _aggregate(rewatches, lambda f: f.get("genres", [])),
            "rw-directors": _aggregate(rewatches, lambda f: f.get("directors", [])),
            "rw-cast": _aggregate(rewatches, lambda f: f.get("cast", [])),
        }
        def by_decade(labels):
            def dimension(f):
                if not f.get("year"):
                    return []
                decade_name = f'{f["year"] // 10 * 10}s'
                return [f"{label} · {decade_name}" for label in labels(f)]
            return dimension

        for name in ("genres",):
            charts[name + "-decade"] = _aggregate(selected, by_decade(lambda f, n=name: f[n]))
        charts["language"] = _aggregate(selected, lambda f: [f["language"]] if f.get("language") else [])
        charts["country-language"] = _aggregate(selected, lambda f: [
            f"{c} · {f['language']}" for c in f["countries"]
        ] if f.get("language") else [])
        language_countries = defaultdict(Counter)
        pair_countries = {}
        for film in selected:
            if film.get("language"):
                for country in film["countries"]:
                    language_countries[film["language"]][country] += 1
                    pair_countries[f"{country} · {film['language']}"] = country
        for row in charts["countries"]:
            row["country"] = row["label"]
        for row in charts["language"]:
            counts = language_countries[row["label"]]
            row["country"] = counts.most_common(1)[0][0] if counts else None
            row["country_counts"] = dict(counts)
        for row in charts["country-language"]:
            row["country"] = pair_countries.get(row["label"])
        for role in crew_data.ROLES:
            charts[role] = _aggregate(selected, lambda f, role=role: [
                p["name"] for p in f["crew_roles"].get(role, [])
            ])
            person_films = defaultdict(list)
            for film in selected:
                for person in film["crew_roles"].get(role, []):
                    person_films[person["name"]].append({k: film.get(k) for k in ("name", "year", "poster", "rating")})
            for row in charts[role]:
                row["films"] = sorted(person_films[row["label"]], key=lambda f: (-(f["rating"] or 0), f["name"].casefold()))
        charts["companies"] = _aggregate(selected, lambda f: sorted(set(f["companies"])))
        collaborations = Counter((director, actor) for film in selected
                                 for director in set(film["directors"]) for actor in set(film["cast"]))
        charts["collaborations"] = [
            {"director": director, "actor": actor, "count": count}
            for (director, actor), count in collaborations.most_common(10)
        ]

        gender_labels = {1: "Feminine", 2: "Masculine", 3: "Nonbinary"}
        gender_counts = Counter(gender_labels.get(g, "Unknown") for f in selected for g in f["cast_genders"])
        for role in crew_data.ROLES:
            for row in charts[role]:
                path = analyzer._cache.get("person|||" + row["label"])
                if isinstance(path, str) and path.startswith("/"):
                    row["person_image"] = f"{analyzer.TMDB_IMG_BASE}w500{path}"
                row["film"] = None
        for name in ("directors", "cast"):
            person_films = defaultdict(list)
            for film in selected:
                for person in set(film[name]):
                    person_films[person].append({k: film.get(k) for k in ("name", "year", "poster", "rating")})
            for film_list in person_films.values():
                film_list.sort(key=lambda f: (-(f["rating"] or 0), f["name"].casefold(), f["year"] or 0))
            for row in charts[name]:
                row["films"] = person_films[row["label"]]
                path = analyzer._cache.get("person|||" + row["label"])
                if isinstance(path, str) and path.startswith("/"):
                    row["person_image"] = f"{analyzer.TMDB_IMG_BASE}w500{path}"
        # Calendar categories retain their natural order.
        for key in ("rw-directors", "rw-cast"):
            for row in charts[key]:
                row["film"] = None
                path = analyzer._cache.get("person|||" + row["label"])
                if isinstance(path, str) and path.startswith("/"):
                    row["person_image"] = f"{analyzer.TMDB_IMG_BASE}w500{path}"
        charts["rw-decade"].sort(key=lambda r: int(r["label"][:-1]))
        for row in charts["century"] + charts["rw-century"]:
            n = int(row["label"])
            suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
            row["label"] = f"{n}{suffix} century"
        charts["decade"].sort(key=lambda r: int(r["label"][:-1]))
        charts["month"].sort(key=lambda r: r["label"])
        charts["weekday"].sort(key=lambda r: r["label"])
        for r in charts["month"]:
            r["label"] = r["label"][3:]
        for r in charts["weekday"]:
            r["label"] = r["label"][2:]
        scoped_reviews = reviews if period == "all" else reviews[reviews["_date"].dt.year == int(period)]
        highlight = None
        if "Review" in scoped_reviews:
            for _, review in scoped_reviews.sort_values("_date", ascending=False).iterrows():
                raw = review.get("Review")
                if pd.isna(raw):
                    continue
                excerpt = " ".join(unescape(re.sub(r"<[^>]+>", " ", str(raw))).split())
                if not excerpt:
                    continue
                if len(excerpt) > 220:
                    excerpt = excerpt[:217].rsplit(" ", 1)[0] + "…"
                highlight = {"name": str(review.get("Name", "")), "text": excerpt,
                             "rating": _number(review.get("Rating")),
                             "year": int(review["Year"]) if pd.notna(review.get("Year")) else None}
                break
        runtimes = [f["runtime"] for f in selected if isinstance(f.get("runtime"), (int, float)) and f["runtime"] > 0]
        profile_details = {
            "director": favorite_person(selected, "directors"),
            "actor": favorite_person(selected, "cast"),
            "review": highlight,
            "features": sum(r > 40 for r in runtimes),
            "shorts": sum(r <= 40 for r in runtimes),
            "runtime_known": len(runtimes),
        }
        rs = [f["rating"] for f in selected if f.get("rating") is not None]
        extras = extra_data.build_extras(selected, events, first_watches, period, diary["_date"].min().date().isoformat() if diary["_date"].notna().any() else None)
        extras["discovery"] = extra_data.discovery_by_year(diary, films_by_identity, period)
        extras["career"] = filmography_data.completion(selected, analyzer._cache,
            (pd.Timestamp.today().date().isoformat() if period == "all" else period + "-12-31"))
        extras["rating_changes"] = extra_data.rating_changes(rating_history, period)
        extras["surprises"] = extra_data.rating_surprises(selected)
        extras["watchlist_aging"] = extra_data.watchlist_aging(data["watchlist"], period)
        periods[period] = {"extras": extras, "count": len(selected), "rated": len(rs),
                           "average": round(sum(rs)/len(rs), 2) if rs else None,
                           "logs": len(events), "charts": charts, "profile_details": profile_details,
                           "cast_gender": dict(gender_counts),
                           "reviews": profile["total_reviews"] if period == "all" else int((pd.to_datetime(data["reviews"]["Date"], errors="coerce").dt.year == int(period)).sum()),
                           "likes": len(data["liked_films"]) if period == "all" else None if public_profile else int((pd.to_datetime(data["liked_films"]["Date"], errors="coerce").dt.year == int(period)).sum()),
                           "watchlist": len(data["watchlist"]) if period == "all" else None if public_profile else int((pd.to_datetime(data["watchlist"]["Date"], errors="coerce").dt.year == int(period)).sum()),
                           "rewatches": int(d["Rewatch"].astype(str).str.lower().str.strip().eq("yes").sum())}
    # Fetch portraits for the default entries chart and the leading rating
    # results at each available threshold. Less common performers use initials
    # when a portrait has not been cached.
    for period_data in periods.values():
        cast_rows = period_data["charts"]["cast"]
        cast_portrait_names.update(r["label"] for r in cast_rows if r["count"] >= 4)
        for minimum in (1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 15, 20, 25):
            ranked = sorted((r for r in cast_rows if r["count"] >= minimum and r["rating"] is not None),
                            key=lambda r: (-r["rating"], -r["count"], r["label"].casefold()))
            cast_portrait_names.update(r["label"] for r in ranked[:25])
    for period_data in periods.values():
        for role in crew_data.ROLES:
            people = period_data["charts"][role]
            cast_portrait_names.update(r["label"] for r in people if r["count"] >= 4)
            cast_portrait_names.update(r["label"] for r in sorted(
                (r for r in people if r["rating"] is not None),
                key=lambda r: (-r["rating"], -r["count"]))[:25])
    _person_portraits(cast_portrait_names, api_key)
    for period_data in periods.values():
        for role in ("cast", *crew_data.ROLES):
            for row in period_data["charts"][role]:
                path = analyzer._cache.get("person|||" + row["label"])
                if isinstance(path, str) and path.startswith("/"):
                    row["person_image"] = f"{analyzer.TMDB_IMG_BASE}w500{path}"
    return {"profile": profile, "favorites": favorites[:4], "groups": groups, "periods": periods, "public_profile": public_profile,
            "geography": country_data.geography()}


def generate_journal(data, *, progress=None):
    payload = build_journal(data, progress=progress)
    if progress:
        progress("Rendering the journal…")
    template = Path(__file__).with_name("journal.html").read_text(encoding="utf-8")
    # Escape HTML delimiters so profile and film names cannot end the data script.
    encoded = json.dumps(payload, ensure_ascii=False, allow_nan=False).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    return template.replace("/* JOURNAL_DATA */ null", encoded)
