"""GitHub Issues keys: `owner/repo#n`, as GitHub writes a cross-repository reference.

The gate reads a `gh` command line as written (GitHubKeys.cli_keys): which issues it writes to, or that it cannot
tell. It gates or refuses every line in which an issue write shows in gh's own words or is reachable through the
ordinary indirections, is never defeated by size or time, and calls a line unreadable rather than guess whenever
something in it can change what a word means. It does not try to defeat deliberate obfuscation that leaves no word
`gh` in the line.

A line is unreadable when:
- it is longer than 32,768 characters, or has more than 64 words `gh`;
- it cannot be split as the shell would (an unbalanced quote, a heredoc without its terminator, `case` inside a
  substitution, a substitution in `${…}`, substitutions nested more than 16 deep, any `<<` inside a backtick
  substitution (here-strings included), or an ordinary heredoc with an unquoted delimiter whose body holds `$(`, a backtick or a
  backslash-newline: the whole line is then unreadable);
- it has a gh run the splitter cannot see (a Windows path such as `C:\\tools\\gh.exe`);
- a word `gh` in it is neither a gh run read in full nor text of a command that does not run it: echo, printf (not
  `printf -v`), grep, egrep, fgrep, rg (not `rg --pre`), cat, which, type, git commit/log (not with `-o`/`--output`),
  brew install/info/…, each by its bare name or from /bin, /usr/bin, /usr/local/bin or /opt/homebrew/bin (`./cat` is
  another program); and that text's output must go nowhere but the terminal or a pure reader (grep, rg, wc, head,
  tail, cat, less, jq, sort, uniq, cut, tr, named the same way; not `sort` with an `o` in a short flag, `--output` or
  `--compress-program`, not `uniq` with an output file, not `less` with `-o`/`-O`, `--log-file`/`--LOG-FILE` or a
  `+command`): not to a file, not into a substitution, not out of a group (braces, parentheses, if, for, while,
  case), not behind an assignment prefix;
- a word or heredoc that names gh expands (`$`, a backtick), even inside a free-text value;
- it defines a function, or has a command that rewires the shell: alias, unalias, hash, enable, builtin, source, `.`,
  exec, trap, shopt, setopt, or `set` with anything but -e, -u, -x, -v (with - or +, bare `set -`/`set +` too) and
  -o/+o pipefail, errexit, nounset or xtrace;
- it runs a shell or a script anywhere: sh, bash, zsh, dash, ksh, fish, eval, xargs, parallel, a command word ending
  in `.sh`, or a command whose first argument ends in `.sh`;
- a word in it (quotes removed) names PATH, BROWSER, GH_BROWSER, GH_CONFIG_DIR, GH_HOST, GH_REPO, IFS, BASH_ENV,
  ENV, SHELLOPTS, PROMPT_COMMAND or PS4 (which `set -x` runs): the word is the bare name (`printf -v PATH`, `read
  PATH`, `unset PATH`), starts with `NAME=`, `NAME+=` or `NAME[` (plain, export, declare, a prefix), or is `-vNAME`
  (`printf -vPATH`, `printf -v'PATH'`); except a `GH_REPO=` or `GH_HOST=` prefix of gh itself, which is read; or a
  parameter expansion sets it, `${NAME=…}`, `${NAME:=…}` or `${NAME::=…}`, outside comments and heredoc bodies
  (`${PATH}`, `${PATH:-x}`, `${PATH#x}` only read it);
- a variable name is built by the shell: an export/declare/typeset/readonly/local word whose name part (before `=` or
  `+=`, or the whole word) holds `$`, a backtick, a substitution, `{` or a quote (`export ${p}TH=…`, `export $x=a/b`,
  `export GH_REPO{,}=a/b`), the same in a `printf -v` target or a `read` argument; a `$` in the value
  (`export FOO="$BAR"`) is not one;
- a gh run has a word the shell may change: an unquoted `*`, `?`, `[`, a leading `~`, or an unquoted `{` with a `,`
  or `..` (gh's own `{owner}` stays one word); a `$` or backtick in gh's command word or a gh flag before it, or in
  a word before gh other than a plain `NAME=` prefix (`FOO=$X gh pr list` is read; a `GH_REPO=`, `GH_HOST=`,
  `GIT_DIR=` or `GIT_WORK_TREE=` prefix with one is not); or, in a `gh issue` or `gh api` run only, a `$` or
  backtick outside a quoted free-text value (`gh pr view $PR` is read);
- a gh run's first word is not one of gh's own commands (an alias, an extension), or it is `gh alias set|import|
  delete`, `gh extension exec|install|…`, `gh copilot`, `gh config set`, `gh repo set-default`, or `gh codespace
  ssh|cp` with gh after it;
- a `gh issue` verb cannot be read with that verb's flags, names an issue it cannot place (a bare number after cd,
  pushd, popd, `git -C`, `git --git-dir`/`--work-tree`, `GIT_DIR=`, `GIT_WORK_TREE=`, `env -C`/`--chdir` or
  `sudo -D`; another host; a pull request), or creates one (`create`, `new`);
- a `gh api` write names an endpoint not plainly an issue or plainly not one: `..`, `.`, an empty segment, `%`, `\\`,
  a character that is not ASCII, another host, GraphQL with a mutation or a query from a file;
- a literal heredoc body, `"$(cat <<'EOF' … EOF)"`, stands anywhere but as an argument of a command that is not gh or
  as the value of a free-text flag of a gh run other than `gh api`: -b/--body, -t/--title, -c/--comment, -n/--notes
  (for `gh issue`, only where the verb's flag takes free text; never --body-file). A body as a command word or before
  gh is refused. It is literal text only when the whole double-quoted word is exactly that, no body line starts with
  the delimiter, macOS /bin/bash 3.2 ends the substitution at the same `)` or finds no `)` before the end of the line
  (an odd apostrophe: bash 3.2 and sh then fail and run nothing), and the body holds no `$'` or `$"` from the `$(` to
  the end of the line (bash 3.2 reads `\\'` inside `$'…'`, which this model does not). With an unquoted delimiter, a
  body holding `$(`, a backtick or a backslash-newline is not literal, and one holding `$` expands.

Known limits: a variable name that the line itself builds and passes to `getopts`, `let`, `((…))`/`$((…))`, zsh
`print -v`/`zstyle -s`/`${(P)…}`, or a nameref (`declare -n`, bash 4.3+) is not recognised; trace output rewritten
into a script by `sed` is not recognised.
"""
from __future__ import annotations

