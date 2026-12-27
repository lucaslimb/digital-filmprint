"""Prepare the journal's Natural Earth globe and flag assets.

Run with network access. Natural Earth map data is public domain.
"""
import base64
import json
import math
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
WORLD = "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/ne_110m_admin_0_countries.geojson"
ALIASES = {
    "United States": "United States of America", "United Kingdom": "United Kingdom",
    "South Korea": "South Korea", "Czech Republic": "Czechia", "Turkey": "Turkey",
    "Hong Kong SAR China": "Hong Kong", "Vietnam": "Vietnam", "Iran": "Iran",
}
EXTRA = {
    "Hong Kong SAR China": {"code": "HK", "lon": 114.17, "lat": 22.32},
    "Singapore": {"code": "SG", "lon": 103.82, "lat": 1.35},
    "Soviet Union": {"code": None, "lon": 55, "lat": 55},
    "Czechoslovakia": {"code": None, "lon": 17, "lat": 49},
    "Yugoslavia": {"code": None, "lon": 20, "lat": 44},
}


def simplify(points, tolerance=0.35):
    if len(points) < 3:
        return points
    a, b = points[0], points[-1]
    dx, dy = b[0] - a[0], b[1] - a[1]
    norm = dx * dx + dy * dy

    def distance(p):
        t = max(0, min(1, ((p[0]-a[0])*dx + (p[1]-a[1])*dy) / norm)) if norm else 0
        return math.hypot(p[0]-a[0]-t*dx, p[1]-a[1]-t*dy)

    distances = [distance(p) for p in points[1:-1]]
    largest = max(distances)
    if largest <= tolerance:
        return [a, b]
    i = distances.index(largest) + 1
    return simplify(points[:i+1], tolerance)[:-1] + simplify(points[i:], tolerance)


def main():
    response = requests.get(WORLD, timeout=30)
    response.raise_for_status()
    world = response.json()
    shapes, places = [], dict(EXTRA)
    for feature in world["features"]:
        p, geometry = feature["properties"], feature["geometry"]
        code = p.get("ISO_A2_EH")
        code = code if code and len(code) == 2 and code.isalpha() else None
        place = {"code": code, "lon": p["LABEL_X"], "lat": p["LABEL_Y"]}
        for name in (p["ADMIN"], p["NAME"], p["NAME_LONG"]):
            places.setdefault(name, place)
        polygons = geometry["coordinates"] if geometry["type"] == "MultiPolygon" else [geometry["coordinates"]]
        rings = []
        for polygon in polygons:
            ring = simplify(polygon[0])
            if len(ring) >= 4:
                rings.append([[round(x, 2), round(y, 2)] for x, y in ring])
        shapes.append({"code": code, "name": p["ADMIN"], "rings": rings})

    for alias, name in ALIASES.items():
        if name in places and alias not in EXTRA:
            places[alias] = places[name]

    # Only download flags for production countries present in the local cache.
    cache = json.loads((ROOT / "cache/tmdb_cache.json").read_text())
    used = {name for meta in cache.values() if isinstance(meta, dict) for name in meta.get("countries", [])}
    flags = {}
    for name in sorted(used):
        code = places.get(name, {}).get("code")
        if not code or code in flags:
            continue
        try:
            flag = requests.get(f"https://flagcdn.com/{code.lower()}.svg", timeout=10)
            flag.raise_for_status()
            flags[code] = "data:image/svg+xml;base64," + base64.b64encode(flag.content).decode()
        except requests.RequestException:
            pass
    result = {"shapes": shapes, "places": places, "flags": flags}
    (ROOT / "src/geography.json").write_text(json.dumps(result, separators=(",", ":")))
    print("Unmapped countries:", sorted(used - places.keys()))
    print("Flags:", len(flags), "Shapes:", len(shapes))


if __name__ == "__main__":
    main()
