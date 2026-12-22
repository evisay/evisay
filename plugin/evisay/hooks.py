"""Claude Code hooks: session-start, user-prompt-submit, pre-tool-use.

Runs on Python 3.9 with only the stdlib and vendored PyYAML, so a missing venv still yields a
clear answer. The service is imported lazily through backend_factory; if that fails, gated calls
are blocked (fail closed) and everything else is allowed. PreToolUse deny = exit 2 + stderr.
"""
from __future__ import annotations

import fnmatch
import functools
import json
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from evisay import agent_bindings, dispatch
from evisay._yaml import yaml
from evisay.shell_forms import normalise

REGISTERED_AGENTS = {"test-reviewer": "test-reviewer", "explorer": "explorer", "tech-analyst": "tech-analyst"}
MARKER_AGENTS = {"test-reviewer", "explorer", "test-executor", "tech-analyst"}  # names of dispatch templates
FILE_WRITE_TOOLS = {"Write", "Edit", "NotebookEdit", "MultiEdit"}
POLICY_FILE = Path(__file__).resolve().parent / "policy" / "gates.yml"
SETUP_MSG = "Evisay's database is unavailable ({reason}). Run /evisay:setup, then retry."
# A subagent's first command binds it to its own agent run; the hook does the binding before the command runs.
# Claude Code runs commands with Bash, or on Windows also with a PowerShell tool: both get the same command rules.
SHELL_TOOLS = ("Bash", "PowerShell")
BIND_RE = re.compile(r'\b(?:evisay|assay)["\']?\s+dispatch\s+bind\s+([0-9a-f-]{36})\b')  # old name: assay
BINDABLE = set(REGISTERED_AGENTS) | {"test-executor"}  # registered agent types: each binds only its own agent's runs
NEED_KEY_MSG = ("could not read which issue this command writes to: give the issue number and -R group/project (or set "
                "tracker.default_repo), then approve with evisay gate approve <KEY> tracker_write")
GITHUB_NEED_KEY_MSG = ("could not read which issue this command writes to: the line mentions gh and could not be read "
                       "as written; run the gh command on its own line with literal arguments, and if it writes to an "
                       "issue, give the issue number and -R owner/repo (or set tracker.default_repo), then approve "
                       "with evisay gate approve <KEY> tracker_write")
CLI_MAX_LINE = 32_768  # the command parsers read no longer line (github_keys.MAX_LINE)
TOO_LONG_HINT = ("the command is too long for the gate to read; put long text in a file (--body-file) and pass the "
                 "file instead")


def _need_key_msg(command: str, ttype_cache: list) -> str:
    """The refusal for a write the parser could not read: the too-long hint for a line over the cap, else how to name
    the issue (owner/repo on GitHub, group/project elsewhere)."""
    if len(command) > CLI_MAX_LINE:
        return TOO_LONG_HINT
    return GITHUB_NEED_KEY_MSG if ttype_cache and ttype_cache[0][0] == "github" else NEED_KEY_MSG


UNBOUND_MSG = "run `evisay dispatch bind <agent run id>` from your prompt first; every other tool is held until then."


@dataclass
class Decision:
    allow: bool
    message: str | None = None


def load_policy(path: Path | None = None) -> dict:
    raw = yaml.safe_load((path or POLICY_FILE).read_text(encoding="utf-8")) or {}
    groups = {k: list(v or []) for k, v in (raw.get("tool_groups") or {}).items()}
    patterns = dict(raw.get("bash_patterns") or {})

    def tools(items):
        out = []
        for it in items or []:
            out.extend(groups.get(it[1:], []) if str(it).startswith("$") else [it])
        return out

    def bash(items):
        out = []
        for it in items or []:
            if str(it).startswith("$"):
                if it[1:] not in patterns:  # a misspelt name would never match, and the rule would silently fail open
                    raise ValueError(f"gate policy names unknown bash pattern '{it}' (bash_patterns has no '{it[1:]}')")
                out.append(patterns[it[1:]])
            else:
                out.append(it)
        return out

    profiles = {}
    for name, block in (raw.get("profiles") or {}).items():
        block = block or {}
        profiles[name] = {
            "deny_tools": tools(block.get("deny_tools")),
            "deny_bash": bash(block.get("deny_bash")),
            "require": [{**r, "tools": tools(r.get("tools")), "bash": bash(r.get("bash"))}
                        for r in block.get("require") or []],
        }
    return {"groups": groups, "patterns": patterns, "profiles": profiles}


def effective_rules(policy: dict, profile: str) -> dict:
    empty = {"deny_tools": [], "deny_bash": [], "require": []}
    base = policy["profiles"].get(profile) or empty
    layers = [] if profile in SESSION_WIDE else [policy["profiles"].get("_subagent") or empty]
    if os.environ.get("EVISAY_CI") == "1":  # in CI nobody approves or posts from the Claude run, the main one included
        layers.append(policy["profiles"].get("_ci") or empty)
    if not layers:
        return base
    return {k: [*(x for layer in layers for x in layer.get(k, [])), *base.get(k, [])] for k in empty}


OUTSIDER = "outsider"  # a subagent that is not Evisay's: no binding, no evisay: type, no marker
SESSION_WIDE = ("main", OUTSIDER)  # profiles that get no subagent rules: Evisay's gates stay out of their work


def _subagent(payload: dict) -> tuple[str, dict | None]:
    """The profile of whoever makes the call, and the context that granted it: the agent run binding (its item and
    project), a legacy marker, or None."""
    agent_id = payload.get("agent_id")
    if not agent_id:
        return "main", None
    binding = agent_bindings.read(str(agent_id))
    if binding is not None:
        agent = binding.get("agent")
        return (str(agent) if agent in MARKER_AGENTS else "subagent-unknown"), binding
    if str(payload.get("agent_type") or "").startswith("evisay:"):
        return "unbound", None  # Evisay's own agents are held until they bind to their agent run
    # Legacy single active-agent marker, kept so an upgrade in the middle of a run keeps working (remove later).
    marker = dispatch.read_marker()
    if marker and marker.get("agent") in MARKER_AGENTS:
        return str(marker["agent"]), {"item": marker.get("key")}
    # Not one of Evisay's agents (the user's own skills and agents): only Evisay's approvals and secrets are guarded.
    return OUTSIDER, None


def resolve_profile(payload: dict) -> str:
    return _subagent(payload)[0]


def _bind(payload: dict, run_id: str, backend_factory: Callable[[], Any]) -> str | None:
    """Bind the calling subagent to agent run `run_id` (database row, then the local binding file).
    Returns why it was refused, or None once bound. Any doubt refuses: the agent stays held."""
    try:
        svc = backend_factory()
    except Exception as exc:
        return SETUP_MSG.format(reason=getattr(exc, "message", None) or str(exc) or type(exc).__name__)
    raw_type = str(payload.get("agent_type") or "")
    agent_type = raw_type[len("evisay:"):] if raw_type.startswith("evisay:") else raw_type
    try:
        run = svc.get_agent_run(run_id)
        if agent_type in BINDABLE:
            if run.agent != agent_type:
                return f"this agent run belongs to {run.agent}; a {agent_type} agent cannot bind it."
        elif raw_type != "general-purpose":  # the fallback attempt of every dispatch; nothing else binds a run
            return (f"this agent run belongs to {run.agent}; only that agent (or its general-purpose fallback) "
                    "may bind it.")
        run = svc.bind_agent_run(run_id, str(payload["agent_id"]), payload.get("session_id") or None)
    except Exception as exc:
        if getattr(exc, "code", None) in ("conflict", "invalid", "not_found"):
            return getattr(exc, "message", None) or str(exc)
        return SETUP_MSG.format(reason=getattr(exc, "message", None) or str(exc) or type(exc).__name__)
    try:
        agent_bindings.write(str(payload["agent_id"]), {"agent_run_id": str(run.id), "agent": run.agent,
                                                        "item": run.item, "mode": run.mode,
                                                        "project": run.project_key})
    except OSError as exc:
        return f"could not record the binding ({exc}); run `evisay dispatch bind {run_id}` again."
    return None


