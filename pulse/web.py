"""Pages and forms."""
import base64
import hashlib
import hmac
import json
import secrets
import time
from datetime import datetime
from functools import wraps
from urllib.parse import urlencode
from zoneinfo import ZoneInfo, available_timezones

from flask import Blueprint, Flask, Response, abort, current_app, flash, g, redirect, render_template, request, session, url_for

from . import db, digest, mailer
from .events import KINDS, combine
from .feed import collect
from .github import LOGIN, AccessEnded, GitHubError, exchange_code, revoke
from .scheduler import SPAN, next_slot

bp = Blueprint("web", __name__)
ZONES = sorted(z for z in available_timezones() if "/" in z and not z.startswith(("Etc/", "SystemV/", "US/"))) + ["UTC"]
WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
SAMPLE_WAIT = 300


def init_app(app: Flask) -> None:
    app.register_blueprint(bp)

    @app.context_processor
    def shared():
        return {"csrf": csrf_token, "user": g.get("user"), "demo": app.config["DEMO"], "ready": app.config["GITHUB_READY"] or app.config["DEMO"]}

    @app.template_filter("local")
    def local(item_at: str, form: str = "%H:%M"):
        zone = ZoneInfo(g.user["tz"]) if g.get("user") else ZoneInfo("UTC")
        return datetime.fromisoformat(item_at.replace("Z", "+00:00")).astimezone(zone).strftime(form)

    @app.after_request
    def protect(r: Response):
        r.headers.setdefault("Content-Security-Policy", (
            "default-src 'none'; style-src 'self'; script-src 'self'; font-src 'self'; frame-src 'self'; "
            "img-src 'self' https://avatars.githubusercontent.com; form-action 'self' https://github.com; base-uri 'none'; frame-ancestors 'none'"))
        r.headers["X-Content-Type-Options"] = "nosniff"
        r.headers["Referrer-Policy"] = "same-origin"
        if app.config["SESSION_COOKIE_SECURE"]:
            r.headers["Strict-Transport-Security"] = "max-age=31536000"
        if request.endpoint != "static":
            r.headers["Cache-Control"] = "no-store"
        return r

    for code, title, text in (
        (400, "This form has expired", "Go back, reload the page and try again."),
        (404, "This page does not exist", "The link may be old or mistyped."),
        (405, "This link cannot be opened directly", "Use the buttons in the app instead."),
        (500, "Something went wrong here", "The problem was written to the server log. Please try again."),
    ):
        def page(_e, code=code, title=title, text=text):
            return render_template("message.html", title=title, text=text), code

        app.register_error_handler(code, page)


def csrf_token() -> str:
    return session.setdefault("csrf", secrets.token_urlsafe(24))


@bp.before_app_request
def prepare():
    if request.endpoint == "static":
        return
    g.user = db.user(session.get("uid"))
    if request.method == "POST" and request.endpoint != "web.unsubscribe":  # that link carries its own signed token
        if not hmac.compare_digest(request.form.get("csrf", ""), session.get("csrf", "-")):
            abort(400)


def signed_in(view):
    @wraps(view)
    def inner(*args, **kwargs):
        if g.user is None:
            session.pop("uid", None)
            return redirect(url_for("web.index"))
        if db.token_of(g.user) is None:
            return reconnect()
        try:
            return view(*args, **kwargs)
        except AccessEnded:
            db.update_user(g.user["id"], token=None)
            return reconnect()
        except GitHubError as e:
            return render_template("message.html", title="GitHub could not be read", text=f"{e}. Please try again in a few minutes."), 503

    return inner


def reconnect():
    return render_template("message.html", title="Connect GitHub again", text="Your GitHub access has ended. Your settings are kept.", connect=True), 403


@bp.get("/")
def index():
    if g.user is not None:
        return redirect(url_for("web.dashboard"))
    return render_template("index.html")