import functools
import re
import shlex
from urllib.parse import quote, urlsplit

from evisay.shell_forms import cli_name, command_word_spans, command_words, unquote
from evisay.trackers.keys import KeyContext, PathKeys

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
_GIT_DIR_ENV_RE = re.compile(r"(?:GIT_DIR|GIT_WORK_TREE)=")
_GH_ISSUE_ARG_RE = re.compile(r"#?([0-9]{1,9})")
# the word gh in a word's text: `gh`, `gh.exe`, `/usr/bin/gh`, `sh -c 'gh issue close 6'` (not `gh-pages`, `ghost`)
_GH_WORD_RE = re.compile(r"(?<![\w.-])gh(?:\.exe)?(?![\w-])(?!\.\w)", re.I)
MAX_LINE = 32_768  # a longer line is not read at all: no reading of it can then outlast the hook's time limit
_GH_MAX_WORDS = 64  # a line with more gh words is not read at all, so that reading it stays cheap
_GH_GLOB_RE = re.compile(r"[*?\[]")
# commands that change what a later word means (aliases, functions, the command hash, builtins, options, traps) or
# run code from elsewhere: a line with gh and one of them is not read
_GH_REWIRING = frozenset(("alias", "unalias", "hash", "enable", "builtin", "function", "source", ".", "exec", "trap",
                          "set", "shopt", "setopt"))
_GH_SHELLS = frozenset(("sh", "bash", "zsh", "dash", "ksh", "fish", "eval", "source", ".", "xargs", "parallel"))
_GH_DECLARE = frozenset(("export", "declare", "typeset", "readonly", "local"))
_GH_SUSPECT = _GH_REWIRING | _GH_SHELLS | _GH_DECLARE
_GH_SET_FLAGS_RE = re.compile(r"[-+][euxv]*(o?)")
_GH_SET_OPTIONS = frozenset(("pipefail", "errexit", "nounset", "xtrace"))
# where a text command may live: a bare name (looked up in PATH) or one of these directories
_GH_SYSTEM_DIRS = frozenset(("/bin", "/usr/bin", "/usr/local/bin", "/opt/homebrew/bin"))
# variables that change which program runs, how words split, or which repository or browser gh uses
_GH_RISKY_VARS = frozenset(("PATH", "BROWSER", "GH_BROWSER", "GH_CONFIG_DIR", "GH_HOST", "GH_REPO", "IFS", "BASH_ENV",
                            "ENV", "SHELLOPTS", "PROMPT_COMMAND", "PS4"))
# `${NAME=…}`, `${NAME:=…}`, `${NAME::=…}` (zsh): parameter expansion that sets a risky name
_GH_RISKY_DEFAULT_RE = re.compile(r"\$\{(?:" + "|".join(sorted(_GH_RISKY_VARS)) + r")(?:=|:=|::=)")
_GH_NAMING = _GH_DECLARE | {"printf", "read"}  # commands whose arguments name variables
_GH_NAME_PART_RE = re.compile(r"([^=]*?)\+?=")
_GH_BUILT_NAME_RE = re.compile("[$`{'\"\\x00]")
# such a name as a word, or a word that sets it: NAME, NAME=…, NAME+=…, NAME[…]
_GH_RISKY_WORD_RE = re.compile(r"(" + "|".join(sorted(_GH_RISKY_VARS)) + r")(=|\+=|\[|\Z)")
# the free-text flags whose value may be a literal heredoc body (not --body-file: its value names a file)
_GH_LITERAL_FLAGS = frozenset(("-b", "--body", "-t", "--title", "-c", "--comment", "-n", "--notes"))
_GH_MAX_DEPTH = 16  # nested substitutions read; deeper is not read
# commands that never run their arguments: a gh in their arguments is text, as long as their output goes nowhere but
# the terminal or a reader (not a file, not a substitution, not a pipe into anything else)
_GH_TEXT_COMMANDS = frozenset(("echo", "printf", "grep", "egrep", "fgrep", "rg", "cat", "which", "type"))
_GH_TEXT_GIT = frozenset(("commit", "log"))
_GH_TEXT_BREW = frozenset(("install", "reinstall", "uninstall", "upgrade", "info", "list", "search"))
# what such text may be piped into: readers that write nowhere but their standard output (sort -o, uniq's second
# file and less's log file are refused where they are read)
_GH_READERS = frozenset(("grep", "egrep", "fgrep", "rg", "wc", "head", "tail", "cat", "less", "jq", "sort", "uniq",
                         "cut", "tr"))
_GH_NULL_FILES = frozenset(("/dev/null", "/dev/stdout", "/dev/stderr"))
_GH_OUTPUT_REDIRECTS = frozenset((">", ">>", ">|", "&>", "&>>", "<>"))
_GH_MOVE_COMMANDS = frozenset(("cd", "pushd", "popd"))
_GH_CHDIR_FLAGS = frozenset(("-C", "--chdir", "-D"))  # env -C, sudo -D: gh runs in another directory
# gh's own commands other than issue and api, from `gh --help` of gh 2.96 with the aliases each command's help lists;
# none writes to an issue (pull requests, labels, projects and the rest are repository writes, gated elsewhere).
# Any other first word is an alias or an extension: what it runs is not in the line.
_GH_BUILTINS = frozenset((
    "auth", "browse", "codespace", "cs", "discussion", "gist", "org", "pr", "project", "release", "repo", "skill",
    "skills", "cache", "run", "workflow", "agent-task", "agent-tasks", "agent", "agents", "attestation", "at",
    "completion", "config", "gpg-key", "label", "licenses", "preview", "ruleset", "rs", "search", "secret", "ssh-key",
    "status", "variable", "help", "version"))
