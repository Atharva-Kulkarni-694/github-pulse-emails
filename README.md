# GitHub Pulse Emails

One short email, every day or every week, about what the developers you follow did on GitHub.

## What it does

- **Digest emails.** Choose daily or weekly, the day, the hour, your time zone and your address.
- **Less noise.** Five pushes to one branch become one line. Pick activity types and mute busy people.
- **Activity page.** See the last 8 days and filter by type or person.
- **Preview.** See your email before it is sent, or send yourself a sample.
- **Easy to leave.** One click stops the emails. Another deletes the account and its data.

It reads public activity only. It cannot see private code or change anything on GitHub.

## Try it in two minutes

Needs Python 3.11 or newer. Demo mode uses made-up people and sends no real email.

```bash
python -m venv .venv
# Windows:      .venv\Scripts\activate
# macOS, Linux: source .venv/bin/activate
pip install -r requirements.txt
```

Make a file named `.env` with this one line:

```env
PULSE_DEMO=1
```

Then run `flask run` and open http://127.0.0.1:5000

## Use it for real

1. **Make a GitHub OAuth App.** On GitHub, open Settings, Developer settings, OAuth Apps, New OAuth App.
   - Homepage URL: `http://127.0.0.1:5000`
   - Authorization callback URL: `http://127.0.0.1:5000/github/callback`
2. **Fill in the settings.** Copy `.env.example` to `.env`. Add the secret key, client ID and client secret. Remove `PULSE_DEMO`.
3. **Add a mail server.** Fill in the `SMTP_` lines and `MAIL_FROM`. For Gmail, use `smtp.gmail.com`, port 587 and an app password. Until you do this, emails are saved in `instance/outbox`. You can open those files in a mail app.
4. **Start two programs**, each in its own terminal:

```bash
flask run       # the website
flask worker    # sends digests when they are due
```

If you prefer cron, run `flask send-digests` every 10 minutes in place of the worker.

## Put it online

You need a server with a disk that keeps its files, because the data is in SQLite. Serverless hosts such as Vercel do not fit.

```bash
docker compose up -d --build
```

- Set `BASE_URL` to your real `https://` address. Change the callback URL in the GitHub OAuth App to match.
- Put a proxy with HTTPS, such as Caddy or nginx, in front. Then set `TRUST_PROXY=1`.
- Back up the `data` volume and your `FLASK_SECRET_KEY`.

## How it works

```
pulse/github.py      asks GitHub, with time limits, retries and clear errors
pulse/events.py      turns events into short lines
pulse/feed.py        collects activity, with a shared cache
pulse/digest.py      builds one email
pulse/scheduler.py   decides what is due, sends it once, retries failures
pulse/mailer.py      sends by SMTP, or saves to a folder
pulse/db.py          SQLite; GitHub tokens are encrypted
pulse/web.py         pages and forms
pulse/demo.py        made-up data for demo mode
tests/               run with: pip install -r requirements-dev.txt && pytest
```

## Limits to know about

- GitHub no longer shares commit counts in this data, so emails say "pushed to", not "pushed 3 commits".
- Activity is read for the first 100 people who are not muted. Change this with `FOLLOW_LIMIT`.
- GitHub keeps at most 300 recent events per person. A very active person may lose some in a weekly digest.
- SQLite suits one server. Many thousands of users would need PostgreSQL and a job queue.

## Licence

The first version named the MIT licence but had no LICENSE file. The project owner should add one before sharing it.
