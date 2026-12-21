"""The project's `test_management` setting: which tool, which MCP server, which project, what evidence to publish.

    test_management: {tool, server, project, folder_root?, evidence: {passed, failed, video}, statuses?: {...}}

`tool` is a catalog key (xray-cloud, testrail, allure-testops) or the name of a tool outside the catalog
(`integrations.check_tool_name`); `server` is a catalog server id of that tool or the name of a custom server saved by
`evisay integrations save-custom` (which lives in the local config, never in the project). A tool outside the catalog
can only use a custom server, and a complete setting for it needs the statuses pass, fail and blocked.
"""
from __future__ import annotations

import copy
import re

from evisay import integrations
from evisay.errors import Invalid

CATEGORY = "test_management"
_SERVER_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
EVIDENCE_CHOICES = {"passed": ("final", "steps", "none"), "failed": ("full", "screenshots", "none"),
                    "video": ("failed", "never")}
EVIDENCE_DEFAULT = {"passed": "final", "failed": "full", "video": "failed"}  # equals results.EVIDENCE_DEFAULT
# What is attached to a result, per verdict: {passed: [kinds], failed: [kinds]}. The old words (above) still read.
EVIDENCE_KINDS = ("final_screenshot", "step_screenshots", "video", "console", "network", "a11y")
_OLD_WORDS = {"final": ("final_screenshot",), "steps": ("step_screenshots",), "screenshots": ("step_screenshots",),
              "full": ("step_screenshots", "console", "network", "a11y"), "none": ()}
# What each driver captures (test-executor driver guides); mcp records video only with --caps devtools
DRIVER_CAPTURES = {"cli": ("screenshot", "a11y", "console", "network", "video"),
                   "cdp": ("screenshot", "a11y", "console", "network", "video"),
                   "mcp": ("screenshot", "a11y", "console", "network"),
                   "peekaboo": ("screenshot", "video"), "flaui": ("screenshot",)}
STATUS_KEYS = ("pass", "fail", "blocked", "data_issue", "not_run")
# a tool outside the catalog needs these; data_issue falls back to blocked, and without not_run not-run tests are not sent
OTHER_TOOL_STATUSES = ("pass", "fail", "blocked")
_KEYS = ("tool", "server", "project", "folder_root", "evidence", "statuses", "sync")
# Sync with the tool is configured per project (test_management.sync) and follows that configuration.
SYNC_DIRECTIONS = ("from_tool", "to_tool", "both")
SYNC_TRUTH = ("tool", "evisay", "ask")
# ready: imported approved; needs_work: imported as a draft; needs_change: imported approved with a needs-change mark
SYNC_GROUPS = ("ready", "needs_work", "needs_change", "obsolete", "skip")
# What each Evisay state exports as: None = don't export, "" = export and keep the tool's status, a name = set that status.
EXPORT_STATES = ("approved", "needs_change", "draft", "obsolete")
# How the tool marks automated tests (field None = the tool's own default) and whether they are exported / marked on export.
AUTOMATED_KEYS = ("field", "values", "export", "set_on_export")
SYNC_DEFAULTS = {"enabled": False, "direction": "from_tool", "source_of_truth": "ask", "interval_hours": 4,
                 "scopes": [], "statuses": {}, "folders": {}, "no_status": None,
                 "export": {"approved": "", "needs_change": None, "draft": None, "obsolete": None},
                 "automated": {"field": None, "values": [], "export": False, "set_on_export": False}}
_NESTED_SYNC = ("export", "automated")  # merged key by key over their defaults


