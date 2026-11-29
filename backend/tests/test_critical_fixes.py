"""Tests for the November 2026 critical fixes (see docs/AUDIT-2026-11.md).

Standard library only, so they run with the bundled Python:

    cd backend
    ..\\src-tauri\\sidecar\\python\\python.exe -m unittest discover -s tests -v

No network access: the Claude client is faked.
"""

import json
import os
import shutil
import sys
import tempfile
import unittest
from types import SimpleNamespace

# Configure desktop mode against a throwaway data dir before importing the app.
_TMP = tempfile.mkdtemp(prefix="vod-slicer-tests-")
os.environ.update(
    DESKTOP_MODE="true",
    DATABASE_URL="sqlite+aiosqlite:///" + os.path.join(_TMP, "test.db").replace("\\", "/"),
    STORAGE_DIR=os.path.join(_TMP, "storage"),
    TEMP_DIR=os.path.join(_TMP, "temp"),
    BACKEND_PORT="8765",
)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import anthropic  # noqa: E402
import httpx  # noqa: E402
from pathlib import Path  # noqa: E402

from app.services.storage_factory import StorageException  # noqa: E402
from app.services import local_storage  # noqa: E402
from app.workers.detection import classify  # noqa: E402
from app.services.claude import ClaudeFatalError  # noqa: E402


def tearDownModule():
    shutil.rmtree(_TMP, ignore_errors=True)


# ── Storage path safety (C3, H4, H5) ─────────────────────────────────────


class StoragePathTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(_TMP) / "storage"
        self.root.mkdir(parents=True, exist_ok=True)

    def test_accepts_normal_keys(self):
        p = local_storage.safe_storage_path(self.root, "vods/abc.mp4")
        self.assertEqual(p, (self.root / "vods" / "abc.mp4").resolve())

    def test_rejects_traversal_and_windows_paths(self):
        for key in ["", "../x", "vods/../../x", "\\\\attacker\\share\\x", "C:/Windows/win.ini",
                    "vods\\..\\..\\x", "a\x00b", "/"]:
            with self.subTest(key=key), self.assertRaises(StorageException):
                local_storage.safe_storage_path(self.root, key)

    def test_abort_with_path_upload_id_deletes_nothing(self):
        canary = Path(_TMP) / "canary"
        canary.mkdir(exist_ok=True)
        (canary / "keep.txt").write_text("x")
        svc = local_storage.LocalStorageService()
        for upload_id in [str(canary), "../../canary", "..\\..\\canary"]:
            with self.subTest(upload_id=upload_id), self.assertRaises(StorageException):
                svc.abort_multipart_upload("vods/x.mp4", upload_id)
        self.assertTrue((canary / "keep.txt").exists())

    def test_multipart_round_trip_still_works(self):
        svc = local_storage.LocalStorageService()
        upload_id = svc.create_multipart_upload("vods/rt.mp4")
        svc.save_multipart_part(upload_id, 1, b"hello ")
        svc.save_multipart_part(upload_id, 2, b"world")
        svc.complete_multipart_upload("vods/rt.mp4", upload_id, [{"part_number": 2}, {"part_number": 1}])
        self.assertEqual((self.root / "vods" / "rt.mp4").read_bytes(), b"hello world")

    def test_save_part_rejects_bad_ids_and_numbers(self):
        svc = local_storage.LocalStorageService()
        upload_id = svc.create_multipart_upload("vods/p.mp4")
        with self.assertRaises(StorageException):
            svc.save_multipart_part("..\\..\\x", 1, b"x")
        with self.assertRaises(StorageException):
            svc.save_multipart_part(upload_id, 0, b"x")


# ── Request guard (C2) ───────────────────────────────────────────────────


