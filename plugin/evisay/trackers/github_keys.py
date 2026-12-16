"""GitHub Issues keys: `owner/repo#n`, as GitHub writes a cross-repository reference."""
from __future__ import annotations

import re
import shlex
from urllib.parse import quote, urlsplit

from evisay.shell_forms import cli_name, command_words
from evisay.trackers.keys import KeyContext, PathKeys, split_command

_GH_PATH = r"[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9_.-]+"  # exactly two segments: owner and repository
_GH_ISSUE_PATH_RE = re.compile(rf"/({_GH_PATH})/issues/([0-9]{{1,9}})/?")
_GH_NUMBER_RE = re.compile(r"[0-9]{1,9}")

# `gh issue <verb>`, as gh 2.96 reads it. Each verb's flags: those that take a value, those whose value is one or more
# issues (numbers or URLs, comma-separated), and those that take none. A flag not listed for the verb may take a value
# and hide the issue: the line is not read. -R/--repo and --help hold for every verb.
_GH_WRITE_VERBS = frozenset(("comment", "edit", "close", "reopen", "delete", "transfer", "pin", "unpin", "lock",
                             "unlock", "develop"))
_GH_ISSUE_FLAGS = {  # verb: its flags whose value is one or more other issues
    "edit": frozenset(("--parent", "--add-sub-issue", "--remove-sub-issue", "--add-blocked-by", "--remove-blocked-by",
                       "--add-blocking", "--remove-blocking")),
    "close": frozenset(("--duplicate-of",)),
}
# verb: (value flags, flags without a value); view, list, status and create (new) are read too, so that a line with
# one of them is known to write to no issue (a create is the deny rule's)
_GH_VERB_FLAGS = {
    "comment": ("-b --body -F --body-file", "-e --editor -w --web --create-if-none --delete-last --edit-last --yes"),
    "edit": ("-b --body -F --body-file -t --title -m --milestone --add-label --remove-label --add-assignee "
             "--remove-assignee --add-project --remove-project --type",
             "--remove-milestone --remove-parent --remove-type"),
    "close": ("-c --comment -r --reason", ""),
    "reopen": ("-c --comment", ""),
    "delete": ("", "--yes"),
    "transfer": ("", ""),
    "pin": ("", ""),
    "unpin": ("", ""),
    "lock": ("-r --reason", ""),
    "unlock": ("", ""),
    "develop": ("-b --base --branch-repo -n --name", "-c --checkout -l --list"),
    "view": ("-q --jq --json -t --template", "-c --comments -w --web"),
    "list": ("--app -a --assignee -A --author -q --jq --json -l --label -L --limit --mention -m --milestone -S "
             "--search -s --state -t --template --type", "-w --web"),
    "status": ("-q --jq --json -t --template", ""),
    "create": ("-a --assignee --blocked-by --blocking -b --body -F --body-file -l --label -m --milestone --parent -p "
               "--project --recover -T --template -t --title --type", "-e --editor -w --web"),
}
_GH_VERB_FLAGS["new"] = _GH_VERB_FLAGS["create"]
_GH_COMMON_VALUE_FLAGS = frozenset(("-R", "--repo"))
_GH_COMMON_FLAGS = frozenset(("--help",))
_GH_ARITY = {"edit": (1, None), "transfer": (2, 2)}  # (least, most) positionals after the verb; else exactly one
# gh api: the flags that take a value, those that add a field or a body (a POST unless -X says), and the others
_GH_API_VALUE_FLAGS = frozenset(("-X", "--method", "-f", "--raw-field", "-F", "--field", "--input", "-H", "--header",
                                 "--hostname", "-q", "--jq", "-t", "--template", "-p", "--preview", "--cache"))
_GH_API_BODY_FLAGS = frozenset(("-f", "--raw-field", "-F", "--field", "--input"))
_GH_API_FLAGS = frozenset(("-i", "--include", "--paginate", "--silent", "--slurp", "--verbose", "--help"))
_GH_API_ISSUE_RE = re.compile(r"repos/([^/]+)/([^/]+)/issues(?:/([^/]*))?(?:/.*)?")
_GH_API_MUTATION_RE = re.compile(r"(?=.*mutation)(?=.*(?:issue|comment|label|subissue))", re.I | re.S)
_GH_ASSIGN_RE = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)=(.*)", re.S)
_GH_ENV_RE = re.compile(r"(?:GH_REPO|GH_HOST)=")
_GH_ISSUE_ARG_RE = re.compile(r"#?([0-9]{1,9})")


class _Unreadable(Exception):
    """A gh issue write whose issues cannot be read."""


