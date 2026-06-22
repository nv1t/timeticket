import tempfile

import pytest

from app import create_app
from app.config import Config
from app.extensions import db


class TestConfig(Config):
    TESTING = True
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    AUTH_PASSWORD = None
    AUTH_PASSWORD_HASH = None
    SECRET_KEY = "test"
    WTF_CSRF_ENABLED = False  # exercised explicitly in test_auth instead
    DATA_DIR = tempfile.mkdtemp(prefix="timeticket-test-")  # keep uploads out of ./data


@pytest.fixture
def app():
    app = create_app(TestConfig)
    yield app
    with app.app_context():
        db.session.remove()
        db.drop_all()


@pytest.fixture
def client(app):
    return app.test_client()