def _tool_input(payload: dict) -> dict:
    ti = payload.get("tool_input")
    if not isinstance(ti, dict):
        return {}
    inner = ti.get("inputs")
    if isinstance(inner, dict) and isinstance(ti.get("name"), str):
        return {**inner, "_operation": ti["name"]}
    return ti


def tool_names(payload: dict) -> list[str]:
    """The tool name plus, for executeRead/Write wrappers, the wrapped operation as mcp__<server>__<op>."""
    tool = str(payload.get("tool_name") or "")
    names = [tool]
    ti = payload.get("tool_input")
    if isinstance(ti, dict) and tool.endswith(("executeRead", "executeWrite", "executeDestructive")) \
            and isinstance(ti.get("name"), str):
        names.append(tool.rsplit("__", 1)[0] + "__" + ti["name"])
    return names


def _matches(names: list[str], patterns: list[str]) -> bool:
    return any(fnmatch.fnmatchcase(n, p) for n in names for p in patterns)


_SHIM_KEY = re.compile(r"\b[A-Z][A-Z0-9]{1,15}-\d+\b")


class _ShimKeys:
    """Hook-local Jira/YouTrack key reading, used when the tracker registry cannot be loaded or fails."""

    class _Match:
        def __init__(self, key: str):
            self.key = key

    def find(self, text: str) -> list:
        return [self._Match(m.group()) for m in _SHIM_KEY.finditer(text)]

    def at_start(self, text: str):
        m = _SHIM_KEY.match(text.strip())
        return m.group() if m else None


_SHIM = _ShimKeys()


def _active_format():
    try:
        from evisay.trackers import active

        return active.active_format()
    except Exception:  # noqa: BLE001  (the hook must never fail on the registry or the cache)
        return _SHIM


def _rule_tracker_type(backend_factory: Callable[[], Any], svc_box: list,
                       bound_project: str | None = None) -> tuple[str | None, str | None]:
    """The tracker type, for rules scoped to trackers, of the project a subagent is bound to (`bound_project`) or else
    of the active project, and why the call must be refused (or None).
    The remembered type is used when there is one; otherwise the project is read from the database (the backend is
    kept in svc_box for the gate check) and remembered. A database that cannot answer refuses: a tracker-scoped rule
    never fails open. Without an active project there is nothing to gate."""
    try:
        from evisay import config

        project = bound_project or config.load().get("active_project")
    except Exception as exc:  # noqa: BLE001
        return None, SETUP_MSG.format(reason=getattr(exc, "message", None) or str(exc) or type(exc).__name__)
    if not project:
        return None, None
    try:
        from evisay.trackers import active

        known = active.entry(str(project))
    except Exception:  # noqa: BLE001  (an unreadable cache: ask the database)
        known = None
    if known is not None:
        return known.get("type"), None
    try:
        svc = svc_box[0] if svc_box else backend_factory()
        svc_box[:] = [svc]
        settings = svc.get_project(str(project)).settings or {}
    except Exception as exc:  # noqa: BLE001
        if getattr(exc, "code", None) == "not_found":
            return None, None  # the active project does not exist: nothing to gate
        return None, SETUP_MSG.format(reason=getattr(exc, "message", None) or str(exc) or type(exc).__name__)
    try:
        from evisay.trackers import active

        active.remember_settings(str(project), settings)
    except Exception:  # noqa: BLE001
        pass
    tracker = settings.get("tracker") if isinstance(settings, dict) else None
    kind = tracker.get("type") if isinstance(tracker, dict) else None
    return (kind if isinstance(kind, str) and kind else None), None


@functools.lru_cache(maxsize=16)
def _command_forms(command: str) -> tuple[str, ...]:
    """The command as written, and the copy with each command word written plainly (`"glab"`, `GLAB`, `glab.exe`,
    `g\\lab`, a continued line, `env X=1 glab` -> `glab`) when it differs. A deny_bash pattern or a require rule's bash
    pattern matches when it matches either: a pattern can only match more than it did on the command alone."""
    try:
        plain = normalise(command)
    except Exception:  # noqa: BLE001  (never fail the hook on a line the normaliser cannot read)
        return (command,)
    return (command,) if plain == command else (command, plain)


# `(?s)` and `\A(?:(?!\bglab\b).)*` (the "first glab" prefix) may come before the word
_LEADING_CLI_RE = re.compile(r"(?:\(\?[a-zA-Z]+\))?(?:\\A\(\?:\(\?!\\b(?:glab|gh|az)\\b\)\.\)\*)?\\b(glab|gh|az)(?=\\b|\\s)")


@functools.lru_cache(maxsize=256)
def _required_cli(pattern: str) -> str | None:
    """The vendor CLI word a pattern starts with (`(?s)\\bglab\\b…`, `\\bgh\\s+…`), which every match must contain."""
    m = _LEADING_CLI_RE.match(pattern)
    return m.group(1) if m else None


def _bash_matches(pattern: str, forms: tuple[str, ...]) -> bool:
    """True when the pattern is found in the command or its plain copy. A pattern that starts with a CLI word is not
    run on a command in which that word does not occur at all (in any case): it could not match, and a long command
    (a heredoc) would otherwise be scanned by every CLI rule."""
    word = _required_cli(pattern)
    if word is not None and not any(word in form.lower() for form in forms):
        return False
    return any(re.search(pattern, form) for form in forms)


@functools.lru_cache(maxsize=16)
def _parser_forms(command: str) -> tuple[str, ...]:
    """_command_forms and a copy with every word's shell quoting removed (`iss''ue`, `cl"o"se`, `c\\lose` -> `close`),
    for the rules whose commands a key format's parser reads (`cli_keys`): their coarse patterns must see the words
    however they are quoted, and the parser then decides. Other rules never see this copy."""
    forms = _command_forms(command)
    if len(command) > CLI_MAX_LINE:  # the parser will not read it: a cheap copy that shows a quoted word just as well
        bare = re.sub(r"[\"'\\]", "", command.replace("\\\n", ""))
        return forms if bare in forms else (*forms, bare)
    try:
        from evisay.shell_forms import join_continuations, unquote

        bare = unquote(join_continuations(command))
    except Exception:  # noqa: BLE001
        return forms
    return forms if bare in forms else (*forms, bare)


