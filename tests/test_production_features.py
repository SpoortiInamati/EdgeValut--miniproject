"""Tests for production hardening: security headers, rate limiting, strict auth, metrics, logging."""

import json
import logging
from unittest.mock import patch

from fastapi import HTTPException
from fastapi.testclient import TestClient

from backend.auth import get_current_user
from backend.config import settings
from backend.logging_config import JsonLogFormatter
from backend.main import app
from backend.rate_limit import SlidingWindowRateLimiter


def test_security_and_tracing_headers():
    client = TestClient(app)
    res = client.get("/health")
    assert res.status_code == 200
    assert res.headers.get("x-content-type-options") == "nosniff"
    assert res.headers.get("x-frame-options") == "DENY"
    assert res.headers.get("referrer-policy") == "strict-origin-when-cross-origin"
    assert res.headers.get("permissions-policy") == "camera=(), microphone=(), geolocation=()"
    assert res.headers.get("x-request-id")
    assert res.headers.get("x-process-time-ms")


def test_prometheus_metrics_endpoint():
    client = TestClient(app)
    client.get("/health")
    res = client.get("/metrics")
    assert res.status_code == 200
    body = res.text
    assert "edgevault_uptime_seconds" in body
    assert "edgevault_requests_total" in body
    assert "edgevault_errors_total" in body
    assert "edgevault_request_latency_ms_avg" in body


def test_sliding_window_rate_limiter():
    limiter = SlidingWindowRateLimiter(max_requests=2, window_seconds=60.0)
    assert limiter.allow("1.2.3.4", now=100.0) is True
    assert limiter.allow("1.2.3.4", now=110.0) is True
    assert limiter.allow("1.2.3.4", now=120.0) is False
    # Different IP is independent
    assert limiter.allow("5.6.7.8", now=120.0) is True
    # After window expires, requests are allowed again
    assert limiter.allow("1.2.3.4", now=161.0) is True


def test_strict_auth_mode_fails_closed():
    with patch.object(settings, "REQUIRE_AUTH", True):
        try:
            get_current_user(credentials=None, db=None)
            raise AssertionError("Expected HTTPException(401) when REQUIRE_AUTH=True")
        except HTTPException as exc:
            assert exc.status_code == 401


def test_json_log_formatter_emits_valid_json():
    formatter = JsonLogFormatter()
    record = logging.LogRecord(
        name="edgevault.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="hello %s",
        args=("world",),
        exc_info=None,
    )
    parsed = json.loads(formatter.format(record))
    assert parsed["level"] == "INFO"
    assert parsed["logger"] == "edgevault.test"
    assert parsed["message"] == "hello world"
    assert "ts" in parsed
