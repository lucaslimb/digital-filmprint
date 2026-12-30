"""Shared job state and private journal storage for the hosted app."""
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from gzip import compress
from hashlib import sha256
from itertools import batched
import json
import logging
import os
from secrets import token_urlsafe

import pandas as pd
from upstash_redis import Redis
from vercel.blob import sync as blob

from . import analyzer

RETENTION = 24 * 60 * 60
REPORT_PREFIX = "filmprint/reports/"
JOB_PREFIX = "filmprint:job:"
TOPIC = "filmprint-profiles"
LEASE = "filmprint:build"
LOGGER = logging.getLogger(__name__)


class BuildBusy(Exception):
    pass


class DailyLimit(Exception):
    pass


@lru_cache(maxsize=1)
def redis_client():
    return Redis.from_env(allow_telemetry=False)


def job_state(job_id):
    value = redis_client().get(JOB_PREFIX + job_id)
    return json.loads(value) if value is not None else None


def update_job(job_id, state):
    redis_client().set(JOB_PREFIX + job_id, json.dumps(state), ex=RETENTION)


def reserve_build():
    # A fixed UTC-day counter keeps the anonymous Hobby deployment bounded.
    day = datetime.now(timezone.utc).date().isoformat()
    key = f"filmprint:builds:{day}"
    pipe = redis_client().pipeline()
    pipe.incr(key)
    pipe.expire(key, 2 * RETENTION)
    count, _ = pipe.exec()
    if count > int(os.environ.get("FILMPRINT_DAILY_BUILDS", "12")):
        raise DailyLimit


@contextmanager
def build_slot():
    client = redis_client()
    token = token_urlsafe(24)
    if not client.set(LEASE, token, nx=True, ex=310):
        raise BuildBusy
    try:
        yield
    finally:
        try:
            client.eval(
                "if redis.call('GET', KEYS[1]) == ARGV[1] then return redis.call('DEL', KEYS[1]) end",
                keys=[LEASE], args=[token],
            )
        except Exception:
            LOGGER.warning("Could not release the build slot. Its lease will expire.")


def report_path(job_id):
    return f"{REPORT_PREFIX}{job_id}.html.gz"


def save_report(job_id, html):
    blob.put_blob(
        report_path(job_id), compress(html.encode("utf-8"), compresslevel=4),
        access="private", content_type="application/gzip", allow_overwrite=True,
    )


def open_report(job_id):
    return blob.stream_blob(report_path(job_id), access="private")


def prune_reports():
    cutoff = datetime.now(timezone.utc) - timedelta(seconds=RETENTION)
    expired = [item.pathname for item in blob.query_blobs(prefix=REPORT_PREFIX) if item.uploaded_at < cutoff]
    for paths in batched(expired, 100):
        blob.delete_blob(paths)


def _metadata_key(key):
    return "filmprint:tmdb:" + sha256(key.encode("utf-8")).hexdigest()


@contextmanager
def shared_metadata(watched):
    """Load only the TMDB entries this journal can use and write changed entries."""
    client = redis_client()
    cache = {}
    encoded = {}

    def load(keys):
        for batch in batched(keys, 80):
            values = client.mget(*map(_metadata_key, batch))
            for key, value in zip(batch, values):
                if value is not None:
                    encoded[key] = value
                    cache[key] = json.loads(value)

    try:
        film_keys = set()
        for _, row in watched.iterrows():
            year = row.get("Year")
            film_keys.add(f"{row['Name']}|||{year}")
            film_keys.add(f"{row['Name']}|||{int(year) if pd.notna(year) else None}")
        load(sorted(film_keys | {key + "::v" for key in film_keys}))
        people = set()
        for meta in cache.values():
            if not isinstance(meta, dict):
                continue
            directors = meta.get("directors") or []
            people.update("filmography|||" + name for name in directors)
            people.update("person|||" + name for name in [*directors, *(meta.get("cast") or [])])
            people.update("person|||" + person["name"] for crew in (meta.get("crew_roles") or {}).values()
                          for person in crew)
        load(sorted(people))
    except Exception:
        LOGGER.warning("Could not prefill the shared TMDB cache.")

    def save(values):
        changed = {}
        for key, value in values.items():
            if value is None and values.get(key + "::v") != 2:
                continue
            serialized = json.dumps(value, ensure_ascii=False)
            if serialized != encoded.get(key):
                changed[key] = serialized
        try:
            for batch in batched(changed.items(), 10):
                pipe = client.pipeline()
                for key, value in batch:
                    pipe.set(_metadata_key(key), value, ex=7 * RETENTION)
                pipe.exec()
                encoded.update(batch)
        except Exception:
            LOGGER.warning("Could not update the shared TMDB cache.")

    with analyzer.use_metadata_cache(cache, save):
        yield
