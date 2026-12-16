"""GitHub Issues keys: `owner/repo#n`, as GitHub writes a cross-repository reference."""
from __future__ import annotations

import functools
import re
import shlex
from urllib.parse import quote, urlsplit

from evisay.shell_forms import cli_name, command_words, join_continuations
from evisay.trackers.keys import KeyContext, PathKeys, strip_redirections

_GH_PATH = r"[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9_.-]+"  # exactly two segments: owner and repository
_GH_ISSUE_PATH_RE = re.compile(rf"/({_GH_PATH})/issues/([0-9]{{1,9}})/?")
_GH_NUMBER_RE = re.compile(r"[0-9]{1,9}")

# `gh issue <verb>`, as gh 2.96 reads it. Each verb's flags: those that take a value, those whose value is one or more
# issues (numbers or URLs, comma-separated), and those that take none. A flag not listed for the verb may take a value
# and hide the issue: the line is not read. -R/--repo and --help hold for every verb.
_GH_WRITE_VERBS = frozenset(("comment", "edit", "close", "reopen", "delete", "transfer", "pin", "unpin", "lock",
                             "unlock", "develop"))
_GH_CREATE_VERBS = frozenset(("create", "new"))
_GH_ISSUE_FLAGS = {  # verb: its flags whose value is one or more other issues
    "edit": frozenset(("--parent", "--add-sub-issue", "--remove-sub-issue", "--add-blocked-by", "--remove-blocked-by",
                       "--add-blocking", "--remove-blocking")),
    "close": frozenset(("--duplicate-of",)),
}
# verb: (value flags, flags without a value); view, list, status and create (new) are read too, so that a line with
# one of them is known to write to no issue, or to create one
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
# verb: the flags whose value is free text (or a body file): a `$` or backtick inside it, quoted so that it stays one
# word, cannot change which issue is written to
_GH_FREE_FLAGS = {
    "comment": frozenset(("-b", "--body", "-F", "--body-file")),
    "edit": frozenset(("-b", "--body", "-F", "--body-file", "-t", "--title")),
    "close": frozenset(("-c", "--comment")),
    "reopen": frozenset(("-c", "--comment")),
    "create": frozenset(("-b", "--body", "-F", "--body-file", "-t", "--title")),
}
_GH_FREE_FLAGS["new"] = _GH_FREE_FLAGS["create"]
_GH_COMMON_VALUE_FLAGS = frozenset(("-R", "--repo"))
_GH_COMMON_FLAGS = frozenset(("--help",))
_GH_ARITY = {"edit": (1, None), "transfer": (2, 2)}  # (least, most) positionals after the verb; else exactly one
# gh api: the flags that take a value, those that add a field or a body (a POST unless -X says), and the others
_GH_API_VALUE_FLAGS = frozenset(("-X", "--method", "-f", "--raw-field", "-F", "--field", "--input", "-H", "--header",
                                 "--hostname", "-q", "--jq", "-t", "--template", "-p", "--preview", "--cache"))
_GH_API_FIELD_FLAGS = frozenset(("-f", "--raw-field", "-F", "--field"))
_GH_API_FLAGS = frozenset(("-i", "--include", "--paginate", "--silent", "--slurp", "--verbose", "--help"))
# gh api endpoints that are plainly not issues: the first segment, and under repos/<owner>/<repo>/ the next one
_GH_API_NON_ISSUE_ROOTS = frozenset(("user", "users", "gists", "markdown", "notifications"))
_GH_API_NON_ISSUE_REPO_PARTS = frozenset((
    "pulls", "contents", "git", "branches", "releases", "actions", "hooks", "labels", "milestones", "dispatches",
    "deployments", "statuses", "check-runs", "check-suites", "commits", "comments", "merges", "forks", "collaborators",
    "pages", "environments", "keys", "topics", "rulesets", "codespaces", "tags", "merge-upstream", "autolinks",
    "vulnerability-alerts", "automated-security-fixes", "subscription", "invitations", "properties", "attestations",
    "code-scanning", "dependabot", "secret-scanning", "generate", "transfer", "readme", "license", "languages",
    "stargazers", "subscribers", "traffic", "deployments", "compare"))
