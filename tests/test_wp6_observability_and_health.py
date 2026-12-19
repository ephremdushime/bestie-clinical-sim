"""WP6.7 Backend Observability, Request-ID Correlation, Lifespan & Health Check Tests."""
from __future__ import annotations

import json
import logging
import sys
from pathlib import Path

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

import main as app_main  # noqa: E402
from core.observability import emit_structured_event, redact_sensitive  # noqa: E402


def test_health_endpoint_checks_database_and_returns_request_id(tmp_path, monkeypatch):
    monkeypatch.setattr(app_main, "DB_PATH", tmp_path / "wp6_health.db")
    with TestClient(app_main.app) as client:
        res = client.get("/api/health", headers={"X-Request-ID": "wp6-probe-1234"})
        assert res.status_code == 200
        assert res.headers.get("X-Request-ID") == "wp6-probe-1234"
        body = res.json()
        assert body["status"] == "ok"
        assert body["database"] == "sqlite"
        assert body["database_ok"] is True
        assert isinstance(body["database_latency_ms"], (int, float))
        assert body["observability"] == "structured_json"
        # Ensure health check never leaks secrets or absolute filesystem paths
        raw_body = json.dumps(body)
        assert str(tmp_path) not in raw_body
        assert "password" not in raw_body.lower()
        assert "secret" not in raw_body.lower()


def test_unsafe_request_id_is_replaced_and_auth_failures_are_logged_without_secrets(
    tmp_path, monkeypatch, caplog
):
    monkeypatch.setattr(app_main, "DB_PATH", tmp_path / "wp6_obs.db")
    obs_logger = logging.getLogger("bestie.api")
    old_propagate = obs_logger.propagate
    obs_logger.propagate = True
    try:
        with caplog.at_level(logging.INFO, logger="bestie.api"):
            with TestClient(app_main.app) as client:
                # Malformed header with injection characters must be ignored and replaced
                res = client.get(
                    "/api/auth/me",
                    headers={
                        "X-Request-ID": "bad\r\nheader!value",
                        "Authorization": "Bearer super-secret-token-value-999",
                    },
                )
                assert res.status_code == 401
                req_id = res.headers.get("X-Request-ID") or ""
                assert req_id.startswith("req-")
                assert "\n" not in req_id

        # Verify structured JSON event logged for auth failure and NEVER leaks bearer token
        log_blob = "\n".join(r.getMessage() for r in caplog.records)
        assert "auth_access_denied" in log_blob
        assert "super-secret-token-value-999" not in log_blob
    finally:
        obs_logger.propagate = old_propagate


def test_redaction_helper_scrubs_credentials_tokens_and_transcripts():
    payload = {
        "email": "student@ur.ac.rw",
        "password": "PlaintextPassword123!",
        "access_token": "tok-abc-123",
        "reset_token": "rst-xyz-789",
        "invite_code": "INV-9999",
        "authorization": "Bearer secret-jwt",
        "nested": {"transcript": "Sensitive clinical audio text", "safe_metric": 42},
        "header_val": "Bearer inline-secret-token",
    }
    redacted = redact_sensitive(payload)
    # WP-12: learner email is sensitive learner PII and must be redacted from operational logs
    assert redacted["email"] == "[REDACTED]"
    assert redacted["password"] == "[REDACTED]"
    assert redacted["access_token"] == "[REDACTED]"
    assert redacted["reset_token"] == "[REDACTED]"
    assert redacted["invite_code"] == "[REDACTED]"
    assert redacted["authorization"] == "[REDACTED]"
    assert redacted["nested"]["transcript"] == "[REDACTED]"
    assert redacted["nested"]["safe_metric"] == 42
    assert redacted["header_val"] == "[REDACTED]"

    emitted = emit_structured_event("unit_redaction_check", password="leak", ok=True)
    assert emitted["password"] == "[REDACTED]"
    assert emitted["ok"] is True
