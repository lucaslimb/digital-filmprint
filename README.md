# digital-filmprint

A Python tool that analyzes your [Letterboxd](https://letterboxd.com) data export and generates a self-contained HTML dashboard with stats and visualizations.

## Features

- Generates a vertical, full-screen film journal from a Letterboxd export.
- Opens with the user profile, favorite film posters, and viewing totals.
- Filters chapters by all-time or individual diary years.
- Explores release years, viewing habits, genres, directors, cast, countries and diary tags.
- Switches graph groupings and displays quantity, quality, or both in combined or separate charts.
- Uses TMDB metadata and images when available.

Quality is the mean of available personal ratings on a five-star scale. Film
categories count distinct watched films, while viewing habits and tags count
diary entries. Quality rankings require at least three ratings. Posters and
person images are loaded from TMDB when viewing the report and require an
internet connection.

## Requirements

- Python 3.13 (recommended)
- Dependencies listed in `requirements.txt`

## Setup

```bash
python3.13 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

Optionally, copy `.env.example` to `.env` in the project root and enter your TMDB API key to enable enriched metadata (genres, cast, posters).

```dotenv
TMDB_API_KEY=your_api_key_here
```

A free API key can be obtained at [themoviedb.org/settings/api](https://www.themoviedb.org/settings/api).

## Usage

1. Export your data from Letterboxd: **Settings → Data → Export Your Data**
2. Place the downloaded `.zip` file in `data/`
3. Run:

```bash
python main.py
```

Or specify the path explicitly:

```bash
python main.py path/to/letterboxd-export.zip
```

4. Open `output/report.html` in your browser

## Caching

TMDB responses are cached in `cache/tmdb_cache.json` so each film is only fetched once, and updating your report with new films is always faster than the first time.

## Tests

```bash
python -m unittest discover -s tests -v
```