def _parser_formats(trackers: list[str]) -> dict | None:
    """{tracker type: key format} when every tracker a rule names has a format that reads CLI lines (`cli_keys`);
    else None (the rule is decided by its patterns and `cli_key`, as before)."""
    if not trackers:
        return None
    try:
        from evisay import trackers as registry

        formats = {t: registry.get(t).keys for t in trackers}
    except Exception:  # noqa: BLE001
        return None
    return formats if all(callable(getattr(f, "cli_keys", None)) for f in formats.values()) else None


def _cli_read(fmt: Any, command: str, svc_box: list) -> tuple[list[str], bool, bool]:
    """(keys, readable, creates) of a command read by a format with `cli_keys` (and optionally `cli_creates`); a
    parser that fails reads nothing."""
    try:
        ctx = _cli_context(svc_box[0] if svc_box else None)
        keys, readable = fmt.cli_keys(command, ctx)
        creates = fmt.cli_creates(command, ctx) if callable(getattr(fmt, "cli_creates", None)) else False
        return [str(k) for k in keys], bool(readable), bool(creates)
    except Exception:  # noqa: BLE001
        return [], False, False


def _rule_applies(rule: dict, names: list[str], tool: str, command: str, ttype: Callable[[], str | None],
                  ttype_cache: list, svc_box: list) -> tuple[str | None, tuple | None, bool]:
    """How a require rule applies to this call: (via, parsed, refused). via is "tools", "bash" or None; parsed is
    what the tracker's parser read in the command, for a bash rule whose trackers all have one; refused is True when
    the rule names trackers, matched, and the tracker type cannot be read (the caller refuses with the reason).
    A rule with `trackers` applies only when the active project's tracker type is listed. A bash rule read by a parser
    applies only to a line that writes to an issue or cannot be read (readable with no keys: a read); with
    `cli: create`, only to a line that creates an issue. When the type cannot be read, a line such a parser reads as a
    read is not refused."""
    trackers = [str(t) for t in rule.get("trackers") or []]
    formats = _parser_formats(trackers) if tool in SHELL_TOOLS else None
    if _matches(names, rule.get("tools") or []):
        via = "tools"
    elif tool in SHELL_TOOLS and any(_bash_matches(p, _parser_forms(command) if formats else _command_forms(command))
                                     for p in rule.get("bash") or []):
        via = "bash"
    else:
        return None, None, False
    if not trackers:
        return via, None, False
    current = ttype()
    if ttype_cache and ttype_cache[0][1]:
        if via == "bash" and formats:
            reads = [_cli_read(f, command, svc_box) for f in formats.values()]
            if all(readable and not keys and not creates for keys, readable, creates in reads):
                return None, None, False  # a read in every tracker the rule names
        return None, None, True
    if current not in trackers:
        return None, None, False
    if via != "bash" or not formats:
        return via, None, False
    parsed = _cli_read(formats[current], command, svc_box)
    keys, readable, creates = parsed
    if rule.get("cli") == "create":
        return (via, parsed, False) if creates else (None, None, False)
    if readable and not keys:
        return None, None, False  # writes to no issue
    return via, parsed, False


def _cli_key(command: str, svc: Any) -> str | None:
    """The story key a vendor-CLI command names, read with the active tracker's key format."""
    try:
        return _active_format().cli_key(command, _cli_context(svc))
    except Exception:  # noqa: BLE001
        found = _SHIM.find(command)
        return found[0].key if found else None


def _cli_keys(command: str, svc: Any) -> tuple[list[str], bool]:
    """(the story keys a vendor-CLI command writes to, whether the command could be read), with the active tracker's
    key format: its `cli_keys` when it has one (several keys per command), else its single `cli_key`. A `cli_keys`
    that fails is a command that could not be read."""
    fmt = _active_format()
    if callable(getattr(fmt, "cli_keys", None)):
        try:
            keys, readable = fmt.cli_keys(command, _cli_context(svc))
            return [str(k) for k in keys], bool(readable)
        except Exception:  # noqa: BLE001
            return [], False
    key = _cli_key(command, svc)
    return ([key] if key else []), True


def _cli_context(svc: Any):
    """The key context of a vendor-CLI command: the active project's default repository and tracker URL."""
    from evisay.trackers.keys import KeyContext

    default_repo = base_url = None
    try:
        from evisay import config
        from evisay.trackers import active

        project = config.load().get("active_project")
        known = active.entry(project) if project else None
        if known is not None:
            default_repo, base_url = known.get("default_repo"), known.get("base_url")
        elif project:
            tracker = (svc.get_project(project).settings or {}).get("tracker") or {}
            default_repo, base_url = tracker.get("default_repo"), tracker.get("base_url")
    except Exception:  # noqa: BLE001
        default_repo = base_url = None
    return KeyContext(default_repo=default_repo, base_url=base_url)


def issue_key(payload: dict) -> str | None:
    ttype = None
    try:
        from evisay.trackers import DEFAULT_KEYS, active

        ttype = active.active_tracker()
        fmt = ttype.keys if ttype else DEFAULT_KEYS
    except Exception:  # noqa: BLE001
        fmt = _SHIM
    try:
        tool_input = _tool_input(payload)
        if ttype is not None and ttype.mcp_issue_key is not None and isinstance(tool_input, dict):
            found = ttype.mcp_issue_key(tool_input)
            if found:
                return found
    except Exception:  # noqa: BLE001
        pass

    def walk(v: Any):
        if isinstance(v, str):
            try:
                found = fmt.find(v)
            except Exception:  # noqa: BLE001
                found = _SHIM.find(v)
            return found[0].key if found else None
        if isinstance(v, dict):
            for k in ("issueId", "issueIdOrKey", "issueKey", "issue", "key", "id"):
                if k in v:
                    found = walk(v[k])
                    if found:
                        return found
            for x in v.values():
                found = walk(x)
                if found:
                    return found
        if isinstance(v, list):
            for x in v:
                found = walk(x)
                if found:
                    return found
        return None
    return walk(_tool_input(payload))


READ_TOOLS = {"Read", "Grep", "Glob"}
RAW_READERS = re.compile(r"\b(cat|head|tail|less|more|grep|egrep|rg|ag|jq|sed|awk|python[0-9.]*|node|ruby|perl|base64|"
                         r"xxd|od|strings|cp|mv|tar|zip|curl|scp|rsync|open)\b")
# A search or copy of the home folder (under either name): one of these words, then the folder or its variable later
# in the same command (no `|`, `;` or `&` between). It starts only where a command starts and finds the first such word there
# once (the lookahead and \1 do not backtrack), so it is linear; it matches exactly the lines that
# `\b(grep|…|cp)\b[^|;&]*(\.(?:evisay|assay)\b|(?:EVISAY|ASSAY)_HOME)` matched (that one was quadratic: 69 s on
# 150 KB of `cp `).
QA_HOME_SEARCH = re.compile(r"(?:^|(?<=[|;&]))(?=([^|;&]*?\b(?:grep|rg|ag|ack|find|tar|zip|rsync|cp)\b))\1"
                            r"[^|;&]*(?:\.(?:evisay|assay)\b|(?:EVISAY|ASSAY)_HOME)")
