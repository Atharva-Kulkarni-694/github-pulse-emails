"""Builds one email: who did what in the chosen time."""
import json
from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

from flask import current_app, render_template
from itsdangerous import BadSignature, URLSafeSerializer

from . import db
from .events import combine
from .feed import Feed, collect, iso
from .github import GitHub

MAX_PEOPLE = 25
MAX_LINES = 8


@dataclass
class Digest:
    subject: str
    html: str
    text: str
    items: list[dict]
    failed: list[str]


def client(token: str):
    if current_app.config["DEMO"]:
        from .demo import DemoGitHub

        return DemoGitHub()
    return GitHub(token)


def watched(gh, row) -> tuple[list[dict], list[dict]]:
    """Returns (everyone followed, those whose activity is read)."""
    everyone = gh.following()
    muted = {m.lower() for m in json.loads(row["muted"])}
    chosen = [p for p in everyone if p["login"].lower() not in muted]
    return everyone, chosen[: current_app.config["FOLLOW_LIMIT"]]


def signer() -> URLSafeSerializer:
    return URLSafeSerializer(current_app.config["SECRET_KEY"], salt="unsubscribe")


def unsubscribe_url(user_id: int) -> str:
    return f"{current_app.config['BASE_URL']}/unsubscribe/{signer().dumps(user_id)}"


def read_unsubscribe(token: str) -> int | None:
    try:
        value = signer().loads(token)
    except BadSignature:
        return None
    return value if isinstance(value, int) else None


def _count(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def build(row, since: float, until: float, *, skip_sent: bool, sample: bool = False) -> Digest:
    gh = client(db.token_of(row) or "")
    _, chosen = watched(gh, row)
    feed: Feed = collect(gh, [p["login"] for p in chosen], until)
    kinds = set(json.loads(row["kinds"]))
    sent = set()
    if skip_sent:
        sent = {r["event_id"] for r in db.get().execute("SELECT event_id FROM sent_events WHERE user_id = ?", (row["id"],))}
    start, end = iso(since), iso(until)
    items = [x for x in feed.items if start <= x["at"] <= end and x["kind"] in kinds and x["id"] not in sent]

    people: dict[str, list[dict]] = {}
    for line in combine(items):
        people.setdefault(line["actor"], []).append(line)
    ranked = sorted(people.items(), key=lambda p: (-sum(x["times"] for x in p[1]), p[0].lower()))
    zone = ZoneInfo(row["tz"])
    day = lambda t: datetime.fromtimestamp(t, zone).strftime("%d %b").lstrip("0")
    names = [name for name, _ in ranked]
    who = names[0] if len(names) == 1 else f"{names[0]} and {_count(len(names) - 1, 'other')}" if names else "No activity"
    subject = f"{who}: {_count(len(items), 'update')} on GitHub" if items else "No new activity from people you follow"
    context = {
        "login": row["login"], "sample": sample, "total": len(items), "people_count": len(names),
        "people": [(name, lines[:MAX_LINES], len(lines) - MAX_LINES) for name, lines in ranked[:MAX_PEOPLE]],
        "more_people": max(0, len(ranked) - MAX_PEOPLE),
        "period": f"{day(since)} to {day(until)}", "failed": feed.failed,
        "base": current_app.config["BASE_URL"], "unsubscribe": unsubscribe_url(row["id"]), "frequency": row["frequency"],
    }
    return Digest(subject, render_template("email.html", **context), render_template("email.txt", **context), items, feed.failed)
