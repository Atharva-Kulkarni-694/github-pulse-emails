import json
import re
import sqlite3
import time
from datetime import datetime, timezone
from email import message_from_bytes, policy
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest
import requests

from pulse import create_app, db, digest, github, mailer
from pulse.config import ConfigError
from pulse.events import combine, read_event
from pulse.feed import iso
from pulse.github import AccessEnded, GitHub, GitHubError, RateLimited
from pulse.scheduler import claim, latest_slot, next_slot, send_due

NOW = int(datetime(2027, 1, 6, 9, 5, tzinfo=timezone.utc).timestamp())  # a Wednesday


def push(i, who, at, repo="a/b", ref="refs/heads/main"):
    return {"id": str(i), "type": "PushEvent", "actor": {"login": who}, "repo": {"name": repo}, "created_at": iso(at),
            "payload": {"ref": ref, "before": "a" * 40, "head": "b" * 40}}


def raw(kind, payload):
    return {"id": "1", "type": kind, "actor": {"login": "ann"}, "repo": {"name": "a/b"}, "created_at": "2027-01-01T00:00:00Z", "payload": payload}


def mails(app):
    box = Path(app.config["OUTBOX"])
    return [message_from_bytes(f.read_bytes(), policy=policy.default) for f in sorted(box.glob("*.eml"))] if box.exists() else []


def csrf(page):
    return re.search(r'name="csrf" value="([^"]+)"', page.text)[1]


def sign_in(app):
    c = app.test_client()
    where = c.get("/login?tz=Asia/Kolkata").headers["Location"]
    state = parse_qs(urlparse(where).query)["state"][0]
    return c, c.get(f"/github/callback?code=x&state={state}")


# --- events -------------------------------------------------------------

@pytest.mark.parametrize("kind,payload,verb,link", [
    ("PushEvent", {"ref": "refs/heads/feat/x", "before": "a" * 40, "head": "b" * 40}, "pushed to", "/compare/aaaaaaaaaaaa...bbbbbbbbbbbb"),
    ("PushEvent", {"ref": "refs/heads/new", "before": "0" * 40, "head": "b" * 40}, "pushed to", "/commits/new"),
    ("PullRequestEvent", {"action": "opened", "number": 5, "pull_request": {"number": 5}}, "opened a pull request in", "/pull/5"),
    ("PullRequestEvent", {"action": "merged", "number": 5, "pull_request": {}}, "merged a pull request in", "/pull/5"),
    ("PullRequestEvent", {"action": "closed", "number": 5, "pull_request": {"merged": True}}, "merged a pull request in", "/pull/5"),
    ("IssuesEvent", {"action": "closed", "issue": {"number": 2, "title": "T"}}, "closed an issue in", "/issues/2"),
    ("ReleaseEvent", {"action": "published", "release": {"tag_name": "v1/2"}}, "released", "/releases/tag/v1%2F2"),
    ("WatchEvent", {"action": "started"}, "starred", "https://github.com/a/b"),
])
def test_reads_events(kind, payload, verb, link):
    item = read_event(raw(kind, payload))
    assert item["verb"] == verb
    assert item["link"].endswith(link)


@pytest.mark.parametrize("kind,payload", [
    ("PullRequestEvent", {"action": "labeled", "number": 1}), ("IssuesEvent", {"action": "assigned", "issue": {"number": 1}}),
    ("DeleteEvent", {}), ("CreateEvent", {"ref_type": "branch"}), ("SomethingNew", {}), ("PushEvent", None),
])
def test_ignores_noise_and_survives_gaps(kind, payload):
    item = read_event(raw(kind, payload))
    assert item is None or item["verb"] == "pushed to"


def test_joins_repeated_pushes():
    lines = combine([read_event(push(i, "ann", NOW)) for i in range(4)])
    assert len(lines) == 1 and lines[0]["times"] == 4 and lines[0]["link"].endswith("/commits/main")