# One command on one line, and its path is a plain literal path ending it: no `..`, no `$` or backticks (a
# substitution could append any file), and no `;`, `&`, `|`, `<`, `>` or newline (a second command could read a
# session). Quotes may wrap the path, and inside matching quotes a space is allowed (a home folder with a space).
_PLAIN = r"[A-Za-z0-9_./~+@-]"
STATE_LOAD = re.compile(
    rf"\A[ \t]*(?:{_PLAIN}*/)?playwright-cli\b[^|;&<>`$\r\n]*[ \t]state-load[ \t]+(?![^\r\n]*\.\.)"
    rf"(?:{_PLAIN}*/state/browser/{_PLAIN}+|'[A-Za-z0-9_./~+@ -]*/state/browser/[A-Za-z0-9_./~+@ -]+'"
    rf"|\"[A-Za-z0-9_./~+@ -]*/state/browser/[A-Za-z0-9_./~+@ -]+\")[ \t]*\Z")


def _protected(paths_mod) -> list[Path]:
    from evisay import mcp_secrets

    return [paths_mod.secrets_file().expanduser().resolve(), paths_mod.browser_state_dir().expanduser().resolve(),
            paths_mod.agent_bindings_dir().expanduser().resolve(), mcp_secrets.path().expanduser().resolve()]


def _touches_protected(target: Path, home: Path, protected: list[Path]) -> bool:
    for p in protected:
        if target == p or p in target.parents:
            return True  # the secret itself or inside it
        if target in p.parents and (target == home or home in target.parents):
            return True  # a folder of Evisay's home that contains it (a recursive search would reach it)
    return False


def _qa_home_access(tool: str, ti: dict, profile: str = "") -> str | None:
    """Subagents may not write Evisay's own files (config, marker, secrets), nor read secrets or saved
    browser sessions by any means. The tech analyst may write only to temporary folders."""
    from evisay import paths

    home = paths.home().expanduser().resolve()
    protected = _protected(paths)
    if tool in SHELL_TOOLS:
        command = str(ti.get("command") or "")
        if "/net/" in command and RAW_READERS.search(command):
            return "raw network captures hold secrets until `evisay run network` redacts them; agents never read them."
        if "tm-operation" in command:
            return "the publish operation's state file is written only by `evisay tm approve` from the main session."
        if (("state/browser" in command or "secrets.yml" in command or "playwright-mcp-secrets" in command
             or "PLAYWRIGHT_MCP_SECRETS_FILE" in command) and not STATE_LOAD.match(command)):
            return "secrets and saved browser sessions are never readable by agents; the browser driver loads them itself."
        if re.search(r"\bstate-load\b", command) and not STATE_LOAD.match(command):
            return "state-load takes only a saved browser session (a file under state/browser/)."
        # the home folder under either name (old name: ~/.assay is used in place after the rename)
        if QA_HOME_SEARCH.search(command):
            return "searching or copying Evisay's home folder is reserved for the main session."
        return None
    if tool not in FILE_WRITE_TOOLS and tool not in READ_TOOLS:
        return None
    raw = ti.get("file_path") or ti.get("notebook_path") or ti.get("path")
    if not isinstance(raw, str) or not raw:
        return None
    try:
        target = Path(raw).expanduser().resolve()
    except OSError:
        return None
    if tool in READ_TOOLS:
        tmp = paths.tmp_dir().expanduser().resolve()
        if (tmp in target.parents) and "net" in target.relative_to(tmp).parts:
            return "raw network captures hold secrets until `evisay run network` redacts them; agents never read them."
        if _touches_protected(target, home, protected):
            return "secrets and saved browser sessions are never readable by agents; the browser driver loads them itself."
        return None
    if profile == "tech-analyst":
        import tempfile

        allowed = [paths.tmp_dir().expanduser().resolve(), Path(tempfile.gettempdir()).resolve(),
                   Path("/tmp").resolve(), Path("/private/tmp")]
        if not any(target == a or a in target.parents for a in allowed):
            return "the tech analyst writes only to temporary files (~/.evisay/tmp); it never changes repositories."
        return None
    if target == home or home in target.parents:
        return f"Evisay's own files under {home} are written only through evisay commands from the main session."
    return None


RUN_CODE_TOOL = "mcp__*__browser_run_code*"


def _capture_script_call(payload: dict) -> bool:
    """A Playwright MCP "run code" call that runs one of Evisay's own network-capture scripts, unchanged, by file name
    (no inline code). It is the one run-code call a helper agent may make: the scripts only record the browser's own
    requests for `evisay run network`, and return a count."""
    import hashlib

    tool = str(payload.get("tool_name") or "")
    ti = payload.get("tool_input")
    if not fnmatch.fnmatchcase(tool, RUN_CODE_TOOL) or not isinstance(ti, dict):
        return False
    name = ti.get("filename")
    if ti.get("code") or not isinstance(name, str) or not name.strip():
        return False
    from evisay import network

    path = Path(name).expanduser()
    if not path.is_absolute():
        path = Path(str(payload.get("cwd") or ".")) / path
    try:
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        shipped = {hashlib.sha256(p.read_bytes()).hexdigest() for p in network.capture_scripts()}
    except OSError:
        return False
    return digest in shipped


UI_MSG = "the Evisay UI is for the person, not for agents"
HOST_PORT = re.compile(r"(\[[0-9A-Fa-f:.]+\]|[A-Za-z0-9_.-]+):(\d{1,10})(?!\d)")


def _ui_port() -> int | None:
    """The running UI's port from ui.json, or None when no UI is recorded."""
    from evisay import paths

    try:
        port = json.loads(paths.ui_state_file().read_text(encoding="utf-8")).get("port")
    except (OSError, ValueError, AttributeError):
        return None
    return port if isinstance(port, int) and not isinstance(port, bool) else None


def _strings(v: Any):
    if isinstance(v, str):
        yield v
    elif isinstance(v, dict):
        for k, x in v.items():
            yield str(k)
            yield from _strings(x)
    elif isinstance(v, (list, tuple)):
        for x in v:
            yield from _strings(x)


def _loopback(host: str) -> bool:
    """Any spelling a browser or HTTP client would take to this machine: localhost (with a trailing dot or as a
    *.localhost name), loopback or unspecified IPv4/IPv6, and the short, integer and hex IPv4 forms (127.1,
    2130706433, 0x7f000001, 0)."""
    import ipaddress
    import socket

    h = host.strip("[]").rstrip(".").lower()
    if h == "localhost" or h.endswith(".localhost"):
        return True
    try:
        ip = ipaddress.ip_address(h)
    except ValueError:
        try:
            ip = ipaddress.IPv4Address(socket.inet_aton(h))
        except (OSError, ValueError):
            return False
    mapped = getattr(ip, "ipv4_mapped", None)
    if mapped is not None:
        ip = mapped
    return ip.is_loopback or ip.is_unspecified


def _names_ui(ti: Any) -> bool:
    """Any string in the tool input naming <loopback host>:<ui port>, whatever the tool."""
    port = _ui_port()
    if port is None:
        return False
    from urllib.parse import unquote

    for raw in _strings(ti):
        text = raw
        for _ in range(3):  # %XX escapes, possibly nested (%2531 -> %31 -> 1)
            decoded = unquote(text)
            if decoded == text:
                break
            text = decoded
        for m in HOST_PORT.finditer(raw + "\n" + text):
            if int(m.group(2)) == port and _loopback(m.group(1)):
                return True
    return False


