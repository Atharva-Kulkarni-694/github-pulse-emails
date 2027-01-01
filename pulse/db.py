"""SQLite storage. GitHub tokens are encrypted before they are written."""
import base64
import hashlib
import json
import sqlite3
import time
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken
from flask import Flask, current_app, g

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,              -- GitHub's user number; logins can change
    login TEXT NOT NULL,
    avatar_url TEXT NOT NULL DEFAULT '',
    token TEXT,                          -- encrypted; NULL when GitHub access has ended
    email TEXT,
    frequency TEXT NOT NULL DEFAULT 'off' CHECK (frequency IN ('off', 'daily', 'weekly')),
    weekday INTEGER NOT NULL DEFAULT 0,  -- 0 is Monday
    hour INTEGER NOT NULL DEFAULT 9,
    tz TEXT NOT NULL DEFAULT 'UTC',
    kinds TEXT NOT NULL,
    muted TEXT NOT NULL DEFAULT '[]',
    settings_at INTEGER NOT NULL,        -- digests scheduled before this moment are not sent
    covered_until INTEGER,               -- end of the last digest
    last_sample_at INTEGER NOT NULL DEFAULT 0,
    created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS deliveries (
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    slot INTEGER NOT NULL,               -- the moment this digest was scheduled for
    status TEXT NOT NULL,                -- sending, sent, empty, failed
    attempts INTEGER NOT NULL DEFAULT 1,
    next_try INTEGER NOT NULL DEFAULT 0,
    items INTEGER NOT NULL DEFAULT 0,
    error TEXT NOT NULL DEFAULT '',
    updated_at INTEGER NOT NULL,
    PRIMARY KEY (user_id, slot)
);
CREATE TABLE IF NOT EXISTS sent_events (
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    event_id TEXT NOT NULL,
    at INTEGER NOT NULL,
    PRIMARY KEY (user_id, event_id)
);
CREATE TABLE IF NOT EXISTS event_cache (
    login TEXT PRIMARY KEY,
    etag TEXT NOT NULL DEFAULT '',
    items TEXT NOT NULL,
    fetched_at INTEGER NOT NULL
);
"""
DAY = 86_400


def connect(path: str) -> sqlite3.Connection:
    con = sqlite3.connect(path, timeout=15, isolation_level=None)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    con.execute("PRAGMA busy_timeout = 15000")
    return con


def get() -> sqlite3.Connection:
    if "db" not in g:
        g.db = connect(current_app.config["DATABASE"])
    return g.db


def init_app(app: Flask) -> None:
    path = Path(app.config["DATABASE"])
    path.parent.mkdir(parents=True, exist_ok=True)
    con = connect(str(path))
    con.execute("PRAGMA journal_mode = WAL")
    con.executescript(SCHEMA)
    con.close()

    @app.teardown_appcontext
    def close(_error):
        con = g.pop("db", None)
        if con is not None:
            con.close()


def _box() -> Fernet:
    secret = current_app.config["SECRET_KEY"].encode()
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(b"pulse-token:" + secret).digest()))


def save_user(profile: dict, token: str, kinds: list[str], tz: str) -> int:
    """Adds the user, or refreshes the token and keeps existing settings."""
    now = int(time.time())
    get().execute(
        """INSERT INTO users (id, login, avatar_url, token, kinds, tz, settings_at, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT (id) DO UPDATE SET login = excluded.login, avatar_url = excluded.avatar_url, token = excluded.token""",
        (profile["id"], profile["login"], profile.get("avatar_url") or "", _box().encrypt(token.encode()).decode(), json.dumps(kinds), tz, now, now),
    )
    return profile["id"]


def user(user_id: int | None) -> sqlite3.Row | None:
    return get().execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone() if user_id else None


def token_of(row: sqlite3.Row) -> str | None:
    if not row["token"]:
        return None
    try:
        return _box().decrypt(row["token"].encode()).decode()
    except InvalidToken:  # FLASK_SECRET_KEY was changed: the user has to connect again
        return None


def update_user(user_id: int, **fields) -> None:
    names = ", ".join(f"{name} = ?" for name in fields)  # names are always written in our own code
    get().execute(f"UPDATE users SET {names} WHERE id = ?", (*fields.values(), user_id))


def delete_user(user_id: int) -> None:
    get().execute("DELETE FROM users WHERE id = ?", (user_id,))


def clean_up(now: int) -> None:
    con = get()
    con.execute("DELETE FROM sent_events WHERE at < ?", (now - 40 * DAY,))
    con.execute("DELETE FROM deliveries WHERE updated_at < ?", (now - 90 * DAY,))
    con.execute("DELETE FROM event_cache WHERE fetched_at < ?", (now - 2 * DAY,))
