"""Turns raw GitHub events into short items people can read."""
from urllib.parse import quote

KINDS = {
    "code": "Code pushes",
    "pulls": "Pull requests and reviews",
    "issues": "Issues and comments",
    "releases": "Releases and tags",
    "repos": "New repositories and forks",
    "stars": "Stars",
}
GITHUB = "https://github.com"


def _ref(payload: dict) -> str:
    return (payload.get("ref") or "").removeprefix("refs/heads/")


def read_event(event: dict) -> dict | None:
    """Returns None for events that are noise, such as label changes and deleted branches."""
    p = event.get("payload") or {}
    repo = (event.get("repo") or {}).get("name") or ""
    actor = (event.get("actor") or {}).get("login") or ""
    at = event.get("created_at") or ""
    if not (repo and actor and at and event.get("id")):
        return None
    home = f"{GITHUB}/{quote(repo)}"
    action = p.get("action") or ""
    kind = event.get("type")
    out: tuple[str, str, str, str] | None = None  # group, verb, detail, link

    if kind == "PushEvent":
        # GitHub stopped sending commit lists in October 2025, so there is no count to show.
        branch = _ref(p)
        link = f"{home}/commits/{quote(branch)}" if branch else home
        if p.get("before") and p.get("head") and set(p["before"]) != {"0"}:
            link = f"{home}/compare/{p['before'][:12]}...{p['head'][:12]}"
        out = ("code", "pushed to", branch, link)
    elif kind == "PullRequestEvent":
        pr = p.get("pull_request") or {}
        number = p.get("number") or pr.get("number")
        if action == "closed" and pr.get("merged"):
            action = "merged"
        if action in {"opened", "closed", "reopened", "merged"} and number:
            out = ("pulls", f"{action} a pull request in", f"#{number} {pr.get('title') or ''}".strip(), f"{home}/pull/{number}")
    elif kind == "PullRequestReviewEvent":
        pr = p.get("pull_request") or {}
        if action != "dismissed" and pr.get("number"):
            out = ("pulls", "reviewed a pull request in", f"#{pr['number']} {pr.get('title') or ''}".strip(), f"{home}/pull/{pr['number']}")
    elif kind in {"IssuesEvent", "IssueCommentEvent"}:
        issue = p.get("issue") or {}
        number = issue.get("number")
        detail = f"#{number} {issue.get('title') or ''}".strip()
        if kind == "IssueCommentEvent" and number:
            out = ("issues", "commented in", detail, f"{home}/issues/{number}")
        elif action in {"opened", "closed", "reopened"} and number:
            out = ("issues", f"{action} an issue in", detail, f"{home}/issues/{number}")
    elif kind == "ReleaseEvent" and action == "published":
        tag = (p.get("release") or {}).get("tag_name") or ""
        out = ("releases", "released", tag, f"{home}/releases/tag/{quote(tag, safe='')}" if tag else f"{home}/releases")
    elif kind == "CreateEvent" and p.get("ref_type") == "repository":
        out = ("repos", "created", "", home)
    elif kind == "CreateEvent" and p.get("ref_type") == "tag":
        out = ("releases", "tagged", p.get("ref") or "", f"{home}/releases/tag/{quote(p.get('ref') or '', safe='')}")
    elif kind == "ForkEvent":
        out = ("repos", "forked", "", home)
    elif kind == "PublicEvent":
        out = ("repos", "made public", "", home)
    elif kind == "WatchEvent":
        out = ("stars", "starred", "", home)
    if out is None:
        return None
    group, verb, detail, link = out
    return {
        "id": str(event["id"]), "at": at, "actor": actor, "avatar": (event.get("actor") or {}).get("avatar_url") or "",
        "repo": repo, "kind": group, "verb": verb, "detail": detail[:140], "link": link,
    }


def combine(items: list[dict]) -> list[dict]:
    """Joins repeats by the same person: 5 pushes to one branch become one line."""
    lines: dict[tuple, dict] = {}
    for item in items:
        key = (item["actor"], item["verb"], item["repo"], item["detail"])
        if key in lines:
            lines[key]["times"] += 1
        else:
            lines[key] = {**item, "times": 1}
    for line in lines.values():
        if line["times"] > 1 and line["kind"] == "code":  # one link that covers every push
            line["link"] = f"{GITHUB}/{quote(line['repo'])}/commits/{quote(line['detail'])}".rstrip("/")
    return list(lines.values())
