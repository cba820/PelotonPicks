"""Shared pytest fixtures.

Every test runs fully offline:

* HTTP is blocked at the `requests` level, so any scraper call that slipped
  through would fail loudly instead of hitting a real website.
* The seeders' scraper entry points return empty lists, which makes the app fall
  back to the data embedded in `tdf/seed.py` and `vuelta/seed.py` (the same path
  the app takes in production when a source is down).
* SMTP is blocked, so no email can leave the machine.
* The background poller is never started: `create_app()` accepts
  `start_scheduler=False`, the switch the diagnostic script already uses.
"""
from datetime import timedelta

import pytest
import requests

from config import Config
from tdf import create_app
from tdf.extensions import db
from tdf.models import User

ADMIN_USERNAME = "admin"
ADMIN_PASSWORD = "admin-test-password"
PROMOTED_ADMIN_EMAIL = "organizer@example.com"


class _NetworkBlocked(RuntimeError):
    pass


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Fail any outgoing HTTP request or SMTP connection."""

    def blocked_request(self, method, url, *args, **kwargs):
        raise _NetworkBlocked(f"Network access is disabled in tests: {method} {url}")

    def blocked_smtp(*args, **kwargs):
        raise _NetworkBlocked("SMTP is disabled in tests")

    monkeypatch.setattr(requests.Session, "request", blocked_request)
    monkeypatch.setattr("smtplib.SMTP", blocked_smtp)


@pytest.fixture
def offline_scrapers(monkeypatch):
    """Make every seeder use its embedded fallback data."""
    import tdf.scraper
    import vuelta.scraper

    monkeypatch.setattr(tdf.scraper, "scrape_stages", lambda: [])
    monkeypatch.setattr(tdf.scraper, "scrape_favorites", lambda: [])
    monkeypatch.setattr(vuelta.scraper, "scrape_stages", lambda: [])
    monkeypatch.setattr(vuelta.scraper, "scrape_startlist", lambda: [])
    monkeypatch.setattr(vuelta.scraper, "scrape_results", lambda number: None)
    monkeypatch.setattr(tdf.scraper, "scrape_results", lambda number: None)


@pytest.fixture
def app(tmp_path, offline_scrapers):
    """A fresh application backed by a temporary SQLite file."""

    class TestConfig(Config):
        TESTING = True
        SECRET_KEY = "test-secret-key"
        SQLALCHEMY_DATABASE_URI = "sqlite:///" + (tmp_path / "test.db").as_posix()
        ADMIN_USERNAME = ADMIN_USERNAME
        ADMIN_EMAIL = "admin@example.com"
        ADMIN_PASSWORD = ADMIN_PASSWORD
        ADMIN_EMAILS = [PROMOTED_ADMIN_EMAIL]
        REMINDERS_ENABLED = False
        MAIL_USERNAME = None
        MAIL_PASSWORD = None

    application = create_app(TestConfig, start_scheduler=False)
    yield application

    # Release the SQLite file so the temporary directory can be removed on Windows.
    with application.app_context():
        db.session.remove()
        db.engine.dispose()


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def make_user(app):
    """Create a regular (or blocked) user directly in the database."""

    def _make_user(username="rider", password="secret123", email=None, blocked=False):
        with app.app_context():
            user = User(username=username, email=email or f"{username}@example.com",
                        is_blocked=blocked)
            user.set_password(password)
            db.session.add(user)
            db.session.commit()
            return user.id

    return _make_user


def login(client, identifier, password):
    return client.post("/login", data={"identifier": identifier, "password": password})


@pytest.fixture
def user_client(client, make_user):
    """A test client logged in as a regular participant."""
    make_user("rider", "secret123")
    response = login(client, "rider", "secret123")
    assert response.status_code == 302
    return client


@pytest.fixture
def admin_client(client):
    """A test client logged in as the seeded administrator."""
    response = login(client, ADMIN_USERNAME, ADMIN_PASSWORD)
    assert response.status_code == 302
    return client


@pytest.fixture
def open_stage(app):
    """Make Vuelta stage 1 open for betting right now; returns its id."""
    from vuelta.models import VueltaStage
    from vuelta.timeutils import now_local

    with app.app_context():
        stage = VueltaStage.query.filter_by(number=1).one()
        now = now_local()
        stage.date = now.date()
        stage.start_time = now + timedelta(hours=3)
        stage.is_finished = False
        db.session.commit()
        return stage.id
