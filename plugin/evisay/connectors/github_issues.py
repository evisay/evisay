"""GitHub issues connector over REST. Keys are `owner/repo#n` with owner and repo lower-cased; the repository always
comes from the key. Auth, error rules and the GraphQL call live in `evisay.vendors.github.GitHubAPI`."""
from __future__ import annotations

import re
from datetime import datetime, timezone
from urllib.parse import urljoin, urlsplit

import httpx

from evisay.connectors.base import Issue, IssueSummary
from evisay.errors import Invalid, NotFound, Unavailable
from evisay.trackers.github_keys import web_host
from evisay.vendors.github import GitHubAPI, api_base

KEY = re.compile(r"^([A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9_.-]+)#([0-9]{1,9})$")
_URL_TAIL = r"[^\s)\]\"'<>]+"
ATTACHMENT = re.compile(
    rf"https://github\.com/user-attachments/(?:assets|files)/{_URL_TAIL}"
    rf"|https://github\.com/[^/\s]+/[^/\s]+/(?:assets|files)/{_URL_TAIL}"
    rf"|https://user-images\.githubusercontent\.com/{_URL_TAIL}")
REPO_URL = re.compile(r"/repos/([^/]+/[^/]+)$")
HTML_URL = re.compile(r"^https?://[^/]+/([^/]+/[^/]+)/(?:issues|pull)/[0-9]+")
REASONS = {"completed": "completed", "not_planned": "not planned", "duplicate": "duplicate"}

LINKED_QUERY = """query($owner: String!, $name: String!, $number: Int!) {
  repository(owner: $owner, name: $name) {
    issue(number: $number) {
      closedByPullRequestsReferences(first: 50, includeClosedPrs: true) {
        nodes { number url repository { nameWithOwner } }
      }
      linkedBranches(first: 50) {
        nodes { ref { name repository { nameWithOwner } } }
      }
    }
  }
}"""


def _split(key: str) -> tuple[str, int]:
    """`Acme/Notes#5` -> (`acme/notes`, 5)."""
    m = KEY.match(str(key).strip())
    if not m:
        raise Invalid(f"{key!r} is not a GitHub issue key (expected owner/repo#123)")
    return m.group(1).lower(), int(m.group(2))


def _item_key(item: dict) -> str | None:
    """The canonical key of an issue object as GitHub returns it (its repository is named in one of three places)."""
    repo = (item.get("repository") or {}).get("full_name")
    if not repo:
        m = REPO_URL.search(str(item.get("repository_url") or ""))
        repo = m.group(1) if m else None
    if not repo:
        m = HTML_URL.match(str(item.get("html_url") or ""))
        repo = m.group(1) if m else None
    number = item.get("number")
    return f"{repo.lower()}#{int(number)}" if repo and number else None


