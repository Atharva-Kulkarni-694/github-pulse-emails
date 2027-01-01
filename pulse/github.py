"""Talks to GitHub. Every failure becomes one of four clear errors."""
import time

import requests

API = "https://api.github.com"
LOGIN = "https://github.com/login/oauth"


class GitHubError(Exception):
    """GitHub could not be reached or gave an answer we cannot use."""


class AccessEnded(GitHubError):
    """The user removed access, or the token is no longer valid."""


class RateLimited(GitHubError):
    def __init__(self, reset: int):
        super().__init__("GitHub's hourly limit was reached")
        self.reset = reset


class NotFound(GitHubError):
    pass


class GitHub:
    def __init__(self, token: str):
        self.headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "github-pulse-emails",
        }

    def _get(self, path: str, params: dict | None = None, etag: str = "") -> requests.Response:
        headers = {**self.headers, **({"If-None-Match": etag} if etag else {})}
        for attempt in range(3):
            try:
                r = requests.get(API + path, params=params, headers=headers, timeout=(5, 15))
            except requests.RequestException as e:
                if attempt == 2:
                    raise GitHubError("GitHub did not answer") from e
            else:
                if r.status_code < 500:
                    break
                if attempt == 2:
                    raise GitHubError(f"GitHub had a problem ({r.status_code})")
            time.sleep(0.5 * (attempt + 1))
        if r.status_code in (200, 304):
            return r
        if r.status_code == 401:
            raise AccessEnded("GitHub access has ended")
        if r.status_code == 404:
            raise NotFound(path)
        if r.status_code in (403, 429) and (r.headers.get("X-RateLimit-Remaining") == "0" or "Retry-After" in r.headers):
            wait = r.headers.get("Retry-After", "")
            reset = r.headers.get("X-RateLimit-Reset", "")
            raise RateLimited(int(time.time()) + int(wait) if wait.isdigit() else int(reset) if reset.isdigit() else int(time.time()) + 3600)
        raise GitHubError(f"GitHub refused the request ({r.status_code})")

    def _list(self, r: requests.Response) -> list[dict]:
        try:
            data = r.json()
        except ValueError as e:
            raise GitHubError("GitHub sent an answer that could not be read") from e
        if not isinstance(data, list):
            raise GitHubError("GitHub sent an unexpected answer")
        return data

    def profile(self) -> dict:
        data = self._get("/user").json()
        if not isinstance(data, dict) or not isinstance(data.get("id"), int):
            raise GitHubError("GitHub sent an unexpected answer")
        return data

    def emails(self) -> list[str]:
        """Verified addresses only, main one first, so mail never goes to a stranger."""
        good = [e for e in self._list(self._get("/user/emails", {"per_page": 100})) if e.get("verified")]
        good.sort(key=lambda e: not e.get("primary"))
        return [e["email"] for e in good if not e["email"].endswith("@users.noreply.github.com")]

    def following(self) -> list[dict]:
        people: list[dict] = []
        for page in range(1, 11):  # up to 1,000 people
            batch = self._list(self._get("/user/following", {"per_page": 100, "page": page}))
            people += [{"login": p["login"], "avatar_url": p.get("avatar_url") or ""} for p in batch]
            if len(batch) < 100:
                break
        return people

    def events(self, login: str, since: str, etag: str = "") -> tuple[list[dict] | None, str]:
        """Public events back to `since`. Returns (None, etag) when nothing has changed."""
        path = f"/users/{login}/events/public"
        try:
            r = self._get(path, {"per_page": 100}, etag)
        except NotFound:
            return [], ""
        if r.status_code == 304:
            return None, etag
        new_tag = r.headers.get("ETag", "")
        events = self._list(r)
        batch = events
        for page in (2, 3):  # GitHub keeps at most 300 events
            if len(batch) < 100 or (batch[-1].get("created_at") or "") < since:
                break
            batch = self._list(self._get(path, {"per_page": 100, "page": page}))
            events = events + batch
        return events, new_tag


def exchange_code(config, code: str, verifier: str) -> str:
    """Swaps the one-time code for a token."""
    try:
        r = requests.post(
            f"{LOGIN}/access_token",
            data={
                "client_id": config["GITHUB_CLIENT_ID"],
                "client_secret": config["GITHUB_CLIENT_SECRET"],
                "code": code,
                "redirect_uri": f"{config['BASE_URL']}/github/callback",
                "code_verifier": verifier,
            },
            headers={"Accept": "application/json"},
            timeout=(5, 15),
        )
        token = r.json().get("access_token")
    except (requests.RequestException, ValueError, AttributeError) as e:
        raise GitHubError("GitHub did not complete the sign-in") from e
    if not token:
        raise GitHubError("GitHub did not complete the sign-in")
    return token


def revoke(config, token: str) -> bool:
    """Removes this app from the user's GitHub account."""
    try:
        r = requests.delete(
            f"{API}/applications/{config['GITHUB_CLIENT_ID']}/grant",
            auth=(config["GITHUB_CLIENT_ID"], config["GITHUB_CLIENT_SECRET"]),
            json={"access_token": token},
            headers={"Accept": "application/vnd.github+json"},
            timeout=(5, 15),
        )
        return r.status_code in (204, 404)
    except requests.RequestException:
        return False
