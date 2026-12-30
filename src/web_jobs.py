"""Build hosted journals from in-memory uploads or public username jobs."""
from io import BytesIO
import logging
import os
from time import monotonic
from zipfile import BadZipFile, ZipFile

from . import web_storage as storage
from .filmprint import generate_journal
from .letterboxd_input import ScraperError, load_export, load_member

MAX_UPLOAD = 4 * 1024 * 1024
MAX_EXPANDED = 16 * 1024 * 1024
LOGGER = logging.getLogger(__name__)


class BuildInputError(ValueError):
    pass


def _uploaded_data(filename, body):
    with BytesIO(body) as uploaded:
        try:
            if filename.lower().endswith(".zip"):
                with ZipFile(uploaded) as archive:
                    relevant = {"watched.csv", "ratings.csv", "diary.csv", "reviews.csv",
                                "watchlist.csv", "likes/films.csv", "profile.csv"}
                    if sum(item.file_size for item in archive.infolist() if item.filename in relevant) > MAX_EXPANDED:
                        raise BuildInputError("The CSV files in this export exceed the 16 MiB unpacked limit.")
                uploaded.seek(0)
            data = load_export(uploaded, filename, max_csv_size=MAX_EXPANDED)
            if data["profile"].empty or not {"Name", "Year", "Letterboxd URI"} <= set(data["watched"]):
                raise BuildInputError("Choose a complete Letterboxd export or a valid film CSV.")
            return data
        except BuildInputError:
            raise
        except (ValueError, KeyError, BadZipFile, OSError, RuntimeError) as exc:
            raise BuildInputError("Could not read this file as a Letterboxd CSV or export ZIP.") from exc


def _bounded_progress(progress):
    deadline = monotonic() + 255

    def update(message):
        if monotonic() > deadline:
            raise BuildInputError("This journal exceeded the hosted processing time. Try a smaller export.")
        progress(message)

    return update


def _build(job_id, data, update):
    update("Building your journal…")
    with storage.shared_metadata(data["watched"]):
        html = generate_journal(data, progress=update)
    update("Saving the generated journal…")
    storage.save_report(job_id, html)


def build_upload(job_id, filename, body, progress):
    update = _bounded_progress(progress)
    update("Reading your Letterboxd export…")
    data = _uploaded_data(filename, body)
    try:
        _build(job_id, data, update)
    except (KeyError, TypeError, OverflowError) as exc:
        raise BuildInputError("The export contains unsupported or incomplete film data.") from exc


def build_member(job_id):
    with storage.build_slot():
        state = storage.job_state(job_id)
        if not state or state["status"] in {"ready", "failed"}:
            return

        attempt = state.get("attempts", 0) + 1
        if attempt > 2:
            state.update(status="failed", message="The import exceeded the available processing time.")
            storage.update_job(job_id, state)
            return
        state.update(attempts=attempt, status="running", message="Starting the Letterboxd import…")
        storage.update_job(job_id, state)
        last_update = float("-inf")

        def progress(message):
            nonlocal last_update
            timestamp = monotonic()
            if timestamp - last_update >= 3:
                state.update(status="running", message=message)
                storage.update_job(job_id, state)
                last_update = timestamp

        update = _bounded_progress(progress)
        try:
            data = load_member(state["username"], os.environ.get("LETTERBOXD_SCRAPER_URL"), progress=update)
            _build(job_id, data, update)
        except (ScraperError, BuildInputError) as exc:
            state.update(status="failed", message=str(exc))
        except Exception:
            if attempt < 2:
                state.update(status="queued", message="Retrying the journal import…")
                storage.update_job(job_id, state)
                raise
            LOGGER.exception("Hosted journal build failed")
            state.update(status="failed", message="The journal could not be built. Try again or upload an export.")
        else:
            state.update(status="ready", message="Your journal is ready.")
        storage.update_job(job_id, state)
