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

### Browser menu

Run `python main.py --menu` and open [Digital Filmprint](http://127.0.0.1:8765/). Choose a source to generate the journal in your browser.

- **Letterboxd export** accepts the full ZIP or one film CSV, such as `watched.csv`, `diary.csv`, or `ratings.csv`. A single CSV supports the sections that its columns cover.
- **Letterboxd profile** imports a public username using the scraper bundled with Digital Filmprint. The normal requirements and the menu process are sufficient to run from one checkout. To use an existing Letterboxd Scraper API instance, set `LETTERBOXD_SCRAPER_URL` or pass `--scraper-url`.

The public profile import includes watched films, current ratings, favorites, diary entries, public diary tags, reviews, likes, and the watchlist. It uses the existing TMDB enrichment for film and people analytics. Use the full export for watchlist aging, dated likes, and your account join date.

The menu shows the current import stage and page. The bundled scraper uses the same member watchlist pages as `/members/watchlist` and skips poster requests for watchlist entries. Public username imports require outbound access to Letterboxd from the host running Digital Filmprint. Use a CSV or ZIP export if Letterboxd declines that host's requests.

The bundled member parsers are adapted from Omkar Cloud's Letterboxd Scraper at revision `3c3a34c` under the [MIT license](src/letterboxd_scraper/LICENSE).

### Hosting on Vercel Hobby

Import this repository into a personal Vercel Hobby project using the FastAPI preset. The repository root is the project root. Vercel loads `app.py` and builds the Python queue subscriber declared in `pyproject.toml`. Use Fluid Compute and the default Hobby memory.

Connect a **private Vercel Blob** store and an **Upstash Redis Free** database to the project. Configure these server-side variables for each environment you deploy:

| Variable | Purpose |
| --- | --- |
| `UPSTASH_REDIS_REST_URL`, `UPSTASH_REDIS_REST_TOKEN` | Job status, build limits, and shared TMDB metadata |
| `BLOB_STORE_ID` or `BLOB_READ_WRITE_TOKEN` | Private journal storage. Vercel's SDK uses the deployment's OIDC credentials when the store is connected and its ID is available. |
| `CRON_SECRET` | Protects the daily cleanup endpoint. Configure a long, random secret. |
| `TMDB_API_KEY` | Optional film and people metadata |
| `FILMPRINT_DAILY_BUILDS` | Optional UTC-day cap, shared by uploads and username imports. Defaults to 12. |

The hosted menu accepts CSV and ZIP bodies up to **4 MiB**. Files are read in memory and only the generated journal is stored. A journal is accessible to the browser session that created it for 24 hours. The daily production cron deletes expired report files. Preview deployments with a separate Blob store can be cleaned up through the storage dashboard.

Username imports use Vercel Queues and can finish after a page refresh. Test a preview with an export and a public Letterboxd profile before opening the deployment to other users. Username imports depend on Letterboxd accepting requests from the deployed host.

Vercel Hobby is for personal, non-commercial use. This configuration uses the free allocations for [Vercel Functions and storage](https://vercel.com/docs/plans/hobby), [Vercel Queues](https://vercel.com/docs/queues/pricing), and [Upstash Redis](https://upstash.com/pricing/redis). The caps still apply to traffic, compute, and storage.

### Command line

1. Export your data from Letterboxd: **Settings → Data → Export Your Data**
2. Place the downloaded `.zip` file in `data/`
3. Run:

```bash
python main.py
```

Or specify the path explicitly:

```bash
python main.py path/to/letterboxd-export.zip
python main.py path/to/diary.csv
python main.py --username dave
```

4. Open `output/report.html` in your browser

## Caching

TMDB responses are cached in `cache/tmdb_cache.json` so each film is only fetched once, and updating your report with new films is always faster than the first time.

## Tests

```bash
python -m unittest discover -s tests -v
```