# The phase rail's budget: connect, statement and lock time, applied per connection and per statement (not once per hook
# call). It is a property of the backend the rail builds (`_rail_backend`). On the gated path the rail reuses the
# gate check's own backend instead, which is unbudgeted: that call already fails closed on its own errors.
RAIL_BUDGET_MS = 2000
_A = r"(?:^\s*|[;&|(\n]\s*|/)evisay[\"']?\s+"  # command position only: not inside a quoted argument
IMPLICIT_PHASES: list[tuple[re.Pattern, str]] = [
    (re.compile(_A + r"test\s+(draft|revise)\b"), "test_design"),
    (re.compile(_A + r"kb\s+(propose|revise)\b"), "knowledge"),
    (re.compile(_A + r"run\s+start\b"), "execution"),
    (re.compile(_A + r"bug\s+(draft|create)\b"), "triage"),
    (re.compile(_A + r"source\s+add\s[^|;&\n]*--kind\s+code\b"), "tech_analysis"),
    (re.compile(_A + r"artifact\s+save\s[^|;&\n]*--kind\s+analysis\b"), "analysis"),
    (re.compile(_A + r"artifact\s+save\s[^|;&\n]*--kind\s+grooming\b"), "grooming"),
    (re.compile(_A + r"artifact\s+save\s[^|;&\n]*--kind\s+review\b"), "test_review"),
    (re.compile(_A + r"artifact\s+save\s[^|;&\n]*--kind\s+exploration_report\b"), "exploration"),
]


PHASE_CMD = re.compile(_A + r"session\s+phase\b")


def implicit_phase(command: str) -> str | None:
    """The session phase an `evisay` command implies (first match wins), or None."""
    for pattern, phase in IMPLICIT_PHASES:
        if pattern.search(command):
            return phase
    return None


def _log_implicit_phase(payload: dict, context: dict | None, get_svc: Callable[[], Any]) -> None:
    """The phase rail: log the phase a mapped evisay command implies, for skills that forget to. Never changes the
    decision and never raises; connects to the database only when the command maps."""
    try:
        if str(payload.get("tool_name") or "") not in SHELL_TOOLS:
            return
        phase = implicit_phase(str(_tool_input(payload).get("command") or ""))
        if not phase:
            return
        ctx = context or {}
        key = ctx.get("item") or issue_key(payload)  # a bound agent's own item wins over keys in its command text
        if not key:
            return
        get_svc().log_phase(key, phase, agent_run_id=ctx.get("agent_run_id"), implicit=True,
                                    project=ctx.get("project"))
    except Exception:
        return


def _tm_not_this_projects_tool(tool: str, project: str | None) -> bool:
    """True when the call is outside Evisay's work: no project is active (or bound), the project has no
    test-management tool, or the server is a catalog server of another tool than the project's. Until the project's
    tool is remembered (the next session start writes it), every test-management server stays gated."""
    from evisay import integrations
    from evisay.trackers import active
    from evisay.tm import operation

    known, used = active.tm_tool(project)
    if not known:
        return False
    if used is None:
        return True
    catalog = integrations.tools("test_management")
    if used not in catalog:
        return False  # an Other tool: its server could be any of them
    server = operation._server_part(tool)
    ids = {m[0] for m in integrations.gate_servers(server)[0]} if server else set()
    tools_of = {s["id"]: t for t, spec in catalog.items() for s in spec["servers"]}
    return bool(ids) and all(i in tools_of for i in ids) and used not in {tools_of[i] for i in ids}


def _tm_gate(tool: str, profile: str, project: str | None = None,
             designing: Callable[[str | None], str | None] | None = None) -> str | None:
    """The publish gate: a tool of a test-management MCP server that is not on its read allow-list is a write.
    Evisay's own agents never write there, open operation or not. The user's session and their own agents write there
    freely, except while someone is designing or reviewing tests in an open Evisay session (`designing`: that
    session's key, or None): then only under a publish operation (evisay tm approve, after the user's yes). Only the
    active (or bound) project's own tool is gated: work outside Evisay passes. A failure to decide refuses the call."""
    try:
        from evisay.tm import operation

        gated, _why = operation.classify(tool)
        if not gated:
            return None
        if _tm_not_this_projects_tool(tool, project):
            return None
        if profile not in SESSION_WIDE:
            return (f"Writing to {tool} is reserved for the main session: return the request to it; it runs "
                    "evisay tm approve after the user said yes.")
        if operation.current() is not None:
            return None
        busy = designing(project) if designing else None
        if busy is None:
            return None  # no test design or review going on: the user's own work
    except Exception as exc:
        return f"Writing to {tool} needs your approval first (the publish gate could not be checked: {exc})."
    return (f"Tests are being designed or reviewed in {busy}: writing to {tool} needs your approval first (the main "
            "session runs evisay tm approve after you said yes).")


TRACKER_WRITE_MSG = "Writing to {key} in the tracker needs the user's approval first: evisay gate approve {key} tracker_write"


def _tracker_write_message(rules: dict) -> str:
    """Today's tracker_write message: the policy's tools rule for the tracker_write gate."""
    for rule in rules.get("require") or []:
        if rule.get("gate") == "tracker_write" and rule.get("tools") and rule.get("message"):
            return str(rule["message"])
    return TRACKER_WRITE_MSG


