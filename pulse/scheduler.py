"""Decides which digests are due and sends each one once."""
import logging
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from flask import Flask, current_app, render_template

from . import db, digest, mailer
from .github import AccessEnded, GitHubError, RateLimited

log = logging.getLogger("pulse.scheduler")
MAX_ATTEMPTS = 4
OVERLAP = 6 * 3600  # look back a little further, because GitHub can list an event late
SPAN = {"daily": db.DAY, "weekly": 7 * db.DAY}
LATE = {"daily": 20 * 3600, "weekly": 3 * db.DAY}  # a digest later than this is skipped


def latest_slot(row, now: float) -> int:
    """The most recent moment this user's digest was scheduled for, in their own time zone."""
    zone = ZoneInfo(row["tz"])
    local = datetime.fromtimestamp(now, zone)
    days_back = (local.weekday() - row["weekday"]) % 7 if row["frequency"] == "weekly" else 0
    day = local.date() - timedelta(days=days_back)
    slot = datetime(day.year, day.month, day.day, row["hour"], tzinfo=zone).timestamp()
    if slot > now:
        day -= timedelta(days=7 if row["frequency"] == "weekly" else 1)
        slot = datetime(day.year, day.month, day.day, row["hour"], tzinfo=zone).timestamp()
    return int(slot)


def next_slot(row, now: float) -> int | None:
    if row["frequency"] == "off":
        return None
    zone = ZoneInfo(row["tz"])
    last = datetime.fromtimestamp(latest_slot(row, now), zone).date()
    day = last + timedelta(days=7 if row["frequency"] == "weekly" else 1)
    return int(datetime(day.year, day.month, day.day, row["hour"], tzinfo=zone).timestamp())


def claim(user_id: int, slot: int, now: int) -> int:
    """Returns the attempt number, or 0 if this digest is done, running elsewhere, or not ready to retry."""
    con = db.get()
    if con.execute(
        "INSERT OR IGNORE INTO deliveries (user_id, slot, status, updated_at) VALUES (?, ?, 'sending', ?)", (user_id, slot, now)
    ).rowcount:
        return 1
    if con.execute(
        """UPDATE deliveries SET status = 'sending', attempts = attempts + 1, updated_at = ?
           WHERE user_id = ? AND slot = ? AND status = 'failed' AND attempts < ? AND next_try <= ?""",
        (now, user_id, slot, MAX_ATTEMPTS, now),
    ).rowcount:
        return con.execute("SELECT attempts FROM deliveries WHERE user_id = ? AND slot = ?", (user_id, slot)).fetchone()[0]
    return 0


def finish(user_id: int, slot: int, status: str, now: int, **more) -> None:
    con = db.get()
    con.execute(
        "UPDATE deliveries SET status = ?, items = ?, error = ?, next_try = ?, updated_at = ? WHERE user_id = ? AND slot = ?",
        (status, more.get("items", 0), more.get("error", "")[:200], more.get("next_try", 0), now, user_id, slot),
    )


def send_one(row, slot: int, attempt: int, now: int) -> str:
    span = SPAN[row["frequency"]]
    covered = row["covered_until"]
    since = max(covered - OVERLAP, slot - span - db.DAY) if covered else slot - span
    try:
        d = digest.build(row, since, now, skip_sent=True)
        if d.failed and attempt < MAX_ATTEMPTS:
            raise GitHubError(f"{len(d.failed)} people could not be read")
        if d.items:
            mailer.send(current_app.config, mailer.compose(
                current_app.config, row["email"], d.subject, d.text, d.html, digest.unsubscribe_url(row["id"])))
    except AccessEnded as e:
        db.update_user(row["id"], token=None)
        finish(row["id"], slot, "failed", now, error=str(e))
        ask_to_reconnect(row)
        return "access ended"
    except (GitHubError, mailer.MailError) as e:
        wait = max(600, e.reset - now) if isinstance(e, RateLimited) else 600 * attempt
        finish(row["id"], slot, "failed", now, error=str(e), next_try=now + wait)
        log.warning("digest for user %s failed (try %s): %s", row["id"], attempt, e)
        return "failed"
    con = db.get()
    con.execute("BEGIN IMMEDIATE")
    con.executemany("INSERT OR IGNORE INTO sent_events VALUES (?, ?, ?)", [(row["id"], x["id"], now) for x in d.items])
    con.execute("UPDATE users SET covered_until = ? WHERE id = ?", (now, row["id"]))
    finish(row["id"], slot, "sent" if d.items else "empty", now, items=len(d.items))
    con.execute("COMMIT")
    return "sent" if d.items else "empty"


def ask_to_reconnect(row) -> None:
    """Sent once, because the user has no token afterwards and is skipped from then on."""
    config = current_app.config
    context = {"login": row["login"], "base": config["BASE_URL"], "unsubscribe": digest.unsubscribe_url(row["id"])}
    try:
        mailer.send(config, mailer.compose(
            config, row["email"], "Connect GitHub again to keep your digest",
            render_template("reconnect.txt", **context), render_template("reconnect.html", **context), context["unsubscribe"]))
    except mailer.MailError as e:
        log.warning("reconnect mail for user %s failed: %s", row["id"], e)


def send_due(app: Flask, now: float | None = None) -> dict[str, int]:
    """Checks every user once. One user's failure never stops the others."""
    now = int(now or time.time())
    totals: dict[str, int] = {}
    with app.app_context():
        rows = db.get().execute("SELECT * FROM users WHERE frequency != 'off' AND email IS NOT NULL AND token IS NOT NULL").fetchall()
        for row in rows:
            slot = latest_slot(row, now)
            if slot <= row["settings_at"] or now - slot > LATE[row["frequency"]]:
                continue
            attempt = claim(row["id"], slot, now)
            if not attempt:
                continue
            try:
                result = send_one(row, slot, attempt, now)
            except Exception:
                log.exception("digest for user %s crashed", row["id"])
                finish(row["id"], slot, "failed", now, error="Unexpected problem", next_try=now + 600 * attempt)
                result = "failed"
            totals[result] = totals.get(result, 0) + 1
        db.clean_up(now)
    return totals


def run_forever(app: Flask, every: int = 60) -> None:
    log.info("worker started; mail goes to %s", app.config["SMTP_HOST"] or app.config["OUTBOX"])
    while True:
        try:
            if done := send_due(app):
                log.info("digests: %s", done)
        except Exception:
            log.exception("this round failed; trying again in %s seconds", every)
        time.sleep(every)