class RequestGuardTests(unittest.TestCase):
    def setUp(self):
        from starlette.applications import Starlette
        from starlette.responses import PlainTextResponse
        from starlette.routing import Route
        from starlette.testclient import TestClient

        from app.security import DesktopRequestGuard, TAURI_ORIGINS

        inner = Starlette(routes=[Route("/api/jobs", lambda r: PlainTextResponse("ok"), methods=["GET", "POST"])])
        app = DesktopRequestGuard(inner, port=8765, origins=TAURI_ORIGINS)
        self.client = TestClient(app, base_url="http://127.0.0.1:8765")

    def test_app_requests_allowed(self):
        self.assertEqual(self.client.get("/api/jobs").status_code, 200)  # Rust proxy: no Origin
        self.assertEqual(self.client.post("/api/jobs", headers={"Origin": "http://tauri.localhost"}).status_code, 200)

    def test_foreign_origin_blocked(self):
        for origin in ["https://evil.example", "null", "http://localhost:5173"]:
            with self.subTest(origin=origin):
                self.assertEqual(self.client.post("/api/jobs", headers={"Origin": origin}).status_code, 403)

    def test_dns_rebinding_host_blocked(self):
        r = self.client.get("/api/jobs", headers={"Host": "evil.example:8765"})
        self.assertEqual(r.status_code, 403)
        r = self.client.get("/api/jobs", headers={"Host": "127.0.0.1:9999"})
        self.assertEqual(r.status_code, 403)


# ── Claude classification (C1, H1, triage) ───────────────────────────────


def _ok_reply(n):
    payload = json.dumps([{"frame": i + 1, "state": "gameplay", "confidence": "high"} for i in range(n)])
    return SimpleNamespace(
        stop_reason="end_turn",
        content=[SimpleNamespace(type="thinking", thinking=""), SimpleNamespace(type="text", text=payload)],
        usage=SimpleNamespace(input_tokens=100, output_tokens=20),
    )


def _api_error(cls, status):
    req = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    return cls("boom", response=httpx.Response(status, request=req), body=None)


class FakeClient:
    """Records calls; `behaviour(call_index, kwargs)` returns a reply or raises."""

    def __init__(self, behaviour):
        import threading

        self.calls = []
        self._lock = threading.Lock()
        self._behaviour = behaviour
        self.messages = SimpleNamespace(create=self._create)
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create_beta))

    def _create(self, **kwargs):
        return self._record("standard", kwargs)

    def _create_beta(self, **kwargs):
        return self._record("beta", kwargs)

    def _record(self, endpoint, kwargs):
        with self._lock:
            index = len(self.calls)
            self.calls.append((endpoint, kwargs))
        return self._behaviour(index, kwargs)


class ClassifyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(dir=_TMP)
        self.frames = []
        for i in range(100):  # 5 batches of 20
            path = os.path.join(self.tmp, f"f{i}.jpg")
            with open(path, "wb") as f:
                f.write(b"\xff\xd8fakejpeg")
            self.frames.append((i, float(i * 10), path))
        classify._claude_breaker.record_success()  # reset shared breaker
        self._patches = [
            (classify, "current_api_key", lambda: "sk-test"),
            (classify, "load_feedback_prompt_additions", lambda: ""),
            (classify, "update_progress", lambda *a, **k: None),
        ]
        self._saved = [(m, n, getattr(m, n)) for m, n, _ in self._patches]
        for m, n, v in self._patches:
            setattr(m, n, v)

    def tearDown(self):
        for m, n, v in self._saved:
            setattr(m, n, v)
        classify._claude_breaker.record_success()

    def _use(self, client):
        self._saved.append((classify, "make_client", classify.make_client))
        classify.make_client = lambda key: client

    def test_request_shape_for_sonnet(self):
        client = FakeClient(lambda i, kw: _ok_reply(20))
        self._use(client)
        results = classify.classify_frames_with_claude(self.frames, model="claude-sonnet-5-5")
        self.assertEqual(len(results), 100)
        self.assertEqual(results[0]["state"], "gameplay")
        endpoint, kw = client.calls[0]
        self.assertEqual(endpoint, "beta")
        self.assertEqual(kw["model"], "claude-sonnet-5-5")
        self.assertEqual(kw["betas"], ["server-side-fallback-2026-07-01"])
        self.assertEqual(kw["extra_body"], {"fallbacks": "default"})
        self.assertEqual(kw["output_config"], {"effort": "low"})
        self.assertEqual(kw["max_tokens"], 16000)
        for banned in ("temperature", "top_p", "top_k", "thinking"):
            self.assertNotIn(banned, kw)

    def test_haiku_uses_standard_endpoint(self):
        client = FakeClient(lambda i, kw: _ok_reply(20))
        self._use(client)
        classify.classify_frames_with_claude(self.frames, model="claude-haiku-5-5")
        self.assertEqual({e for e, _ in client.calls}, {"standard"})
        self.assertNotIn("extra_body", client.calls[0][1])

    def test_retired_model_fails_fast_and_loudly(self):
        def behaviour(i, kw):
            raise _api_error(anthropic.NotFoundError, 404)

        client = FakeClient(behaviour)
        self._use(client)
        with self.assertRaises(ClaudeFatalError) as ctx:
            classify.classify_frames_with_claude(self.frames, model="claude-sonnet-4-20250514")
        self.assertIn("not available", str(ctx.exception))
        self.assertLessEqual(len(client.calls), 3)  # stops after the first in-flight wave

    def test_bad_key_fails_loudly(self):
        def behaviour(i, kw):
            raise _api_error(anthropic.AuthenticationError, 401)

        self._use(FakeClient(behaviour))
        with self.assertRaises(ClaudeFatalError) as ctx:
            classify.classify_frames_with_claude(self.frames)
        self.assertIn("API key", str(ctx.exception))

    def test_missing_key_fails_loudly(self):
        classify.current_api_key = lambda: ""
        with self.assertRaises(ClaudeFatalError):
            classify.classify_frames_with_claude(self.frames)

    def test_too_many_failed_batches_fails_job(self):
        def behaviour(i, kw):
            if i < 2:  # 2 of 5 = 40%
                raise _api_error(anthropic.RateLimitError, 429)
            return _ok_reply(20)

        self._use(FakeClient(behaviour))
        with self.assertRaises(ClaudeFatalError):
            classify.classify_frames_with_claude(self.frames)

    def test_refusal_and_truncation_count_as_failures(self):
        def behaviour(i, kw):
            if i == 0:
                return SimpleNamespace(stop_reason="refusal", stop_details=SimpleNamespace(category="cyber"),
                                       content=[], usage=None)
            if i == 1:
                return SimpleNamespace(stop_reason="max_tokens", content=[], usage=None)
            return _ok_reply(20)

        self._use(FakeClient(behaviour))
        with self.assertRaises(ClaudeFatalError):
            classify.classify_frames_with_claude(self.frames)

    def test_occasional_failure_is_tolerated(self):
        frames = self.frames + [(100 + i, 1000.0 + i, self.frames[0][2]) for i in range(100)]  # 10 batches

        def behaviour(i, kw):
            if i == 0:  # 1 of 10 = 10%
                raise _api_error(anthropic.InternalServerError, 500)
            return _ok_reply(20)

        self._use(FakeClient(behaviour))
        results = classify.classify_frames_with_claude(frames)
        self.assertEqual(len(results), 200)
        self.assertEqual(sum(r.get("confidence") == "parse_error" for r in results), 20)

    def test_two_pass_triages_with_haiku_then_refines_with_sonnet(self):
        def behaviour(i, kw):
            n = sum(1 for block in kw["messages"][0]["content"] if block["type"] == "image")
            reply = _ok_reply(n)
            if kw["model"] == "claude-haiku-5-5":
                states = ["gameplay"] * n
                if n == 20 and i == 0:
                    states[10] = "victory"  # a result frame forces refinement
                reply.content[1].text = json.dumps([{"state": s, "confidence": "high"} for s in states])
            return reply

        client = FakeClient(behaviour)
        self._use(client)
        classify.classify_two_pass(self.frames)
        models = [kw["model"] for _, kw in client.calls]
        self.assertIn("claude-haiku-5-5", models)
        self.assertIn("claude-sonnet-5-5", models)
        self.assertEqual(models.count("claude-haiku-5-5"), 5)


if __name__ == "__main__":
    unittest.main()
