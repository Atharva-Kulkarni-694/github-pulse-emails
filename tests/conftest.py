import pytest

from pulse import create_app, db
from pulse.events import KINDS

BASE = {"FLASK_SECRET_KEY": "test-secret-key-0123456789", "GITHUB_CLIENT_ID": "cid", "GITHUB_CLIENT_SECRET": "csec", "TESTING": "1"}


@pytest.fixture
def make(tmp_path):
    return lambda **more: create_app({**BASE, "DATABASE_PATH": str(tmp_path / "t.db"), "OUTBOX_PATH": str(tmp_path / "out"), **more})


@pytest.fixture
def app(make):
    return make()


class FakeGitHub:
    """Stands in for GitHub. Tests change these fields to cause trouble."""

    def __init__(self):
        self.people = ["ann", "bob"]
        self.data = {}
        self.error = {}
        self.calls = 0
        self.mails = ["me@example.com", "other@example.com"]

    def profile(self):
        return {"id": 7, "login": "me", "avatar_url": ""}

    def emails(self):
        return self.mails

    def following(self):
        if "following" in self.error:
            raise self.error["following"]
        return [{"login": p, "avatar_url": ""} for p in self.people]

    def events(self, login, since, etag=""):
        self.calls += 1
        if login in self.error:
            raise self.error[login]
        return self.data.get(login, []), "tag"


@pytest.fixture
def gh(monkeypatch):
    fake = FakeGitHub()
    monkeypatch.setattr("pulse.digest.client", lambda token: fake)
    monkeypatch.setattr("pulse.web.exchange_code", lambda config, code, verifier: "gho_real_token")
    return fake


@pytest.fixture
def add_user(app):
    def add(**fields):
        with app.app_context():
            db.save_user({"id": 7, "login": "me"}, "gho_real_token", list(KINDS), "UTC")
            db.update_user(7, **{"email": "me@example.com", "settings_at": 0, **fields})
    return add