def _tracker_mcp_gate(tool: str, tool_input: dict, profile: str, rules: dict, ttype: Callable[[], str | None],
                      ttype_cache: list, svc_box: list, backend_factory: Callable[[], Any]) -> str | None:
    """The tracker MCP gate, for trackers whose catalog entry has a map (azure; Jira and YouTrack have none and keep
    the glob rules). The call is classified by integrations.tracker_classify. A subagent never writes work items on a
    recognised tracker server (create or key write, an unreadable one included), whatever its project's tracker type
    (M1); on another vendor's server only for a tool that vendor's map names. Its repository writes (scope tools:
    pull and merge requests, branches) pass, except for tech-analyst and in CI (EVISAY_CI=1); an error in the
    classification is denied. In the main session a key write needs the tracker_write gate of every key's story
    (a key without a QA session passes), creates and scope writes pass. Reads and unrecognised tools pass here, so the
    glob rules still apply after. The project's tracker type is read only for a tool a mapped tracker recognises; a
    failure to decide refuses the call."""
    try:
        from evisay import integrations

        mapped = integrations.mapped_tracker_types()
    except Exception:  # noqa: BLE001  (the catalog cannot be read: classify for every registered tracker)
        try:
            from evisay import trackers

            mapped = list(trackers.names())
        except Exception:  # noqa: BLE001
            mapped = []
    if profile in SESSION_WIDE:
        return None  # the user's session and their own agents write to their tracker freely (Evisay's own commands check)
    if not mapped:
        return None
    found: dict = {}
    for kind in mapped:
        try:
            c = integrations.tracker_classify(tool, tool_input, kind)
        except Exception as exc:  # noqa: BLE001
            c = {"kind": "error", "why": str(exc) or type(exc).__name__}
        if c.get("kind") != "unrecognised":
            found[kind] = c
    if not found:
        return None  # not a tracker server: nothing to decide, and no database call
    current = ttype()
    if ttype_cache and ttype_cache[0][1]:
        return ttype_cache[0][1]
    if profile != "main":
        # A subagent's repository writes (scope tools: pull and merge requests, branches) are not tracker writes. Per
        # matched tracker type: a key write or create is denied (for a type other than the project's only when its map
        # names the tool, so a tool the map does not name passes); a scope write passes, except for tech-analyst and in
        # CI; an error is denied. For a type other than the project's only real recognition counts (recognise hints,
        # a detected server, a custom entry), never "the server name contains the tracker type".
        # tech-analyst and CI keep main's decision for a tool another vendor's map does not name: denied.
        scope_denied = profile == "tech-analyst" or os.environ.get("EVISAY_CI") == "1"
        writes = []
        repo_writes = set()  # the kinds denied for a scope (repository) write only
        for kind, c in found.items():
            if kind != current:
                try:
                    c = integrations.tracker_classify(tool, tool_input, kind, by_name=False)
                except Exception as exc:  # noqa: BLE001
                    c = {"kind": "error", "why": str(exc) or type(exc).__name__}
            k = c.get("kind")
            if k in ("write", "create") and kind != current:
                try:
                    names = integrations.tracker_names_tool(tool, kind)
                except Exception:  # noqa: BLE001
                    names = True  # cannot decide: refuse
            else:
                names = True
            if (k == "error" or (k in ("write", "create") and (names or scope_denied))
                    or (k == "scope" and scope_denied)):
                writes.append(kind)
                if k == "scope":
                    repo_writes.add(kind)
        if not writes:
            return None
        if writes[0] == "github" and "github" in repo_writes:  # a pull request or repository tool, not an issue write
            return ("writing to GitHub is reserved for the main session: return the request to it (repository writes "
                    "are not available to this agent)")
        try:
            from evisay import trackers

            label = trackers.get(writes[0]).label
        except Exception:  # noqa: BLE001
            label = writes[0]
        return f"writing to {label} is reserved for the main session: return the request to it"
    c = found.get(current) if current else None
    if c is None:
        return None  # the project's tracker is not one with a map, or does not know this server
    try:
        from evisay import trackers

        label = trackers.get(str(current)).label
    except Exception:  # noqa: BLE001
        label = str(current)
    if c["kind"] == "error":
        return f"writing to {label} needs your approval first (the tracker gate could not be checked: {c['why']})."
    if c["kind"] in ("read", "unrecognised"):
        return None
    if c["kind"] != "write":
        return None
    if c.get("unreadable"):  # it names work items no one can check: fail closed
        if c.get("hint"):
            return f"could not read the issue in {tool}: {c['hint']}"
        if current == "github":  # a comment or sub-issue id: GitHub has issues, not work items
            return (f"could not read the issue in {tool}; ask the user to approve with evisay gate approve <KEY> "
                    "tracker_write after naming the issue")
        return (f"could not read the work item id in {tool}; ask the user to approve with evisay gate approve <KEY> "
                "tracker_write after naming the work item")
    if not c["keys"]:
        return None
    try:
        svc = svc_box[0] if svc_box else backend_factory()
        svc_box[:] = [svc]
    except Exception as exc:  # noqa: BLE001
        return SETUP_MSG.format(reason=getattr(exc, "message", None) or str(exc) or type(exc).__name__)
    template = _tracker_write_message(rules)
    for key in c["keys"]:
        try:
            gates = svc.gate_status(key, None, kind="story")
        except Exception as exc:  # noqa: BLE001
            reason = str(getattr(exc, "message", None) or exc)
            if getattr(exc, "code", None) == "invalid" and "several projects" in reason:
                gates = _gates_in_active_project(svc, key)
                if gates is None:
                    names = reason.split("several projects: ", 1)[-1].split(";", 1)[0]
                    return (f"{key} has QA sessions in several projects ({names}); set the active project "
                            "(evisay project use KEY) so the gate can be checked")
            elif getattr(exc, "code", None) == "not_found":
                continue  # no QA session for this work item: unrelated tracker work is not gated
            else:
                return SETUP_MSG.format(reason=reason)
        if "tracker_write" not in gates:
            return template.replace("{key}", key)
    return None


def pre_tool_use(payload: dict, policy: dict, backend_factory: Callable[[], Any],
                 rail_factory: Callable[[], Any] | None = None) -> Decision:
    tool = str(payload.get("tool_name") or "")
    profile, context = _subagent(payload)
    if profile != "main" and tool in SHELL_TOOLS:
        bind = BIND_RE.search(str(_tool_input(payload).get("command") or ""))
        if bind:
            refused = _bind(payload, bind.group(1), backend_factory)
            if refused:
                return Decision(False, f"[evisay gate] profile={profile} tool={tool}: {refused}")
            profile, context = _subagent(payload)  # the rest of the command is checked as the bound agent
    rules = effective_rules(policy, profile)
    names = tool_names(payload)

    def deny(why: str) -> Decision:
        return Decision(False, f"[evisay gate] profile={profile} tool={tool}: {why}")

    if profile == "unbound":
        return deny(UNBOUND_MSG)
    if _names_ui(payload.get("tool_input")):  # any tool, every profile, the main session included
        return deny(UI_MSG)
    if profile != "main":
        denied = _qa_home_access(tool, _tool_input(payload), profile)
        if denied:
            return deny(denied)
    if _matches(names, rules["deny_tools"]) and not _capture_script_call(payload):
        return deny(f"this tool is not available to the {profile} agent; return the request to the main session.")
    ttype_cache: list = []  # [(tracker type, refusal)], resolved once and only when a tracker-scoped rule matches
    svc_box: list = []  # the backend, when resolving the tracker type already built it

    def ttype() -> str | None:
        if not ttype_cache:
            bound = (context or {}).get("project") if profile != "main" else None
            ttype_cache.append(_rule_tracker_type(backend_factory, svc_box, str(bound) if bound else None))
        return ttype_cache[0][0]

    if tool.startswith("mcp__"):
        bound = (context or {}).get("project") if profile != "main" else None
        def designing(proj: str | None) -> str | None:
            svc = svc_box[0] if svc_box else backend_factory()
            svc_box[:] = [svc]
            return svc.designing_now(proj or _active_project())

        refused = _tm_gate(tool, profile, str(bound) if bound else None, designing)
        if refused:
            return deny(refused)
        refused = _tracker_mcp_gate(tool, _tool_input(payload), profile, rules, ttype, ttype_cache, svc_box,
                                    backend_factory)
        if refused:
            return deny(refused)
    if tool in SHELL_TOOLS:
        command = str(_tool_input(payload).get("command") or "")
        run_id = (context or {}).get("agent_run_id") if profile != "main" else None
        if run_id and PHASE_CMD.search(command) and "--agent-run" not in command:
            # without it the phase would be logged as the user's own person, not this agent run
            return deny(f"log your phase with --agent-run {run_id} (evisay session phase KEY PHASE --agent-run {run_id}).")
        forms = _command_forms(command)
        for pat in rules["deny_bash"]:
            if _bash_matches(pat, forms):
                return deny(f"this command is reserved for the main session (pattern {pat}).")

    command = str(_tool_input(payload).get("command") or "") if tool in SHELL_TOOLS else ""
    applicable = []
    unknown_tracker = False
    for r in rules["require"]:
        via, parsed, refused = _rule_applies(r, names, tool, command, ttype, ttype_cache, svc_box)
        unknown_tracker = unknown_tracker or refused
        if via:
            applicable.append((r, via, parsed))
    for r, _via, _parsed in applicable:
        if r.get("predicate") == "deny":  # always refused, before any backend call
            return deny(str(r.get("message") or "this call is not allowed"))
    if unknown_tracker:  # a tracker-scoped rule matched but the tracker could not be read
        return deny(ttype_cache[0][1])
    if not applicable:
        _log_implicit_phase(payload, context, rail_factory or backend_factory)
        return Decision(True)
    try:
        svc = svc_box[0] if svc_box else backend_factory()
    except Exception as exc:  # no venv, missing deps, database down: fail closed for gated calls only
        reason = getattr(exc, "message", None) or str(exc) or type(exc).__name__
        return deny(SETUP_MSG.format(reason=reason))
    tool_key = issue_key(payload) if any(v == "tools" for _r, v, _p in applicable) else None
    project = None
    if profile != "main":  # a subagent's own item and project, from its agent run binding
        project = (context or {}).get("project")
    for rule, via, parsed in applicable:
        if rule.get("predicate") != "gate_present":
            return deny(f"policy names unknown predicate '{rule.get('predicate')}'")
        if via == "tools":
            keys, readable = ([tool_key] if tool_key else []), True
        elif parsed is not None:  # read by the tracker's parser while deciding whether the rule applies
            keys, readable = list(parsed[0]), parsed[1]
        else:  # a bash rule checks the gate of every issue the command writes to
            keys, readable = _cli_keys(command, svc)
        if not readable:  # never a subagent's own item in place of what the command really writes to
            if via == "bash" and rule.get("need_key"):
                return deny(_need_key_msg(command, ttype_cache))
            if profile == "main":
                continue
            return deny(str(rule.get("message") or f"gate {rule.get('gate')} required").replace(
                "{key}", "<STORY-KEY>") + " (the command could not be read)")
        if profile != "main" and not keys:
            item = (context or {}).get("item")
            keys = [item] if item else []
        gate = str(rule.get("gate"))
        template = str(rule.get("message") or f"gate {gate} required")
        if not keys and profile == "main":
            if via == "bash" and rule.get("need_key"):
                return deny(_need_key_msg(command, ttype_cache))
            continue  # not a write to a story Evisay knows about
        if not keys:
            return deny(template.replace("{key}", "<STORY-KEY>") + " (no story key found in the tool input)")
        for key in keys:
            message = template.replace("{key}", key)
            try:
                gates = svc.gate_status(key, project, kind="story")
            except Exception as exc:
                reason = str(getattr(exc, "message", None) or exc)
                if profile == "main" and getattr(exc, "code", None) == "invalid" and "several projects" in reason:
                    gates = _gates_in_active_project(svc, key)
                    if gates is None:
                        names = reason.split("several projects: ", 1)[-1].split(";", 1)[0]
                        return deny(f"{key} has QA sessions in several projects ({names}); set the active project "
                                    "(evisay project use KEY) so the gate can be checked")
                elif getattr(exc, "code", None) == "not_found":
                    if profile == "main":
                        continue  # no QA session for this issue: unrelated tracker work is not gated
                    return deny(message + f" (no QA session for {key})")
                else:
                    return deny(SETUP_MSG.format(reason=reason))
            if gate not in gates:
                return deny(message)
    _log_implicit_phase(payload, context, lambda: svc)  # reuse the backend the gate check already built
    return Decision(True)


