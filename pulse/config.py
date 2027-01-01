"""All settings come from environment variables (or a .env file). See .env.example."""
import os
import secrets
from datetime import timedelta
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent


class ConfigError(RuntimeError):
    """A setting is missing or wrong. The message tells the owner what to do."""


def _flag(env, name: str) -> bool:
    return env.get(name, "").strip().lower() in {"1", "true", "yes", "on"}


def _number(env, name: str, default: int, low: int, high: int) -> int:
    raw = env.get(name, "").strip()
    if not raw:
        return default
    if not raw.isdigit() or not low <= int(raw) <= high:
        raise ConfigError(f"{name} must be a number from {low} to {high}.")
    return int(raw)


def load_config(overrides: dict | None = None) -> dict:
    if overrides is None:
        load_dotenv(ROOT / ".env")
        env = os.environ
    else:
        env = overrides  # tests pass their own settings and never read .env
    demo = _flag(env, "PULSE_DEMO")
    secret = env.get("FLASK_SECRET_KEY", "").strip()
    if not secret or secret.startswith("YOUR_"):
        if not demo:
            raise ConfigError(
                "FLASK_SECRET_KEY is not set. Make one with\n"
                "  python -c \"import secrets; print(secrets.token_hex(32))\"\n"
                "and put it in your .env file. To look around without any setup, set PULSE_DEMO=1."
            )
        secret = secrets.token_hex(32)
    if len(secret) < 16:
        raise ConfigError("FLASK_SECRET_KEY is too short. Use at least 16 characters.")
    base = env.get("BASE_URL", "http://127.0.0.1:5000").strip().rstrip("/")
    if not base.startswith(("http://", "https://")):
        raise ConfigError("BASE_URL must start with http:// or https://.")
    client_id = env.get("GITHUB_CLIENT_ID", "").strip()
    client_secret = env.get("GITHUB_CLIENT_SECRET", "").strip()
    default_db = ROOT / "instance" / ("demo.db" if demo else "pulse.db")
    return {
        "SECRET_KEY": secret,
        "DEMO": demo,
        "BASE_URL": base,
        "TRUST_PROXY": _flag(env, "TRUST_PROXY"),
        "GITHUB_CLIENT_ID": client_id,
        "GITHUB_CLIENT_SECRET": client_secret,
        "GITHUB_READY": bool(client_id and client_secret and not client_id.startswith("YOUR_")),
        "DATABASE": env.get("DATABASE_PATH") or str(default_db),
        "OUTBOX": env.get("OUTBOX_PATH") or str(ROOT / "instance" / "outbox"),
        "FOLLOW_LIMIT": _number(env, "FOLLOW_LIMIT", 100, 1, 500),
        # Demo mode never sends real mail, even if mail settings exist.
        "SMTP_HOST": "" if demo else env.get("SMTP_HOST", "").strip(),
        "SMTP_PORT": _number(env, "SMTP_PORT", 587, 1, 65535),
        "SMTP_USER": env.get("SMTP_USER", "").strip(),
        "SMTP_PASSWORD": env.get("SMTP_PASSWORD", ""),
        "MAIL_FROM": env.get("MAIL_FROM", "").strip() or "GitHub Pulse <pulse@localhost>",
        "SESSION_COOKIE_NAME": "pulse",
        "SESSION_COOKIE_HTTPONLY": True,
        "SESSION_COOKIE_SAMESITE": "Lax",
        "SESSION_COOKIE_SECURE": base.startswith("https://"),
        "PERMANENT_SESSION_LIFETIME": timedelta(days=30),
        "MAX_CONTENT_LENGTH": 200_000,
        "TESTING": _flag(env, "TESTING"),
    }