@bp.get("/login")
def login():
    config = current_app.config
    session["tz"] = request.args.get("tz", "") if request.args.get("tz") in ZONES else "UTC"
    if config["DEMO"]:
        return sign_in(digest.client("").profile(), "demo")
    if not config["GITHUB_READY"]:
        return render_template("message.html", title="Setup is not finished", text="The owner of this site has to add GITHUB_CLIENT_ID and GITHUB_CLIENT_SECRET. The README explains how."), 503
    session["state"] = secrets.token_urlsafe(24)
    session["verifier"] = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(session["verifier"].encode()).digest()).rstrip(b"=").decode()
    return redirect(f"{LOGIN}/authorize?" + urlencode({
        "client_id": config["GITHUB_CLIENT_ID"], "redirect_uri": f"{config['BASE_URL']}/github/callback",
        "scope": "read:user user:email", "state": session["state"], "code_challenge": challenge, "code_challenge_method": "S256",
    }))


@bp.get("/github/callback")
def github_callback():
    state, verifier = session.pop("state", ""), session.pop("verifier", "")
    if not state or not hmac.compare_digest(request.args.get("state", ""), state):
        return render_template("message.html", title="Sign-in did not finish", text="The sign-in link was old or came from somewhere else. Please start again.", connect=True), 400
    if request.args.get("error") or not request.args.get("code"):
        return render_template("message.html", title="GitHub was not connected", text="You cancelled, or GitHub refused the request. Nothing was saved.", connect=True), 400
    try:
        token = exchange_code(current_app.config, request.args["code"], verifier)
        profile = digest.client(token).profile()
    except GitHubError as e:
        return render_template("message.html", title="Sign-in did not finish", text=f"{e}. Please try again.", connect=True), 502
    return sign_in(profile, token)


def sign_in(profile: dict, token: str):
    tz = session.get("tz", "UTC")
    known = db.user(profile["id"]) is not None
    db.save_user(profile, token, list(KINDS), tz)
    session.clear()
    session.permanent = True
    session["uid"] = profile["id"]
    return redirect(url_for("web.dashboard" if known else "web.settings"))


@bp.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("web.index"))


@bp.get("/dashboard")
@signed_in
def dashboard():
    everyone, chosen = digest.watched(digest.client(db.token_of(g.user)), g.user)
    feed = collect(digest.client(db.token_of(g.user)), [p["login"] for p in chosen])
    kind = request.args.get("kind", "") if request.args.get("kind") in KINDS else ""
    person = request.args.get("person", "")
    shown = [x for x in feed.items if (not kind or x["kind"] == kind) and (not person or x["actor"].lower() == person.lower())]
    zone = ZoneInfo(g.user["tz"])
    days: dict[str, list[dict]] = {}
    for item in shown:
        day = datetime.fromisoformat(item["at"].replace("Z", "+00:00")).astimezone(zone).strftime("%A, %d %B")
        days.setdefault(day, []).append(item)
    return render_template(
        "dashboard.html", days=[(d, combine(items)) for d, items in days.items()], everyone=everyone, chosen=chosen, kinds=KINDS,
        kind=kind, person=person, muted={m.lower() for m in json.loads(g.user["muted"])}, feed=feed, limit=current_app.config["FOLLOW_LIMIT"],
        next_at=when(next_slot(g.user, time.time())),
    )


def when(slot: int | None) -> str:
    return datetime.fromtimestamp(slot, ZoneInfo(g.user["tz"])).strftime("%A, %d %B at %H:%M") if slot else ""


@bp.post("/mute")
@signed_in
def mute():
    login = request.form.get("login", "")[:60]
    muted = json.loads(g.user["muted"])
    rest = [m for m in muted if m.lower() != login.lower()]
    if request.form.get("on") == "1" and login:
        rest.append(login)
    db.update_user(g.user["id"], muted=json.dumps(rest[-1000:]))
    flash(f"{login} is {'muted' if len(rest) > len(muted) else 'shown again'}.")
    return redirect(url_for("web.dashboard"))