def _active_project() -> str | None:
    from evisay import config

    return config.load().get("active_project")


def _gates_in_active_project(svc, key: str):
    """The gates of key's session in the active project, or None without an active project or a session there."""
    from evisay import config

    try:
        active = config.load().get("active_project")
        return svc.gate_status(key, active, kind="story") if active else None
    except Exception:
        return None


def _default_backend(budget_ms: int | None = None):
    from evisay import config
    from evisay.backend import get_backend

    return get_backend(config.load(), budget_ms)


def _rail_backend():
    return _default_backend(RAIL_BUDGET_MS)


def import_legacy_marker(backend_factory: Callable[[], Any]) -> None:
    """Upgrade path for the old single active-agent marker (remove in a later release). A marker younger than
    dispatch.MAX_AGE_HOURS becomes a `running` agent run with no session, once; the file stays (it still gives the
    running agent its profile) until that run is finished. Older or unreadable markers are deleted. Never raises,
    never blocks: with the database down it does nothing and tries again next session."""
    import tempfile
    import time

    from evisay import config, paths

    try:
        path = paths.marker_file()
        if not path.is_file():
            return
        st = path.stat()
        try:
            data = json.loads(path.read_text())
        except ValueError:
            data = None
        if time.time() - st.st_mtime > dispatch.MAX_AGE_HOURS * 3600 or not isinstance(data, dict) \
                or data.get("agent") not in MARKER_AGENTS or not data.get("key"):
            path.unlink()
            return
        svc = backend_factory()
        if data.get("agent_run_id"):
            try:
                done = svc.get_agent_run(data["agent_run_id"]).status != "running"
            except Exception as exc:
                if getattr(exc, "code", None) not in ("not_found", "invalid"):
                    raise
                done = True
            if done:
                dispatch.clear_marker_for_run(str(data["agent_run_id"]))
            return
        project = config.load().get("active_project")
        if not project:
            return
        run = svc.start_agent_run(project, str(data["agent"]), str(data["key"]), data.get("mode"), None, None)
        data["agent_run_id"] = str(run.id)
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".marker-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w") as fh:
                fh.write(json.dumps(data, indent=2))
            os.utime(tmp, (st.st_atime, st.st_mtime))  # keep its age: the marker still expires on time
            os.replace(tmp, path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
    except Exception:  # never block the session over the upgrade
        return


def refresh_mcp_secrets() -> None:
    """Playwright MCP does not start when the file its env variable names is missing; a file written before the
    rename names the secrets ASSAY_SECRET_* (formerly Assay) while the skills now type EVISAY_SECRET_*: write it
    again in both cases."""
    from evisay import mcp_secrets

    p = mcp_secrets.path()
    if not p.exists() or "ASSAY_SECRET_" in p.read_text(encoding="utf-8", errors="replace"):  # old name
        mcp_secrets.write()


def session_start(env=None) -> str:
    from evisay import plugin_config

    env = os.environ if env is None else env
    in_ci = os.environ.get("EVISAY_CI") == "1"  # `evisay ci prepare` already saved and applied the options
    opts = {} if in_ci else plugin_config.read_options(env)
    if opts:  # a form that gave only some answers changes those; the rest keep what Evisay has
        try:
            opts = plugin_config.merged_options(opts, plugin_config.saved_options())
        except Exception:  # never block the session over it
            pass
    if opts:  # kept for a later `evisay setup finish` outside hooks, where Claude Code does not pass them
        try:
            plugin_config.save_options(opts)
        except Exception:  # never block the session over it
            pass
    if not in_ci:  # the `evisay` command in the user's terminal; never block the session over it
        try:
            from evisay import launcher

            launcher.refresh(launcher.plugin_root(env))
        except Exception:
            pass
    try:  # Playwright MCP does not start when the file its env variable names is missing
        refresh_mcp_secrets()
    except Exception:
        pass
    if plugin_config.bootstrap_needed():
        failure = plugin_config.last_failure()
        if failure and not plugin_config.setup_running():
            if plugin_config.failure_is_stale(opts):  # the plugin or the install options changed since: try again
                plugin_config.clear_failure()
            else:
                return (f"Evisay: the automatic install failed (on {plugin_config.failure_date()}): {failure} Tell the "
                        f"user what to fix, then run /evisay:setup. Log: {plugin_config.setup_log()}")
        return "Evisay: " + plugin_config.start_bootstrap()
    import_legacy_marker(_default_backend)
    notes = []
    if opts and plugin_config.options_changed(opts):
        try:
            out = plugin_config.apply(opts, _default_backend)
            plugin_config.remember_options(opts)
            notes.extend(out.get("problems") or [])
            if out["missing"]:
                notes.append("install settings still missing: " + ", ".join(out["missing"])
                             + " (run /evisay:setup or /plugin configure evisay@evisay)")
        except Exception as exc:  # report, never block the session
            notes.append("could not apply install settings: " + (getattr(exc, "message", None) or str(exc)))
    line = _status_line() + "".join("; " + n for n in notes)
    try:
        found = plugin_config.pending_message(_default_backend())
    except Exception:  # never block the session over it
        found = None
    reminders = checkin_reminders()
    return line + ("\n" + found if found else "") + "".join("\n" + r for r in reminders)


def checkin_reminders() -> list[str]:
    """One line per environment check-in with undo steps still pending (reads only the local state file)."""
    try:
        from evisay import env_checkins

        out = []
        for c in env_checkins.status():
            if not c["pending"]:
                continue
            steps = "; ".join(f"{p['id']} — {p['undo']}" for p in c["pending"])
            out.append(f"Evisay: you are still checked in to {c['env']} ({c['project']}) since {c['at']}"
                       f"{' (stale)' if c['stale'] else ''}; still to undo: {steps}")
        return out
    except Exception:  # never block the session over it
        return []


def _db_mode(cfg: dict) -> str:
    """`local`, or `remote host:port` from the configured URL (no user, no password, no connection)."""
    url = cfg.get("database_url")
    if not url:
        return "local"
    from evisay import dbswitch

    hostport = dbswitch.redact(url).rsplit("@", 1)[-1].split("/", 1)[0]
    return f"remote {hostport}"


def _upgrade_note(svc) -> tuple[int, int] | None:
    """The shared-database upgrade to announce once: this open's own, or one an earlier process recorded (the
    background bootstrap, or this session's import_legacy_marker / apply opens). Consumes the record."""
    from evisay.storage import db as storage_db

    try:
        recorded = storage_db.pop_upgrade()
    except Exception:  # never block the session over the announcement
        recorded = None
    old = getattr(getattr(svc, "db", None), "upgraded_from", None)
    if old:
        from evisay.storage import migrate

        return old, migrate.bundled_version()
    return recorded


def _status_line() -> str:
    from evisay.errors import SchemaMismatch

    try:
        from evisay import config

        cfg = config.load()
        project, driver = cfg.get("active_project") or "none", cfg.get("browser_driver")
        svc = _default_backend()
        if cfg.get("active_project"):
            settings = svc.get_project(cfg["active_project"]).settings
            driver = driver or settings.get("browser_driver")
            try:
                from evisay.trackers import active

                active.remember_settings(cfg["active_project"], settings)  # the gates read the tracker from it
            except Exception:  # noqa: BLE001  (never block the session over it)
                pass
            from evisay import integrations

            integrations.remember_tm_server(settings)  # the publish gate knows the project's server (never raises)
        db = "ok (" + _db_mode(cfg) + ")"
        upgrade = _upgrade_note(svc)
        if upgrade:
            db += (f", upgraded from version {upgrade[0]} to {upgrade[1]}; "
                   "teammates on older Evisay must update the plugin")
    except SchemaMismatch as exc:
        if exc.db_version > exc.client_version:
            from evisay.storage.db import Database

            db = (f"is newer than this Evisay (version {exc.db_version}, this Evisay knows up to "
                  f"{exc.client_version}). " + Database.update_hint())
        else:
            db = "unavailable: " + exc.message
        project = locals().get("project", "none")
        driver = locals().get("driver")
    except Exception as exc:
        db = "unavailable: " + (getattr(exc, "message", None) or str(exc) or type(exc).__name__)
        project = locals().get("project", "none")
        driver = locals().get("driver")
    return f"Evisay: project {project}, browser driver {driver or 'unset'}, database {db}"


def user_prompt_submit(payload: dict) -> str:
    prompt = str(payload.get("prompt") or "").strip()
    try:
        key = _active_format().at_start(prompt)
    except Exception:  # noqa: BLE001  (a broken key format must not break the prompt hook)
        key = _SHIM.at_start(prompt)
    if key and len(prompt.split()) <= 6:
        return (f"SYSTEM: '{key}' looks like a story key. Invoke the evisay:orchestrator skill "
                "to handle it.")
    return ""


BROWSER_TOOL = re.compile(r"^mcp__.+__browser_[a-z_]+$")


def _scrubbed(value: Any, known: list[str]) -> Any:
    from evisay import secrets

    if isinstance(value, str):
        return secrets.scrub(value, known)
    if isinstance(value, list):
        return [_scrubbed(v, known) for v in value]
    if isinstance(value, dict):
        return {k: _scrubbed(v, known) for k, v in value.items()}
    return value


def post_tool_use(payload: dict) -> dict | None:
    """A browser MCP tool's output with every stored secret replaced, in any form Evisay knows (raw, JSON-, HTML- and
    URL-escaped, base64); None when there is nothing to replace. Playwright MCP redacts the raw value of what is in its
    secrets file; this also covers escaped forms and a password the user typed by hand."""
    if not BROWSER_TOOL.match(str(payload.get("tool_name") or "")):
        return None
    from evisay import secrets

    known = secrets.known_values()
    response = payload.get("tool_response")
    if not known or response is None:
        return None
    if isinstance(response, dict) and isinstance(response.get("content"), list):
        response = response["content"]
    new = _scrubbed(response, known)
    if new == response:
        return None
    return {"hookSpecificOutput": {"hookEventName": "PostToolUse", "updatedMCPToolOutput": new}}


def main(argv: list[str]) -> int:
    event = argv[0] if argv else ""
    try:
        payload = (json.load(sys.stdin)
                   if event in ("pre-tool-use", "user-prompt-submit", "post-tool-use") else {})
    except (json.JSONDecodeError, ValueError):
        payload = {}
    if event == "post-tool-use":
        try:
            out = post_tool_use(payload)
        except Exception as exc:  # never fail the tool over it
            sys.stderr.write(f"[evisay redact] hook error: {exc}\n")
            return 0
        if out:
            print(json.dumps(out))
        return 0
    if event == "pre-tool-use":
        try:
            decision = pre_tool_use(payload, load_policy(), _default_backend, _rail_backend)
        except Exception as exc:  # a broken hook must not silently open a gate
            sys.stderr.write(f"[evisay gate] hook error: {exc}\n")
            return 2
        if not decision.allow:
            sys.stderr.write((decision.message or "[evisay gate] denied") + "\n")
            return 2
        return 0
    if event == "session-start":
        print(session_start())
        return 0
    if event == "user-prompt-submit":
        out = user_prompt_submit(payload)
        if out:
            print(out)
        return 0
    sys.stderr.write(f"unknown hook event '{event}'\n")
    return 1
