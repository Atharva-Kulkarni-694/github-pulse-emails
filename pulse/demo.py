"""Made-up people and events, shaped like GitHub's answers. Used only when PULSE_DEMO=1."""
import time

from .feed import iso

PEOPLE = ["mira-codes", "dev-arjun", "lena-builds", "tomasz-k", "octo-nia", "sam-writes-rust"]
_PLAN = [  # person, hours ago, type, repository, payload
    ("mira-codes", 1, "PushEvent", "mira-codes/tiny-router", {"ref": "refs/heads/main"}),
    ("mira-codes", 2, "PushEvent", "mira-codes/tiny-router", {"ref": "refs/heads/main"}),
    ("mira-codes", 5, "ReleaseEvent", "mira-codes/tiny-router", {"action": "published", "release": {"tag_name": "v2.1.0"}}),
    ("dev-arjun", 3, "PullRequestEvent", "openmaps/tiles", {"action": "opened", "number": 412, "pull_request": {"number": 412}}),
    ("dev-arjun", 9, "PullRequestReviewEvent", "openmaps/tiles", {"action": "created", "pull_request": {"number": 409}}),
    ("dev-arjun", 30, "WatchEvent", "lena-builds/paper-charts", {"action": "started"}),
    ("lena-builds", 4, "IssuesEvent", "lena-builds/paper-charts", {"action": "closed", "issue": {"number": 88, "title": "Axis labels overlap on phones"}}),
    ("lena-builds", 6, "PushEvent", "lena-builds/paper-charts", {"ref": "refs/heads/mobile-labels"}),
    ("lena-builds", 27, "IssueCommentEvent", "openmaps/tiles", {"action": "created", "issue": {"number": 377, "title": "Night theme for map tiles"}}),
    ("tomasz-k", 8, "CreateEvent", "tomasz-k/home-sensors", {"ref_type": "repository"}),
    ("tomasz-k", 7, "PushEvent", "tomasz-k/home-sensors", {"ref": "refs/heads/main"}),
    ("tomasz-k", 52, "ForkEvent", "mira-codes/tiny-router", {"action": "forked"}),
    ("octo-nia", 11, "PullRequestEvent", "mira-codes/tiny-router", {"action": "merged", "number": 57, "pull_request": {"number": 57}}),
    ("octo-nia", 12, "WatchEvent", "tomasz-k/home-sensors", {"action": "started"}),
    ("octo-nia", 75, "PushEvent", "octo-nia/dotfiles", {"ref": "refs/heads/main"}),
]


class DemoGitHub:
    def profile(self) -> dict:
        return {"id": 1, "login": "demo-user", "avatar_url": ""}

    def emails(self) -> list[str]:
        return ["demo@example.com", "work@example.com"]

    def following(self) -> list[dict]:
        return [{"login": p, "avatar_url": ""} for p in PEOPLE]

    def events(self, login: str, since: str, etag: str = ""):
        start = time.time()
        return [
            {"id": f"demo-{i}", "type": kind, "actor": {"login": who}, "repo": {"name": repo}, "payload": payload, "created_at": iso(start - hours * 3600)}
            for i, (who, hours, kind, repo, payload) in enumerate(_PLAN) if who == login
        ], ""
