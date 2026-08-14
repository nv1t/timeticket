"""Environment-variable based configuration."""
import os


def _bool(name: str, default: bool = False) -> bool:
    val = os.environ.get(name)
    if val is None:
        return default
    return val.strip().lower() in {"1", "true", "yes", "on"}


class Config:
    SECRET_KEY = os.environ.get("SECRET_KEY", "dev-insecure-change-me")

    # Where SQLite lives. In Docker this is a mounted volume.
    DATA_DIR = os.environ.get("DATA_DIR", os.path.join(os.getcwd(), "data"))
    SQLALCHEMY_DATABASE_URI = os.environ.get(
        "DATABASE_URL"
    ) or "sqlite:///" + os.path.join(DATA_DIR, "data.db")
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    # Cap on request size, which bounds attachment uploads (default 25 MB).
    MAX_CONTENT_LENGTH = int(os.environ.get("MAX_UPLOAD_MB", "25")) * 1024 * 1024

    # Flask-WTF's CSRF token defaults to expiring after 1 hour. This is a
    # single-user, self-hosted app people leave open in a tab all day, so a
    # stale token turned every click into a silent 400 until a manual reload.
    # The token is still tied to SECRET_KEY/session, so this only drops the
    # *time* limit, not the CSRF check itself.
    WTF_CSRF_TIME_LIMIT = None
    SQLALCHEMY_ENGINE_OPTIONS = {
        "pool_pre_ping": True,
        # Allow the gunicorn workers / live-timer polling to share the file.
        "connect_args": {"check_same_thread": False},
    }

    # Optional auth. Set AUTH_PASSWORD_HASH (preferred, a Werkzeug hash) or
    # AUTH_PASSWORD (plaintext) to require login. Either one enables the gate.
    AUTH_PASSWORD = os.environ.get("AUTH_PASSWORD")
    AUTH_PASSWORD_HASH = os.environ.get("AUTH_PASSWORD_HASH")
    AUTH_USERNAME = os.environ.get("AUTH_USERNAME", "admin")

    # Reverse-proxy subpath support, e.g. APPLICATION_ROOT=/timeticket
    APPLICATION_ROOT = os.environ.get("APPLICATION_ROOT", "/")
