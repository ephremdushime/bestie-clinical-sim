"""BVIE WP6 Tests — Voice QA Matrix, Log Redaction Hygiene, All-Case Voice Profiles & Benchmark Dry-Run."""
from __future__ import annotations

import logging
import subprocess
import sys
from pathlib import Path

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

import main as app_main  # noqa: E402
from identity import create_user, init_identity_schema, issue_session  # noqa: E402
from voice.profiles import VOICE_PROFILES, resolve_voice_profile  # noqa: E402


def test_every_builtin_clinical_case_maps_to_consistent_character_voice_profile():
    assert len(app_main.CASES) >= 12
    for case_id in app_main.CASES:
        profile = resolve_voice_profile(case_id=case_id)
        assert profile.profile_id in VOICE_PROFILES
        assert profile.openai_voice
        assert profile.elevenlabs_voice_id
        assert 0.75 <= profile.default_speed <= 1.25


def test_voice_endpoints_never_log_api_keys_bearer_tokens_or_raw_transcripts(tmp_path, monkeypatch, caplog):
    monkeypatch.setattr(app_main, "DB_PATH", tmp_path / "bvie_wp6_logs.db")
    monkeypatch.setattr(app_main, "APP_ENV", "development")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-never-log-this-voice-key-777")
    app_main.init_db()
    with app_main.conn() as db:
        init_identity_schema(db)
        db.execute("INSERT OR IGNORE INTO institutions(institution_id,name,created_at) VALUES(?,?,?)", ("inst-qa", "QA Hosp", app_main.now()))
        uid = create_user(db, email="qa@hosp.edu", display_name="QA", password="QaPassword12345!", role="medical_student", institution_id="inst-qa")
        tok = issue_session(db, uid)
        db.commit()

    obs_logger = logging.getLogger("bestie.api")
    old_prop = obs_logger.propagate
    obs_logger.propagate = True
    try:
        with caplog.at_level(logging.INFO, logger="bestie.api"):
            tc = TestClient(app_main.app)
            tc.headers.update({"Authorization": f"Bearer {tok}"})
            res = tc.post(
                "/api/voice/correct",
                json={
                    "raw_transcript": "UniqueSecretPatientPhrase99123 denies chest pain and took 500 mg paracetamol",
                    "clinical_context": "clinical_note",
                },
            )
            assert res.status_code == 200
            cap_res = tc.get("/api/voice/capabilities")
            assert cap_res.status_code == 200

        log_blob = "\n".join(r.getMessage() for r in caplog.records)
        assert "sk-never-log-this-voice-key" not in log_blob
        assert tok not in log_blob
        assert "UniqueSecretPatientPhrase99123" not in log_blob
    finally:
        obs_logger.propagate = old_prop


def test_voice_provider_benchmark_script_dry_run_validates_all_8_clinical_criteria(tmp_path):
    out_dir = tmp_path / "bench_out"
    completed = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "benchmark_voice_providers.py"), "--dry-run", "--output-dir", str(out_dir)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert completed.returncode == 0, completed.stderr
    report_file = out_dir / "voice_benchmark_report.json"
    assert report_file.is_file()
    content = report_file.read_text(encoding="utf-8")
    assert "01_female_patient_abdominal" in content
    assert "02_male_patient_respiratory" in content
    assert "07_drugs_doses_vitals" in content
    assert "openai" in content and "elevenlabs" in content