_GH_RUNS_CODE = frozenset(("copilot",))  # runs the Copilot CLI, an agent that may run gh itself
_GH_ALIAS_READS = frozenset(("list", "ls"))  # gh alias set|import|delete define what a later gh word runs
_GH_EXTENSION_COMMANDS = frozenset(("extension", "extensions", "ext"))
_GH_EXTENSION_READS = frozenset(("list", "ls", "search", "browse"))  # exec|install|upgrade|… run or fetch code
# the shell's grouping words, at the start of a simple command: text inside a group may be piped or redirected as a
# whole after it closes
_GH_GROUP_OPEN = frozenset(("{", "if", "while", "until", "for", "select", "case"))
_GH_GROUP_CLOSE = frozenset(("}", "fi", "done", "esac"))
_GH_KEYWORD_PREFIX = frozenset(("!", "{", "if", "then", "else", "elif", "do", "while", "until", "time"))
_GH_PLAIN_RE = re.compile(r"[^ \t\n'\"\\$`;&|()<>]+")
_GH_DQ_PLAIN_RE = re.compile(r"[^\"\\$`]+")
_GH_OP_RE = re.compile(r";;&|;;|;&|;|&&|&|\|\||\|&|\|")
_GH_REDIRECT_RE = re.compile(r"<<<|<<-|<<|<>|<&|<|>>|>\||>&|>|&>>|&>")
_GH_FD_RE = re.compile(r"[0-9]+")
# the whole value of a double-quoted word that is `$(cat <<'DELIM'⏎…⏎DELIM⏎)`: the body is literal text
_GH_LITERAL_RE = re.compile(r"\$\([ \t]*cat[ \t]*<<[ \t]*(?:'([A-Za-z0-9_]+)'|\"([A-Za-z0-9_]+)\"|([A-Za-z0-9_]+))"
                            r"[ \t]*\n")
_GH_LITERAL_END_RE = re.compile(r"[ \t\n]*\)\"")


class _Word(str):
    """A shell word, unquoted, with what the shell does to it: `expands` when it holds a `$` or a backtick outside
    single quotes (the shell substitutes there), `splits` when one is outside any quotes (the result may become several
    words), `quoted` when any part of it was quoted or escaped. A command substitution stands as `\\x00` in the text:
    what it runs is read as commands of its own."""

    expands = False
    splits = False
    quoted = False
    literal = False  # it holds the body of a literal heredoc substitution
    glob = False  # an unquoted `*`, `?`, `[`, `{` or a leading `~`: the shell may turn it into other words


class _Bad(Exception):
    """A line that cannot be split as the shell would split it."""


class _Segment:
    """A simple command: its words, the operator after it, whether its output goes to a file (`writes`), what it reads
    on standard input from the line itself (heredoc bodies and here-strings, as words), whether its output is captured
    by a substitution (`captured`) or it is inside a group (`grouped`: braces, parentheses, if, for, while, case),
    and the command its output is piped to."""

    __slots__ = ("words", "op", "writes", "inputs", "captured", "grouped", "pipe_to", "info", "flows", "sink")

    def __init__(self, captured: bool, grouped: bool):
        self.words, self.inputs = [], []
        self.op = self.pipe_to = self.info = self.flows = self.sink = None
        self.writes = False
        self.captured, self.grouped = captured, grouped


class _Context:
    """The state of one level of a line being split: the top level, or the inside of a `$(…)`, `<(…)` or `>(…)`."""

    def __init__(self, scanner, captured: bool, closing: bool, token: int):
        self.sc, self.captured, self.closing, self.token = scanner, captured, closing, token
        self.seg = self.pipe_from = self.redirect = None
        self.parens = self.groups = 0
        self.buf = []
        self.started = self.expands = self.splits = self.quoted = self.literal = self.glob = False
        self.brace = self.brace_sep = False
        self.keywords_only = True  # every word of the current command so far is a keyword like `then`

    def segment(self) -> _Segment:
        if self.seg is None:
            self.seg = _Segment(self.captured, self.groups > 0 or self.parens > 0)
        return self.seg

    def end_word(self) -> None:
        if not self.started:
            return
        w = _Word("".join(self.buf))
        w.expands, w.splits, w.quoted = self.expands, self.splits, self.quoted
        w.literal, w.glob = self.literal, self.glob or (self.brace and self.brace_sep)
        self.buf = []
        self.started = self.expands = self.splits = self.quoted = self.literal = self.glob = False
        self.brace = self.brace_sep = False
        seg = self.segment()
        op, self.redirect = self.redirect, None
        if op is None:
            at_keyword = self.keywords_only and not w.quoted
            self.keywords_only = at_keyword and w in _GH_KEYWORD_PREFIX
            if at_keyword:
                if w in _GH_GROUP_OPEN:
                    self.groups += 1
                    seg.grouped = True
                elif w in _GH_GROUP_CLOSE:
                    self.groups = max(0, self.groups - 1)
                elif w == "function":
                    self.sc.function_def = True
                if self.closing and w == "case":
                    raise _Bad  # its patterns end with `)`, which would end the substitution here
            seg.words.append(w)
        elif op in ("<<", "<<-"):
            self.sc.pending.append((seg, str(w), w.quoted, op == "<<-", self.token))
            self.sc.pending_in[self.token] = self.sc.pending_in.get(self.token, 0) + 1
        elif op == "<<<":
            seg.inputs.append(w)
        elif op in _GH_OUTPUT_REDIRECTS or (op == ">&" and (w.expands or not _GH_FD_RE.fullmatch(w) and w != "-")):
            if w.expands or w not in _GH_NULL_FILES:
                seg.writes = True
        # `<` and `<&` read a file or a descriptor

    def end_segment(self, op) -> None:
        self.end_word()
        if self.redirect is not None:
            raise _Bad  # an operator without its target
        seg, self.seg = self.seg, None
        self.keywords_only = True
        if seg is None:
            return  # `(…) | x`: the commands inside the parentheses are grouped, their text never accounted
        seg.op = op
        self.sc.segments.append(seg)
        if self.pipe_from is not None:
            self.pipe_from.pipe_to = seg
        self.pipe_from = seg if _is_pipe(op) else None


