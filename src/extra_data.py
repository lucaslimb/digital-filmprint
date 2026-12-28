"""Additional analyses of diary dates and film credits."""
from collections import Counter, defaultdict
from datetime import date
from itertools import combinations
from math import isfinite


def build_extras(selected, events, first_watches, period, first_diary_date=None):
    # Dates are ISO strings, so sorting is chronological.
    dates = sorted({e["date"] for e in events})
    days = [date.fromisoformat(d) for d in dates]
    streaks = []
    for day in days:
        if streaks and (day - streaks[-1]["end"]).days == 1:
            streaks[-1]["end"] = day
            streaks[-1]["days"] += 1
        else:
            streaks.append({"start": day, "end": day, "days": 1})
    gaps = [{"start": a.isoformat(), "end": b.isoformat(), "days": (b-a).days-1}
            for a, b in zip(days, days[1:]) if (b-a).days > 1]
    streaks.sort(key=lambda r: (-r["days"], r["start"]))
    for row in streaks:
        row["start"], row["end"] = row["start"].isoformat(), row["end"].isoformat()

    delays, before_release = [], []
    for film in selected:
        release = film.get("theatrical_date")
        first = first_watches.get((film["name"], film["year"]), {}).get("first")
        if not release or not first or not first_diary_date or release < first_diary_date:
            continue
        try:
            days_to_watch = (date.fromisoformat(first) - date.fromisoformat(release)).days
        except ValueError:
            continue
        entry = {"name": film["name"], "year": film["year"], "poster": film.get("poster"),
                 "release": release, "watched": first, "days": abs(days_to_watch)}
        if days_to_watch < 0:
            before_release.append(entry)
        else:
            delays.append(entry)
    delays.sort(key=lambda r: (r["days"], r["name"].casefold()))
    delay_extremes = {"fastest": delays[:3], "slowest": sorted(delays, key=lambda r: (-r["days"], r["name"].casefold()))[:3]}
    before_release.sort(key=lambda r: (-r["days"], r["name"].casefold()))
    current = date.today().year if period == "all" else int(period)
    releases = sorted((f for f in selected if f.get("year") == current),
                      key=lambda f: (f["rating"] is None, -(f["rating"] or 0), f["name"].casefold()))

    ordered = sorted(events, key=lambda e: e["date"])
    def entry_info(e):
        return {k: e.get(k) for k in ("name", "year", "date", "runtime", "poster")}
    films_by_name = {}
    calendar = defaultdict(list)
    for event in ordered:
        calendar[event["date"]].append({k: event.get(k) for k in ("name", "year")})
        if event.get("name"):
            films_by_name[(event["name"], event.get("year"))] = event
    dated = [e for e in films_by_name.values() if isinstance(e.get("year"), int)]
    timed = [e for e in films_by_name.values() if isinstance(e.get("runtime"), (int, float)) and e["runtime"] > 0]
    milestones = {
        "first": entry_info(ordered[0]) if ordered else None,
        "last": entry_info(ordered[-1]) if ordered else None,
        "oldest": entry_info(min(dated, key=lambda e: (e["year"], e["name"]))) if dated else None,
        "newest": entry_info(max(dated, key=lambda e: (e["year"], e["name"]))) if dated else None,
        "shortest": entry_info(min(timed, key=lambda e: (e["runtime"], e["name"]))) if timed else None,
        "longest": entry_info(max(timed, key=lambda e: (e["runtime"], e["name"]))) if timed else None,
    }

    # A diary may log the same film multiple times. Rank each film once.
    diary_films = {}
    for event in events:
        score = event.get("popularity")
        if event.get("name") and isinstance(score, (int, float)) and isfinite(score) and score >= 0:
            key = (event["name"], event.get("year"))
            diary_films[key] = {"name": key[0], "year": key[1], "popularity": score}
    obscure = sorted(diary_films.values(), key=lambda r: (r["popularity"], r["name"].casefold()))[:5]
    famous = sorted(diary_films.values(), key=lambda r: (-r["popularity"], r["name"].casefold()))[:5]

    composers = Counter((director, person["name"]) for f in selected
                        for director in set(f["directors"])
                        for person in f["crew_roles"].get("music", []))
    coproductions = Counter(pair for f in selected for pair in combinations(sorted(set(f["countries"])), 2))
    network = [{"a": a, "b": b, "count": n} for (a, b), n in coproductions.most_common(30)]

    rewatch_delays = []
    for key, record in first_watches.items():
        if not record.get("first") or not record.get("rewatch"):
            continue
        first, again = record["first"], record["rewatch"]
        if period != "all" and again[:4] != period:
            continue
        delta = (date.fromisoformat(again) - date.fromisoformat(first)).days
        if delta >= 0:
            rewatch_delays.append({"name": key[0], "year": key[1], "first": first,
                                   "rewatch": again, "days": delta, "poster": record.get("poster")})
    rewatch_delays.sort(key=lambda r: (r["days"], r["name"].casefold()))

    tag_counts = Counter(tag for e in events for tag in set(e["tags"]))
    tag_names = sorted(tag_counts, key=lambda tag: (-tag_counts[tag], tag.casefold()))
    pairs = Counter(pair for e in events for pair in combinations(sorted(set(e["tags"])), 2))
    tag_pairs = [{"a": a, "b": b, "count": n} for (a, b), n in pairs.most_common()]
    return {
        "milestones": milestones, "calendar": dict(calendar), "delay_extremes": delay_extremes, "before_release": before_release, "popularity_extremes": {"obscure": obscure, "famous": famous}, "current_year": current,
        "current_releases": [{k: f.get(k) for k in ("name", "year", "poster", "rating")} for f in releases],
        "streaks": streaks[:10], "gaps": sorted(gaps, key=lambda r: -r["days"])[:10],
        "composer_pairs": [{"director": a, "composer": b, "count": n}
                           for (a, b), n in composers.most_common(5)],
        "coproductions": network, "rewatch_delays": rewatch_delays[:30], "tag_pairs": tag_pairs, "tag_names": tag_names,
    }


