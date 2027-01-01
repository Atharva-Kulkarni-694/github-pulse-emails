# GitHub Pulse Emails, explained simply

## The project in one line

This app sends you **one short email** about what the developers you follow did on GitHub.

---

## The problem

GitHub is a website where developers keep and share their code. You can follow other developers there, like you follow people on Instagram.

Say you follow 50 developers. Every day they write code, fix problems and launch new things. To keep up, you must open GitHub, scroll a lot, and remember what you already saw.

Most people stop checking. Then they miss useful things, such as a new version of a tool they use.

---

## The solution

Think of a newspaper. You do not visit every place in the city to get the news. Someone collects it and brings one paper to your door.

This app is that newspaper for GitHub.

```
People you follow  →  App collects their activity  →  Removes the noise  →  One email to you
```

---

## Example email

> **7 updates from 3 people**
>
> **mira-codes**
> - pushed 4 times to tiny-router
> - released tiny-router v2.1.0
>
> **dev-arjun**
> - opened a pull request in openmaps/tiles
>
> **lena-builds**
> - starred home-sensors

These names are made up. In a real email, each project name is a link.

---

## Who is it for?

- Students who want to learn from good developers
- Developers who use open-source tools
- Team leads who want a quick view of public work

---

## The features

### 1. Sign in with GitHub

You press one button and allow access. You never give this app your GitHub password.

The app can read your profile, your verified emails and who you follow. It **cannot** see private code or change anything.

### 2. Digest email

A digest is a short summary. You choose:

- every day, or once a week
- the day and the hour
- your time zone
- which of your verified emails gets it

If nothing happened, no email is sent.

### 3. Choose what you want to see

Turn each type on or off:

| Type | What it means |
| --- | --- |
| Code pushes | Someone uploaded new code |
| Pull requests and reviews | Someone asked to add a change, or checked one |
| Issues and comments | Someone reported or discussed a problem |
| Releases and tags | A new version came out |
| New repositories and forks | A new project, or a copy of one |
| Stars | Someone liked a project |

### 4. Mute people

Some people are very active. Mute them and they leave your email and activity page. You still follow them on GitHub.

### 5. Less noise

Five pushes to the same place become one line: "pushed 5 times". Small events, such as label changes, are left out.

### 6. Activity page

See the last 8 days on one page. Filter by type or by person.

### 7. Preview and sample

See how your email will look before it is sent. You can also send yourself a sample.

### 8. Easy to leave

- Stop emails from a link in every email. No sign-in needed.
- Delete your account, and the app deletes your settings, history and GitHub access key.

### 9. Demo mode

Try the whole app with made-up people. You need no GitHub keys, and no real email is sent.

---

## How does it work inside?

The app has two parts that run side by side.

Think of a restaurant:

- **The website** is the waiter. It takes your order, which is your settings.
- **The worker** is the cook. It watches the clock and prepares your email on time.

Every minute, the worker does this:

1. **Check the clock.** Whose email is due now?
2. **Collect.** Ask GitHub what those people did.
3. **Clean.** Remove muted people, unwanted types and things already sent.
4. **Join.** Turn repeats into one line.
5. **Send** the email and remember what was sent.

### What if something goes wrong?

| Problem | What the app does |
| --- | --- |
| GitHub does not answer | Waits, then tries again, up to 4 times in total |
| The mail server fails | Waits, then tries again |
| One person cannot be read | After the last try, sends the rest and says who is missing |
| You removed GitHub access | Sends one email asking you to connect again |
| Two workers run together | Only one of them sends your email |

### Why is it fast?

The app remembers GitHub's answers for 5 minutes. After that, it first asks GitHub, "Has anything changed?" If not, it uses what it already has.

---

## How does it keep you safe?

- **Your access key is locked.** GitHub gives the app a key, called a token. It is encrypted before it is saved.
- **No fake sign-ins.** The app checks a secret code to confirm the sign-in really started with you.
- **No fake forms.** Other websites cannot press buttons in your name.
- **No emails to strangers.** Email goes only to an address you verified on GitHub.

---

## What changed from the old version?

| Before | Now |
| --- | --- |
| Promised emails, but had no email feature | Sends real digest emails |
| Showed "pushed 0 commit(s)" | Shows correct lines |
| Crashed when GitHub's limit was reached | Shows a clear message |
| Access key could be read in the browser cookie | Key is encrypted on the server |
| Read only 10 people | Reads 100 by default, and you can change it |
| No tests | 48 tests |

---

## How to try it

1. Install Python 3.11 or newer.
2. Unzip the project and open a terminal in its folder.
3. Run `pip install -r requirements.txt`
4. Make a file named `.env` with this line: `PULSE_DEMO=1`
5. Run `flask run`
6. Open http://127.0.0.1:5000

For real use, you also need GitHub app keys and a mail server. The README shows each step.

---

## What is it built with?

| Part | Tool | Why |
| --- | --- | --- |
| Website | Python and Flask | Simple and easy to read |
| Pages | HTML and CSS | Light and quick to load |
| Saved data | SQLite | A small database in one file |
| GitHub data | GitHub API | The official way to read GitHub |
| Email | SMTP | The standard way to send mail |
| Locking the key | cryptography | A trusted security library |
| Testing | pytest | Checks that the app still works after changes |

---

## What it cannot do yet

- **No instant alerts.** It sends daily or weekly emails only.
- **No commit counts.** GitHub no longer shares them in this data.
- **Very active people:** GitHub keeps only their latest 300 events, so a weekly email may miss some.
- **One server only.** Many thousands of users would need a bigger database.
- **Not yet tried with** a real GitHub sign-in or a real mail service such as Gmail. Test both before launch.

---

## Easy words list

| Word | Meaning |
| --- | --- |
| Repository (repo) | A project folder on GitHub |
| Commit | One saved change to the code |
| Push | Uploading your saved changes |
| Pull request | Asking to add your change to a project |
| Issue | A reported problem or idea |
| Fork | Your own copy of someone's project |
| Star | A like or bookmark for a project |
| API | A way for one program to ask another for data |
| OAuth | Signing in through GitHub without sharing your password with this app |
| Token | A key that lets the app read your data |
| Digest | A short summary email |

---

## Explain it in 30 seconds

> Developers follow many people on GitHub, but nobody has time to check them all. My app collects what those people did, removes the noise, and sends one short email every day or week. You choose the time, the topics and the people. It reads only public activity, keeps your GitHub key encrypted, and you can stop the emails from any email.
