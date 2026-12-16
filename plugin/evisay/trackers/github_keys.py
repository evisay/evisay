"""GitHub Issues keys: `owner/repo#n`, as GitHub writes a cross-repository reference."""
from __future__ import annotations

import re
from urllib.parse import quote, urlsplit

from evisay.trackers.keys import KeyContext, PathKeys

_GH_PATH = r"[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9_.-]+"  # exactly two segments: owner and repository
_GH_ISSUE_PATH_RE = re.compile(rf"/({_GH_PATH})/issues/([0-9]{{1,9}})/?")
_GH_NUMBER_RE = re.compile(r"[0-9]{1,9}")


def web_host(base_url: str | None) -> str:
    """The web host of a tracker URL: github.com for none, `https://github.com` and `https://api.github.com`; the host
    of a GitHub Enterprise Server URL (`https://ghe.example` or `https://ghe.example/api/v3`). Lower-cased."""
    url = (base_url or "").strip()
    if not url:
        return "github.com"
    try:
        host = urlsplit(url if "//" in url else f"https://{url}").netloc.lower()
    except ValueError:
        return "github.com"
    return "github.com" if host in ("", "api.github.com", "www.github.com") else host


class GitHubKeys(PathKeys):
    """GitHub issues: `owner/repo#n`, stored with owner and repo lower-cased and n without leading zeros. A short `#n`
    is read only where the repository is known (a PR's repository on GitHub, or tracker.default_repo)."""

    example = "owner/repo#123"
    path_keys = True  # a key holds the repository path, so its URL does too
    unreadable_hint = "pass owner and repo (owner/repo) with the issue number"
    host_name = "github"
    path = _GH_PATH
    iid_fields = ("issue_number",)  # `issue` and `number` are other tools' arguments (a pull request's, a count)

    def _key(self, path: str | None, number: str) -> str | None:
        if not path or not self._path_re.fullmatch(path) or int(number) == 0:
            return None
        return path.lower() + "#" + str(int(number))

    def _tool_project(self, tool_input: dict):
        """`owner/repo` of a tool input; an owner or a repo alone is a project that cannot be read (never the default
        repository in its place)."""
        owner, repo = tool_input.get("owner"), tool_input.get("repo")
        if owner in (None, "") and repo in (None, ""):
            return None
        return f"{owner if isinstance(owner, str) else ''}/{repo if isinstance(repo, str) else ''}"

    def url(self, base_url: str | None, key: str) -> str:
        path, _, n = key.rpartition("#")
        return (f"https://{web_host(base_url)}/" + "/".join(quote(p, safe="") for p in path.split("/"))
                + "/issues/" + quote(n, safe=""))

    def _rest(self, url: str, ctx: KeyContext) -> str | None:
        """The URL's path when it is on the tracker's web host (host compared case-insensitively, scheme http or
        https), else None."""
        try:
            got = urlsplit(url.strip())
        except ValueError:
            return None
        if got.scheme.lower() not in ("http", "https") or got.netloc.lower() != web_host(ctx.base_url):
            return None
        return got.path or "/"

    def from_url(self, url: str, ctx: KeyContext = KeyContext()) -> str | None:
        """`/<owner>/<repo>/issues/<n>` on the tracker's web host (a `#fragment` or `?query` may follow) -> its key;
        anything else (another host, a pull request, a repository page) -> None."""
        rest = self._rest(url, ctx)
        m = _GH_ISSUE_PATH_RE.fullmatch(rest) if rest else None
        return self._key(m.group(1), m.group(2)) if m else None

    def foreign_url(self, url: str, ctx: KeyContext = KeyContext()) -> bool:
        """True for a URL on the tracker's host that is not an issue: a pull request or a repository page."""
        return self._rest(url, ctx) is not None and self.from_url(url, ctx) is None

    def cli_key(self, command: str, ctx: KeyContext = KeyContext()) -> str | None:
        return None  # `gh` is read in a later task

    def cli_keys(self, command: str, ctx: KeyContext = KeyContext()) -> tuple[list[str], bool]:
        """(the issues a `gh` command line writes to, whether it writes to one it cannot read). Until `gh` is read
        here, every line is unreadable."""
        return [], True


def github_mcp_issue_key(tool_input: dict) -> str | None:
    """The key of an MCP tool input that names `owner`, `repo` and `issue_number`, else None."""
    owner, repo, number = tool_input.get("owner"), tool_input.get("repo"), tool_input.get("issue_number")
    if not isinstance(owner, str) or not isinstance(repo, str) or isinstance(number, bool):
        return None
    if not isinstance(number, (int, str)) or not _GH_NUMBER_RE.fullmatch(str(number)):
        return None
    return GitHubKeys()._key(f"{owner}/{repo}", str(number))