_GH_ASSIGN_RE = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)=(.*)", re.S)
_GH_ENV_RE = re.compile(r"(?:GH_REPO|GH_HOST)=")
_GH_REPO_ENV_RE = re.compile(r"(?:GIT_DIR|GIT_WORK_TREE)=")
_GH_ISSUE_ARG_RE = re.compile(r"#?([0-9]{1,9})")
# the word gh in a word's text: `gh`, `gh.exe`, `/usr/bin/gh`, `sh -c 'gh issue close 6'` (not `gh-pages`, `ghost`)
_GH_WORD_RE = re.compile(r"(?<![\w.-])gh(?:\.exe)?(?![\w-])(?!\.\w)", re.I)
# commands that never run their arguments: a gh in their arguments is text (unless their output goes to a shell)
_GH_TEXT_COMMANDS = frozenset(("echo", "printf", "grep", "egrep", "fgrep", "rg"))
_GH_TEXT_GIT = frozenset(("commit", "log"))
# what such text may be piped into: commands that do not run what they read
_GH_TEXT_SINKS = frozenset(("cat", "less", "more", "head", "tail", "grep", "egrep", "fgrep", "rg", "wc", "sort",
                            "uniq", "cut", "tr", "tee", "jq"))
_GH_MOVE_COMMANDS = frozenset(("cd", "pushd", "popd"))
_GH_CHDIR_FLAGS = frozenset(("-C", "--chdir", "-D"))  # env -C, sudo -D: gh runs in another directory


class _Word(str):
    """A shell word, unquoted, with what the shell does to it: `expands` when it holds a `$` or a backtick outside
    single quotes (the shell substitutes there), `splits` when one is outside any quotes (the result may become several
    words), `comment` when it starts an unquoted `#`."""

    expands = False
    splits = False
    comment = False


class _Unreadable(Exception):
    """A gh line, or one of its runs, whose issue writes cannot be read; `create` when it creates an issue."""

    def __init__(self, create: bool = False):
        super().__init__()
        self.create = create


def _split(command: str):
    """The simple commands of a shell line, each as (words, the operator after it), and whether the line defines a
    shell function; None for an unbalanced quote. Split as the shell would at `;`, `&`, `|`, `(`, `)` and newlines
    outside quotes; redirections are dropped and continued lines joined first."""
    text = strip_redirections(join_continuations(command))
    segments, words, buf = [], [], []
    state = {"in": False, "expands": False, "splits": False, "comment": False}
    function_def, last_op = False, None
    i, n = 0, len(text)

    def end_word():
        if state["in"]:
            w = _Word("".join(buf))
            w.expands, w.splits, w.comment = state["expands"], state["splits"], state["comment"]
            words.append(w)
        buf.clear()
        state.update({"in": False, "expands": False, "splits": False, "comment": False})

    def end_segment(op):
        end_word()
        if words:
            segments.append((list(words), op))
            words.clear()

    while i < n:
        ch = text[i]
        if ch in " \t":
            end_word()
            i += 1
            continue
        if ch == "\n" or ch in ";&|()<>":
            j = i + 1
            if ch != "\n":
                while j < n and text[j] in ";&|()<>":
                    j += 1
            op = ";" if ch == "\n" else text[i:j]
            had_words = state["in"] or bool(words)
            if "()" in op or (op.startswith(")") and last_op is not None and last_op.endswith("(")
                              and not had_words):
                function_def = True
            end_segment(op)
            last_op = op
            i = j
            continue
        if not state["in"]:
            state["comment"] = ch == "#"
        state["in"] = True
        last_op = None
        if ch == "\\":
            if i + 1 < n:
                buf.append(text[i + 1])
            i += 2
            continue
        if ch == "'":
            j = text.find("'", i + 1)
            if j < 0:
                return None
            buf.append(text[i + 1:j])
            i = j + 1
            continue
        if ch == '"':
            i += 1
            while True:
                if i >= n:
                    return None
                c = text[i]
                if c == '"':
                    i += 1
                    break
                if c == "\\" and i + 1 < n and text[i + 1] in '$`"\\':
                    buf.append(text[i + 1])
                    i += 2
                    continue
                if c in "$`":
                    state["expands"] = True
                buf.append(c)
                i += 1
            continue
        if ch in "$`":
            state["expands"] = state["splits"] = True
        buf.append(ch)
        i += 1
    end_segment(None)
    return segments, function_def


