<div align="center">

# Digital Filmprint

**Your Letterboxd history, turned into an interactive film journal.**

Explore when you watch, which genres you rate highest, and the filmmakers you keep coming back to.

**[Open Digital Filmprint ↗](https://digital-filmprint.vercel.app/)**

[Create a journal](#create-a-journal) · [Explore the report](#explore-the-report) · [Behind the app](#behind-the-app)

</div>

---

## Create a journal

Open [Digital Filmprint](https://digital-filmprint.vercel.app/) and choose how to bring in your Letterboxd history.

| Start with | What you get |
| --- | --- |
| **Public Letterboxd username** | Import watched films, ratings, favorites, diary entries, public tags, reviews, likes, and your current watchlist. The menu shows progress as the import runs. |
| **Letterboxd export ZIP** | Use the full export for the most complete journal, including watchlist aging, dated likes, and your account join date. |
| **Single film CSV** | Analyze the data in one file, such as `watched.csv`, `diary.csv`, or `ratings.csv`. The available charts depend on the file’s columns. |

To get a ZIP, open **Settings → Data → Export Your Data** on Letterboxd, then upload the downloaded archive as-is. The hosted app accepts ZIP and CSV files up to **4 MiB**. An export also works when Letterboxd blocks a public-profile import.

## Explore the report

The journal opens with your favorites and viewing totals. Switch between **All-time** and individual diary years, or jump directly to a chapter.

| Chapter | What to explore |
| --- | --- |
| **Film habits** | Release years, decades, and centuries alongside diary calendars, viewing streaks, and milestones. |
| **Genres and ratings** | The genres you watch most, how you rate them, and where your ratings diverge from TMDB audience scores. |
| **Cast and crew** | Directors, performers, composers, and other credits across your films. Explore frequent collaborations and how much of a director’s filmography you’ve seen. |
| **Countries and languages** | Production countries, original languages, and co-production links. |
| **Rewatches and tags** | Films you revisit, time between rewatches, and the tags you use together. |
| **Watchlist aging** | How long films have been on your current watchlist, using the dates in a full export. |

Many charts let you compare **quantity** and **quality**. Film categories count distinct watched titles, while viewing habits and tags count diary entries. Quality is the mean of your available ratings on a five-star scale. TMDB supplies metadata and images where available.

## Data and privacy

- Uploaded archives and CSVs are processed in memory and discarded after analysis.
- Generated journals are stored privately and are available to the browser session that created them for up to **24 hours**. A scheduled cleanup removes expired report files.
- Username imports use public Letterboxd data.

## Behind the app

Digital Filmprint runs on Vercel as a single Python project. FastAPI serves the menu, pandas powers the analysis, and the journal renders as HTML with interactive charts. Vercel Queues handles username imports, Upstash Redis tracks job status and caches TMDB metadata, and private Vercel Blob stores finished journals.

| Part | Source |
| --- | --- |
| Web routes and report delivery | [`app.py`](app.py) |
| Letterboxd CSV, ZIP, and profile imports | [`src/letterboxd_input.py`](src/letterboxd_input.py) |
| Chart data and journal layout | [`src/filmprint.py`](src/filmprint.py) · [`src/journal.html`](src/journal.html) |
| Background worker and shared storage | [`src/web_worker.py`](src/web_worker.py) · [`src/web_storage.py`](src/web_storage.py) |

<details>
<summary><strong>Development and self-hosting</strong></summary>

The project targets Python 3.13. With the dependencies in [`requirements.txt`](requirements.txt) installed, run the test suite with:

```bash
python -m unittest discover -s tests -v
```

For a separate Vercel deployment, import the repository with the FastAPI preset and connect a private Blob store and an Upstash Redis database. The function configuration and daily cleanup schedule are in [`vercel.json`](vercel.json). The queue subscriber is registered in [`pyproject.toml`](pyproject.toml).

| Server environment variable | Purpose |
| --- | --- |
| `UPSTASH_REDIS_REST_URL`, `UPSTASH_REDIS_REST_TOKEN` | Redis REST credentials. For Marketplace connections that create `KV_REST_API_*` variables, copy the URL and read-write token under the names shown here. |
| `BLOB_STORE_ID` or `BLOB_READ_WRITE_TOKEN` | Private Blob access. Vercel supplies OIDC credentials for a connected store. |
| `CRON_SECRET` | Authorizes scheduled cleanup of expired journals. |
| `TMDB_API_KEY` | Optional film and people metadata enrichment. |
| `FILMPRINT_DAILY_BUILDS` | Optional daily build cap across both import methods. Defaults to 12. |

</details>

### Credits

Film history comes from [Letterboxd](https://letterboxd.com/), with film and people metadata from [TMDB](https://www.themoviedb.org/). The bundled public-profile parsers are adapted from [Omkar Cloud’s Letterboxd Scraper](https://github.com/omkarcloud/letterboxd-scraper) under its [MIT license](src/letterboxd_scraper/LICENSE).