class _Scanner:
    """Splits a shell line into simple commands as the shell would: quotes, escapes, continued lines, comments,
    redirections, heredocs, `$(…)`, backticks, `<(…)` and `>(…)` (whose commands are read as commands of their own,
    their output captured), and `${…}`. Raises _Bad for anything it cannot split soundly."""

    def __init__(self, text: str, segments=None):
        self.text, self.n = text, len(text)
        self.last_dollar_quote = max(text.rfind("$'"), text.rfind('$"'))  # the last $'…' or $"…" in the line
        self.segments = [] if segments is None else segments
        self.function_def = False
        self.masked = []  # (start, end): comments and heredoc bodies, which hold no commands
        self.pending = []  # heredocs waiting for the end of their line: (segment, delimiter, quoted, <<-, context)
        self.pending_in = {}  # context: how many of them it started
        self.contexts = 0

    def masked_text(self) -> str:
        """The line with comments and heredoc bodies blanked."""
        out, last = [], 0
        for start, end in sorted(self.masked):
            if start < last:
                continue
            out.append(self.text[last:start])
            out.append(" " * (end - start))
            last = end
        out.append(self.text[last:])
        return "".join(out)

    def scan(self, i: int, depth: int, captured: bool, closing: bool) -> int:
        """Reads commands from i to the end of the line, or (closing) to the `)` that ends a substitution; returns
        the index after where it stopped."""
        if depth > _GH_MAX_DEPTH:
            raise _Bad
        text, n = self.text, self.n
        self.contexts += 1
        cx = _Context(self, captured, closing, self.contexts)
        while i < n:
            ch = text[i]
            nxt = text[i + 1:i + 2]
            if ch in " \t":
                cx.end_word()
                i += 1
            elif ch == "\n":
                cx.end_segment(";")
                i = self.heredocs(i + 1, cx.token)
            elif ch == "\\":
                if nxt == "\n":  # a continued line
                    i += 2
                    continue
                cx.started = cx.quoted = True
                cx.buf.append(nxt)
                i += 2
            elif ch == "#" and not cx.started:
                j = text.find("\n", i)
                j = n if j < 0 else j
                self.masked.append((i, j))
                i = j
            elif ch in "<>" and nxt == "(" and not cx.started:  # process substitution
                i = self.scan(i + 2, depth + 1, True, True)
                cx.started = cx.expands = True
                cx.buf.append("\x00")
            elif ch in "<>" or (ch == "&" and nxt == ">"):
                if cx.started and not cx.quoted and not cx.expands and _GH_FD_RE.fullmatch("".join(cx.buf)):
                    cx.buf = []  # `2>`: the digits name a file descriptor
                    cx.started = False
                else:
                    cx.end_word()
                if cx.redirect is not None:
                    raise _Bad
                op = _GH_REDIRECT_RE.match(text, i).group()
                cx.redirect = op
                i += len(op)
            elif ch in ";&|()":
                cx.end_word()
                if ch == "(":
                    j = i + 1
                    while j < n and text[j] in " \t":
                        j += 1
                    if text[j:j + 1] == ")":
                        self.function_def = True  # `name ()`: a function definition
                    cx.end_segment("(")
                    cx.parens += 1
                    i += 1
                elif ch == ")":
                    if cx.parens == 0 and closing:
                        cx.end_segment(None)
                        if self.pending_in.get(cx.token):
                            raise _Bad  # a heredoc whose body never came
                        return i + 1
                    cx.end_segment(")")
                    cx.parens = max(0, cx.parens - 1)
                    i += 1
                else:
                    op = _GH_OP_RE.match(text, i).group()
                    cx.end_segment(op)
                    i += len(op)
            elif ch == "'":
                j = text.find("'", i + 1)
                if j < 0:
                    raise _Bad
                cx.started = cx.quoted = True
                cx.buf.append(text[i + 1:j])
                i = j + 1
            elif ch == "$" and nxt == "'":  # ANSI-C quoting
                j = i + 2
                while j < n and text[j] != "'":
                    j += 2 if text[j] == "\\" else 1
                if j >= n:
                    raise _Bad
                cx.started = cx.quoted = True
                cx.buf.append(unquote(text[i:j + 1]))
                i = j + 1
            elif ch == '"' or (ch == "$" and nxt == '"'):
                i = self.dquote(i + (2 if ch == "$" else 1), cx, depth)
            elif ch == "$" and nxt == "(":
                i = self.scan(i + 2, depth + 1, True, True)
                cx.started = cx.expands = cx.splits = True
                cx.buf.append("\x00")
            elif ch == "$" and nxt == "{":
                raw, i = self.brace(i)
                cx.started = cx.expands = cx.splits = True
                cx.buf.append(raw)
            elif ch == "$":
                cx.started = cx.expands = cx.splits = True
                cx.buf.append("$")
                i += 1
            elif ch == "`":
                i = self.backtick(i + 1, depth, False)
                cx.started = cx.expands = cx.splits = True
                cx.buf.append("\x00")
            else:
                m = _GH_PLAIN_RE.match(text, i)
                run = m.group()
                if _GH_GLOB_RE.search(run) or (not cx.started and ch == "~"):
                    cx.glob = True
                if "{" in run:  # brace expansion needs a `,` or `..` too: `{owner}` stays one word
                    cx.brace = True
                if "," in run or ".." in run:
                    cx.brace_sep = True
                cx.started = True
                cx.buf.append(m.group())
                i = m.end()
        if closing:
            raise _Bad  # a substitution that never closes
        cx.end_segment(None)
        if self.pending:
            raise _Bad  # a heredoc whose body never came
        return n

    def heredocs(self, i: int, token: int) -> int:
        """Reads the bodies of the heredocs of the line that just ended, from i; returns the index after the last
        terminator. A body is a word of its command's input: literal for a quoted delimiter; for an unquoted one,
        expanding when it holds a `$`, and not read at all when it holds a command substitution or a continued line."""
        if not self.pending:
            return i
        if self.pending_in.get(token, 0) != len(self.pending):
            raise _Bad  # a heredoc started at another level of substitution
        pending, self.pending = self.pending, []
        self.pending_in[token] = 0
        text, n = self.text, self.n
        for seg, delim, quoted, strip, _token in pending:
            start = pos = i
            while True:
                if pos >= n:
                    raise _Bad  # no terminator
                nl = text.find("\n", pos)
                end = n if nl < 0 else nl
                line = text[pos:end]
                if (line.lstrip("\t") if strip else line) == delim:
                    body = text[start:pos]
                    i = n if nl < 0 else end + 1
                    break
                pos = end + 1
            self.masked.append((start, i))
            w = _Word(body)
            if not quoted:
                if "$(" in body or "`" in body or "\\\n" in body:
                    raise _Bad
                w.expands = "$" in body
            seg.inputs.append(w)
        return i

    def dquote(self, i: int, cx: _Context, depth: int) -> int:
        """Reads a double-quoted string from i (after its quote) into the word; returns the index after its end."""
        text, n = self.text, self.n
        cx.started = cx.quoted = True
        m = _GH_LITERAL_RE.match(text, i)
        if m:
            end = self.literal(m, cx)
            if end is not None:
                return end
        while True:
            if i >= n:
                raise _Bad
            m = _GH_DQ_PLAIN_RE.match(text, i)
            if m:
                cx.buf.append(m.group())
                i = m.end()
                continue
            c, nxt = text[i], text[i + 1:i + 2]
            if c == '"':
                return i + 1
            if c == "\\":
                if nxt == "\n":
                    i += 2
                elif nxt and nxt in '$`"\\':
                    cx.buf.append(nxt)
                    i += 2
                else:
                    cx.buf.append("\\")
                    i += 1
            elif c == "$" and nxt == "(":
                i = self.scan(i + 2, depth + 1, True, True)
                cx.expands = True
                cx.buf.append("\x00")
            elif c == "$" and nxt == "{":
                raw, i = self.brace(i)
                cx.expands = True
                cx.buf.append(raw)
            elif c == "$":
                cx.expands = True
                cx.buf.append("$")
                i += 1
            else:  # a backtick
                i = self.backtick(i + 1, depth, True)
                cx.expands = True
                cx.buf.append("\x00")

    def literal(self, m, cx: _Context):
        """`"$(cat <<'DELIM'⏎body⏎DELIM⏎)"`, the whole of a double-quoted string, as the literal text of its body;
        the index after the closing quote, or None when the string is not exactly that. With an unquoted delimiter the
        body is literal too unless it holds a `$` (then it expands); a command substitution in it is left to the
        general reading, which does not read it.

        Older shells (macOS /bin/bash 3.2 and /bin/sh) do not end the substitution at the heredoc's terminator: they
        end it at the `)` that balances `$(`, counting quotes in the body. The body is literal only when that `)` is
        the one after the terminator, or it finds none before the end of the line (then it fails and runs nothing from
        that command on: verified under zsh, bash 3.2 and sh) and no `$'` or `$"` follows (bash 3.2 reads `\'` in an
        ANSI-C quote, which the model does not), and no body line starts with the delimiter (`EOF)`); otherwise the
        general reading decides (a body that names gh is then not read)."""
        delim = m.group(1) or m.group(2) or m.group(3)
        text, n = self.text, self.n
        start = pos = m.end()
        while True:
            if pos >= n:
                return None
            nl = text.find("\n", pos)
            end = n if nl < 0 else nl
            line = text[pos:end]
            if line == delim:
                break
            if line.startswith(delim):
                return None
            pos = end + 1
        tail = _GH_LITERAL_END_RE.match(text, end)
        # the older shell must end the substitution where the literal reading does, or run off the end of the line
        # (an odd apostrophe: it then fails with a syntax error and runs nothing from there on)
        # and never when an ANSI-C or locale quote ($'…', $"…") follows, which the model does not read: wherever the
        # model ends, bash 3.2 may end elsewhere
        old = _old_shell_end(text, m.start() + 2)
        if tail is None or self.last_dollar_quote > m.start() or old not in (tail.end() - 1, -1):
            return None
        body = text[start:pos]
        if m.group(3) is not None:
            if "$(" in body or "`" in body or "\\\n" in body:
                return None
            cx.expands = cx.expands or "$" in body
        cx.buf.append(body.rstrip("\n"))  # as the substitution strips trailing newlines
        cx.literal = True
        self.masked.append((start, end))
        return tail.end()

    def backtick(self, i: int, depth: int, in_dquote: bool) -> int:
        """Reads the commands of a backtick substitution starting at i (after the backtick); returns the index after
        the closing one."""
        text, n = self.text, self.n
        j = i
        while j < n and text[j] != "`":
            j += 2 if text[j] == "\\" else 1
        if j >= n:
            raise _Bad
        body = re.sub(r'\\([\\`$"])' if in_dquote else r"\\([\\`$])", r"\1", text[i:j])
        if "<<" in body:
            raise _Bad
        sub = _Scanner(body, self.segments)
        sub.scan(0, depth + 1, True, False)
        self.function_def = self.function_def or sub.function_def
        return j + 1

    def brace(self, i: int):
        """(the text of a `${…}` starting at i, the index after it). One that holds a substitution is not read."""
        text, n = self.text, self.n
        j, level = i + 2, 1
        while j < n:
            c = text[j]
            if c == "\\":
                j += 2
                continue
            if c == "'":
                k = text.find("'", j + 1)
                if k < 0:
                    raise _Bad
                j = k + 1
                continue
            if c == '"':
                k = j + 1
                while k < n and text[k] != '"':
                    k += 2 if text[k] == "\\" else 1
                if k >= n:
                    raise _Bad
                j = k + 1
                continue
            if c == "{":
                level += 1
            elif c == "}":
                level -= 1
                if level == 0:
                    raw = text[i:j + 1]
                    if "$(" in raw or "`" in raw or "<(" in raw or ">(" in raw:
                        raise _Bad
                    return raw, j + 1
            j += 1
        raise _Bad