def _is_pipe(op) -> bool:
    return op is not None and op.startswith("|") and not op.startswith("||")


def _gh_at(words):
    """The index of the word that runs gh in a simple command (after assignments and wrappers, `sudo -u gh gh` gives
    the second), or None when gh is not its command."""
    for i, w in enumerate(words):
        if cli_name(w) == "gh":
            found = command_words(shlex.join(words[:i + 1]))
            if found and cli_name(found[-1]) == "gh":
                return i
    return None


def _flag_table(verb: str):
    """(value flags, issue flags, flags without a value) of a `gh issue` verb."""
    values, plain = _GH_VERB_FLAGS[verb]
    return (frozenset(values.split()) | _GH_COMMON_VALUE_FLAGS, _GH_ISSUE_FLAGS.get(verb, frozenset()),
            frozenset(plain.split()) | _GH_COMMON_FLAGS)


def _read_flags(words, values, issue_flags, plain, free=frozenset()):
    """(positional words, repo flag values, issue flag values, indexes of the words that hold a `free` flag's value)
    of words read with these flags, as pflag reads them: `--flag value`, `--flag=value`, `-f value`, `-fvalue`,
    `-f=value`, a cluster of short flags without a value ending in one with a value; after `--` every word is
    positional. None when a flag is not in the tables or a value is missing."""
    takes_value = values | issue_flags
    positional, repos, issues, free_at = [], [], [], set()
    i, plain_words = 0, False
    while i < len(words):
        tok = words[i]
        at_tok = i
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
                value_at = at_tok
                if not eq:
                    if i >= len(words):
                        return None
                    value, value_at = words[i], i
                    i += 1
                if name in ("-R", "--repo"):
                    repos.append(value)
                elif name in issue_flags:
                    issues.append(value)
                elif name in free:
                    free_at.add(value_at)
            elif name not in plain:
                return None
    return positional, repos, issues, free_at


def _parse_issue_command(words):
    """(verb, positionals after the verb, repo flag values, issue flag values, free-text value indexes) of
    `issue <verb> …` (the words after gh), read with that verb's flags; None when no verb reads the words as itself
    (an unknown flag, another command). Several verbs reading the words, each as itself, is None too."""
    found = []
    for verb in _GH_VERB_FLAGS:
        if verb not in words:
            continue
        parsed = _read_flags(words, *_flag_table(verb), free=_GH_FREE_FLAGS.get(verb, frozenset()))
        if parsed is None:
            continue
        positional, repos, issues, free_at = parsed
        if len(positional) >= 2 and positional[0] == "issue" and positional[1] == verb:
            found.append((verb, positional[2:], repos, issues, free_at))
    return found[0] if len(found) == 1 else None


def _mentions(words, verbs) -> bool:
    """Coarse: the word `issue`, then one of the verbs anywhere after it."""
    at = next((i for i, w in enumerate(words) if w == "issue"), None)
    return at is not None and any(w in verbs for w in words[at + 1:])


def _first_index(words) -> int | None:
    """The index of the command gh runs: its first word that is not a flag (gh's own flags take no value; `-R` takes
    one)."""
    i = 0
    while i < len(words):
        if words[i] in ("-R", "--repo"):
            i += 2
        elif words[i].startswith("-"):
            i += 1
        else:
            return i
    return None


def _api_call(words):
    """(method, endpoint, --hostname value or None, fields as (flag, key, value, word index), --input given,
    indexes of field words) of a `gh api` run (the words after gh). Raises _Unreadable for a flag gh api does not
    have or a value flag without its value."""
    method, body, positional, hostname, fields, given_input = None, False, [], None, [], False
    i, plain_words = 0, False
    while i < len(words):
        tok = words[i]
        at_tok = i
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
                    raise _Unreadable  # it may take a value and hide the endpoint or the method
                continue
            value_at = at_tok
            if not eq:
                if i >= len(words):
                    raise _Unreadable
                value, value_at = words[i], i
                i += 1
            if name in ("-X", "--method"):
                method = value.upper()
            elif name in _GH_API_FIELD_FLAGS:
                body = True
                key, _, field_value = value.partition("=")
                fields.append((name, key, field_value, value_at))
            elif name == "--input":
                body = given_input = True
            elif name == "--hostname":
                hostname = value
    if method is None:
        method = "POST" if body else "GET"
    endpoint = positional[1] if len(positional) > 1 else ""
    return method, endpoint, hostname, fields, given_input


