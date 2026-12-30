"""Vercel ASGI entry point for Digital Filmprint."""
from contextlib import ExitStack
from hashlib import sha256
import json
import logging
from math import inf
import os
from pathlib import Path
import re
from secrets import compare_digest, token_urlsafe
from time import time
from uuid import UUID, uuid4

from anyio import BrokenResourceError, create_memory_object_stream, create_task_group, from_thread, to_thread
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel, Field
from starlette.background import BackgroundTask
from vercel.blob import BlobNotFoundError
from vercel.queue import send

from src import web_jobs, web_storage as storage
from src.letterboxd_input import member_username

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
LOGGER = logging.getLogger(__name__)
MENU = Path(__file__).parent / "src" / "input_menu.html"
COOKIE = "filmprint_session"
PRIVATE_HEADERS = {"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"}
REPORT_HEADERS = {
    **PRIVATE_HEADERS,
    "Content-Encoding": "gzip",
    "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": (
        "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
        "img-src https: data:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
    ),
}


class UsernameInput(BaseModel):
    username: str = Field(max_length=64)


def _scheme(request):
    return "https" if os.environ.get("VERCEL_ENV") in {"production", "preview"} else request.url.scheme


def _session(request):
    cookie = request.cookies.get(COOKIE, "")
    return cookie if re.fullmatch(r"[\w-]{43}", cookie, flags=re.ASCII) else None


def _owner(request):
    if session := _session(request):
        return sha256(session.encode()).hexdigest()
    raise HTTPException(403, "Open the Filmprint menu first.")


def _post_owner(request):
    if request.headers.get("Origin") != f"{_scheme(request)}://{request.url.netloc}":
        raise HTTPException(403, "Submit the request from the Filmprint menu.")
    return _owner(request)


def _owned_state(request, job_id):
    owner = _owner(request)
    try:
        state = storage.job_state(job_id)
    except Exception as exc:
        raise HTTPException(503, "Journal storage is temporarily unavailable.") from exc
    if not state or state["owner"] != owner:
        raise HTTPException(404, "This journal is unavailable or has expired.")
    return state


@app.get("/")
def menu(request: Request):
    html = MENU.read_text(encoding="utf-8").replace('data-hosted="false"', 'data-hosted="true"', 1)
    response = HTMLResponse(html, headers=PRIVATE_HEADERS)
    if not _session(request):
        response.set_cookie(COOKIE, token_urlsafe(32), max_age=storage.RETENTION,
                            httponly=True, secure=_scheme(request) == "https", samesite="lax")
    return response


@app.post("/api/jobs", status_code=202)
async def enqueue_member(request: Request, source: UsernameInput):
    owner = _post_owner(request)
    try:
        username = member_username(source.username)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc

    job_id = str(uuid4())
    state = {"owner": owner, "username": username, "status": "queued", "message": "Waiting to import your profile…",
             "created": time()}
    try:
        await to_thread.run_sync(storage.reserve_build)
        await to_thread.run_sync(storage.update_job, job_id, state)
        await send(storage.TOPIC, {"job_id": job_id}, idempotency_key=job_id, retention=1800)
    except storage.DailyLimit as exc:
        raise HTTPException(429, "Today's journal limit has been reached. Try again tomorrow.") from exc
    except Exception as exc:
        LOGGER.exception("Could not enqueue Letterboxd import")
        raise HTTPException(503, "Could not start the journal import. Try again shortly.") from exc
    return JSONResponse({"job": job_id}, status_code=202, headers=PRIVATE_HEADERS)


@app.get("/api/jobs/{job_id}")
def job_status(request: Request, job_id: UUID):
    job_id = str(job_id)
    state = _owned_state(request, job_id)
    status, message = state["status"], state["message"]
    result = {"status": status, "message": message}
    if status == "ready":
        result["report"] = f"/reports/{job_id}"
    elif status in {"queued", "running"} and time() - state["created"] >= 1800:
        result = {"status": "failed", "message": "The import expired. Try again or upload an export."}
    return JSONResponse(result, headers=PRIVATE_HEADERS)


@app.post("/api/uploads")
async def analyze_upload(request: Request, name: str):
    owner = _post_owner(request)
    if len(name) > 255 or not name.lower().endswith((".csv", ".zip")):
        raise HTTPException(400, "Choose a Letterboxd CSV or export ZIP.")
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > web_jobs.MAX_UPLOAD:
            raise HTTPException(413, "This site accepts CSV and ZIP files up to 4 MiB.")
        body.extend(chunk)
    if not body:
        raise HTTPException(400, "Choose a nonempty file.")

    job_id = str(uuid4())

    def run(send_progress):
        with storage.build_slot():
            storage.reserve_build()
            try:
                web_jobs.build_upload(job_id, name, body, send_progress)
            finally:
                body.clear()
            storage.update_job(job_id, {"owner": owner, "status": "ready", "message": "Your journal is ready."})

    async def stream():
        sender, receiver = create_memory_object_stream(inf)

        def progress(message):
            try:
                from_thread.run_sync(sender.send_nowait, {"progress": message})
            except BrokenResourceError:
                raise web_jobs.BuildInputError("The browser closed the upload.") from None

        async def generate():
            async with sender:
                try:
                    await to_thread.run_sync(run, progress)
                except web_jobs.BuildInputError as exc:
                    await sender.send({"error": str(exc)})
                except storage.BuildBusy:
                    await sender.send({"error": "Another journal is being built. Try again shortly."})
                except storage.DailyLimit:
                    await sender.send({"error": "Today's journal limit has been reached. Try again tomorrow."})
                except Exception:
                    LOGGER.exception("Could not build uploaded journal")
                    await sender.send({"error": "Could not build the journal. Try again shortly."})
                else:
                    await sender.send({"report": f"/reports/{job_id}"})

        async with create_task_group() as group:
            group.start_soon(generate)
            async with receiver:
                async for event in receiver:
                    yield json.dumps(event) + "\n"

    return StreamingResponse(stream(), media_type="application/x-ndjson", headers=PRIVATE_HEADERS)


@app.get("/reports/{job_id}")
def report(request: Request, job_id: UUID):
    job_id = str(job_id)
    if _owned_state(request, job_id)["status"] != "ready":
        raise HTTPException(404, "The journal is unavailable.")
    stack = ExitStack()
    try:
        download = stack.enter_context(storage.open_report(job_id))
    except BlobNotFoundError as exc:
        stack.close()
        raise HTTPException(404, "The journal is unavailable or has expired.") from exc
    except Exception as exc:
        stack.close()
        raise HTTPException(503, "Journal storage is temporarily unavailable.") from exc
    return StreamingResponse(download, media_type="text/html", headers=REPORT_HEADERS,
                             background=BackgroundTask(stack.close))


@app.get("/api/cron/prune")
def prune(request: Request):
    secret = os.environ.get("CRON_SECRET")
    provided = request.headers.get("Authorization", "").encode()
    if not secret or not compare_digest(provided, f"Bearer {secret}".encode()):
        raise HTTPException(404)
    storage.prune_reports()
    return JSONResponse({"ok": True}, headers=PRIVATE_HEADERS)
