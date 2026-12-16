"""GitHub issues connector over REST. Keys are `owner/repo#n` with owner and repo lower-cased; the repository always
comes from the key. Auth, error rules and the GraphQL call live in `evisay.vendors.github.GitHubAPI`."""
from __future__ import annotations

import re
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import httpx

from evisay.connectors.base import Issue, IssueSummary
from evisay.errors import Invalid, NotFound, PartiallyCreated, QAError, Unavailable
from evisay.trackers.github_keys import web_host
from evisay.vendors.github import GitHubAPI, api_base

KEY = re.compile(r"^([A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9_.-]+)#([0-9]{1,9})$")
REPO = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9_.-]+")
FIELD_NAMES = {"labels": "labels", "label": "labels", "milestone": "milestone", "assignees": "assignees",
               "assignee": "assignees", "type": "type"}
LINK_KINDS = {"blocked by": "blocked by", "is blocked by": "blocked by", "blocked_by": "blocked by",
              "blocks": "blocks", "parent": "parent"}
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

    def _request(self, method: str, path: str, allow: tuple[int, ...] = (), **kwargs) -> httpx.Response:
        """Send a request; statuses in `allow` come back as responses. A rate limit is told apart from other 403s."""
        response = self.api._send(method, path, allow=(*allow, 403, 429), **kwargs)
        code = response.status_code
        if code in (403, 429) and (response.headers.get("x-ratelimit-remaining") == "0"
                                   or "retry-after" in response.headers):
            raise Unavailable(f"GitHub rate limit reached; try again after {_retry_after(response)}")
        if code >= 400 and code not in allow:
            raise Unavailable(f"GitHub returned HTTP {code} for {method} {response.request.url.path}")
        return response

    def _get(self, path: str, allow: tuple[int, ...] = (), **params) -> httpx.Response:
        return self._request("GET", path, allow, params=params or None)

    def _post(self, path: str, body: dict, allow: tuple[int, ...] = ()) -> httpx.Response:
        return self._request("POST", path, allow, json=body)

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

    # --- writing --------------------------------------------------------------------------------

    def add_comment(self, key: str, text: str) -> str:
        path, n = _split(key)
        return str(self._post(f"repos/{path}/issues/{n}/comments", {"body": text}).json().get("id"))

    def add_tag(self, key: str, tag: str) -> None:
        tag = str(tag).strip()
        if not tag or len(tag) > 50:
            raise Invalid(f"GitHub labels are 1 to 50 characters: {tag!r}")
        path, n = _split(key)
        have = (label.get("name") if isinstance(label, dict) else label for label in self._issue(path, n).get("labels") or [])
        if tag.lower() in (str(name).lower() for name in have):
            return
        add = f"repos/{path}/issues/{n}/labels"
        if self._post(add, {"labels": [tag]}, allow=(404, 422)).status_code < 400:
            return
        # the label may not exist yet: create it (a 422 `already_exists` is fine), then add it once more
        self._post(f"repos/{path}/labels", {"name": tag, "color": "ededed"}, allow=(403, 404, 422))
        if self._post(add, {"labels": [tag]}, allow=(403, 404, 422)).status_code >= 400:
            raise Invalid(f"the label {tag!r} could not be added to {path}#{n}: it does not exist, and creating "
                          f"labels needs push access to {path}")

    # --- bugs ---------------------------------------------------------------------------------------

    def _bug_repo(self, project: str | None) -> str:
        """The repository to file in: a `owner/repo` given by the caller, else bugs.project, else
        tracker.default_repo (the caller's Evisay project key is not a repository)."""
        if project and "/" in str(project):
            chosen = str(project).strip().lower()
        else:
            chosen = str(self.bugs.get("project") or "").strip().lower() or self.default_repo
        if not chosen:
            raise Invalid("set bugs.project or tracker.default_repo")
        if not REPO.fullmatch(chosen):
            raise Invalid(f"{chosen!r} is not a GitHub repository (expected owner/repo)")
        return chosen

    def _issue_types(self, repo: str) -> list[str]:
        """The organisation's enabled issue types; none when the owner is a user or the token cannot list them."""
        response = self._get(f"orgs/{repo.split('/')[0]}/issue-types", allow=(403, 404))
        if response.status_code >= 400:
            return []
        return [str(t["name"]) for t in response.json() if t.get("is_enabled", True) and t.get("name")]

    def bug_fields(self, project: str | None = None, issue_type: str | None = None) -> list[dict]:
        """What an issue can carry: {id, name, required, type, allowed}. `issue_type` is not used: the type is a
        field of the issue."""
        repo = self._bug_repo(project)
        labels = [str(label["name"]) for label in self._pages(f"repos/{repo}/labels", allow=())]
        milestones = [str(m["title"]) for m in self._pages(f"repos/{repo}/milestones", allow=(), state="open")]
        fields = [{"id": "title", "name": "Title", "required": True, "type": "string", "allowed": None},
                  {"id": "description", "name": "Description", "required": False, "type": "string", "allowed": None},
                  {"id": "labels", "name": "Labels", "required": False, "type": "array of label", "allowed": labels},
                  {"id": "milestone", "name": "Milestone", "required": False, "type": "milestone",
                   "allowed": milestones},
                  {"id": "assignees", "name": "Assignees", "required": False, "type": "array of user",
                   "allowed": None}]
        types = self._issue_types(repo)
        if types:
            fields.append({"id": "type", "name": "Type", "required": False, "type": "issue type", "allowed": types})
        return fields

    def _milestone_number(self, repo: str, value) -> int:
        open_ones = list(self._pages(f"repos/{repo}/milestones", allow=(), state="open"))
        for m in open_ones:
            if str(m.get("title")).lower() == str(value).strip().lower():
                return m["number"]
        if re.fullmatch(r"[0-9]+", str(value).strip()) and int(value) in (m.get("number") for m in open_ones):
            return int(value)
        raise Invalid(f"no open milestone {value!r}; `evisay bug fields` lists them. Nothing was created.")

    def create_issue(self, project: str | None, summary: str, description: str, fields: dict | None = None,
                     links=(), attachments=()) -> str:
        """Create an issue, then link it. Returns its key (`owner/repo#n`)."""
        attachments = [Path(a) for a in attachments or ()]
        missing = [str(a) for a in attachments if not a.is_file()]
        if missing:
            raise Invalid(f"attachment(s) not found: {', '.join(missing)}; nothing was created")
        repo = self._bug_repo(project)
        values: dict = {}
        for name, value in (fields or {}).items():
            field = FIELD_NAMES.get(str(name).strip().lower())
            if not field:
                raise Invalid(f"GitHub issues have no field named {name!r}; fields: labels, milestone, assignees, "
                              "type. Nothing was created.")
            if field in ("labels", "assignees"):  # `label` and `labels` (`assignee`, `assignees`) are merged
                values[field] = [*values.get(field, []), *_names(value)]
            else:
                values[field] = value
        labels = list(dict.fromkeys(_names(self.bugs.get("labels")) + values.get("labels", [])))
        assignees = list(dict.fromkeys(name.lstrip("@") for name in values.get("assignees", [])))
        issue_type = str(values.get("type") or self.bugs.get("type") or "").strip()
        body = {"title": summary, "body": description or ""}
        if attachments:  # nothing here uploads a file: the evidence stays in Evisay
            line = "Evidence kept in Evisay: " + ", ".join(a.name for a in attachments)
            body["body"] = f"{body['body']}\n\n{line}".strip()
        if labels:
            body["labels"] = labels
        if values.get("milestone"):
            body["milestone"] = self._milestone_number(repo, values["milestone"])
        if assignees:
            body["assignees"] = assignees
        if issue_type:
            body["type"] = issue_type
        response = self._post(f"repos/{repo}/issues", body, allow=(404, 410, 422))
        if response.status_code >= 400:
            raise Invalid(f"GitHub refused to create the issue in {repo} (HTTP {response.status_code}): the "
                          "repository is not there, has issues turned off, or a label, assignee, milestone or type is "
                          "not valid. Nothing was created.")
        created = response.json()
        key = f"{repo}#{created['number']}"
        problems = []
        dropped = _dropped(body, created)
        if dropped:
            problems.append(f"GitHub dropped {' / '.join(dropped)}: the token has no push access to {repo}")
        for link_type, target in links or ():
            try:
                self._link(repo, created, str(link_type).strip().lower(), target)
            except QAError as exc:
                problems.append(f"linking it to {target} ({link_type}) failed ({exc.message}; use relates, blocks, "
                                "blocked by or parent, and a key like owner/repo#123)")
        if problems:
            raise PartiallyCreated(key, problems)
        return key

    def _link(self, repo: str, created: dict, kind: str, target: str) -> None:
        """One link of a new issue. Dependencies and sub-issues need the target's numeric id, so the target is read
        first (a pull request or an issue the token cannot read is refused)."""
        target_repo, target_n = _split(target)
        number = created["number"]
        if kind not in LINK_KINDS:
            self._post(f"repos/{repo}/issues/{number}/comments", {"body": f"Related to {target_repo}#{target_n}"})
            return
        target_id = self._issue(target_repo, target_n)["id"]
        base = f"repos/{target_repo}/issues/{target_n}"
        if LINK_KINDS[kind] == "blocked by":
            self._post(f"repos/{repo}/issues/{number}/dependencies/blocked_by", {"issue_id": target_id})
        elif LINK_KINDS[kind] == "blocks":
            self._post(f"{base}/dependencies/blocked_by", {"issue_id": created["id"]})
        else:
            self._post(f"{base}/sub_issues", {"sub_issue_id": created["id"]})


def _names(value) -> list[str]:
    if not value:
        return []
    items = value.split(",") if isinstance(value, str) else value
    return [str(v).strip() for v in items if str(v).strip()]


def _dropped(asked: dict, created: dict) -> list[str]:
    """What the request named that the created issue lacks (GitHub drops these without push access)."""
    out = []
    got = {str(l.get("name") if isinstance(l, dict) else l).lower() for l in created.get("labels") or []}
    labels = [l for l in asked.get("labels") or [] if l.lower() not in got]
    if labels:
        out.append("labels " + ", ".join(labels))
    got = {str((a or {}).get("login")).lower() for a in created.get("assignees") or []}
    people = [a for a in asked.get("assignees") or [] if a.lower() not in got]
    if people:
        out.append(("assignee " if len(people) == 1 else "assignees ") + ", ".join(people))
    if asked.get("milestone") and (created.get("milestone") or {}).get("number") != asked["milestone"]:
        out.append(f"milestone {asked['milestone']}")
    kind = (created.get("type") or {}).get("name") if isinstance(created.get("type"), dict) else None
    if asked.get("type") and str(kind or "").lower() != asked["type"].lower():
        out.append(f"type {asked['type']}")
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