class _Unreadable(Exception):
    """A gh line, or one of its runs, whose issue writes cannot be read; `create` when it creates an issue."""

    def __init__(self, create: bool = False):
        super().__init__()
        self.create = create


def _is_pipe(op) -> bool:
    return op in ("|", "|&")


def _old_shell_end(text: str, i: int) -> int:
    """The index after the `)` that ends a `$(` opened just before i, as bash 3.2 finds it: by counting parentheses,
    skipping quoted strings and backticks, blind to heredocs. -1 when it runs off the end of the text (the older shell
    then stops with a syntax error and runs nothing from that command on); -2 past its nesting limit."""
    n, stack = len(text), [["(", 1]]
    while i < n:
        if len(stack) > 64:
            return -2
        mode, c = stack[-1][0], text[i]
        if mode == "'":
            j = text.find("'", i)
            if j < 0:
                return -1
            stack.pop()
            i = j + 1
            continue
        if c == "\\":
            i += 2
            continue
        if mode == '"':
            if c == '"':
                stack.pop()
            elif c == "$" and text.startswith("(", i + 1):
                stack.append(["(", 1])
                i += 1
            elif c == "`":
                stack.append(["`", 0])
        elif mode == "`":
            if c == "`":
                stack.pop()
        elif c == "(":
            stack[-1][1] += 1
        elif c == ")":
            stack[-1][1] -= 1
            if stack[-1][1] == 0:
                stack.pop()
                if not stack:
                    return i + 1
        elif c in "'\"`":
            stack.append([c, 0])
        i += 1
    return -1