def _flag_table(verb: str):
    """(value flags, issue flags, flags without a value) of a `gh issue` verb."""
    values, plain = _GH_VERB_FLAGS[verb]
    return (frozenset(values.split()) | _GH_COMMON_VALUE_FLAGS, _GH_ISSUE_FLAGS.get(verb, frozenset()),
            frozenset(plain.split()) | _GH_COMMON_FLAGS)


def _read_flags(words, values, issue_flags, plain):
    """(positional words, repo flag values, issue flag values) of words read with these flags, as pflag reads them:
    `--flag value`, `--flag=value`, `-f value`, `-fvalue`, `-f=value`, a cluster of short flags without a value ending
    in one with a value; after `--` every word is positional. None when a flag is not in the tables or a value is
    missing."""
    takes_value = values | issue_flags
    positional, repos, issues = [], [], []
    i, plain_words = 0, False
    while i < len(words):
        tok = words[i]
        i += 1
        if plain_words or not tok.startswith("-") or tok == "-":
            positional.append(tok)
            continue
        if tok == "--":
            plain_words = True
            continue
        if tok.startswith("--"):
            name, eq, value = tok.partition("=")
            flags = [(name, eq, value)]
        else:
            flags = []
            for at in range(1, len(tok)):
                name = "-" + tok[at]
                if name in takes_value:
                    rest = tok[at + 1:]
                    flags.append((name, "=" if rest else "", rest[1:] if rest.startswith("=") else rest))
                    break
                flags.append((name, "", ""))
        for name, eq, value in flags:
            if name in takes_value:
                if not eq:
                    if i >= len(words):
                        return None
                    value = words[i]
                    i += 1
                if name in ("-R", "--repo"):
                    repos.append(value)
                elif name in issue_flags:
                    issues.append(value)
            elif name not in plain:
                return None
    return positional, repos, issues


def _parse_issue_command(words):
    """(verb, positionals after the verb, repo flag values, issue flag values) of `issue <verb> …` (the words after
    gh), read with that verb's flags; None when no verb reads the words as itself (an unknown flag, another command).
    Several verbs reading the words, each as itself, is None too."""
    found = []
    for verb in _GH_VERB_FLAGS:
        if verb not in words:
            continue
        parsed = _read_flags(words, *_flag_table(verb))
        if parsed is None:
            continue
        positional, repos, issues = parsed
        if len(positional) >= 2 and positional[0] == "issue" and positional[1] == verb:
            found.append((verb, positional[2:], repos, issues))
    return found[0] if len(found) == 1 else None


def _mentions_issue_write(words) -> bool:
    """Coarse, as the gate's pattern: the word `issue`, then a write verb anywhere after it."""
    at = next((i for i, w in enumerate(words) if w == "issue"), None)
    return at is not None and any(w in _GH_WRITE_VERBS for w in words[at + 1:])


def _first_word(words) -> str | None:
    """The command gh runs: its first word that is not a flag (gh's own flags take no value; `-R` takes one)."""
    i = 0
    while i < len(words):
        if words[i] in ("-R", "--repo"):
            i += 2
        elif words[i].startswith("-"):
            i += 1
        else:
            return words[i]
    return None


def _api_call(words):
    """What a `gh api` run (the words after gh) does: None for a read (no -X/--method and no field or body flag, or an
    explicit GET) or a GraphQL call that is not a mutation on issues, comments or labels; ("unreadable",) for such a
    mutation or a flag gh api does not have; else (method, endpoint, --hostname value or None)."""
    method, body, positional, hostname = None, False, [], None
    i, plain_words = 0, False
    while i < len(words):
        tok = words[i]
        i += 1
        if plain_words or not tok.startswith("-") or tok == "-":
            positional.append(tok)
            continue
        if tok == "--":
            plain_words = True
            continue
        if tok.startswith("--"):
            name, eq, value = tok.partition("=")
            flags = [(name, eq, value)]
        else:  # a short-flag cluster, as pflag reads it: -i, -iX, -XPOST, -X=PUT, -fbody=x
            flags = []
            for at in range(1, len(tok)):
                name = "-" + tok[at]
                if name in _GH_API_VALUE_FLAGS:
                    rest = tok[at + 1:]
                    flags.append((name, "=" if rest else "", rest[1:] if rest.startswith("=") else rest))
                    break
                flags.append((name, "", ""))
        for name, eq, value in flags:
            if name not in _GH_API_VALUE_FLAGS:
                if name not in _GH_API_FLAGS:
                    return ("unreadable",)  # it may take a value and hide the endpoint or the method
                continue
            if not eq:
                value = words[i] if i < len(words) else ""
                i += 1
            if name in ("-X", "--method"):
                method = value.upper()
            elif name in _GH_API_BODY_FLAGS:
                body = True
            elif name == "--hostname":
                hostname = value
    if method is None:
        method = "POST" if body else "GET"
    if method not in ("POST", "PUT", "PATCH", "DELETE"):
        return None
    endpoint = positional[1] if len(positional) > 1 else ""
    if re.fullmatch(r"/*graphql/*|https?://[^/]+(?:/api)?/graphql/*", endpoint, re.I):
        return ("unreadable",) if _GH_API_MUTATION_RE.match("\n".join(words)) else None
    return (method, endpoint, hostname)


