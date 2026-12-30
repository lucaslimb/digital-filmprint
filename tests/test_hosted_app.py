from base64 import b64encode
from contextlib import contextmanager, nullcontext
from gzip import compress
import json
import random
import re
from unittest import TestCase
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from app import app
from src import web_jobs


CSV = b"Name,Year,Letterboxd URI,Rating\nTest Film,2020,https://boxd.it/test,4\n"
ORIGIN = {"Origin": "http://testserver"}


class HostedAppTests(TestCase):
    def setUp(self):
        self.jobs = {}
        self.reports = {}
        self.client = TestClient(app)
        self.assertIn('data-hosted="true"', self.client.get("/").text)

        def start(target, **kwargs):
            mock = patch(target, **kwargs)
            self.addCleanup(mock.stop)
            return mock.start()

        start("src.web_storage.job_state", side_effect=self.jobs.get)
        start("src.web_storage.update_job", side_effect=lambda job, state: self.jobs.update({job: state.copy()}))
        start("src.web_storage.build_slot", side_effect=nullcontext)
        self.reserve_build = start("src.web_storage.reserve_build")
        start("src.web_storage.shared_metadata", side_effect=lambda _: nullcontext())
        start("src.analyzer.get_tmdb_api_key", return_value="")
        start("src.web_storage.save_report", side_effect=lambda job, html: self.reports.update({job: compress(html.encode())}))
        start("src.web_storage.open_report", side_effect=self.open_report)
        self.send = start("app.send", new_callable=AsyncMock)

    @contextmanager
    def open_report(self, job):
        body = self.reports[job]
        yield (body[index:index + 64 * 1024] for index in range(0, len(body), 64 * 1024))

    def test_upload_streams_journal_and_checks_ownership(self):
        response = self.client.post("/api/uploads?name=ratings.csv", content=CSV, headers=ORIGIN)
        events = [json.loads(line) for line in response.iter_lines()]
        self.assertIn("progress", events[0])
        url = events[-1]["report"]
        report = self.client.get(url)
        self.assertEqual(report.status_code, 200)
        payload = json.loads(re.search(r"const DATA = (.*);", report.text).group(1))
        self.assertEqual(payload["periods"]["all"]["count"], 1)
        self.assertEqual(payload["periods"]["all"]["average"], 4)
        self.assertEqual(report.headers["cache-control"], "private, no-store")
        with TestClient(app) as stranger:
            stranger.get("/")
            self.assertEqual(stranger.get(url).status_code, 404)

    def test_rejects_cross_origin_and_oversized_files_before_build(self):
        target = "/api/uploads?name=watched.csv"
        foreign = self.client.post(target, content=CSV, headers={"Origin": "https://example.com"})
        self.assertEqual(foreign.status_code, 403)
        oversized = self.client.post(target, content=b"A" * (web_jobs.MAX_UPLOAD + 1), headers=ORIGIN)
        self.assertEqual(oversized.status_code, 413)
        self.reserve_build.assert_not_called()

    def test_job_queues_only_id_and_duplicate_delivery_reuses_report(self):
        response = self.client.post("/api/jobs", json={"username": "@Tester"}, headers=ORIGIN)
        self.assertEqual(response.status_code, 202)
        job = response.json()["job"]
        self.send.assert_awaited_once()
        self.assertEqual(self.send.await_args.args[1], {"job_id": job})
        self.assertEqual(self.jobs[job]["username"], "tester")
        self.assertEqual(self.client.get(f"/api/jobs/{job}").json()["status"], "queued")
        with patch("src.web_jobs.load_member", return_value=None) as loader, patch(
            "src.web_jobs._build", side_effect=lambda job_id, *_: self.reports.update({job_id: compress(b"<html>Journal</html>")})
        ) as build:
            web_jobs.build_member(job)
            web_jobs.build_member(job)
        loader.assert_called_once()
        build.assert_called_once()
        result = self.client.get(f"/api/jobs/{job}").json()
        self.assertEqual(result["status"], "ready")
        self.assertEqual(self.client.get(result["report"]).text, "<html>Journal</html>")

    def test_streams_report_over_function_response_limit(self):
        encoded = b64encode(random.Random(0).randbytes(8 * 1024 * 1024)).decode()
        large = "<html>" + encoded + "</html>"
        with patch("src.web_jobs.generate_journal", return_value=large):
            upload = self.client.post("/api/uploads?name=ratings.csv", content=CSV, headers=ORIGIN)
        url = json.loads(upload.text.splitlines()[-1])["report"]
        self.assertGreater(len(next(iter(self.reports.values()))), 4_500_000)
        self.assertEqual(self.client.get(url).text, large)

    def test_cron_requires_secret(self):
        with patch.dict("os.environ", {"CRON_SECRET": "test-secret"}), patch("src.web_storage.prune_reports") as prune:
            self.assertEqual(self.client.get("/api/cron/prune").status_code, 404)
            self.assertEqual(self.client.get("/api/cron/prune", headers={"Authorization": "Bearer test-secret"}).status_code, 200)
        prune.assert_called_once()