# --- GitHub client --------------------------------------------------------

class Answer:
    def __init__(self, code=200, body=None, headers=None):
        self.status_code, self.body, self.headers = code, body, headers or {}

    def json(self):
        return self.body


def test_github_errors(monkeypatch):
    monkeypatch.setattr(time, "sleep", lambda s: None)
    gh = GitHub("t")
    for answer, error in [
        (Answer(401), AccessEnded), (Answer(403, headers={"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "99"}), RateLimited),
        (Answer(429, headers={"Retry-After": "60"}), RateLimited), (Answer(403), GitHubError), (Answer(502), GitHubError), (Answer(200, {"message": "no"}), GitHubError),
    ]:
        monkeypatch.setattr(requests, "get", lambda *a, answer=answer, **k: answer)
        with pytest.raises(error):
            gh.following()

    def down(*a, **k):
        assert k["timeout"]
        raise requests.ConnectionError

    monkeypatch.setattr(requests, "get", down)
    with pytest.raises(GitHubError):
        gh.profile()


def test_reads_every_page_of_following(monkeypatch):
    people = [{"login": f"u{i}"} for i in range(230)]
    monkeypatch.setattr(requests, "get", lambda url, params, **k: Answer(200, people[(params["page"] - 1) * 100: params["page"] * 100]))
    assert len(GitHub("t").following()) == 230


def test_only_verified_emails(monkeypatch):
    body = [{"email": "b@x.com", "verified": True}, {"email": "no@x.com", "verified": False}, {"email": "a@x.com", "verified": True, "primary": True}, {"email": "1+me@users.noreply.github.com", "verified": True}]
    monkeypatch.setattr(requests, "get", lambda *a, **k: Answer(200, body))
    assert GitHub("t").emails() == ["a@x.com", "b@x.com"]


def test_events_use_etag_and_stop_early(monkeypatch):
    seen = []

    def get(url, params, headers, timeout):
        seen.append((params.get("page", 1), headers.get("If-None-Match")))
        if headers.get("If-None-Match") == "old":
            return Answer(304)
        return Answer(200, [push(i, "ann", NOW - i * 3600) for i in range(100)], {"ETag": "new"})

    monkeypatch.setattr(requests, "get", get)
    assert GitHub("t").events("ann", iso(NOW), "old") == (None, "old")
    events, tag = GitHub("t").events("ann", iso(NOW - 10 * 3600))
    assert len(events) == 100 and tag == "new" and [p for p, _ in seen] == [1, 1]
    assert len(GitHub("t").events("ann", iso(0))[0]) == 300


# --- sign-in and safety -----------------------------------------------------

def test_missing_setup_is_explained(tmp_path):
    with pytest.raises(ConfigError, match="FLASK_SECRET_KEY"):
        create_app({"DATABASE_PATH": str(tmp_path / "x.db")})
    app = create_app({"FLASK_SECRET_KEY": "x" * 32, "DATABASE_PATH": str(tmp_path / "x.db")})
    assert "Setup is not finished" in app.test_client().get("/login").text


def test_sign_in(app, gh):
    c = app.test_client()
    query = parse_qs(urlparse(c.get("/login").headers["Location"]).query)
    assert query["code_challenge_method"] == ["S256"] and query["state"] and query["redirect_uri"] == ["http://127.0.0.1:5000/github/callback"]
    assert c.get("/github/callback?code=x&state=forged").status_code == 400
    c, r = sign_in(app)
    assert r.headers["Location"] == "/settings"
    assert sign_in(app)[1].headers["Location"] == "/dashboard"  # second time
    with app.app_context():
        assert db.user(7)["tz"] == "Asia/Kolkata"


def test_cancelled_sign_in(app, gh):
    c = app.test_client()
    state = parse_qs(urlparse(c.get("/login").headers["Location"]).query)["state"][0]
    assert "Nothing was saved" in c.get(f"/github/callback?error=access_denied&state={state}").text


def test_token_is_never_readable(app, gh):
    c, r = sign_in(app)
    assert "gho_" not in str(r.headers)
    stored = sqlite3.connect(app.config["DATABASE"]).execute("SELECT token FROM users").fetchone()[0]
    assert "gho_" not in stored
    with app.app_context():
        assert db.token_of(db.user(7)) == "gho_real_token"


def test_changed_secret_asks_to_connect_again(app, make, gh):
    sign_in(app)
    with make(FLASK_SECRET_KEY="another-secret-key-9876").app_context():
        assert db.token_of(db.user(7)) is None


def test_forms_need_csrf(app, gh):
    c, _ = sign_in(app)
    for path in ("/logout", "/settings", "/mute", "/send-sample", "/delete-account"):
        assert c.post(path).status_code == 400
    assert c.get("/logout").status_code == 405
    with app.app_context():
        assert db.user(7)


def test_pages_need_sign_in(app):
    for path in ("/dashboard", "/settings", "/preview"):
        assert app.test_client().get(path).headers["Location"] == "/"


def test_security_headers(app):
    r = app.test_client().get("/")
    assert "script-src 'self'" in r.headers["Content-Security-Policy"]
    assert "https://cdn" not in r.text and "unpkg" not in r.text


# --- pages ----------------------------------------------------------------

def test_dashboard_shows_filters_and_mutes(app, gh):
    now = time.time()
    gh.data = {"ann": [push(1, "ann", now - 60), {**raw("WatchEvent", {}), "id": "2", "created_at": iso(now - 90)}], "bob": [push(3, "bob", now - 30, "zed/c<script>")]}
    c, _ = sign_in(app)
    page = c.get("/dashboard")
    assert "pushed to" in page.text and "starred" in page.text and "0 commit" not in page.text
    assert "zed/c<script>" not in page.text and "zed/c&lt;script&gt;" in page.text
    assert "starred" not in c.get("/dashboard?kind=code").text
    assert "zed/c" not in c.get("/dashboard?person=ann").text
    c.post("/mute", data={"csrf": csrf(page), "login": "bob", "on": "1"})
    page = c.get("/dashboard")
    assert "zed/c" not in page.text and "Unmute bob" in page.text


def test_dashboard_when_github_fails(app, gh):
    c, _ = sign_in(app)
    gh.error = {"ann": RateLimited(NOW + 99)}
    assert "hourly limit" in c.get("/dashboard").text
    gh.error = {"following": GitHubError("GitHub did not answer")}
    r = c.get("/dashboard")
    assert r.status_code == 503 and "GitHub did not answer" in r.text
    gh.error = {"following": AccessEnded("x")}
    assert "Connect GitHub again" in c.get("/dashboard").text


def test_cache_saves_requests(app, gh):
    c, _ = sign_in(app)
    c.get("/dashboard")
    calls = gh.calls
    c.get("/dashboard")
    assert gh.calls == calls == 2


FORM = {"frequency": "weekly", "weekday": "4", "hour": "18", "tz": "Asia/Kolkata", "email": "me@example.com", "kinds": ["code", "stars"]}


def test_settings(app, gh):
    c, _ = sign_in(app)
    token = csrf(c.get("/settings"))
    page = c.post("/settings", data={**FORM, "csrf": token}, follow_redirects=True).text
    assert "Saved. Your next digest is on Friday" in page and "18:00" in page
    for bad in ({"email": "stranger@example.com"}, {"hour": "24"}, {"tz": "Mars/Base"}, {"kinds": []}, {"frequency": "hourly"}):
        assert c.post("/settings", data={**FORM, **bad, "csrf": token}).status_code == 400
    with app.app_context():
        assert db.user(7)["email"] == "me@example.com"


def test_preview_and_sample(app, gh):
    gh.data = {"ann": [push(1, "ann", time.time() - 60)]}
    c, _ = sign_in(app)
    page = c.get("/settings")
    c.post("/settings", data={**FORM, "csrf": csrf(page)})
    assert "ann" in c.get("/preview").text
    c.post("/send-sample", data={"csrf": csrf(page)})
    c.post("/send-sample", data={"csrf": csrf(page)})  # too soon
    assert len(mails(app)) == 1


def test_delete_account(app, gh, monkeypatch):
    calls = []
    monkeypatch.setattr("pulse.web.revoke", lambda config, token: calls.append(token) or True)
    c, _ = sign_in(app)
    c.post("/delete-account", data={"csrf": csrf(c.get("/settings"))})
    assert calls == ["gho_real_token"]
    with app.app_context():
        assert db.user(7) is None


# --- schedule and sending ---------------------------------------------------

def row(**k):
    return {"frequency": "daily", "weekday": 0, "hour": 9, "tz": "UTC", **k}


def test_schedule_times():
    assert iso(latest_slot(row(), NOW)) == "2027-01-06T09:00:00Z"
    assert iso(latest_slot(row(hour=10), NOW)) == "2027-01-05T10:00:00Z"
    assert iso(latest_slot(row(tz="Asia/Kolkata"), NOW)) == "2027-01-06T03:30:00Z"
    assert iso(latest_slot(row(frequency="weekly", weekday=4), NOW)) == "2027-01-01T09:00:00Z"
    assert iso(next_slot(row(frequency="weekly", weekday=2), NOW)) == "2027-01-13T09:00:00Z"
    # 9:00 stays 9:00 in New York when clocks change on 14 March 2027
    spring = int(datetime(2027, 3, 13, 20, tzinfo=timezone.utc).timestamp())
    assert iso(next_slot(row(tz="America/New_York"), spring)) == "2027-03-14T13:00:00Z"


def test_digest_is_sent_once_with_new_items_only(app, gh, add_user):
    add_user(frequency="daily")
    gh.data = {"ann": [push(1, "ann", NOW - 3600), push(2, "ann", NOW - 7200)], "bob": [push(9, "bob", NOW - 3 * 86400)]}
    assert send_due(app, NOW) == {"sent": 1}
    assert send_due(app, NOW + 60) == {}
    [m] = mails(app)
    assert m["To"] == "me@example.com" and m["Subject"] == "ann: 2 updates on GitHub"
    assert "/unsubscribe/" in m["List-Unsubscribe"]
    assert "pushed 2 times to a/b" in m.get_body(("plain",)).get_content() and "bob" not in m.get_body(("html",)).get_content()
    gh.data["ann"].append(push(3, "ann", NOW - 1800))  # GitHub listed it late
    assert send_due(app, NOW + 86400) == {"sent": 1}
    assert "1 update " in mails(app)[1]["Subject"] and len(mails(app)) == 2


def test_two_workers_cannot_send_twice(app, add_user):
    add_user(frequency="daily")
    with app.app_context():
        assert [claim(7, 100, NOW), claim(7, 100, NOW)] == [1, 0]


def test_nothing_new_means_no_mail(app, gh, add_user):
    add_user(frequency="daily")
    assert send_due(app, NOW) == {"empty": 1} and mails(app) == []


def test_kinds_and_mutes_apply(app, gh, add_user):
    add_user(frequency="daily", kinds='["stars"]', muted='["bob"]')
    gh.data = {"ann": [push(1, "ann", NOW - 60)], "bob": [{**raw("WatchEvent", {}), "created_at": iso(NOW - 60)}]}
    assert send_due(app, NOW) == {"empty": 1}


def test_saving_settings_does_not_send_an_old_digest(app, gh, add_user):
    add_user(frequency="daily", settings_at=NOW)
    assert send_due(app, NOW) == {}


def test_long_outage_skips_old_digests(app, gh, add_user):
    add_user(frequency="daily", hour=10)
    assert send_due(app, NOW) == {}


def test_failure_retries_then_sends_what_it_has(app, gh, add_user):
    add_user(frequency="daily")
    gh.data = {"ann": [push(1, "ann", NOW - 60)]}
    gh.error = {"bob": GitHubError("down")}
    assert send_due(app, NOW) == {"failed": 1}
    assert send_due(app, NOW + 60) == {}  # waits before trying again
    assert send_due(app, NOW + 700) == {"failed": 1}
    assert send_due(app, NOW + 2000) == {"failed": 1}
    assert send_due(app, NOW + 4000) == {"sent": 1}
    assert "could not be read for: bob" in mails(app)[0].get_body(("plain",)).get_content()


def test_mail_server_failure_is_retried(app, gh, add_user, monkeypatch):
    add_user(frequency="daily")
    gh.data = {"ann": [push(1, "ann", NOW - 60)]}
    real = mailer.send
    monkeypatch.setattr(mailer, "send", lambda *a: (_ for _ in ()).throw(mailer.MailError("no")))
    assert send_due(app, NOW) == {"failed": 1}
    monkeypatch.setattr(mailer, "send", real)
    assert send_due(app, NOW + 700) == {"sent": 1}


def test_ended_access_sends_one_reconnect_mail(app, gh, add_user):
    add_user(frequency="daily")
    gh.error = {"following": AccessEnded("x")}
    assert send_due(app, NOW) == {"access ended": 1}
    assert send_due(app, NOW + 86400) == {}
    assert [m["Subject"] for m in mails(app)] == ["Connect GitHub again to keep your digest"]


def test_one_crash_does_not_stop_others(app, gh, add_user, monkeypatch):
    add_user(frequency="daily")
    with app.app_context():
        db.save_user({"id": 8, "login": "two"}, "t", ["code"], "UTC")
        db.update_user(8, email="two@example.com", frequency="daily", settings_at=0)
    gh.data = {"ann": [push(1, "ann", NOW - 60)]}
    real = digest.build
    monkeypatch.setattr(digest, "build", lambda r, *a, **k: 1 / 0 if r["id"] == 7 else real(r, *a, **k))
    assert send_due(app, NOW) == {"failed": 1, "sent": 1}


def test_unsubscribe(app, add_user):
    add_user(frequency="daily")
    with app.test_request_context():
        link = urlparse(digest.unsubscribe_url(7)).path
    c = app.test_client()
    assert "Stop digest emails" in c.get(link).text
    with app.app_context():
        assert db.user(7)["frequency"] == "daily"  # opening the link, as mail scanners do, changes nothing
    assert c.post(link, data={"List-Unsubscribe": "One-Click"}).status_code == 200
    with app.app_context():
        assert db.user(7)["frequency"] == "off"
    assert c.get(link + "x").status_code == 404


def test_one_click_header_only_on_https(make):
    for base, there in (("http://x.test", False), ("https://x.test", True)):
        app = make(BASE_URL=base)
        m = mailer.compose(app.config, "a@b.c", "s", "t", "<p>t</p>", base + "/unsubscribe/1")
        assert ("List-Unsubscribe-Post" in m) is there


def test_revoke_survives_network_failure(app, monkeypatch):
    def down(*a, **k):
        raise requests.Timeout
    monkeypatch.setattr(requests, "delete", down)
    assert github.revoke(app.config, "t") is False


def test_demo_never_sends_real_mail(make):
    app = make(PULSE_DEMO="1", SMTP_HOST="smtp.example.com")
    c = app.test_client()
    assert c.get("/login").headers["Location"] == "/settings"
    page = c.get("/settings")
    c.post("/settings", data={**FORM, "email": "demo@example.com", "kinds": list(json.loads('["code","pulls"]')), "csrf": csrf(page)})
    c.post("/send-sample", data={"csrf": csrf(page)})
    assert len(mails(app)) == 1 and "mira-codes" in c.get("/dashboard").text