def _api_endpoint(path: str):
    """What a REST path names: ("issue", owner, repo, number) under `repos/<owner>/<repo>/issues/<n>[/…]`;
    ("issues", owner, repo) for `repos/<owner>/<repo>/issues` (a create when POSTed); ("none",) for an endpoint that is
    plainly not an issue; ("unknown",) for anything else (`repositories/<id>/…`, a comment id, an unknown segment).
    Segments are compared in any case."""
    parts = path.split("/")
    while parts and parts[-1] == "":
        parts.pop()
    if not parts or "" in parts:
        return ("unknown",)
    low = [p.lower() for p in parts]
    if low[0] in _GH_API_NON_ISSUE_ROOTS:
        return ("none",)
    if low[0] != "repos" or len(parts) < 3:
        return ("unknown",)
    owner, repo = parts[1], parts[2]
    if len(parts) == 3:
        return ("none",)  # the repository itself
    if low[3] == "issues":
        if len(parts) == 4:
            return ("issues", owner, repo)
        if _GH_NUMBER_RE.fullmatch(parts[4]):
            return ("issue", owner, repo, parts[4])
        return ("unknown",)  # issues/comments/<id>, issues/events/<id>, …
    return ("none",) if low[3] in _GH_API_NON_ISSUE_REPO_PARTS else ("unknown",)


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