@bp.route("/settings", methods=["GET", "POST"])
@signed_in
def settings():
    emails = digest.client(db.token_of(g.user)).emails()
    errors: list[str] = []
    if request.method == "POST":
        f = request.form
        kinds = [k for k in KINDS if k in f.getlist("kinds")]
        number = lambda name, top: int(f[name]) if f.get(name, "").isdigit() and int(f[name]) <= top else None
        frequency, hour, weekday = f.get("frequency"), number("hour", 23), number("weekday", 6)
        if frequency not in {"off", "daily", "weekly"} or hour is None or weekday is None or f.get("tz") not in ZONES:
            errors.append("Choose how often, which hour and which time zone.")
        if frequency != "off" and f.get("email") not in emails:
            errors.append("Choose one of your verified GitHub email addresses.")
        if not kinds:
            errors.append("Choose at least one type of activity.")
        if not errors:
            db.update_user(
                g.user["id"], frequency=frequency, hour=hour, weekday=weekday, tz=f["tz"], kinds=json.dumps(kinds),
                email=f.get("email") if f.get("email") in emails else None, settings_at=int(time.time()),
            )
            g.user = db.user(g.user["id"])
            flash(f"Saved. Your next digest is on {when(next_slot(g.user, time.time()))}." if frequency != "off" else "Saved. You will not get digest emails.")
            return redirect(url_for("web.settings"))
    history = db.get().execute("SELECT * FROM deliveries WHERE user_id = ? ORDER BY slot DESC LIMIT 7", (g.user["id"],)).fetchall()
    return render_template(
        "settings.html", emails=emails, errors=errors, kinds=KINDS, chosen=set(json.loads(g.user["kinds"])), zones=ZONES, weekdays=WEEKDAYS,
        next_at=when(next_slot(g.user, time.time())), live=mailer.is_live(current_app.config), history=[(when(h["slot"]), h) for h in history],
    ), 400 if errors else 200


def sample_digest():
    now = time.time()
    span = SPAN["weekly" if g.user["frequency"] == "weekly" else "daily"]
    return digest.build(g.user, now - span, now, skip_sent=False, sample=True)


@bp.get("/preview")
@signed_in
def preview():
    r = Response(sample_digest().html, mimetype="text/html")
    r.headers["Content-Security-Policy"] = "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'; frame-ancestors 'self'"
    return r


@bp.post("/send-sample")
@signed_in
def send_sample():
    now = int(time.time())
    if not g.user["email"]:
        flash("Save an email address first.")
    elif now - g.user["last_sample_at"] < SAMPLE_WAIT:
        flash("A sample was sent a moment ago. Wait five minutes before the next one.")
    else:
        d = sample_digest()
        db.update_user(g.user["id"], last_sample_at=now)
        try:
            mailer.send(current_app.config, mailer.compose(current_app.config, g.user["email"], d.subject, d.text, d.html, digest.unsubscribe_url(g.user["id"])))
            flash(f"Sample sent to {g.user['email']}." if mailer.is_live(current_app.config) else "Email sending is not set up, so the sample was saved as a file in the outbox folder.")
        except mailer.MailError as e:
            flash(f"The sample was not sent. {e}.")
    return redirect(url_for("web.settings"))


@bp.route("/unsubscribe/<token>", methods=["GET", "POST"])
def unsubscribe(token: str):
    user_id = digest.read_unsubscribe(token)
    row = db.user(user_id)
    if row is None:
        return render_template("message.html", title="This link no longer works", text="The account may already be deleted. You will not get more emails."), 404
    if request.method == "POST":
        db.update_user(row["id"], frequency="off")
        return render_template("message.html", title="You are unsubscribed", text="You will not get digest emails. You can turn them on again in settings.")
    return render_template("unsubscribe.html", login=row["login"])


@bp.post("/delete-account")
def delete_account():
    if g.user is None:
        return redirect(url_for("web.index"))
    token = db.token_of(g.user)
    removed = True if current_app.config["DEMO"] else revoke(current_app.config, token) if token else False
    db.delete_user(g.user["id"])
    session.clear()
    text = "Your settings, history and GitHub token were deleted here." + ("" if removed else " To remove the app from GitHub too, open GitHub settings, then Applications.")
    return render_template("message.html", title="Your account is deleted", text=text)


@bp.get("/healthz")
def healthz():
    db.get().execute("SELECT 1")
    return {"ok": True}