def _validate_sync(sync) -> None:
    if not isinstance(sync, dict):
        raise Invalid(f"test_management.sync must be a mapping: {list(SYNC_DEFAULTS)}")
    unknown = sorted(set(sync) - set(SYNC_DEFAULTS))
    if unknown:
        raise Invalid(f"unknown test_management.sync setting {unknown}; known: {list(SYNC_DEFAULTS)}")
    for key, choices in (("direction", SYNC_DIRECTIONS), ("source_of_truth", (*SYNC_TRUTH, "assay"))):  # old name
        if key in sync and sync[key] not in choices:
            raise Invalid(f"test_management.sync.{key} must be one of {list(choices)}, not '{sync[key]}'")
    if "enabled" in sync and not isinstance(sync["enabled"], bool):
        raise Invalid("test_management.sync.enabled must be true or false")
    hours = sync.get("interval_hours", 1)
    if isinstance(hours, bool) or not isinstance(hours, int) or hours < 1:
        raise Invalid("test_management.sync.interval_hours must be a whole number of hours, 1 or more")
    if sync.get("no_status") not in (None, "ready", "needs_work"):
        raise Invalid("test_management.sync.no_status must be ready or needs_work")
    scopes = sync.get("scopes", [])
    if not isinstance(scopes, list) or not all(isinstance(s, str) and s.strip() for s in scopes):
        raise Invalid("test_management.sync.scopes must be a list of folder paths")
    statuses = sync.get("statuses", {})
    if not isinstance(statuses, dict):
        raise Invalid("test_management.sync.statuses must map each tool status to one of " + str(list(SYNC_GROUPS)))
    for name, group in statuses.items():
        if group not in SYNC_GROUPS:
            raise Invalid(f"test_management.sync.statuses.{name} must be one of {list(SYNC_GROUPS)}, not '{group}'")
    folders = sync.get("folders", {})
    if not isinstance(folders, dict):
        raise Invalid("test_management.sync.folders must map a folder path to an area key, or to null for no area")
    for path, area in folders.items():
        if area is not None and (not isinstance(area, str) or not area.strip()):
            raise Invalid(f"test_management.sync.folders.{path} must be an area key or null")
    export = sync.get("export", {})
    if not isinstance(export, dict):
        raise Invalid("test_management.sync.export must map each state to a status name, \"\" or null: "
                      + ", ".join(EXPORT_STATES))
    unknown = [s for s in export if s not in EXPORT_STATES]
    if unknown:
        raise Invalid(f"unknown test_management.sync.export state {unknown}; known: {', '.join(EXPORT_STATES)}")
    for state, status in export.items():
        if status is not None and (not isinstance(status, str) or (status != "" and not status.strip())):
            raise Invalid(f"test_management.sync.export.{state} must be a status name, \"\" (keep the tool's status) "
                          "or null (don't export)")
    automated = sync.get("automated", {})
    if not isinstance(automated, dict):
        raise Invalid("test_management.sync.automated must be a mapping: " + ", ".join(AUTOMATED_KEYS))
    unknown = [k for k in automated if k not in AUTOMATED_KEYS]
    if unknown:
        raise Invalid(f"unknown test_management.sync.automated setting {unknown}; known: {', '.join(AUTOMATED_KEYS)}")
    field = automated.get("field")
    if field is not None and (not isinstance(field, str) or not field.strip()):
        raise Invalid("test_management.sync.automated.field must be a field name or null (the tool's default)")
    values = automated.get("values", [])
    if not isinstance(values, list) or not all(isinstance(v, str) and v.strip() for v in values):
        raise Invalid("test_management.sync.automated.values must be a list of the tool's values for automated tests")
    for key in ("export", "set_on_export"):
        if key in automated and not isinstance(automated[key], bool):
            raise Invalid(f"test_management.sync.automated.{key} must be true or false")


def sync_config(settings: dict | None) -> dict:
    """The project's sync configuration with its defaults, and `configured`: whether the user has set it up."""
    raw = ((settings or {}).get("test_management") or {}).get("sync")
    if raw is not None:
        _validate_sync(raw)
    out = copy.deepcopy({**SYNC_DEFAULTS, **(raw or {}), "configured": bool(raw)})  # callers may change what they get
    for key in _NESTED_SYNC:  # a partial mapping keeps the other rows' defaults
        out[key] = copy.deepcopy({**SYNC_DEFAULTS[key], **((raw or {}).get(key) or {})})
    if out["source_of_truth"] == "assay":  # saved before the rename (formerly Assay): the same choice
        out["source_of_truth"] = "evisay"
    return out