def _info(seg: _Segment):
    """[(index of the word, program name)] of a simple command's command words, wrappers first and the command it
    runs last (`sudo -u gh gh` gives sudo and the second gh); computed once per command."""
    if seg.info is None:
        quoted = [shlex.quote(w) for w in seg.words]
        starts, pos = {}, 0
        for k, q in enumerate(quoted):
            starts[pos] = k
            pos += len(q) + 1
        seg.info = [(starts.get(s), cli_name(plain)) for s, _e, plain in command_word_spans(" ".join(quoted))]
    return seg.info


def _system_program(word: str, name: str) -> bool:
    """True when a command word names the program `name` itself: a bare name, or a path in a system directory."""
    folder, sep, base = word.rpartition("/")
    return base.lower() == name and (not sep or folder in _GH_SYSTEM_DIRS)


def _pure_reader(seg: _Segment) -> bool:
    """A command that only reads what is piped into it and writes it nowhere but its standard output."""
    if seg.sink is None:
        info = _info(seg)
        ok = (len(info) == 1 and info[0][0] is not None and info[0][1] in _GH_READERS and not seg.inputs
              and _system_program(seg.words[info[0][0]], info[0][1]))
        if ok:
            name, args = info[0][1], seg.words[info[0][0] + 1:]
            short = [a for a in args if a.startswith("-") and not a.startswith("--")]
            if name == "sort":  # -o FILE, --output, --compress-program
                ok = not any("o" in a for a in short) and not any(a.startswith(("--o", "--c")) for a in args)
            elif name == "uniq":  # uniq INPUT OUTPUT
                ok = sum(1 for a in args if not a.startswith("-") or a == "-") <= 1
            elif name == "less":  # -o/-O log file, +cmd
                ok = not any("o" in a or "O" in a for a in short) and not any(
                    a.startswith(("--l", "--L", "+")) for a in args)
            elif name == "rg":
                ok = not any(a.startswith("--pre") for a in args)
        seg.sink = ok
    return seg.sink


def _flows(seg: _Segment) -> bool:
    """True when a command's output goes nowhere but the terminal or readers: not to a file, not into a substitution,
    and through pipes only into pure readers that do the same."""
    path, s = [], seg
    while True:
        if s.flows is not None:
            result = s.flows
            break
        path.append(s)
        if s.writes or s.captured:
            result = False
            break
        if not _is_pipe(s.op):
            result = True
            break
        if s.pipe_to is None or not _pure_reader(s.pipe_to):
            result = False
            break
        s = s.pipe_to
    for p in path:
        p.flows = result
    return result


def _literal_flag_value(words, i: int) -> bool:
    """True when words[i] is the value of a free-text flag (`--body X`, `-t X`, `--body=X`)."""
    w = words[i]
    return (i > 0 and words[i - 1] in _GH_LITERAL_FLAGS) or any(
        w.startswith(flag + "=") for flag in _GH_LITERAL_FLAGS if flag.startswith("--"))


def _harmless_set(args) -> bool:
    """`set` with only -e, -u, -x, -v (with - or +, in any cluster) and -o/+o pipefail|errexit|nounset|xtrace."""
    i = 0
    while i < len(args):
        m = _GH_SET_FLAGS_RE.fullmatch(args[i])
        if not m:
            return False
        i += 1
        if m.group(1):  # a cluster ending in o takes the option name next
            if i >= len(args) or args[i] not in _GH_SET_OPTIONS:
                return False
            i += 1
    return True


def _built_name(name: str, args) -> bool:
    """True when a command that names variables gets a name the shell builds: `export ${p}TH=…`, `export $x=a/b`,
    `export GH_REPO{,}=a/b`, `printf -v "$v" …`, `read $v`. A `$` in the value (`export FOO="$BAR"`) is not one."""
    if name == "printf":
        targets = [w[2:] for w in args if w.startswith("-v") and len(w) > 2]
        targets += [args[i + 1] for i, w in enumerate(args[:-1]) if w == "-v"]
    elif name == "read":
        targets = [w for w in args if not w.startswith("-")]
    else:
        targets = [w for w in args if not w.startswith(("-", "+"))]
    return any(_GH_BUILT_NAME_RE.search(_assignment_name(w)) for w in targets)


def _assignment_name(word: str) -> str:
    m = _GH_NAME_PART_RE.match(word)
    return m.group(1) if m else word


