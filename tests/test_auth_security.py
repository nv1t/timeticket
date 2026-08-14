"""Password hashing and CSRF protection."""
from werkzeug.security import generate_password_hash

from app import create_app
from app.config import Config


class HashAuthConfig(Config):
    TESTING = True
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    SECRET_KEY = "t"
    WTF_CSRF_ENABLED = False
    AUTH_USERNAME = "admin"
    AUTH_PASSWORD = None
    AUTH_PASSWORD_HASH = generate_password_hash("s3cret")


def test_hashed_password_login():
    client = create_app(HashAuthConfig).test_client()
    # gate is active -> protected pages redirect to login
    assert client.get("/", follow_redirects=False).status_code == 302
    # wrong password stays out
    client.post("/login", data={"username": "admin", "password": "nope"})
    assert client.get("/", follow_redirects=False).status_code == 302
    # correct password (verified against the hash) gets in
    client.post("/login", data={"username": "admin", "password": "s3cret"})
    assert client.get("/").status_code == 200


def test_wrong_username_rejected():
    client = create_app(HashAuthConfig).test_client()
    client.post("/login", data={"username": "root", "password": "s3cret"})
    assert client.get("/", follow_redirects=False).status_code == 302


class CsrfConfig(Config):
    TESTING = True
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    SECRET_KEY = "t"
    WTF_CSRF_ENABLED = True
    AUTH_PASSWORD = None
    AUTH_PASSWORD_HASH = None


def test_csrf_blocks_post_without_token():
    client = create_app(CsrfConfig).test_client()
    r = client.post("/tasks/", data={"title": "no token"})
    assert r.status_code == 400  # missing/invalid CSRF token
    # a GET is unaffected
    assert client.get("/").status_code == 200


def test_csrf_allows_post_with_header_token():
    """htmx sends the token via the X-CSRFToken header (window.TT_CSRF)."""
    import re

    client = create_app(CsrfConfig).test_client()
    html = client.get("/").data.decode()
    token = re.search(r'window\.TT_CSRF = "([^"]+)"', html).group(1)
    r = client.post("/tasks/", data={"title": "with token"}, headers={"X-CSRFToken": token})
    assert r.status_code == 200


def test_csrf_token_survives_a_long_lived_tab():
    """Flask-WTF's default token expiry (1h) turned every click into a
    silent 400 for anyone leaving the app open in a tab past that — the app
    disables the time limit (WTF_CSRF_TIME_LIMIT = None) so the token stays
    valid for as long as the session/SECRET_KEY do."""
    import re
    from unittest.mock import patch

    import itsdangerous.timed as timed

    client = create_app(CsrfConfig).test_client()
    html = client.get("/").data.decode()
    token = re.search(r'window\.TT_CSRF = "([^"]+)"', html).group(1)

    real_time = timed.time.time()
    with patch.object(timed.time, "time", return_value=real_time + 7200):  # +2h
        r = client.post("/tasks/", data={"title": "still valid"}, headers={"X-CSRFToken": token})
    assert r.status_code == 200