def _server_ids(tool: str) -> list[str]:
    ids = [s["id"] for s in integrations.servers(CATEGORY, tool)] if integrations.is_catalog_tool(tool) else []
    ids += [name for name, entry in integrations.custom(CATEGORY).items() if entry.get("tool") == tool]
    return ids


def evidence_kinds(evidence) -> dict:
    """The evidence policy as kinds per verdict, from the new form ({passed: [kinds]}) or the old words
    ({passed: final, failed: full, video: failed|all|never}); a verdict not given keeps the default. Kinds come in
    EVIDENCE_KINDS order. Unknown words or kinds raise Invalid."""
    evidence = evidence or {}
    if not isinstance(evidence, dict):
        raise Invalid("test_management.evidence must be a mapping: passed, failed (lists of kinds)")
    words = {**EVIDENCE_DEFAULT, **{k: v for k, v in evidence.items() if v is not None and not isinstance(v, list)}}
    out = {}
    for verdict in ("passed", "failed"):
        given = evidence.get(verdict)
        if isinstance(given, list):
            bad = [k for k in given if k not in EVIDENCE_KINDS]
            if bad:
                raise Invalid(f"unknown evidence kind '{bad[0]}'; known: {list(EVIDENCE_KINDS)}")
            kinds = set(given)
        else:
            word = words[verdict]
            if word not in _OLD_WORDS:
                raise Invalid(f"test_management.evidence.{verdict} must be a list of {list(EVIDENCE_KINDS)}, "
                              f"not '{word}'")
            kinds = set(_OLD_WORDS[word])
            video = words.get("video")
            if word != "none" and (video == "all" or (video == "failed" and verdict == "failed")):
                kinds.add("video")
        out[verdict] = [k for k in EVIDENCE_KINDS if k in kinds]
    return out


def validate(setting, complete: bool = False) -> dict:
    """Check a test_management mapping and return it with the evidence defaults filled. Unknown keys, tools, servers and
    evidence values are refused. `complete` also requires tool, server and project (a setting that can publish)."""
    if not isinstance(setting, dict):
        raise Invalid("test_management must be a mapping: tool, server, project, folder_root, evidence, statuses")
    unknown = sorted(set(setting) - set(_KEYS))
    if unknown:
        raise Invalid(f"unknown test_management setting {unknown}; known: {list(_KEYS)}")
    out = copy.deepcopy(setting)
    tool, server = out.get("tool"), out.get("server")
    if tool is not None:
        try:
            integrations.check_tool_name(tool)
        except Invalid as e:
            raise Invalid(f"test_management.tool must be one of {list(integrations.tools(CATEGORY))} or the name of "
                          f"another test-management tool: {e}") from None
    if server is not None:
        if tool is None:
            raise Invalid("set test_management.tool before test_management.server")
        ids = _server_ids(tool)
        if not integrations.is_catalog_tool(tool) or server not in ids:
            # an Other tool's server, or a catalog tool's server outside the catalog, needs no mapping: any MCP server
            # name, unless it is saved for another tool (its plain reads pass the gate, other tools wait for approval)
            if not isinstance(server, str) or not _SERVER_NAME.match(server):
                raise Invalid(f"test_management.server must be an MCP server name (letters, digits, '.', '_', '-'), "
                              f"not '{server}'")
            catalog_of = {sid: t for t in integrations.tools(CATEGORY) for sid in _server_ids(t)
                          if integrations.is_catalog_tool(t)}
            other = catalog_of.get(server) or (integrations.custom(CATEGORY).get(server) or {}).get("tool")
            if other and other != tool:
                raise Invalid(f"test_management.server '{server}' is saved on this machine for {other}, not {tool}")
    for key in ("project", "folder_root"):
        if out.get(key) is not None and (not isinstance(out[key], str) or not out[key].strip()):
            raise Invalid(f"test_management.{key} must be a non-empty string")
    evidence = out.get("evidence") or {}
    if not isinstance(evidence, dict):
        raise Invalid("test_management.evidence must be a mapping: passed, failed (lists of kinds)")
    for key, value in evidence.items():
        if key not in EVIDENCE_CHOICES:
            raise Invalid(f"unknown test_management.evidence.{key}; known: passed, failed")
        if value is not None and not isinstance(value, list) and value not in EVIDENCE_CHOICES[key] + (
                ("all",) if key == "video" else ()):
            raise Invalid(f"test_management.evidence.{key} must be a list of {list(EVIDENCE_KINDS)} or one of "
                          f"{list(EVIDENCE_CHOICES[key])}, not '{value}'")
    if evidence.get("video") is not None and all(isinstance(evidence.get(k), list) for k in ("passed", "failed")):
        raise Invalid("test_management.evidence.video applies to the old words only; video is now a kind: set "
                      "test_management.evidence.failed (or .passed) to a comma list of kinds with or without video")
    out["evidence"] = evidence_kinds(evidence)
    statuses = out.get("statuses")
    if statuses is not None:
        if not isinstance(statuses, dict):
            raise Invalid(f"test_management.statuses must be a mapping of {list(STATUS_KEYS)} to the tool's status names")
        for key, value in statuses.items():
            if key not in STATUS_KEYS:
                raise Invalid(f"unknown test_management.statuses.{key}; known: {list(STATUS_KEYS)}")
            if not isinstance(value, str) or not value.strip():
                raise Invalid(f"test_management.statuses.{key} must be a non-empty status name")
    if out.get("sync") is not None:
        _validate_sync(out["sync"])
    if complete:
        missing = [k for k in ("tool", "server", "project") if not out.get(k)]
        if missing:
            raise Invalid(f"test_management is missing {missing}")
        if not integrations.is_catalog_tool(out["tool"]):  # Evisay knows no status names for a tool outside the catalog
            missing = [f"test_management.statuses.{k}" for k in OTHER_TOOL_STATUSES if not (statuses or {}).get(k)]
            if missing:
                raise Invalid(f"{out['tool']} is not a catalog tool, so its result status names are needed: {missing}")
    return out


