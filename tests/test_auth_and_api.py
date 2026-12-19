"""Regression tests for password hashing, JWT auth routes, and core API endpoints."""

import hashlib
from datetime import timedelta

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from backend.auth import create_access_token, get_password_hash, verify_password
from backend.config import settings
from backend.database import Base, _set_sqlite_pragmas, get_db
from backend.main import app


@pytest.fixture()
def isolated_client(tmp_path):
    """Provide a TestClient wired to a fresh per-test SQLite DB without triggering lifespan."""
    db_path = tmp_path / "auth_test.db"
    eng = create_engine(f"sqlite:///{db_path}", connect_args={"check_same_thread": False})
    event.listen(eng, "connect", _set_sqlite_pragmas)
    Base.metadata.create_all(bind=eng)
    TestSession = sessionmaker(autocommit=False, autoflush=False, bind=eng)

    def _override_get_db():
        db = TestSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_get_db
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.pop(get_db, None)
        eng.dispose()


def test_password_hash_uses_pbkdf2_with_unique_salt():
    h1 = get_password_hash("s3cr3t-pass")
    h2 = get_password_hash("s3cr3t-pass")
    assert h1.startswith("pbkdf2_sha256$")
    assert h1 != h2
    assert verify_password("s3cr3t-pass", h1) is True
    assert verify_password("wrong-pass", h1) is False


def test_verify_password_supports_legacy_sha256_and_rejects_plaintext():
    salt = "deadbeef"
    digest = hashlib.sha256((salt + "legacy-pw").encode("utf-8")).hexdigest()
    legacy = f"sha256${salt}${digest}"

    assert verify_password("legacy-pw", legacy) is True
    assert verify_password("other", legacy) is False
    assert verify_password("plaintext", "plaintext") is False
    assert verify_password("", "") is False
    assert verify_password("x", "pbkdf2_sha256$notanint$salt$hash") is False


def test_access_token_round_trip_and_expiry():
    token = create_access_token({"sub": "user@example.com", "role": "Factory Operator"})
    decoded = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
    assert decoded["sub"] == "user@example.com"
    assert decoded["role"] == "Factory Operator"

    expired = create_access_token({"sub": "user@example.com"}, expires_delta=timedelta(seconds=-5))
    with pytest.raises(jwt.ExpiredSignatureError):
        jwt.decode(expired, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])


def test_register_duplicate_email_returns_409(isolated_client):
    payload = {
        "full_name": "Alice Operator",
        "employee_id": "EV-9001",
        "email": "alice@edgevault.io",
        "role": "Factory Operator",
        "password": "initial-password",
    }
    first = isolated_client.post("/api/auth/register", json=payload)
    assert first.status_code == 200
    assert "access_token" in first.json()

    dup = isolated_client.post(
        "/api/auth/register",
        json={**payload, "email": "ALICE@edgevault.io", "password": "attacker-password"},
    )
    assert dup.status_code == 409

    # Original password still works; attacker password does not.
    ok_login = isolated_client.post(
        "/api/auth/login",
        json={"email": "alice@edgevault.io", "password": "initial-password"},
    )
    assert ok_login.status_code == 200
    bad_login = isolated_client.post(
        "/api/auth/login",
        json={"email": "alice@edgevault.io", "password": "attacker-password"},
    )
    assert bad_login.status_code == 401


def test_login_ignores_role_session_escalation(isolated_client):
    isolated_client.post(
        "/api/auth/register",
        json={
            "full_name": "Bob Operator",
            "employee_id": "EV-9002",
            "email": "bob@edgevault.io",
            "role": "Factory Operator",
            "password": "bob-password",
        },
    )
    res = isolated_client.post(
        "/api/auth/login",
        json={
            "email": "bob@edgevault.io",
            "password": "bob-password",
            "role_session": "System Administrator",
        },
    )
    assert res.status_code == 200
    assert res.json()["user"]["role"] == "Factory Operator"


def test_me_and_change_password_flow(isolated_client):
    assert isolated_client.get("/api/auth/me").status_code == 401
    assert isolated_client.get("/api/auth/me", headers={"Authorization": "Bearer bad"}).status_code == 401

    reg = isolated_client.post(
        "/api/auth/register",
        json={
            "full_name": "Carol Engineer",
            "employee_id": "EV-9003",
            "email": "carol@edgevault.io",
            "role": "Maintenance Engineer",
            "password": "old-password",
        },
    )
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}
    me = isolated_client.get("/api/auth/me", headers=headers)
    assert me.status_code == 200
    assert me.json()["email"] == "carol@edgevault.io"

    wrong = isolated_client.post(
        "/api/auth/change-password",
        json={"old_password": "wrong", "new_password": "new-password"},
        headers=headers,
    )
    assert wrong.status_code == 400

    changed = isolated_client.post(
        "/api/auth/change-password",
        json={"old_password": "old-password", "new_password": "new-password"},
        headers=headers,
    )
    assert changed.status_code == 200

    relogin = isolated_client.post(
        "/api/auth/login",
        json={"email": "carol@edgevault.io", "password": "new-password"},
    )
    assert relogin.status_code == 200


def test_health_endpoint(isolated_client):
    res = isolated_client.get("/health")
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "HEALTHY"
    assert "cache-control" in res.headers
