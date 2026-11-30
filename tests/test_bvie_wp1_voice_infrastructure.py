"""BVIE WP1 Tests — Neural Voice Infrastructure, Provider Adapters, Failover, Cache & Security."""
from __future__ import annotations

import base64
import json
import sys
from pathlib import Path

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

import main as app_main  # noqa: E402
from identity import create_user, init_identity_schema, issue_session  # noqa: E402
from voice.profiles import VOICE_PROFILES, resolve_voice_profile  # noqa: E402
from voice.providers import get_voice_service  # noqa: E402


def _make_auth_clients(tmp_path, monkeypatch):
    monkeypatch.setattr(app_main, "DB_PATH", tmp_path / "bvie_wp1.db")
    monkeypatch.setattr(app_main, "APP_ENV", "development")
    get_voice_service().cache.clear()
    app_main.init_db()
    with app_main.conn() as db:
        init_identity_schema(db)
        db.execute(
            "INSERT OR IGNORE INTO institutions(institution_id,name,created_at) VALUES(?,?,?)",
            ("inst-a", "Hospital A", app_main.now()),
        )
        db.execute(
            "INSERT OR IGNORE INTO institutions(institution_id,name,created_at) VALUES(?,?,?)",
            ("inst-b", "Hospital B", app_main.now()),
        )
        uid_a = create_user(
            db,
            email="student.a@hospa.edu",
            display_name="Student A",
            password="StrongVoicePassword123!",
            role="medical_student",
            institution_id="inst-a",
        )
        uid_b = create_user(
            db,
            email="student.b@hospb.edu",
            display_name="Student B",
            password="StrongVoicePassword123!",
            role="medical_student",
            institution_id="inst-b",
        )
        tok_a = issue_session(db, uid_a)
        tok_b = issue_session(db, uid_b)
        db.commit()

    client_a = TestClient(app_main.app)
    client_a.headers.update({"Authorization": f"Bearer {tok_a}"})
    client_b = TestClient(app_main.app)
    client_b.headers.update({"Authorization": f"Bearer {tok_b}"})
    return client_a, client_b


def _mock_httpx_factory(handler):
    class FakeResp:
        def __init__(self, *, content=b"", json_data=None, status_code=200):
            self.content = content
            self._json = json_data
            self.status_code = status_code

        def raise_for_status(self):
            if self.status_code >= 400:
                raise RuntimeError(f"upstream HTTP {self.status_code}")

        def json(self):
            return self._json

    class FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, headers=None, json=None, data=None, files=None):
            return handler(FakeResp, url=url, headers=headers or {}, json=json, data=data, files=files)

    return FakeAsyncClient


def test_voice_profiles_consistent_across_patients_and_staff():
    assert resolve_voice_profile(case_id="respiratory-severe-001").profile_id == "patient_male_adult"
    assert resolve_voice_profile(case_id="malaria-001").profile_id == "patient_female_adult"
    assert resolve_voice_profile(case_id="pediatric-001").profile_id == "patient_pediatric"
    assert resolve_voice_profile(role="nurse").profile_id == "staff_nurse"
    assert resolve_voice_profile(role="consultant").profile_id == "staff_consultant"
    assert resolve_voice_profile(role="pharmacist").profile_id == "staff_pharmacist"
    assert len(VOICE_PROFILES) >= 8


def test_capabilities_require_auth_and_never_leak_api_keys(tmp_path, monkeypatch):
    client_a, _ = _make_auth_clients(tmp_path, monkeypatch)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-super-secret-openai-99999")
    monkeypatch.setenv("ELEVENLABS_API_KEY", "el-test-super-secret-eleven-88888")

    # Unauthenticated request denied
    anon = TestClient(app_main.app)
    assert anon.get("/api/voice/capabilities").status_code == 401

    res = client_a.get("/api/voice/capabilities")
    assert res.status_code == 200
    body = res.json()
    assert body["neural_tts_ready"] is True
    assert body["available_tts_providers"] == ["openai", "elevenlabs"]
    assert body["audio_retention_policy"] == "ephemeral_memory_only_no_permanent_storage"
    raw = json.dumps(body)
    assert "sk-test-super-secret" not in raw
    assert "el-test-super-secret" not in raw


