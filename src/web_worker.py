"""Vercel Queues subscriber for hosted username imports."""
from anyio import to_thread
from vercel.queue import Message, RetryAfter, subscribe

from . import web_jobs, web_storage


@subscribe(topic=web_storage.TOPIC, max_concurrency=1)
async def build_username(message: Message[dict[str, str]]) -> None:
    try:
        await to_thread.run_sync(web_jobs.build_member, message.payload["job_id"])
    except web_storage.BuildBusy as exc:
        raise RetryAfter(15) from exc