class GitHubIssuesConnector:
    def __init__(self, base_url: str | None, token: str, default_repo: str | None = None, repos=(),
                 bugs: dict | None = None, token_alias: str | None = "github",
                 transport: httpx.BaseTransport | None = None):
        self.default_repo = (default_repo or "").strip().lower() or None
        self.repos = [str(r).strip().lower() for r in repos or () if str(r).strip()]
        self.bugs = {k: v for k, v in (bugs or {}).items() if v}
        self.token_alias = token_alias
        self.host = web_host(base_url)
        self.api = GitHubAPI(token, "", api_base(self.host), transport=transport)
        self.warnings: list[str] = []

    # --- requests ---------------------------------------------------------------------------------

    def _get(self, path: str, allow: tuple[int, ...] = (), **params) -> httpx.Response:
        """GET a path; statuses in `allow` come back as responses. A rate limit is told apart from other 403s."""
        response = self.api._send("GET", path, allow=(*allow, 403, 429), params=params or None)
        code = response.status_code
        if code in (403, 429) and (response.headers.get("x-ratelimit-remaining") == "0"
                                   or "retry-after" in response.headers):
            raise Unavailable(f"GitHub rate limit reached; try again after {_retry_after(response)}")
        if code >= 400 and code not in allow:
            raise Unavailable(f"GitHub returned HTTP {code} for GET {response.request.url.path}")
        return response

    def _pages(self, path: str, allow: tuple[int, ...] = (404,), **params):
        """Every item of a paged list; a status in `allow` on a page ends the list (an endpoint this host lacks)."""
        url, params = path, {"per_page": 100, **params}
        requested: set[str] = set()
        while url:
            response = self._get(url, allow=allow, **params)
            if response.status_code >= 400:
                return
            yield from response.json()
            url = response.links.get("next", {}).get("url")
            params = {}
            if url:
                url = self._on_api(url)
                if url is None:
                    raise Unavailable("GitHub returned a paging link to another host")
                if url in requested:
                    raise Unavailable("GitHub paging did not end")
                requested.add(url)

    # --- reading ----------------------------------------------------------------------------------

    def _issue(self, path: str, n: int) -> dict:
        response = self._get(f"repos/{path}/issues/{n}", allow=(301, 404, 410))
        code = response.status_code
        if code == 301:
            raise Invalid(f"{path}#{n} was transferred to {self._moved_to(response)}")
        if code == 404:
            raise NotFound(f"issue {path}#{n} not found in GitHub (or the token cannot see it)")
        if code == 410:
            raise NotFound(f"issue {path}#{n} was deleted")
        raw = response.json()
        if raw.get("pull_request") is not None:
            raise Invalid(f"{path}#{n} is a pull request, not an issue; pull requests go to the PR check")
        return raw

    def _on_api(self, url: str) -> str | None:
        """The absolute form of a URL the API named, or None when it is not under the API base (httpx would send the
        token to any absolute URL, so nothing else is requested)."""
        absolute = urljoin(self.api.api + "/", url)
        return absolute if absolute.startswith(self.api.api + "/") else None

    def _moved_to(self, response: httpx.Response) -> str:
        """Where a transferred issue lives now: its page when the new location can be read, else the Location header.
        The location is requested only on the API host (the token goes nowhere else) and never followed further."""
        location = urljoin(self.api.api + "/", response.headers.get("location") or "")
        if self._on_api(location):
            moved = self._get(location, allow=(301, 404, 410))
            if moved.status_code == 200:
                try:
                    return moved.json().get("html_url") or location
                except ValueError:
                    pass
        return location

    def fetch_issue(self, key: str) -> Issue:
        self.warnings = []
        path, n = _split(key)
        raw = self._issue(path, n)
        base = f"repos/{path}/issues/{n}"
        comments = [{"author": (c.get("user") or {}).get("login") or "unknown", "created": c.get("created_at"),
                     "text": c.get("body") or ""} for c in self._pages(f"{base}/comments", allow=())]
        links = self._links(base)
        attachments = _attachments([raw.get("body") or "", *(c["text"] for c in comments)])
        milestone = (raw.get("milestone") or {}).get("title")
        return Issue(f"{path}#{n}", raw.get("title") or "", raw.get("body") or "", _status(raw), milestone,
                     [milestone] if milestone else [], comments, links, attachments, raw.get("html_url") or "", raw)

    def _links(self, base: str) -> list[dict]:
        found: list[dict] = []

        def add(kind: str, item: dict):
            key = _item_key(item)
            if key and {"type": kind, "key": key} not in found:
                found.append({"type": kind, "key": key})

        parent = self._get(f"{base}/parent", allow=(404,))
        if parent.status_code == 200 and isinstance(parent.json(), dict):
            add("parent", parent.json())
        for kind, suffix in (("sub-issue", "sub_issues"), ("blocked by", "dependencies/blocked_by"),
                             ("blocks", "dependencies/blocking")):
            for item in self._pages(f"{base}/{suffix}"):
                add(kind, item)
        for event in self._pages(f"{base}/timeline", allow=()):
            issue = (event.get("source") or {}).get("issue") if event.get("event") == "cross-referenced" else None
            if issue and "pull_request" not in issue:
                add("mentioned in", issue)
        return found

    def search(self, query: str, limit: int = 20) -> list[IssueSummary]:
        self.warnings = []
        query = query.strip()
        limit = max(1, int(limit))
        out: dict[str, IssueSummary] = {}
        if re.fullmatch(r"[0-9]+", query) and self.default_repo:
            try:
                raw = self._issue(self.default_repo, int(query))
                out[f"{self.default_repo}#{int(query)}"] = IssueSummary(f"{self.default_repo}#{int(query)}",
                                                                         raw.get("title") or "")
            except (NotFound, Invalid):
                pass
        scoped = re.search(r"(?:^|\s)-?(?:repo|org|user):", query, re.I)
        repos = list(dict.fromkeys([r for r in [self.default_repo, *self.repos] if r]))
        if not scoped and not repos:
            raise Invalid("set tracker.default_repo")
        parts = [query] if query else []
        if not re.search(r"(?:^|\s)is:issue(?:\s|$)", query, re.I):
            parts.append("is:issue")
        if not scoped:
            parts += [f"repo:{r}" for r in repos]
        response = self._get("search/issues", allow=(422,), q=" ".join(parts), per_page=min(limit, 100))
        if response.status_code == 422:
            raise Invalid("GitHub refused the search: the token cannot see one of "
                          f"{', '.join(repos) or 'the repositories in the query'}, or the query is malformed")
        for item in response.json().get("items") or []:
            key = _item_key(item)
            if key and "pull_request" not in item:
                out.setdefault(key, IssueSummary(key, item.get("title") or ""))
        return list(out.values())[:limit]

    # --- branches and pull requests ----------------------------------------------------------------

    def field_changes(self, key: str) -> list[dict]:
        return []

    def linked_changes(self, key: str) -> list[dict]:
        """Pull requests that mention or close the issue, and the branches linked to it."""
        self.warnings = []
        path, n = _split(key)
        out: list[dict] = []
        seen: set[tuple] = set()

        def add(kind: str, repo: str, ref, url: str):
            if repo and ref and (kind, repo.lower(), ref) not in seen:
                seen.add((kind, repo.lower(), ref))
                out.append({"kind": kind, "repo": repo, "ref": ref, "url": url, "found_by": "tracker_link"})

        for event in self._pages(f"repos/{path}/issues/{n}/timeline", allow=()):
            issue = (event.get("source") or {}).get("issue") if event.get("event") == "cross-referenced" else None
            if issue and "pull_request" in issue:
                add("pr", (issue.get("repository") or {}).get("full_name") or "", issue.get("number"),
                    issue.get("html_url") or "")
        owner, name = path.split("/")
        try:
            data = self.api.graphql(LINKED_QUERY, {"owner": owner, "name": name, "number": n})
        except Unavailable as exc:
            self.warnings.append(f"linked branches could not be read (GraphQL): {exc}")
            return out
        issue = ((data.get("repository") or {}).get("issue")) or {}
        for pr in (issue.get("closedByPullRequestsReferences") or {}).get("nodes") or []:
            add("pr", (pr.get("repository") or {}).get("nameWithOwner") or "", pr.get("number"), pr.get("url") or "")
        for node in (issue.get("linkedBranches") or {}).get("nodes") or []:
            ref = node.get("ref") or {}
            repo = (ref.get("repository") or {}).get("nameWithOwner") or ""
            add("branch", repo, ref.get("name"), f"https://{self.host}/{repo}/tree/{ref.get('name')}")
        return out


def _status(raw: dict) -> str | None:
    if raw.get("state") == "closed":
        reason = REASONS.get(raw.get("state_reason") or "")
        return f"Closed ({reason})" if reason else "Closed"
    custom = raw.get("status")
    name = custom.get("name") if isinstance(custom, dict) else None
    return f"Open · {name}" if name else "Open"


def _attachments(texts: list[str]) -> list[dict]:
    found: dict[str, dict] = {}
    for text in texts:
        for url in ATTACHMENT.findall(text):
            url = url.rstrip(".,;:")
            name = urlsplit(url).path.rstrip("/").rsplit("/", 1)[-1]
            found.setdefault(url, {"name": name, "url": url})
    return list(found.values())


def _retry_after(response: httpx.Response) -> str:
    if response.headers.get("retry-after"):
        return f"{response.headers['retry-after']} seconds"
    try:
        reset = datetime.fromtimestamp(int(response.headers["x-ratelimit-reset"]), timezone.utc)
        return reset.strftime("%Y-%m-%d %H:%M UTC")
    except (KeyError, ValueError, OverflowError, OSError):
        return "a while"
