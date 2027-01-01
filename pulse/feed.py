"""Collects activity for a group of people, with a shared cache so GitHub is asked as little as possible."""
import json
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timezone

from . import db
from .events import read_event
from .github import AccessEnded, GitHub, GitHubError, RateLimited

FRESH = 300  # seconds before we ask GitHub about the same person again
DEPTH = 8 * db.DAY  # enough for a weekly digest


def iso(t: float) -> str:
    return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass
class Feed:
    items: list[dict]
    failed: list[str] = field(default_factory=list)
    limited_until: int = 0


def collect(gh: GitHub, logins: list[str], now: float | None = None) -> Feed:
    now = now or time.time()
    since = iso(now - DEPTH)
    con = db.get()
    saved = {}
    for i in range(0, len(logins), 500):
        part = [x.lower() for x in logins[i:i + 500]]
        marks = ",".join("?" * len(part))
        saved |= {r["login"]: r for r in con.execute(f"SELECT * FROM event_cache WHERE login IN ({marks})", part)}
    stale = [x for x in logins if (r := saved.get(x.lower())) is None or now - r["fetched_at"] >= FRESH]
    feed = Feed([])

    def ask(login: str):
        if feed.limited_until:
            return login, RateLimited(feed.limited_until)
        row = saved.get(login.lower())
        try:
            return login, gh.events(login, since, row["etag"] if row else "")
        except RateLimited as e:
            feed.limited_until = e.reset
            return login, e
        except GitHubError as e:
            return login, e

    found = {x: json.loads(saved[x]["items"]) for x in saved}
    if stale:
        with ThreadPoolExecutor(max_workers=6) as pool:  # only network work here; the database stays on one thread
            answers = list(pool.map(ask, stale))
        for login, answer in answers:
            if isinstance(answer, AccessEnded):
                raise answer
            if isinstance(answer, GitHubError):
                feed.failed.append(login)
                continue
            events, etag = answer
            key = login.lower()
            if events is not None:
                found[key] = [x for e in events if (x := read_event(e)) and x["at"] >= since]
            con.execute("INSERT OR REPLACE INTO event_cache VALUES (?, ?, ?, ?)", (key, etag, json.dumps(found.get(key, [])), int(now)))
    seen = set()
    for login in logins:
        for item in found.get(login.lower(), []):
            if item["id"] not in seen:
                seen.add(item["id"])
                feed.items.append(item)
    feed.items.sort(key=lambda x: (x["at"], x["id"]), reverse=True)
    return feed