def test_openai_tts_synthesis_caching_and_elevenlabs_failover(tmp_path, monkeypatch):
    client_a, _ = _make_auth_clients(tmp_path, monkeypatch)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-openai-live-mock-key-12345")
    monkeypatch.setenv("ELEVENLABS_API_KEY", "el-eleven-live-mock-key-67890")
    monkeypatch.setenv("VOICE_TTS_PROVIDER", "auto")

    calls = []
    fail_openai = {"flag": False}

    def handler(FakeResp, *, url, headers, json, data, files):
        calls.append({"url": url, "headers": headers, "json": json})
        if "openai.com" in url:
            if fail_openai["flag"]:
                return FakeResp(status_code=503)
            return FakeResp(content=b"ID3-OPENAI-MP3-BYTES", status_code=200)
        if "elevenlabs.io" in url:
            if url.endswith("/with-timestamps"):
                return FakeResp(
                    json_data={
                        "audio_base64": base64.b64encode(b"ID3-ELEVEN-MP3").decode("ascii"),
                        "alignment": {
                            "characters": ["H", "i"],
                            "character_start_times_seconds": [0.0, 0.12],
                            "character_end_times_seconds": [0.12, 0.25],
                        },
                    },
                    status_code=200,
                )
            return FakeResp(content=b"ID3-ELEVEN-MP3", status_code=200)
        raise AssertionError(f"Unexpected URL: {url}")

    import voice.providers as vp

    monkeypatch.setattr(vp.httpx, "AsyncClient", _mock_httpx_factory(handler))

    # 1. Auto selects OpenAI first and caches
    r1 = client_a.post(
        "/api/voice/synthesize",
        json={"text": "My breathing is worse today.", "case_id": "respiratory-severe-001", "response_format": "json"},
    )
    assert r1.status_code == 200
    d1 = r1.json()
    assert d1["provider"] == "openai"
    assert d1["profile_id"] == "patient_male_adult"
    assert d1["cached"] is False
    assert base64.b64decode(d1["audio_base64"]) == b"ID3-OPENAI-MP3-BYTES"
    assert "sk-openai-live-mock" not in r1.text

    # Repeat hits in-memory cache (no new upstream HTTP call)
    r2 = client_a.post(
        "/api/voice/synthesize",
        json={"text": "My breathing is worse today.", "case_id": "respiratory-severe-001", "response_format": "json"},
    )
    assert r2.status_code == 200 and r2.json()["cached"] is True
    assert len(calls) == 1

    # 2. If OpenAI fails on new text, fails over cleanly to ElevenLabs with alignment!
    fail_openai["flag"] = True
    r3 = client_a.post(
        "/api/voice/synthesize",
        json={
            "text": "Hi doctor, please help.",
            "role": "nurse",
            "response_format": "json",
            "include_alignment": True,
        },
    )
    assert r3.status_code == 200
    d3 = r3.json()
    assert d3["provider"] == "elevenlabs"
    assert d3["profile_id"] == "staff_nurse"
    assert len(d3["alignment"]) == 2
    assert d3["alignment"][0]["char"] == "H"


def test_unconfigured_tts_returns_503_with_fallback_metadata_and_tenant_session_guard(tmp_path, monkeypatch):
    client_a, client_b = _make_auth_clients(tmp_path, monkeypatch)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("VOICE_OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("ELEVENLABS_API_KEY", raising=False)
    monkeypatch.delenv("VOICE_ELEVENLABS_API_KEY", raising=False)

    # Create session under Institution A
    sess = client_a.post("/api/sessions", json={"learner": "Student A", "case_id": "respiratory-severe-001", "mode": "practice"}).json()
    sid = sess["session_id"]

    # Student B from Institution B must be blocked from using Student A's session_id
    cross = client_b.post("/api/voice/synthesize", json={"text": "Hello", "session_id": sid})
    assert cross.status_code in (403, 404)

    # Student A gets structured 503 browser_tts fallback guidance when no keys are configured
    unconf = client_a.post("/api/voice/synthesize", json={"text": "Hello", "session_id": sid, "case_id": "respiratory-severe-001"})
    assert unconf.status_code == 503
    assert unconf.json()["detail"]["fallback"] == "browser_tts"


def test_chunked_long_form_dictation_stitches_chunks_and_requires_approval(tmp_path, monkeypatch):
    client_a, _ = _make_auth_clients(tmp_path, monkeypatch)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-openai-stt-mock-key-12345")

    chunk_replies = iter([
        "Patient reports four days of productive yellow sputum",
        "with pleuritic chest pain and no haemoptysis.",
    ])

    def handler(FakeResp, *, url, headers, json, data, files):
        assert "/audio/transcriptions" in url
        return FakeResp(json_data={"text": next(chunk_replies)}, status_code=200)

    import voice.providers as vp

    monkeypatch.setattr(vp.httpx, "AsyncClient", _mock_httpx_factory(handler))

    payload = {
        "chunks": [
            {"audio_base64": base64.b64encode(b"chunk-1-bytes").decode("ascii"), "content_type": "audio/webm"},
            {"audio_base64": base64.b64encode(b"chunk-2-bytes").decode("ascii"), "content_type": "audio/webm"},
        ],
        "language": "en",
        "clinical_context": "clinical_note",
    }
    res = client_a.post("/api/voice/dictation/transcribe", json=payload)
    assert res.status_code == 200
    body = res.json()
    assert body["chunks_processed"] == 2
    assert body["approval_required"] is True
    assert body["audio_retained"] is False
    assert "four days of productive yellow sputum" in body["raw_transcript"]
    assert "no haemoptysis" in body["raw_transcript"]