def _gh_runs(segments, command: str):
    """(runs, env elsewhere) of a split line: runs are (words before gh, words after gh) of each simple command whose
    command word is gh (after assignments and wrappers), not a gh word in another command's arguments (`echo gh …`);
    env elsewhere is True when another command of the line sets GH_REPO or GH_HOST (`export GH_REPO=…; gh …`). None
    when the line names gh as a command more often than the splitter sees it run (`gh$'' …`, a Windows path)."""
    runs, elsewhere = [], False
    for words in segments:
        if not any(cli_name(w) == "gh" for w in command_words(shlex.join(words))):
            elsewhere = elsewhere or any(_GH_ENV_RE.match(w) for w in words)
            continue
        at = next((i for i, w in enumerate(words) if cli_name(w) == "gh"), None)
        if at is None:
            return None
        runs.append((words[:at], words[at + 1:]))
    if sum(cli_name(w) == "gh" for w in command_words(command)) > len(runs):
        return None
    return runs, elsewhere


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
        """The only issue a `gh` line writes to, or None (no write, several issues, or a write it cannot read)."""
        keys, readable = self.cli_keys(command, ctx)
        return keys[0] if readable and len(keys) == 1 else None

    def cli_keys(self, command: str, ctx: KeyContext = KeyContext()) -> tuple[list[str], bool]:
        """(the issues a `gh` command line writes to, whether the line is read). ([], True): no issue write;
        (keys, True): every issue written to; ([], False): an issue write whose issues cannot be read.
        The line is split as the shell would; in each simple command whose command word is gh (`GH`, `"gh"`,
        `gh.exe`, behind `env` or `sudo`), `gh [-R X] issue <verb> [args]` with flags anywhere after gh, or `gh api`.
        A verb's issues are its positionals (numbers, `#n` or issue URLs; transfer's second is the destination
        repository) and the values of its issue flags (`--parent`, `--add-blocked-by`, `--duplicate-of`, …,
        comma-separated); a number is in the repository of the last -R/--repo, else of a `GH_REPO=` prefix, else
        tracker.default_repo. Not read: an unbalanced quote, a gh run the splitter cannot see, a flag the verb does not
        have, a pull request URL, another host, `$(…)` or backticks, a GH_REPO/GH_HOST set elsewhere in the line, an
        api create, a comment id or a GraphQL mutation on issues, comments or labels."""
        segments = split_command(command)
        found = _gh_runs(segments, command) if segments is not None else None
        if found is None:
            return [], False
        runs, elsewhere = found
        keys: list[str] = []
        try:
            for before, after in runs:
                keys.extend(self._run_keys(before, after, ctx))
        except _Unreadable:
            return [], False
        if keys and (elsewhere or "$(" in command or "`" in command):
            return [], False  # the shell may change the words, or the repository, before gh sees them
        return list(dict.fromkeys(keys)), True

    def _run_keys(self, before, after, ctx: KeyContext) -> list[str]:
        """The issues one gh run writes to (raises _Unreadable)."""
        if _first_word(after) == "api":
            return self._api_keys(before, after, ctx)
        parsed = _parse_issue_command(after)
        if parsed is None:
            if _mentions_issue_write(after):
                raise _Unreadable
            return []
        verb, args, repos, issue_values = parsed
        if verb not in _GH_WRITE_VERBS:
            return []
        least, most = _GH_ARITY.get(verb, (1, 1))
        if len(args) < least or (most is not None and len(args) > most):
            raise _Unreadable
        if verb == "transfer":
            args = args[:1]  # the second is the destination repository
        repo = self._run_repo(before, repos, ctx)
        keys = [self._issue_key(a, repo, ctx) for a in args]
        keys += [self._issue_key(part, repo, ctx) for value in issue_values for part in value.split(",")]
        return keys

    def _env(self, before, ctx: KeyContext) -> dict:
        """The GH_* assignments before gh; a host other than the tracker's, or xargs (which adds words), is not read."""
        env = {}
        for w in before:
            if cli_name(w) == "xargs":
                raise _Unreadable
            m = _GH_ASSIGN_RE.fullmatch(w)
            if m:
                env[m.group(1)] = m.group(2)
        if "GH_HOST" in env and env["GH_HOST"].strip().lower() != web_host(ctx.base_url):
            raise _Unreadable
        return env

    def _run_repo(self, before, repos, ctx: KeyContext) -> str | None:
        """`owner/repo` of a gh run: the last -R/--repo, else GH_REPO, else tracker.default_repo (None: none set). A
        repo flag or GH_REPO that cannot be read raises: never the default repository in its place."""
        env = self._env(before, ctx)
        value = repos[-1] if repos else env.get("GH_REPO")
        if value is None:
            return ctx.default_repo
        repo = self._cli_repo(value, ctx)
        if repo is None:
            raise _Unreadable
        return repo

    def _cli_repo(self, value: str, ctx: KeyContext) -> str | None:
        """A -R/GH_REPO value as `owner/repo`: `OWNER/REPO`, `HOST/OWNER/REPO` or `https://HOST/OWNER/REPO[.git]` with
        HOST the tracker's web host; None for anything else."""
        host = web_host(ctx.base_url)
        value = value.strip()
        if re.match(r"https?://", value, re.I):
            try:
                url = urlsplit(value)
            except ValueError:
                return None
            if url.netloc.lower() != host:
                return None
            value = url.path.strip("/")
            value = value[:-4] if value.endswith(".git") else value
        else:
            parts = value.split("/")
            if len(parts) == 3 and parts[0].lower() == host:
                value = "/".join(parts[1:])
        return value if self._path_re.fullmatch(value) else None

    def _issue_key(self, arg: str, repo: str | None, ctx: KeyContext) -> str:
        """The key of an issue argument: a number or `#n` in `repo`, or an issue URL on the tracker's host."""
        if re.match(r"https?://", arg, re.I):
            key = self.from_url(arg, ctx)
        else:
            m = _GH_ISSUE_ARG_RE.fullmatch(arg.strip())
            key = self._key(repo, m.group(1)) if m and repo else None
        if key is None:
            raise _Unreadable
        return key

    def _api_keys(self, before, after, ctx: KeyContext) -> list[str]:
        """The issue a `gh api` write names: `[/]repos/<owner>/<repo>/issues/<n>[/…]` (`{owner}`/`{repo}`: the run's
        repository); a create, a comment id or another issue endpoint is not read; any other endpoint is no issue."""
        call = _api_call(after)
        if call is None:
            return []
        if call[0] == "unreadable":
            raise _Unreadable
        method, endpoint, hostname = call
        host = web_host(ctx.base_url)
        path = endpoint
        if re.match(r"https?://", path, re.I):
            try:
                url = urlsplit(path)
            except ValueError:
                raise _Unreadable from None
            api_hosts = (host, "api.github.com") if host == "github.com" else (host,)
            if url.netloc.lower() not in api_hosts:
                if _GH_API_ISSUE_RE.search(url.path):
                    raise _Unreadable
                return []
            path = url.path
        path = re.sub(r"^/*(?:api/v3/)?", "", path.split("?", 1)[0].split("#", 1)[0])
        m = _GH_API_ISSUE_RE.fullmatch(path)
        if not m:
            return []
        if hostname is not None and hostname.strip().lower() != host:
            raise _Unreadable
        owner, repo, number = m.groups()
        if "{" in owner + repo:  # gh fills {owner} and {repo} from the current repository
            default = self._run_repo(before, [], ctx)
            if default is None:
                raise _Unreadable
            d_owner, d_repo = default.split("/")
            owner = d_owner if owner == "{owner}" else owner
            repo = d_repo if repo == "{repo}" else repo
        else:
            self._env(before, ctx)  # GH_HOST elsewhere: not read
        if number is None or not _GH_NUMBER_RE.fullmatch(number):
            raise _Unreadable  # a create (POST …/issues), a comment id, events, …
        key = self._key(f"{owner}/{repo}", number)
        if key is None:
            raise _Unreadable
        return [key]


def github_mcp_issue_key(tool_input: dict) -> str | None:
    """The key of an MCP tool input that names `owner`, `repo` and `issue_number`, else None."""
    owner, repo, number = tool_input.get("owner"), tool_input.get("repo"), tool_input.get("issue_number")
    if not isinstance(owner, str) or not isinstance(repo, str) or isinstance(number, bool):
        return None
    if not isinstance(number, (int, str)) or not _GH_NUMBER_RE.fullmatch(str(number)):
        return None
    return GitHubKeys()._key(f"{owner}/{repo}", str(number))