def discovery_by_year(diary, films_by_identity, period="all"):
    seen = {"directors": set(), "countries": set(), "genres": set()}
    result = {}
    for _, row in diary.sort_values("_date").iterrows():
        if str(row["_date"]) == "NaT":
            continue
        try:
            year = int(row["Year"]) if str(row.get("Year")) != "nan" else None
        except (ValueError, TypeError):
            year = None
        film = films_by_identity.get((str(row.get("Name", "")).strip().casefold(), year), {})
        y = str(row["_date"].year)
        counts = result.setdefault(y, dict.fromkeys(seen, 0))
        for field in seen:
            new = set(film.get(field, [])) - seen[field]
            counts[field] += len(new)
            seen[field].update(new)
    return result if period == "all" else {period: result.get(period, dict.fromkeys(seen, 0))}


def rating_changes(history, period):
    rows = []
    for (name, year), entries in history.items():
        rewatches = [e for e in entries if e["rewatch"] and (period == "all" or e["date"][:4] == period)]
        if not rewatches:
            continue
        rows.append({"name": name, "year": year, "rewatches": len(rewatches), "history": entries})
    return sorted(rows, key=lambda r: (-r["rewatches"], r["name"].casefold()))[:5]


def rating_surprises(films):
    rows = []
    for f in films:
        own, community = f.get("rating"), f.get("tmdb_rating")
        if not isinstance(own, (int, float)) or not isinstance(community, (int, float)):
            continue
        if not isfinite(own) or not isfinite(community) or not 0 <= community <= 10:
            continue
        rows.append({"name": f["name"], "year": f.get("year"), "poster": f.get("poster"),
                     "own": own, "community": round(community / 2, 2), "difference": round(own - community / 2, 2)})
    return {"lower": sorted((r for r in rows if r["difference"] < 0), key=lambda r: r["difference"])[:5],
            "higher": sorted((r for r in rows if r["difference"] > 0), key=lambda r: -r["difference"])[:5]}


def watchlist_aging(watchlist, period):
    cutoff = date.today() if period == "all" else min(date.today(), date(int(period), 12, 31))
    rows = []
    for _, row in watchlist.iterrows():
        try:
            added = date.fromisoformat(str(row.get("Date"))[:10])
        except ValueError:
            continue
        if added <= cutoff and row.get("Name"):
            rows.append({"name": str(row["Name"]), "added": added.isoformat(), "days": (cutoff-added).days})
    return sorted(rows, key=lambda r: (-r["days"], r["name"].casefold()))[:10]