def _changes_meaning(seg: _Segment, gh_at) -> bool:
    """True when a command can change what the line's words mean or run code the line does not show: alias, hash,
    enable, builtin, source, exec, trap, set (but -e, -u, -x, -v, -o pipefail and the like) and the like; a shell,
    eval, xargs or parallel; a script (a command word ending in `.sh`, or a first argument that does); a heredoc body as
    a command word; or a risky variable's name in any form (`NAME`, `NAME=`, `NAME+=`, `NAME[`: export, printf -v,
    read, a prefix; `-vNAME` as one word), but a GH_REPO= or GH_HOST= prefix before gh itself, which is read; or a
    name built by the shell (`$`, a backtick, `{`, a quote) in an export/declare/typeset/readonly/local word, a
    `printf -v` target or a `read` argument."""
    words = seg.words
    for k, w in enumerate(words):
        m = _GH_RISKY_WORD_RE.match(w)
        if m and not (gh_at is not None and k < gh_at and m.group(1) in ("GH_REPO", "GH_HOST") and m.group(2) == "="):
            return True
        if w.startswith("-v") and _GH_RISKY_WORD_RE.match(w, 2):
            return True  # `printf -vPATH …`, `printf -v'PATH' …`
    if not any(w.literal or w.endswith(".sh") or w.rsplit("/", 1)[-1].lower() in _GH_SUSPECT
               or w.rsplit("/", 1)[-1] in ("printf", "read") for w in words):
        return False
    info = _info(seg)
    last = info[-1][0] if info and info[-1][0] is not None else len(words)
    for k, name in info:
        if name == "set" and k is not None and _harmless_set(words[k + 1:]):
            continue
        if name in _GH_REWIRING or name in _GH_SHELLS or name.endswith(".sh") or (k is not None and words[k].literal):
            return True
        if k is not None and name in _GH_NAMING and _built_name(name, words[k + 1:]):
            return True
    return last + 1 < len(words) and words[last + 1].endswith(".sh")  # `python3 run.sh`, `nohup x.sh`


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
    Segments are compared in any case. An empty, `.` or `..` segment is unknown (one trailing `/` is allowed)."""
    parts = path.split("/")
    if parts and parts[-1] == "":
        parts.pop()
    if not parts or any(p in ("", ".", "..") for p in parts):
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

        The line is split as the shell would (quotes, escapes, comments, redirections, heredocs; the commands of a
        `$(…)`, backtick or `<(…)` substitution are runs of their own). A line with more than 64 words `gh` is not
        read. Every word `gh` in it must be accounted for: the command word of a gh run (`GH`, `"gh"`, `gh.exe`,
        behind `env` or `sudo`) that is read in full, or text in the arguments or heredoc of a command that does not
        run them (echo, printf, grep, rg, cat, git commit/log, …, a gh run's own arguments, a comment) whose output goes
        nowhere but the terminal or a pure reader: not to a file, not into a substitution, not out of a group. Anything
        else (`sh -c`, `eval`, `xargs`, `find -exec`, `ssh`, `> run.sh`, `| tee`, a function definition) is not read.
        `"$(cat <<'EOF'⏎…⏎EOF⏎)"`, the whole of a double-quoted word, is literal text.

        In a gh run, the first word must be one of gh's own commands: an alias or an extension is not read, nor are
        `gh alias set|import|delete`, `gh extension exec|install|…` and `gh copilot`; gh's other commands write to no
        issue. `gh [-R X] issue <verb> [args]` with flags anywhere after gh, or `gh api`. A verb's issues are its
        positionals (numbers, `#n` or issue URLs; transfer's second is the destination repository) and the values of
        its issue flags (`--parent`, `--add-blocked-by`, `--duplicate-of`, …, comma-separated); a number is in the
        repository of the last -R/--repo, else of a `GH_REPO=` prefix, else tracker.default_repo, which is not used
        after a `cd`, `pushd`, `popd`, `git -C`/`--git-dir`, `GIT_DIR=` or `env -C` earlier in the line. A `$` or
        backtick in an issue or api run is read only inside a quoted free-text value (`-b "$(cat body.md)"`, an api
        field value). `gh api`: a write method on `repos/<o>/<r>/issues/<n>[/…]` names that issue; on an endpoint that
        is plainly not an issue it is no issue write; any other write endpoint is not read (another host, a `.` or `..`
        or empty segment, a `%`, a backslash, a character that is not ASCII); GraphQL is read only from a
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
        if len(command) > MAX_LINE:
            return (), False, False
        count = 0
        for _hit in _GH_WORD_RE.finditer(command):
            count += 1
            if count > _GH_MAX_WORDS:
                return (), False, False
        scanner = _Scanner(command)
        try:
            scanner.scan(0, 0, False, False)
        except _Bad:
            return (), False, False
        keys: list[str] = []
        # a function, or `${PATH:=…}`-style assignment of a risky name, outside comments and heredoc bodies
        unreadable = count > 0 and (scanner.function_def
                                    or ("${" in command and _GH_RISKY_DEFAULT_RE.search(scanner.masked_text())))
        creates = moved = elsewhere = False
        runs = 0
        for seg in scanner.segments:
            words = seg.words
            gh_word = any(w.lower().startswith("gh") or "/" in w or "\\" in w for w in words)
            info = _info(seg) if gh_word else []
            at = info[-1][0] if info and info[-1][1] == "gh" else None
            if _changes_meaning(seg, at):
                unreadable = True
            if at is None:
                if not self._accounted(seg):
                    unreadable = True
                if any(w.lower().endswith(("cd", "pushd", "popd")) or w in ("-C", "--git-dir", "--work-tree")
                       or w.startswith(("--git-dir=", "--work-tree=")) for w in words):
                    info = _info(seg)
                    name = info[-1][1] if info else ""
                    if name in _GH_MOVE_COMMANDS or (name == "git" and any(
                            w in ("-C", "--git-dir", "--work-tree") or w.startswith(("--git-dir=", "--work-tree="))
                            for w in words)):
                        moved = True
                moved = moved or any(_GIT_DIR_ENV_RE.match(w) for w in words)
                elsewhere = elsewhere or any(_GH_ENV_RE.match(w) for w in words)
                continue
            runs += 1
            if any(i != at and w.expands and _GH_WORD_RE.search(w) for i, w in enumerate(words)) or any(
                    w.expands and _GH_WORD_RE.search(w) for w in seg.inputs):
                unreadable = True  # `${X:-gh …}`, an expanding heredoc that names gh
            before, after = words[:at], words[at + 1:]
            run_moved = moved or any(_GIT_DIR_ENV_RE.match(w) or w in _GH_CHDIR_FLAGS or w.startswith("--chdir=")
                                     for w in before)
            try:
                keys.extend(self._run_keys(before, after, ctx, run_moved))
            except _Unreadable as exc:
                unreadable = True
                creates = creates or exc.create
        if count and sum(cli_name(w) == "gh" for w in command_words(scanner.masked_text())) > runs:
            unreadable = True  # a gh run the splitter cannot see (a Windows path)
        if keys and elsewhere:
            unreadable = True  # `export GH_REPO=…; gh …`: the repository is not the one read
        if unreadable:
            return (), False, creates
        return tuple(dict.fromkeys(keys)), True, creates

    @staticmethod
    def _accounted(seg: _Segment) -> bool:
        """True when every gh word in a simple command that does not run gh is harmless text: there is none, or the
        command is one that does not run its arguments (echo, printf without -v, grep, rg, cat, which, type, git
        commit/log, brew install/info/…), the gh words are its arguments or its heredoc, none of them is substituted,
        it is not inside a group, and its output goes nowhere but the terminal or pure readers."""
        hits = [k for k, w in enumerate(seg.words) if _GH_WORD_RE.search(w)]
        inputs = [w for w in seg.inputs if _GH_WORD_RE.search(w)]
        if not hits and not inputs:
            return True
        if any(seg.words[k].expands for k in hits) or any(w.expands for w in inputs):
            return False
        if seg.grouped or not _flows(seg):
            return False
        info = _info(seg)
        if len(info) != 1 or info[0][0] is None:
            return False
        at, name = info[0]
        if at > 0:
            return False  # `PATH=… cat`, `GIT_PAGER='gh …' git log`: an assignment may change what runs
        if not _system_program(seg.words[at], name):
            return False  # `./cat`, `k/echo`: a program of that name, not the command
        args = seg.words[at + 1:]
        if name == "git":  # git log --output=FILE writes the text to a file
            return (bool(args) and args[0] in _GH_TEXT_GIT
                    and not any(a == "-o" or a.startswith("--output") for a in args))
        if name == "brew":
            return bool(args) and args[0] in _GH_TEXT_BREW
        if name == "printf":
            return not any(a.startswith("-v") for a in args)  # printf -v NAME assigns what it prints
        if name == "rg":
            return not any(a.startswith("--pre") for a in args)  # rg --pre runs a command
        return name in _GH_TEXT_COMMANDS

    def _run_keys(self, before, after, ctx: KeyContext, moved: bool) -> list[str]:
        """The issues one gh run writes to (raises _Unreadable)."""
        if any(w.glob or w.literal for w in before) or any(w.glob for w in after):
            raise _Unreadable  # a pattern or a brace the shell expands; a heredoc body as a prefix
        for w in before:
            if cli_name(w) in ("xargs", "parallel"):
                raise _Unreadable  # it adds words from its input
            m = _GH_ASSIGN_RE.fullmatch(w)
            if w.expands and not (m and not _GH_ENV_RE.match(w) and not _GIT_DIR_ENV_RE.match(w)):
                raise _Unreadable
        first = _first_index(after)
        if first is None:
            if any(w.expands for w in after):
                raise _Unreadable
            return []
        if any(w.expands for w in after[:first + 1]):
            raise _Unreadable  # the command gh runs, or a repository before it, is substituted
        sub = after[first]
        literal_at = [i for i, w in enumerate(after) if w.literal]
        if literal_at and (sub == "api" or not all(_literal_flag_value(after, i) for i in literal_at)):
            raise _Unreadable  # a heredoc body is text only as the value of a free-text flag
        rest = after[first + 1:]
        then = rest[_first_index(rest)] if _first_index(rest) is not None else None
        if (sub, then) in (("config", "set"), ("repo", "set-default")):
            raise _Unreadable  # it changes what later gh words do (the browser, the default repository)
        if sub in ("codespace", "cs") and then in ("ssh", "cp") and any(_GH_WORD_RE.search(w) for w in rest):
            raise _Unreadable  # it runs gh elsewhere
        if sub == "api":
            return self._api_keys(before, after, ctx, moved)
        if sub in ("alias",) + tuple(_GH_EXTENSION_COMMANDS):
            rest = after[first + 1:]
            at = _first_index(rest)
            if at is not None and rest[at].expands:
                raise _Unreadable
            reads = _GH_ALIAS_READS if sub == "alias" else _GH_EXTENSION_READS
            if at is None or rest[at] in reads:
                return []
            raise _Unreadable  # it defines what a gh word runs, or runs or installs an extension
        if sub in _GH_RUNS_CODE:
            raise _Unreadable
        if sub != "issue":
            if sub in _GH_BUILTINS:
                return []
            raise _Unreadable  # an alias or an extension: what it runs is not in the line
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
        if any(i not in free_at for i in literal_at):
            raise _Unreadable(create=verb in _GH_CREATE_VERBS)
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
        self._env(before, ctx)  # GH_HOST other than the tracker's: not read
        if hostname is not None and hostname.strip().lower() != host:
            raise _Unreadable  # another host: what its paths name is not known
        if re.search(r"[%\\]|[^\x00-\x7f]", endpoint):
            raise _Unreadable  # an encoded or escaped path may name another endpoint than it seems to
        path = endpoint
        if re.match(r"https?://", path, re.I):
            try:
                url = urlsplit(path)
            except ValueError:
                raise _Unreadable from None
            api_hosts = (host, "api.github.com") if host == "github.com" else (host,)
            if url.netloc.lower() not in api_hosts:
                raise _Unreadable
            path = url.path
        path = re.sub(r"^/?(?:api/v3/)?", "", path.split("?", 1)[0].split("#", 1)[0], flags=re.I)
        what = _api_endpoint(path)
        if what[0] == "none":
            return []
        if what[0] == "unknown":
            raise _Unreadable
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
