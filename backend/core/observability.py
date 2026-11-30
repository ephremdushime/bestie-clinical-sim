"""Structured JSON observability, request-ID propagation, and redaction helpers (WP6.7).

Design guarantees:
- Every HTTP request receives a safe correlation ID (`X-Request-ID`) returned in response headers.
- Structured JSON logs record request latency, status, route, and auth-failure signals.
- Sensitive fields (passwords, bearer/session/reset tokens, invite codes, secrets, and
  unnecessary clinical free-text/transcripts) are strictly redacted before serialization.
"""
from __future__ import annotations

import json
import logging
import re
import secrets
import threading
import time
from datetime import datetime, timezone
from typing import Any

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

_SAFE_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{4,64}$")

SENSITIVE_KEY_MARKERS = (
    "password",
    "passwd",
    "secret",
    "token",
    "authorization",
    "cookie",
    "api_key",
    "apikey",
    "invite_code",
    "reset_code",
    "credential",
    "private_key",
    "transcript",
    "audio",
)

logger = logging.getLogger("bestie.api")
if not logger.handlers:
    _handler = logging.StreamHandler()
    _handler.setFormatter(logging.Formatter("%(message)s"))
    logger.addHandler(_handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False


class _OperationalMetrics:
    """Thread-safe in-memory counters for operational telemetry (no PII)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.requests_total = 0
        self.errors_5xx_total = 0
        self.auth_failures_total = 0
        self.slow_requests_total = 0

    def record(self, status_code: int, duration_ms: float) -> None:
        with self._lock:
            self.requests_total += 1
            if status_code >= 500:
                self.errors_5xx_total += 1
            if status_code in (401, 403):
                self.auth_failures_total += 1
            if duration_ms >= 1500.0:
                self.slow_requests_total += 1

    def snapshot(self) -> dict[str, int]:
        with self._lock:
            return {
                "requests_total": self.requests_total,
                "errors_5xx_total": self.errors_5xx_total,
                "auth_failures_total": self.auth_failures_total,
                "slow_requests_total": self.slow_requests_total,
            }


METRICS = _OperationalMetrics()


def sanitize_request_id(raw: str | None) -> str:
    candidate = (raw or "").strip()
    if candidate and _SAFE_REQUEST_ID_RE.match(candidate):
        return candidate
    return f"req-{secrets.token_hex(8)}"


def redact_sensitive(value: Any) -> Any:
    """Recursively redact any dictionary key matching sensitive secret/token/PHI markers."""
    if isinstance(value, dict):
        cleaned: dict[str, Any] = {}
        for k, v in value.items():
            key_lower = str(k).lower()
            if any(marker in key_lower for marker in SENSITIVE_KEY_MARKERS):
                cleaned[k] = "[REDACTED]"
            else:
                cleaned[k] = redact_sensitive(v)
        return cleaned
    if isinstance(value, list):
        return [redact_sensitive(item) for item in value]
    if isinstance(value, str) and value.lower().startswith("bearer "):
        return "[REDACTED]"
    return value


def emit_structured_event(event: str, *, level: int = logging.INFO, **fields: Any) -> dict[str, Any]:
    record = {
        "timestamp": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
        "service": "bestie-clinical-sim-api",
        "event": event,
        **redact_sensitive(fields),
    }
    logger.log(level, json.dumps(record, separators=(",", ":"), default=str))
    return record


class RequestObservabilityMiddleware(BaseHTTPMiddleware):
    """Attaches X-Request-ID and emits redacted structured JSON telemetry per request."""

    async def dispatch(self, request: Request, call_next) -> Response:
        request_id = sanitize_request_id(request.headers.get("X-Request-ID"))
        request.state.request_id = request_id
        started = time.perf_counter()
        path = request.url.path
        method = request.method

        try:
            response = await call_next(request)
        except Exception as exc:
            duration_ms = round((time.perf_counter() - started) * 1000.0, 2)
            METRICS.record(500, duration_ms)
            emit_structured_event(
                "http_request_exception",
                level=logging.ERROR,
                request_id=request_id,
                method=method,
                path=path,
                status_code=500,
                duration_ms=duration_ms,
                error_type=type(exc).__name__,
            )
            raise

        duration_ms = round((time.perf_counter() - started) * 1000.0, 2)
        status_code = response.status_code
        METRICS.record(status_code, duration_ms)
        response.headers["X-Request-ID"] = request_id

        # Skip noisy health-probe logging when healthy unless slow; always log auth failures and errors.
        is_health = path == "/api/health" and status_code == 200 and duration_ms < 500
        if not is_health:
            event_name = "http_request"
            level = logging.INFO
            if status_code >= 500:
                event_name = "http_server_error"
                level = logging.ERROR
            elif status_code in (401, 403):
                event_name = "auth_access_denied"
                level = logging.WARNING
            elif duration_ms >= 1500.0:
                event_name = "http_slow_request"
                level = logging.WARNING
            emit_structured_event(
                event_name,
                level=level,
                request_id=request_id,
                method=method,
                path=path,
                status_code=status_code,
                duration_ms=duration_ms,
            )

        return response