@functools.lru_cache(maxsize=32)
def _read_line(command: str, ctx: KeyContext) -> tuple[tuple[str, ...], bool, bool]:
    return GitHubKeys()._read(command, ctx)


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
        (keys, True): every issue written to; ([], False): the line may write to an issue it cannot name (a create
        included: see cli_creates).

        The line is split as the shell would. Every word `gh` in it must be accounted for: the command word of a gh
        run (`GH`, `"gh"`, `gh.exe`, behind `env` or `sudo`) that is read in full, or text in the arguments of a
        command that does not run them (echo, printf, grep, rg, git commit/log, a gh run's own arguments, a comment)
        whose output does not go on to anything but a reader; anything else (`sh -c`, `eval`, `xargs`, `find -exec`,
        `ssh`, a function definition, a substitution that mentions gh) is not read.

        In a gh run, `gh [-R X] issue <verb> [args]` with flags anywhere after gh, or `gh api`. A verb's issues are its
        positionals (numbers, `#n` or issue URLs; transfer's second is the destination repository) and the values of
        its issue flags (`--parent`, `--add-blocked-by`, `--duplicate-of`, …, comma-separated); a number is in the
        repository of the last -R/--repo, else of a `GH_REPO=` prefix, else tracker.default_repo, which is not used
        after a `cd`, `pushd`, `popd`, `git -C`/`--git-dir`, `GIT_DIR=` or `env -C` earlier in the line. A `$` or
        backtick in an issue or api run is read only inside a quoted free-text value (`-b "$(cat body.md)"`, an api
        field value). `gh api`: a write method on `repos/<o>/<r>/issues/<n>[/…]` names that issue; on an endpoint that
        is plainly not an issue it is no issue write; any other write endpoint is not read; GraphQL is read only from a
        literal query without `mutation`. Not read either: an unbalanced quote, a flag the verb does not have, a pull
        request URL, another host, a GH_REPO/GH_HOST set elsewhere in the line, xargs or parallel feeding gh."""
        keys, readable, _creates = _read_line(command, ctx)
        return list(keys), readable

    def cli_creates(self, command: str, ctx: KeyContext = KeyContext()) -> bool:
        """True when the line creates an issue: `gh issue create|new`, or `gh api` POST to `repos/<o>/<r>/issues`
        (cli_keys calls such a line unreadable: a create names no issue)."""
        return _read_line(command, ctx)[2]

    def _read(self, command: str, ctx: KeyContext) -> tuple[tuple[str, ...], bool, bool]:
        """(keys, readable, creates) of a line."""
        split = _split(command)
        if split is None:
            return (), False, False
        segments, function_def = split
        keys: list[str] = []
        unreadable = function_def and bool(_GH_WORD_RE.search(command))
        creates = moved = elsewhere = False
        runs = 0
        for index, (words, _op) in enumerate(segments):
            at = _gh_at(words)
            if at is None:
                if not self._accounted(segments, index):
                    unreadable = True
                found = command_words(shlex.join(words))
                name = cli_name(found[-1]) if found else ""
                if name in _GH_MOVE_COMMANDS or (name == "git" and any(
                        w in ("-C", "--git-dir", "--work-tree") or w.startswith(("--git-dir=", "--work-tree="))
                        for w in words)):
                    moved = True
                moved = moved or any(_GH_REPO_ENV_RE.match(w) for w in words)
                elsewhere = elsewhere or any(_GH_ENV_RE.match(w) for w in words)
                continue
            runs += 1
            if any(i != at and w.expands and _GH_WORD_RE.search(w) for i, w in enumerate(words)):
                unreadable = True  # a substitution that runs gh
            before, after = words[:at], words[at + 1:]
            run_moved = moved or any(_GH_REPO_ENV_RE.match(w) or w in _GH_CHDIR_FLAGS or w.startswith("--chdir=")
                                     for w in before)
            try:
                keys.extend(self._run_keys(before, after, ctx, run_moved))
            except _Unreadable as exc:
                unreadable = True
                creates = creates or exc.create
        if sum(cli_name(w) == "gh" for w in command_words(command)) > runs:
            unreadable = True  # a gh run the splitter cannot see (`gh$'' …`, a Windows path)
        if keys and elsewhere:
            unreadable = True  # `export GH_REPO=…; gh …`: the repository is not the one read
        if unreadable:
            return (), False, creates
        return tuple(dict.fromkeys(keys)), True, creates

    @staticmethod
    def _accounted(segments, index: int) -> bool:
        """True when every gh word in a simple command that does not run gh is harmless text: there is none, it is in
        a comment, or the command is one that does not run its arguments, its words with gh are not substituted, and
        its output goes on (through pipes) only to readers."""
        words, _op = segments[index]
        hits = [i for i, w in enumerate(words) if _GH_WORD_RE.search(w)]
        if not hits:
            return True
        start = next((i for i, w in enumerate(words) if w.comment), None)
        if start is not None and all(i >= start for i in hits):
            return True
        if any(words[i].expands for i in hits):
            return False
        found = command_words(shlex.join(words))
        if len(found) != 1:
            return False
        name = cli_name(found[0])
        if name == "git":
            at = next(i for i, w in enumerate(words) if cli_name(w) == "git")
            if at + 1 >= len(words) or words[at + 1] not in _GH_TEXT_GIT:
                return False
        elif name not in _GH_TEXT_COMMANDS:
            return False
        j = index
        while _is_pipe(segments[j][1]):
            j += 1
            if j >= len(segments):
                return False
            sink = command_words(shlex.join(segments[j][0]))
            if len(sink) != 1 or cli_name(sink[0]) not in _GH_TEXT_SINKS:
                return False
        return True

    def _run_keys(self, before, after, ctx: KeyContext, moved: bool) -> list[str]:
        """The issues one gh run writes to (raises _Unreadable)."""
        for w in before:
            if cli_name(w) in ("xargs", "parallel"):
                raise _Unreadable  # it adds words from its input
            m = _GH_ASSIGN_RE.fullmatch(w)
            if w.expands and not (m and not _GH_ENV_RE.match(w) and not _GH_REPO_ENV_RE.match(w)):
                raise _Unreadable
        first = _first_index(after)
        if first is None:
            if any(w.expands for w in after):
                raise _Unreadable
            return []
        if any(w.expands for w in after[:first + 1]):
            raise _Unreadable  # the command gh runs, or a repository before it, is substituted
        if after[first] == "api":
            return self._api_keys(before, after, ctx, moved)
        if after[first] != "issue":
            return []
        parsed = _parse_issue_command(after)
        if parsed is None:
            if any(w.expands for w in after):
                raise _Unreadable
            if _mentions(after, _GH_CREATE_VERBS):
                raise _Unreadable(create=True)
            if _mentions(after, _GH_WRITE_VERBS):
                raise _Unreadable
            return []
        verb, args, repos, issue_values, free_at = parsed
        if any(w.expands and (i not in free_at or w.splits) for i, w in enumerate(after)):
            raise _Unreadable(create=verb in _GH_CREATE_VERBS)
        if verb in _GH_CREATE_VERBS:
            raise _Unreadable(create=True)
        if verb not in _GH_WRITE_VERBS:
            return []
        least, most = _GH_ARITY.get(verb, (1, 1))
        if len(args) < least or (most is not None and len(args) > most):
            raise _Unreadable
        if verb == "transfer":
            args = args[:1]  # the second is the destination repository
        repo = self._run_repo(before, repos, ctx, moved)
        keys = [self._issue_key(a, repo, ctx) for a in args]
        keys += [self._issue_key(part, repo, ctx) for value in issue_values for part in value.split(",")]
        return keys

    def _env(self, before, ctx: KeyContext) -> dict:
        """The GH_* assignments before gh; a host other than the tracker's is not read."""
        env = {}
        for w in before:
            m = _GH_ASSIGN_RE.fullmatch(w)
            if m:
                env[m.group(1)] = m.group(2)
        if "GH_HOST" in env and env["GH_HOST"].strip().lower() != web_host(ctx.base_url):
            raise _Unreadable
        return env

    def _run_repo(self, before, repos, ctx: KeyContext, moved: bool) -> str | None:
        """`owner/repo` of a gh run: the last -R/--repo, else GH_REPO, else tracker.default_repo (None: none set, or
        the line changed directory before: a number alone then cannot be read). A repo flag or GH_REPO that cannot be
        read raises: never the default repository in its place."""
        env = self._env(before, ctx)
        value = repos[-1] if repos else env.get("GH_REPO")
        if value is None:
            return None if moved else ctx.default_repo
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

    def _api_keys(self, before, after, ctx: KeyContext, moved: bool) -> list[str]:
        """The issue a `gh api` run writes to (raises _Unreadable; see cli_keys)."""
        method, endpoint, hostname, fields, given_input = _api_call(after)
        graphql = bool(re.fullmatch(r"/*graphql/*|https?://[^/]+(?:/api)?/graphql/*", endpoint, re.I))
        field_at = {at for _f, key, _v, at in fields if not (graphql and key == "query")}
        if any(w.expands and (i not in field_at or w.splits) for i, w in enumerate(after)):
            raise _Unreadable
        if graphql:
            queries = [(flag, value) for flag, key, value, _at in fields if key == "query"]
            if given_input or len(queries) != 1:
                raise _Unreadable  # the query is read from a file or from standard input
            flag, value = queries[0]
            if (flag in ("-F", "--field") and value.startswith("@")) or "mutation" in value.lower():
                raise _Unreadable
            return []
        if method not in ("POST", "PUT", "PATCH", "DELETE"):
            return []
        host = web_host(ctx.base_url)
        path = endpoint
        foreign = False
        if re.match(r"https?://", path, re.I):
            try:
                url = urlsplit(path)
            except ValueError:
                raise _Unreadable from None
            api_hosts = (host, "api.github.com") if host == "github.com" else (host,)
            foreign = url.netloc.lower() not in api_hosts
            path = url.path
        path = re.sub(r"^/*(?:api/v3/)?", "", path.split("?", 1)[0].split("#", 1)[0], flags=re.I)
        what = _api_endpoint(path)
        if what[0] == "none":
            return []
        if foreign or (hostname is not None and hostname.strip().lower() != host):
            raise _Unreadable
        if what[0] == "unknown":
            raise _Unreadable
        self._env(before, ctx)  # GH_HOST other than the tracker's: not read
        owner, repo = what[1], what[2]
        if "{" in owner + repo:  # gh fills {owner} and {repo} from the current repository
            default = self._run_repo(before, [], ctx, moved)
            if default is None:
                raise _Unreadable(create=what[0] == "issues" and method == "POST")
            d_owner, d_repo = default.split("/")
            owner = d_owner if owner == "{owner}" else owner
            repo = d_repo if repo == "{repo}" else repo
        if what[0] == "issues":
            raise _Unreadable(create=method == "POST")  # a create, or a write to the whole collection
        key = self._key(f"{owner}/{repo}", what[3])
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
