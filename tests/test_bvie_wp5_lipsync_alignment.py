"""BVIE WP5 Tests — Phoneme-to-Viseme Alignment, Provider Timestamps & Audio Sync Payloads."""
from __future__ import annotations

import base64
import sys
from pathlib import Path

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

import main as app_main  # noqa: E402
import patient_engine  # noqa: E402
from identity import create_user, init_identity_schema, issue_session  # noqa: E402
from voice.providers import get_voice_service  # noqa: E402
from voice.viseme_aligner import (  # noqa: E402
    VALID_VISEMES,
    align_from_phonemes,
    align_from_provider_timestamps,
    build_synchronized_viseme_payload,
)


def test_g2p_phoneme_aligner_replaces_first_letter_heuristic_with_multi_phoneme_articulation():
    # Single clinical phrase should produce multi-phoneme articulation per word, NOT 1 viseme per word
    timeline = align_from_phonemes("Severe pneumonia with SpO2 88% and dyspnoea.")
    non_sil = [f for f in timeline if f["viseme"] != "sil"]
    assert len(non_sil) >= 15
    assert all(f["viseme"] in VALID_VISEMES for f in timeline)
    assert all(f["alignment_source"] == "g2p_phoneme_aligned" for f in timeline)
    # Monotonic timestamps
    offsets = [f["offset_ms"] for f in timeline]
    assert offsets == sorted(offsets)

    # Backward compatibility with patient_engine.generate_viseme_timeline
    pe_timeline = patient_engine.generate_viseme_timeline("My chest hurts when I breathe in.")
    assert len(pe_timeline) >= 12
    assert all({"offset_ms", "duration_ms", "viseme", "weight"} <= set(f.keys()) for f in pe_timeline)


def test_provider_timestamp_alignment_maps_exact_digraph_audio_timings():
    chars = [
        {"char": "t", "start_ms": 0, "end_ms": 40},
        {"char": "h", "start_ms": 40, "end_ms": 80},
        {"char": "e", "start_ms": 80, "end_ms": 160},
        {"char": " ", "start_ms": 160, "end_ms": 210},
        {"char": "p", "start_ms": 210, "end_ms": 260},
        {"char": "a", "start_ms": 260, "end_ms": 380},
        {"char": "i", "start_ms": 380, "end_ms": 440},
        {"char": "n", "start_ms": 440, "end_ms": 510},
    ]
    timeline = align_from_provider_timestamps(chars)
    visemes = [f["viseme"] for f in timeline]
    assert visemes[0] == "TH"
    assert timeline[0]["offset_ms"] == 0 and timeline[0]["duration_ms"] == 80
    assert "PP" in visemes and "E" in visemes and "nn" in visemes
    assert all(f["alignment_source"] == "provider_timestamps" for f in timeline)

    pack = build_synchronized_viseme_payload(text="the pain", character_alignment=chars)
    assert pack["alignment_method"] == "provider_timestamps"


def test_synthesize_json_endpoint_returns_synchronized_viseme_timeline(tmp_path, monkeypatch):
    monkeypatch.setattr(app_main, "DB_PATH", tmp_path / "bvie_wp5.db")
    monkeypatch.setattr(app_main, "APP_ENV", "development")
    get_voice_service().cache.clear()
    app_main.init_db()
    with app_main.conn() as db:
        init_identity_schema(db)
        db.execute("INSERT OR IGNORE INTO institutions(institution_id,name,created_at) VALUES(?,?,?)", ("inst-ls", "LS Hosp", app_main.now()))
        uid = create_user(db, email="ls@hosp.edu", display_name="LS", password="LipSyncPassword123!", role="medical_student", institution_id="inst-ls")
        tok = issue_session(db, uid)
        db.commit()

    monkeypatch.setenv("ELEVENLABS_API_KEY", "el-test-align-key-123")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("VOICE_OPENAI_API_KEY", raising=False)

    class FakeResp:
        status_code = 200
        def raise_for_status(self): pass
        def json(self):
            return {
                "audio_base64": base64.b64encode(b"ID3-MP3-SYNC").decode("ascii"),
                "alignment": {
                    "characters": ["O", "k", "a", "y"],
                    "character_start_times_seconds": [0.0, 0.1, 0.2, 0.3],
                    "character_end_times_seconds": [0.1, 0.2, 0.3, 0.45],
                },
            }

    class FakeClient:
        def __init__(self, *a, **k): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
        async def post(self, *a, **k): return FakeResp()

    import voice.providers as vp
    monkeypatch.setattr(vp.httpx, "AsyncClient", FakeClient)

    tc = TestClient(app_main.app)
    tc.headers.update({"Authorization": f"Bearer {tok}"})
    r = tc.post(
        "/api/voice/synthesize",
        json={"text": "Okay", "case_id": "respiratory-severe-001", "response_format": "json", "include_alignment": True},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["alignment_method"] == "provider_timestamps"
    assert len(body["viseme_timeline"]) >= 4
    assert body["viseme_timeline"][0]["viseme"] == "O"