def coerce_value(path: str, raw: str):
    """The CLI value of a `test_management.*` setting. Single values stay text, because `none` is a real evidence choice
    (and project keys can be digits); only `null` clears one. Whole mappings (`test_management`, `.evidence`, `.statuses`)
    are JSON, as everywhere else."""
    from evisay.cli._common import coerce

    if path in ("test_management", "test_management.evidence", "test_management.statuses") or (
            path in ("test_management.sync", "test_management.sync.export", "test_management.sync.automated",
                     "test_management.sync.automated.values", "test_management.sync.automated.export",
                     "test_management.sync.automated.set_on_export")
            or path.rsplit(".", 1)[-1] in ("enabled", "interval_hours", "scopes", "statuses", "folders")
            and path.startswith("test_management.sync.")):
        return coerce(raw)
    if path in ("test_management.evidence.passed", "test_management.evidence.failed") and (
            "," in raw or raw.strip() in EVIDENCE_KINDS or raw.strip().startswith("[")):
        if raw.strip().startswith("["):
            return coerce(raw)
        return [k.strip() for k in raw.split(",") if k.strip()]
    if path.startswith("test_management.sync.folders."):
        return None if raw.strip().lower() in ("null", "none") else raw
    return None if raw.strip().lower() == "null" else raw


def set_sync_value(settings: dict, path: str, value) -> dict:
    """`set_dotted`, except that an export row set to null is kept as an explicit null: dropping the key would bring
    its default back (approved exports by default, so "don't export" has to be stored)."""
    from evisay.cli._common import set_dotted

    out = set_dotted(settings, path, value)
    parts = path.split(".")
    if value is None and len(parts) == 4 and parts[:3] == ["test_management", "sync", "export"]:
        out["test_management"]["sync"]["export"][parts[3]] = None
    return out


def check_setting(path: str, value, settings: dict) -> None:
    """Refuse a `test_management.*` project setting that publishing would reject later (checked on the result of the
    change, so a tool change that leaves an unknown server is refused too)."""
    candidate = set_sync_value(copy.deepcopy(settings), path, value).get("test_management")
    if candidate:
        validate(candidate)


def resolve(settings: dict | None) -> dict | None:
    """The validated, default-filled setting of a project; None when the project has none."""
    raw = (settings or {}).get("test_management")
    return validate(raw) if raw else None
