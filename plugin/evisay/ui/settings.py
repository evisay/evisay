"""The Settings page: the project's settings and this machine's, with the same checks the install and the CLI use.

Secret values never leave: the page sees whether each one is set, and may replace or forget it. Only the tracker's
token and the fields of the project's registered credentials can be written here; the database password, the
secrets store and the active database stay with `evisay db` and setup.
"""
from __future__ import annotations

import copy
import re

from evisay import apps as apps_mod
from evisay import config, env_rules, integrations, machines, secrets, setting_checks, trackers
from evisay.cli._common import set_dotted
from evisay.service.credentials import DEFAULT_FIELDS
from evisay.tm import settings as tm_settings
from evisay.errors import Invalid, NotFound
from evisay.service.exploration import EXPLORATION_FLAGS, PROJECT_ACTION_POLICIES, SAFETY_DEFAULTS, SLOW_DEFAULTS, \
    origin_of

ENV_NAME = re.compile(r"^[A-Za-z0-9_-]{1,40}$")
TRACKER_FIELDS = ("base_url", "project", "default_repo", "email")
TRACKER_ACCESS = ("api", "mcp")
AGENTS = ("tech-analyst", "explorer", "test-reviewer", "test-executor")
# what runs use when evidence.* is not set (service.runs: video; capture: network)
EVIDENCE_DEFAULTS = {"video": "failures", "steps": "light", "network": "full"}
EXPLORATION_KEYS = (*SAFETY_DEFAULTS, *SLOW_DEFAULTS, "allowed_origins")
MACHINE_SETTINGS = ("browser_driver", "user.name", "user.email", "ui.base_url",
                    *(f"agents.{a}.{x}" for a in AGENTS for x in ("model", "effort")))


def _env_rows(svc, project: str, settings: dict) -> list[dict]:
    """Each environment: url, exploration flag, every app's address there, and its rules (team and only-me)."""
    default = apps_mod.default_app(settings)
    rows = []
    for name, value in sorted((settings.get("environments") or {}).items()):
        url, flag = (value.get("url"), value.get("exploration")) if isinstance(value, dict) else (value, None)
        addresses = {default: {"url": url}} if url else {}
        addresses.update((value.get("apps") or {}) if isinstance(value, dict) else {})
        try:
            rules = env_rules.merge((value.get("rules") or []) if isinstance(value, dict) else [],
                                    config.local_env_rules(project, name))
        except Invalid as e:  # a broken rule list is shown, not hidden
            rules = [{"id": "?", "when": "?", "do": f"the rules of {name} cannot be read: {e.message}", "level": "?"}]
        rows.append({"name": name, "url": url, "exploration": flag or svc._default_exploration_flag(name),
                     "exploration_set": bool(flag), "apps": sorted(addresses), "addresses": addresses,
                     "rules": rules})
    return rows


# Trackers whose keys name a repository (group/project#12): a bare #12 needs a default repository.
REPO_TRACKERS = ("gitlab", "github")


def tracker_fields(kind: str) -> list[dict]:
    """The settings fields a tracker type uses, each with what it is for (the install form's wording)."""
    t = trackers.get(kind)
    out = [{"name": "base_url", "label": "URL",
            "help": f"The address of your {t.label}" + (f" (empty: {t.default_base_url})" if t.default_base_url
                                                        else "") + "."}]
    if kind == "azure":
        out.append({"name": "project", "label": "Team project",
                    "help": "The Azure DevOps team project your stories live in, for example Acme Notes."})
    if kind in REPO_TRACKERS:
        out.append({"name": "default_repo", "label": "Default repository",
                    "help": "group/project (or owner/repo): lets you write an issue as #12 instead of group/project#12."})
    if t.needs_email:
        out.append({"name": "email", "label": "Account email",
                    "help": "Jira Cloud: the email of the account that owns the API token. Empty for Jira Server."})
    return out


def _tracker_view(settings: dict) -> dict:
    tr = dict(settings.get("tracker") or {})
    kind = tr.get("type")
    view = {k: tr.get(k) for k in ("type", "access", *TRACKER_FIELDS)}
    view["token"] = ("set" if kind and secrets.provider().get(kind) is not None else "missing") if kind else None
    view["types"] = [{"name": n, "label": trackers.get(n).label} for n in trackers.names()]
    view["fields"] = {n: tracker_fields(n) for n in trackers.names()}
    view["accesses"] = list(TRACKER_ACCESS)
    return view


def _machine_view() -> dict:
    cfg = config.load()

    def at(dotted):
        node = cfg
        for part in dotted.split("."):
            node = node.get(part) if isinstance(node, dict) else None
        return node

    return {"browser_driver": cfg.get("browser_driver"), "values": {k: at(k) for k in MACHINE_SETTINGS},
            "machines": [{**m, "drivable": m["kind"] not in machines.NOT_DRIVABLE} for m in machines.listing()],
            "machine_kinds": list(machines.KINDS), "sessions": _browser_sessions(),
            "choices": {k: [c for c in (config.ALLOWED.get(k) or ()) if c is not None] for k in MACHINE_SETTINGS}}


def _browser_sessions() -> list[str]:
    """Names of the browser sessions Evisay opened on this machine (to read a 2FA setup page from)."""
    from evisay import browser_sessions
    return sorted(browser_sessions._read())


def _machine_for(project: str) -> dict:
    out: dict = {}
    for p, env, app, name in config.machine_uses():
        if p == project:
            out.setdefault(env, {})[app] = name
    return out


def _other_secrets(svc, project: str) -> list[str]:
    """Aliases stored on this machine that neither the project's tracker token nor one of its logins shows."""
    settings = svc.get_project(project).settings or {}
    kind = (settings.get("tracker") or {}).get("type")
    mine = {kind} if kind else set()
    for c in svc.list_credentials(project):
        for f in c.fields:
            mine.add(f"{c.alias}.{f}")
            mine.update(f"{c.alias}@{e}.{f}" for e in (settings.get("environments") or {}))
    return sorted(a for a in secrets.provider().aliases() if a not in mine)


def show(svc, project: str) -> dict:
    p = svc.get_project(project)
    settings = p.settings or {}
    tracker = _tracker_view(settings)
    rows = []
    if tracker["type"]:
        rows.append({"alias": tracker["type"], "kind": "tracker", "label": f"{tracker['type']} token",
                     "fields": [{"field": None, "set": tracker["token"] == "set"}]})
    env_names = sorted((settings.get("environments") or {}))
    prov = secrets.provider()
    for c in svc.list_credentials(project):
        rows.append({"alias": c.alias, "kind": "credential", "label": c.description or c.type, "type": c.type,
                     "fields": [{"field": f, "set": bool(c.set_here.get(f))} for f in c.fields],
                     # each environment's own values (used before the shared ones on that environment)
                     "envs": {e: {f: prov.get(f"{c.alias}@{e}.{f}") is not None for f in c.fields} for e in env_names}})
    tm = {k: v for k, v in (settings.get("test_management") or {}).items() if "token" not in k and "secret" not in k}
    if tm.get("evidence") is not None or tm:
        tm["evidence"] = tm_settings.evidence_kinds(tm.get("evidence"))
        cfg_sync = tm_settings.sync_config(settings)  # the page shows the defaults of export and automated
        tm["sync"] = {**(tm.get("sync") or {}), "export": cfg_sync["export"], "automated": cfg_sync["automated"]}
    tm_choices = {"tools": list(integrations.tools(tm_settings.CATEGORY)),
                  "servers": {t: tm_settings._server_ids(t) for t in integrations.tools(tm_settings.CATEGORY)},
                  "evidence_kinds": list(tm_settings.EVIDENCE_KINDS),
                  "captures": {d: list(c) for d, c in tm_settings.DRIVER_CAPTURES.items()},
                  "attach": _attach_support(tm), "default_statuses": _default_statuses()}
    cfg = config.load()
    app_rows = [{"name": n, **a, "default": n == apps_mod.default_app(settings),
                 "effective_driver": apps_mod.effective_driver(cfg, settings, n)}
                for n, a in apps_mod.apps_of(settings).items()]
    return {"settings_version": p.settings_version, "environments": _env_rows(svc, project, settings),
            "tracker": tracker, "test_management": tm, "tm_choices": tm_choices, "apps": app_rows,
            "app_choices": {"kinds": list(apps_mod.KINDS), "drivers": {k: list(v) for k, v in apps_mod.DRIVERS.items()},
                            "driver_names": dict(apps_mod.DRIVER_NAMES)},
            "rule_choices": {"when": list(env_rules.WHEN), "kinds": list(env_rules.KINDS)},
            **_system_integrations_view(svc, project, settings),
            "login_types": {t: list(f) for t, f in DEFAULT_FIELDS.items()},
            "secrets": rows,
            "other_secrets": [{"alias": a, "login_name": secrets.is_login_name(a)} for a in _other_secrets(svc, project)],
            "machine": _machine_view(), "machine_for": _machine_for(project), "exploration_flags": list(EXPLORATION_FLAGS),
            "setup": setup_view(svc, project), **_simple_sections(settings),
            "project": {"key": p.key, "name": p.name, "active": cfg.get("active_project") == p.key}}


def setup_view(svc, project: str | None) -> dict:
    """The Setup overview: `evisay setup check`'s steps for this project, hints without their CLI commands."""
    from evisay import setup_status

    out = setup_status.check(lambda: svc, project=project, cached=True)
    return {"steps": [{**s, "hint": setup_status.plain(s["hint"])} for s in out["steps"]],
            "notices": out["notices"],
            # what only Claude Code or the terminal can do, word for word, for the page's Copy button
            "commands": {s["id"]: s["hint"] for s in out["steps"]
                         if s["hint"] and s["id"] in ("playwright_mcp", "desktop_tools")}}


def _simple_sections(settings: dict) -> dict:
    from evisay import agent_models

    code = settings.get("code") or {}
    return {"roles": settings.get("roles") or {},
            "exploration": {"values": {k: v for k, v in (settings.get("exploration") or {}).items()
                                       if k in EXPLORATION_KEYS},
                            "defaults": {**SAFETY_DEFAULTS, **SLOW_DEFAULTS},
                            "action_policies": list(PROJECT_ACTION_POLICIES)},
            "evidence": {"values": settings.get("evidence") or {}, "defaults": dict(EVIDENCE_DEFAULTS),
                         "choices": {k: list(v) for k, v in setting_checks.EVIDENCE.items()}},
            "code": {"repos": code.get("repos") or {}, "automation_repo": (settings.get("automation") or {}).get("repo"),
                     "hosts": list(setting_checks.CODE_HOSTS)},
            "agents": {"values": settings.get("agents") or {},
                       "defaults": {a: agent_models.defaults(a) for a in AGENTS},  # each agent's own model, effort
                       "choices": {"agents": list(AGENTS), "models": list(agent_models.MODELS),
                                   "efforts": list(agent_models.EFFORTS)}},
            "browser_driver": settings.get("browser_driver")}


def _int(b: dict, name: str) -> int:
    v = b.get(name)
    if isinstance(v, bool) or not isinstance(v, int):
        raise Invalid(f"{name} must be a whole number")
    return v


def _str(b: dict, name: str) -> str:
    v = b.get(name, "")
    if v is None:
        return ""
    if not isinstance(v, str):
        raise Invalid(f"{name} must be text")
    return v.strip()


def save_environment(svc, b: dict, project: str) -> dict:
    """Add or change one environment: name, url and (optionally) its exploration flag. Whatever else the entry holds
    (apps, rules) is kept."""
    name, url, flag = _str(b, "name"), _str(b, "url"), _str(b, "exploration") or None
    if not ENV_NAME.match(name):
        raise Invalid(f"'{name}' is not a valid environment name (letters, digits, - and _, up to 40)")
    if not re.match(r"^https?://", url):
        raise Invalid(f"the url for '{name}' must start with http:// or https://")
    origin_of(url)
    if flag is not None and flag not in EXPLORATION_FLAGS:
        raise Invalid(f"exploration must be one of {list(EXPLORATION_FLAGS)}")
    p = svc.get_project(project)
    settings = copy.deepcopy(p.settings or {})
    envs = settings.setdefault("environments", {})
    old = envs.get(name)
    entry = dict(old) if isinstance(old, dict) else {}
    entry["url"] = url
    if flag is not None:
        entry["exploration"] = flag
    envs[name] = entry if set(entry) != {"url"} else url  # a plain url stays a plain url
    return {"project": svc.update_project_settings(project, _int(b, "base_version"), settings).to_dict()}


def remove_environment(svc, b: dict, project: str) -> dict:
    name = _str(b, "name")
    p = svc.get_project(project)
    settings = copy.deepcopy(p.settings or {})
    if name not in (settings.get("environments") or {}):
        raise Invalid(f"{project} has no environment '{name}'")
    del settings["environments"][name]
    return {"project": svc.update_project_settings(project, _int(b, "base_version"), settings).to_dict()}


def save_tracker(svc, b: dict, project: str) -> dict:
    """The tracker's address, project, default repository, account email, and (when given) its type and access. An
    empty field is removed."""
    from evisay.trackers import active

    p = svc.get_project(project)
    settings = copy.deepcopy(p.settings or {})
    tr = dict(settings.get("tracker") or {})
    if "type" in b:
        kind = _str(b, "type")
        trackers.get(kind)  # refuses an unsupported tracker
        tr["type"] = kind
    if "access" in b:
        access = _str(b, "access")
        if access not in TRACKER_ACCESS:
            raise Invalid(f"tracker access must be one of {list(TRACKER_ACCESS)}")
        tr["access"] = access
    kind = tr.get("type")
    used = {f["name"] for f in tracker_fields(kind)} if kind else set(TRACKER_FIELDS)
    for field in TRACKER_FIELDS:
        if field not in used:
            tr.pop(field, None)  # a field this tracker does not use (an email on YouTrack, a repo on Jira) is dropped
            continue
        if field not in b:
            continue
        value = _str(b, field)
        if field == "base_url" and value:
            if not re.match(r"^https?://", value):
                raise Invalid("the tracker URL must start with http:// or https://")
            value = value.rstrip("/")
        if value:
            tr[field] = value
        else:
            tr.pop(field, None)
    settings["tracker"] = tr
    updated = svc.update_project_settings(project, _int(b, "base_version"), settings)
    active.remember_settings(updated.key, updated.settings)
    return {"project": updated.to_dict()}


def _secret_alias(svc, b: dict, project: str) -> str:
    """The stored alias this write may touch: the project's tracker token, or one field of a registered credential."""
    alias, field, env = _str(b, "alias"), _str(b, "field") or None, _str(b, "env") or None
    kind = ((svc.get_project(project).settings or {}).get("tracker") or {}).get("type")
    if field is None:
        if kind and alias == kind:
            return alias
        if alias in _other_secrets(svc, project):
            return alias
        raise Invalid(f"'{alias}' cannot be changed here: only the tracker token, registered credentials and "
                      "secrets stored on this machine")
    cred = next((c for c in svc.list_credentials(project) if c.alias == alias), None)
    if cred is None:
        raise Invalid(f"'{alias}' is not a credential registered in {project}")
    if field not in cred.fields:
        raise Invalid(f"credential '{alias}' has no field '{field}' (fields: {', '.join(cred.fields)})")
    if env is not None:
        if env not in ((svc.get_project(project).settings or {}).get("environments") or {}):
            raise NotFound(f"{project} has no environment '{env}'")
        return f"{alias}@{env}.{field}"
    return f"{alias}.{field}"


def set_secret(svc, b: dict, project: str) -> dict:
    value = b.get("value")
    if not isinstance(value, str) or not value.strip():
        raise Invalid("the new value is empty")
    alias = _secret_alias(svc, b, project)
    if alias.endswith(".totp"):  # an authenticator key: the key or its otpauth:// link, stored normalised
        from evisay import totp_capture
        value = totp_capture.key_from_input(value)
    secrets.provider().set(alias, value.strip("\n"))
    return {"alias": alias, "set": True}  # never the value


_SESSION = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


def _totp_alias(svc, b: dict, project: str) -> str:
    """`alias` or `alias@env` of a registered login with an authenticator key (its .totp is what is read or set)."""
    return _secret_alias(svc, {**b, "field": "totp"}, project).removesuffix(".totp")


def capture_totp(svc, b: dict, project: str) -> dict:
    """Read the authenticator key from the 2FA setup page open in a Playwright CLI session; never returned."""
    from evisay import totp_capture
    session = _str(b, "session")
    if not _SESSION.match(session):
        raise Invalid("session: the name of a Playwright CLI session (letters, digits, '.', '_', '-')")
    out = totp_capture.capture(_totp_alias(svc, b, project), session, None, False)
    return {"alias": out["alias"], "captured": True, "source": out["source"]}


def totp_code(svc, b: dict, project: str) -> dict:
    """The current authenticator code of a login (for a manual run); never the key."""
    from evisay import secret_inject, totp
    alias = _str(b, "alias")
    _totp_alias(svc, b, project)  # a registered login with an authenticator key
    return {"alias": alias, "code": secret_inject.value_for(alias, "totp", _str(b, "env") or None),
            "valid_for_seconds": totp.valid_for_seconds()}


# ---- machines: this user's, local config (every project) ----

def add_machine(svc, b: dict) -> dict:
    fields = {k: _str(b, k) for k in machines.FIELDS if k != "port"}
    port = b.get("port")
    if port not in (None, ""):
        try:
            fields["port"] = int(port)
        except (TypeError, ValueError):
            raise Invalid("port must be a number") from None
        if not 0 < fields["port"] < 65536:
            raise Invalid("port must be between 1 and 65535")
    machines.add(_str(b, "name"), _str(b, "kind"), **fields)
    return {"machine": _machine_view()}


def remove_machine(svc, b: dict) -> dict:
    machines.remove(_str(b, "name"))
    return {"machine": _machine_view()}


def start_machine(svc, b: dict) -> dict:
    from evisay import browser_sessions
    name = _str(b, "name")
    return {"machine": name, "endpoint": browser_sessions.ensure_container(name, machines.docker_machine(name))}


def stop_machine(svc, b: dict) -> dict:
    from evisay import browser_sessions
    name = _str(b, "name")
    machines.docker_machine(name)
    browser_sessions.stop_container(name)
    return {"machine": name, "stopped": True}


def use_machine(svc, b: dict, project: str) -> dict:
    """Run an app of an environment of this project on one of this user's machines (local resets)."""
    settings = svc.get_project(project).settings or {}
    env, app = _str(b, "env"), _str(b, "app")
    if env not in (settings.get("environments") or {}):
        raise NotFound(f"{project} has no environment '{env}'")
    if app not in apps_mod.apps_of(settings):
        raise NotFound(f"{project} has no app '{app}'")
    return {"use": machines.use(project, env, app, _str(b, "machine") or "local"), "machine_for": _machine_for(project)}


def forget_secret(svc, b: dict, project: str) -> dict:
    alias = _secret_alias(svc, b, project)
    secrets.provider().delete(alias)
    return {"alias": alias, "set": False}


def save_machine(svc, b: dict) -> dict:
    name = _str(b, "name")
    if name not in MACHINE_SETTINGS:
        raise Invalid(f"'{name}' cannot be changed here; allowed: {', '.join(MACHINE_SETTINGS)}")
    value = b.get("value")
    if value is not None and not isinstance(value, str):
        raise Invalid("value must be text")
    config.set_value(name, (value or "").strip() or None)
    return {"machine": _machine_view()}


def _default_statuses() -> dict:
    """Each catalog tool's own result status names, shown as placeholders (an Other tool has none)."""
    from evisay.tm import results

    return {"xray-cloud": dict(results.XRAY_STATUSES), "testrail": dict(results.TESTRAIL_STATUSES),
            "allure-testops": dict(results.ALLURE_STATUSES)}


def _attach_support(tm: dict):
    """Can the project's server attach files to a result? yes | unverified | no (a catalog server, by its
    attach_evidence operation); depends (a tool outside the catalog: the publisher reads the server's tools);
    None while no server is set."""
    tool, server = tm.get("tool"), tm.get("server")
    if not tool or not server:
        return None
    if not integrations.is_catalog_tool(tool):
        return "depends"
    entry = next((x for x in integrations.servers(tm_settings.CATEGORY, tool) if x["id"] == server), None)
    if entry is None:
        return "depends"
    op = entry["capabilities"].get("attach_evidence")
    return "no" if op is None else "unverified" if op.get("unverified") else "yes"


def tm_servers(svc, project: str, tool: str | None) -> dict:
    """The servers for a test-management tool: found in Claude Code (detect), the catalog's with their install text,
    and every MCP server name Claude Code has (an Other tool's server is one of those). Reads configuration only."""
    from evisay import plugin_config

    svc.get_project(project)
    tool = (tool or "").strip()
    catalog = integrations.is_catalog_tool(tool) if tool else False
    found = [{"server": f["server"], "id": f["server_id"], "level": f["level"], "report": f.get("report", "")}
             for f in integrations.detect(tm_settings.CATEGORY) if f.get("tool") == tool] if tool else []
    servers = integrations.servers(tm_settings.CATEGORY, tool) if catalog else []
    servers.sort(key=lambda x: x["level"] != "recommended")
    mine = [{"id": name, "label": f"{name} (your mapping)", "level": "custom", "install": ""}
            for name, entry in integrations.custom(tm_settings.CATEGORY).items()
            if isinstance(entry, dict) and entry.get("tool") == tool] if catalog else []
    return {"found": found,
            "catalog": [{"id": x["id"], "label": x["label"], "level": x["level"], "install": x["install"]}
                        for x in servers] + mine,
            # server names only: a plugin's id (name@plugin) is not what test_management.server holds
            "configured": sorted({name for name, _ in plugin_config._mcp_servers()
                                  if tm_settings._SERVER_NAME.match(name)})}


def tm_reach(svc, project: str) -> dict:
    """Can Evisay read the project's test-management tool itself (direct) or does Claude Code relay it (carried)?
    Starts the server: only on the user's Check again. What a server prints is redacted (tm.reach does it)."""
    from evisay.tm import reach as reach_mod

    out = reach_mod.reach(svc.get_project(project).settings)
    return {k: out.get(k) for k in ("way", "reason", "server", "tool", "missing_read_tools")}


def tm_lists(svc, project: str) -> dict:
    """The tool's projects and result status names, read from its server, when Evisay has a lister for it (TestRail
    through uarlouski-testrail-mcp-server). Otherwise, or when the server does not answer, empty lists and why."""
    from evisay.tm import reach as reach_mod
    from evisay.tm.readers.testrail import TestRailReader

    settings = svc.get_project(project).settings or {}
    tm = settings.get("test_management") or {}
    if tm.get("server") != "uarlouski-testrail-mcp-server":
        return {"projects": [], "statuses": [], "automation_fields": [],
                "reason": f"{tm.get('tool') or 'This tool'} does not list its projects to Evisay; type the key"}
    try:
        with reach_mod.open_reader_client(settings, 30.0) as client:
            reader = TestRailReader()
            out = {"projects": reader.list_projects(client), "statuses": reader.list_statuses(client), "reason": ""}
            try:
                out["automation_fields"] = reader.list_automation_fields(client, tm.get("project"))
                out["automation_reason"] = ""
            except Exception as e:  # the fields are a convenience: the dialog falls back to typing them
                out["automation_fields"] = []
                out["automation_reason"] = "could not list the tool's fields: " + (reach_mod.redact_reason(
                    getattr(e, "message", None) or str(e), tm.get("server")) or "")
            return out
    except Exception as e:  # never a 500 for a server that does not answer
        return {"projects": [], "statuses": [], "automation_fields": [],
                "reason": reach_mod.redact_reason(getattr(e, "message", None) or str(e), tm.get("server"))}


SYNC_KEYS = ("enabled", "direction", "source_of_truth", "interval_hours")


def save_tm_sync(svc, b: dict, project: str) -> dict:
    """Sync on/off, direction, source of truth, interval and the item statuses (tool status → ready | needs_work |
    obsolete | skip), checked as `evisay tm sync-set` checks them. The user's decision, made on this page."""
    p = svc.get_project(project)
    settings = copy.deepcopy(p.settings or {})
    if not (settings.get("test_management") or {}).get("tool"):
        raise Invalid("choose a test-management tool first")
    changes = {k: b[k] for k in SYNC_KEYS if k in b}
    if "statuses" in b:
        if not isinstance(b["statuses"], dict):
            raise Invalid("statuses must map each tool status to ready, needs_work, needs_change, obsolete or skip")
        changes["statuses"] = {str(k).strip(): v for k, v in b["statuses"].items() if str(k).strip() and v}
    for key in ("export", "automated"):  # merged over what is saved, row by row
        if key in b:
            if not isinstance(b[key], dict):
                raise Invalid(f"{key} must be a mapping")
            current = ((settings.get("test_management") or {}).get("sync") or {}).get(key) or {}
            changes[key] = {**current, **b[key]}
    for key, value in changes.items():
        path = f"test_management.sync.{key}"
        if isinstance(value, str) and key != "direction" and key != "source_of_truth":
            value = tm_settings.coerce_value(path, value)
        tm_settings.check_setting(path, value, settings)
        settings = tm_settings.set_sync_value(settings, path, value)
    return {"project": svc.update_project_settings(project, _int(b, "base_version"), settings).to_dict()}


def save_test_management(svc, b: dict, project: str) -> dict:
    """Set up or change the project's test-management tool: tool, server, project, folder root and evidence; sync and
    status names already set are kept. Checked like `evisay project set test_management.*`: a known tool and one of its
    servers on this machine, known evidence choices, and no tool change while links under the old tool exist."""
    from evisay.cli.project import _refuse_orphaning_links

    p = svc.get_project(project)
    before = copy.deepcopy(p.settings or {})
    tm = dict(before.get("test_management") or {})
    for key in ("tool", "server", "project", "folder_root"):
        if key in b:
            value = _str(b, key)
            if value:
                tm[key] = value
            else:
                tm.pop(key, None)
    if "tool" in b and not tm.get("tool"):  # no tool: what belongs to it goes too; what to attach stays
        tm = {k: v for k, v in tm.items() if k == "evidence"}
    if "evidence" in b:
        if not isinstance(b["evidence"], dict):
            raise Invalid("evidence must be a mapping: passed, failed, video")
        posted = b["evidence"]
        # kinds per verdict replace the stored policy (an old video word would not apply to them); old words merge
        lists = all(isinstance(posted.get(k), list) for k in ("passed", "failed"))
        tm["evidence"] = dict(posted) if lists else {**(tm.get("evidence") or {}), **posted}
    if "statuses" in b:
        if not isinstance(b["statuses"], dict):
            raise Invalid("statuses must be a mapping of results to the tool's status names")
        tm["statuses"] = {k: v for k, v in b["statuses"].items() if v}
    checked = tm_settings.validate(tm)  # step by step: tool, then server, then project (setup check says what is missing)
    after = copy.deepcopy(before)
    after["test_management"] = checked
    _refuse_orphaning_links(svc, project, before, after)
    updated = svc.update_project_settings(project, _int(b, "base_version"), after)
    integrations.remember_tm_server(updated.settings)
    return {"project": updated.to_dict()}


# ---- apps, each environment's app addresses, environment rules, logins ----

def _system_integrations_view(svc, project: str, settings: dict) -> dict:
    """The integrations, each environment's pair; and what a target can be: every project's apps and environments."""
    from evisay import system_integrations as si

    rows = [si.row(svc, project, settings, n, e) for n, e in si.of(settings).items() if isinstance(e, dict)]
    targets = []
    for p in svc.list_projects():
        ps = settings if p.key == project else (svc.get_project(p.key).settings or {})
        targets.append({"project": p.key, "name": p.name, "apps": list(apps_mod.apps_of(ps)),
                        "environments": sorted(ps.get("environments") or {})})
    return {"system_integrations": rows, "integration_targets": targets}


def save_system_integration(svc, b: dict, project: str) -> dict:
    """Add or change one System Integration, whole: name, app (empty: the project), target, for, environments."""
    from evisay import system_integrations as si

    name = _str(b, "name")
    settings = copy.deepcopy(svc.get_project(project).settings or {})
    target = b.get("target") if isinstance(b.get("target"), dict) else {}
    target = {k: (v.strip() if isinstance(v, str) else v) for k, v in target.items() if v not in (None, "")}
    envs = b.get("environments") if isinstance(b.get("environments"), dict) else {}
    entry = {"target": target, "for": _str(b, "for"), **({"app": _str(b, "app")} if _str(b, "app") else {}),
             **({"environments": envs} if envs else {})}
    entry = si.check_entry(name, entry)
    si.check_known(svc, project, settings, name, entry)
    if b.get("new") and name in si.of(settings):
        raise Invalid(f"the project already has a system integration {name}")
    settings.setdefault(si.KEY, {})[name] = entry
    return _save_settings(svc, project, _int(b, "base_version"), settings)


def remove_system_integration(svc, b: dict, project: str) -> dict:
    from evisay import system_integrations as si

    name = _str(b, "name")
    settings = copy.deepcopy(svc.get_project(project).settings or {})
    if name not in si.of(settings):
        raise NotFound(f"the project has no system integration {name}")
    del settings[si.KEY][name]
    if not settings[si.KEY]:
        del settings[si.KEY]
    return _save_settings(svc, project, _int(b, "base_version"), settings)


def _save_settings(svc, project: str, base_version: int, settings: dict) -> dict:
    return {"project": svc.update_project_settings(project, base_version, settings).to_dict()}


def save_app(svc, b: dict, project: str) -> dict:
    """Add an app (name and kind) or change one's driver and description; the kind of an app stays as it was."""
    name = _str(b, "name")
    settings = copy.deepcopy(svc.get_project(project).settings or {})
    found = apps_mod.apps_of(settings)
    entry = dict(found.get(name) or {"kind": _str(b, "kind")})
    if "driver" in b:
        entry["driver"] = _str(b, "driver") or None
    if "description" in b:
        entry["description"] = _str(b, "description")
    found[name] = apps_mod.validate_app(name, entry)
    settings["apps"] = found
    return _save_settings(svc, project, _int(b, "base_version"), settings)


def remove_app(svc, b: dict, project: str) -> dict:
    name = _str(b, "name")
    settings = copy.deepcopy(svc.get_project(project).settings or {})
    found = apps_mod.apps_of(settings)
    apps_mod.check_removable(svc, project, found, name)
    del found[name]
    settings["apps"] = found
    return _save_settings(svc, project, _int(b, "base_version"), settings)


def _env_entry(settings: dict, project: str, env: str) -> dict:
    envs = settings.setdefault("environments", {})
    if env not in envs:
        raise NotFound(f"environment '{env}' is not set for {project}")
    value = envs[env]
    return dict(value) if isinstance(value, dict) else {"url": value}


def save_app_address(svc, b: dict, project: str) -> dict:
    """An app's address in one environment: a url for a web app, a build (and optionally a server) for a desktop app.
    The default web app's address is the environment's own url."""
    env, app = _str(b, "env"), _str(b, "app")
    settings = copy.deepcopy(svc.get_project(project).settings or {})
    known = apps_mod.apps_of(settings)
    if app not in known:
        raise NotFound(f"the project has no app {app}; known: {', '.join(known)}")
    kind = known[app]["kind"]
    url, build, server = _str(b, "url"), _str(b, "build"), _str(b, "server")
    if kind == "web" and (not url or build or server):
        raise Invalid(f"{app} is a web app: give its url")
    if kind == "desktop" and (not build or url):
        raise Invalid(f"{app} is a desktop app: give its build (a path or a version) and, if it needs one, its server")
    if url and not re.match(r"^https?://", url):
        raise Invalid(f"the url of {app} must start with http:// or https://")
    entry = _env_entry(settings, project, env)
    if app == apps_mod.default_app(settings) and kind == "web":
        entry["url"] = url
    else:
        entry.setdefault("apps", {})[app] = {"url": url} if kind == "web" else \
            {k: v for k, v in (("build", build), ("server", server)) if v}
    settings["environments"][env] = entry
    return _save_settings(svc, project, _int(b, "base_version"), settings)


def _level(b: dict) -> str:
    level = _str(b, "level")
    if level not in ("team", "personal"):
        raise Invalid("level must be team (in the project) or personal (only you, on this machine)")
    return level


def save_rule(svc, b: dict, project: str) -> dict:
    """Add a before or while rule to an environment, for the team (in the project) or only for me (local config)."""
    env, level = _str(b, "env"), _level(b)
    settings = copy.deepcopy(svc.get_project(project).settings or {})
    entry = _env_entry(settings, project, env)
    scope = {}
    for key in ("kinds", "areas", "roles"):
        values = b.get(key) or []
        if not isinstance(values, list):
            raise Invalid(f"{key} must be a list")
        if values:
            scope[key] = values
    rule = {"id": _str(b, "id"), "when": _str(b, "when"), "do": _str(b, "do"), "for": scope}
    if _str(b, "undo"):
        rule["undo"] = _str(b, "undo")
    rule = env_rules.validate(rule)
    team = list(entry.get("rules") or [])
    personal = config.local_env_rules(project, env)
    if any(r.get("id") == rule["id"] for r in (team if level == "team" else personal)):
        raise Invalid(f"environment {env} already has a rule {rule['id']}", code="rule_id_taken")
    if level == "team":
        env_rules.merge(team + [rule], personal)
        entry["rules"] = team + [rule]
        settings["environments"][env] = entry
        return _save_settings(svc, project, _int(b, "base_version"), settings)
    env_rules.merge(team, personal + [rule])
    config.set_local_env_rules(project, env, personal + [rule])
    return {"rule": {**rule, "level": "personal"}}


def remove_rule(svc, b: dict, project: str) -> dict:
    env, level, rid = _str(b, "env"), _level(b), _str(b, "id")
    settings = copy.deepcopy(svc.get_project(project).settings or {})
    entry = _env_entry(settings, project, env)
    current = list(entry.get("rules") or []) if level == "team" else config.local_env_rules(project, env)
    kept = [r for r in current if r.get("id") != rid]
    if len(kept) == len(current):
        raise NotFound(f"environment {env} has no {level} rule {rid}")
    if level == "personal":
        config.set_local_env_rules(project, env, kept)
        return {"removed": rid}
    if kept:
        entry["rules"] = kept
    else:
        entry.pop("rules", None)
    settings["environments"][env] = entry
    return _save_settings(svc, project, _int(b, "base_version"), settings)


def add_login(svc, b: dict, project: str) -> dict:
    """Register a login (or another credential): its name, type and what it is for. Values are set afterwards, per
    field, and stay on this machine."""
    cred = svc.add_credential(project, _str(b, "alias"), _str(b, "type"), _str(b, "description"), _str(b, "purpose"))
    return {"login": cred.to_dict()}


def remove_login(svc, b: dict, project: str) -> dict:
    svc.remove_credential(project, _str(b, "alias"))
    return {"removed": _str(b, "alias")}


def _set(svc, b: dict, project: str, changes: dict) -> dict:
    """Write dotted project settings (None removes one), each through the CLI's check, as one new version."""
    current = svc.get_project(project).settings or {}
    settings = copy.deepcopy(current)
    for path, value in changes.items():
        value = setting_checks.check(path, value, settings)
        set_dotted(settings, path, value)
    _drop_empty(settings, {p.split(".", 1)[0] for p in changes})
    return _save_settings(svc, project, _int(b, "base_version"), settings)


def _drop_empty(settings: dict, sections: set) -> None:
    for name in sections:
        node = settings.get(name)
        if isinstance(node, dict):
            for key in [k for k, v in node.items() if v == {}]:
                del node[key]
            if not node:
                del settings[name]


def _opt(b: dict, name: str) -> str | None:
    return _str(b, name) or None


def _set_entry(svc, b: dict, project: str, where: tuple[str, ...], name: str, entry: dict | None, check) -> dict:
    """Write or remove one named entry (a role, a repo) by its name, which may hold a dot; only it is checked."""
    settings = copy.deepcopy(svc.get_project(project).settings or {})
    nodes, node = [], settings
    for key in where:
        nodes.append((node, key))
        if node.get(key) is None:
            node[key] = {}
        node = node[key]
        if not isinstance(node, dict):
            raise Invalid(f"{'.'.join(where)} must be a mapping; fix it with evisay project set")
    check(name, entry, set(node))
    if entry is None:
        node.pop(name, None)
    else:
        node[name] = entry
    for parent, key in reversed(nodes):  # the last entry gone: its empty containers go too
        if parent.get(key) == {}:
            del parent[key]
    return _save_settings(svc, project, _int(b, "base_version"), settings)


def save_role(svc, b: dict, project: str) -> dict:
    """A role with only a name is kept (an explorer can log in as it); blank fields are left out."""
    name = _str(b, "name")
    if not name:
        raise Invalid("give the role's name")
    entry = {k: v for k, v in (("description", _str(b, "description")), ("login_url", _opt(b, "login_url"))) if v}
    return _set_entry(svc, b, project, ("roles",), name, entry, setting_checks.check_role)


def remove_role(svc, b: dict, project: str) -> dict:
    name = _str(b, "name")
    if name not in ((svc.get_project(project).settings or {}).get("roles") or {}):
        raise NotFound(f"the project has no role {name}")
    return _set_entry(svc, b, project, ("roles",), name, None, setting_checks.check_role)


def save_exploration(svc, b: dict, project: str) -> dict:
    values = b.get("values")
    if not isinstance(values, dict) or not values:
        raise Invalid("values must be a mapping of exploration settings")
    unknown = [k for k in values if k not in EXPLORATION_KEYS]
    if unknown:
        raise Invalid(f"not an exploration setting: {', '.join(unknown)}; known: {', '.join(EXPLORATION_KEYS)}")
    return _set(svc, b, project, {f"exploration.{k}": v for k, v in values.items()})


def save_evidence(svc, b: dict, project: str) -> dict:
    return _set(svc, b, project, {f"evidence.{k}": _opt(b, k) for k in setting_checks.EVIDENCE if k in b})


def save_code_repo(svc, b: dict, project: str) -> dict:
    name = _str(b, "name")
    if not name:
        raise Invalid("give the repo's name")
    entry = {k: v for k in setting_checks.REPO_FIELDS if (v := _opt(b, k))}
    return _set_entry(svc, b, project, ("code", "repos"), name, entry, setting_checks.check_repo)


def remove_code_repo(svc, b: dict, project: str) -> dict:
    name = _str(b, "name")
    if name not in (((svc.get_project(project).settings or {}).get("code") or {}).get("repos") or {}):
        raise NotFound(f"the project has no code repo {name}")
    return _set_entry(svc, b, project, ("code", "repos"), name, None, setting_checks.check_repo)


def save_automation_repo(svc, b: dict, project: str) -> dict:
    return _set(svc, b, project, {"automation.repo": _opt(b, "repo")})


def save_agent_defaults(svc, b: dict, project: str) -> dict:
    agent = _str(b, "agent")
    if agent not in AGENTS:
        raise Invalid(f"agent must be one of {list(AGENTS)}")
    return _set(svc, b, project, {f"agents.{agent}.model": _opt(b, "model"),
                                  f"agents.{agent}.effort": _opt(b, "effort")})


def save_browser_driver(svc, b: dict, project: str) -> dict:
    return _set(svc, b, project, {"browser_driver": _opt(b, "driver")})


def setup_page(svc) -> dict:
    """The Setup page of a machine: the steps of the active project (or of none), this machine, the projects."""
    active = config.load().get("active_project")
    projects = [{"key": p.key, "name": p.name, "active": p.key == active} for p in svc.list_projects()]
    if active not in {p["key"] for p in projects}:
        active = None  # an active project that is gone (another database): set up as if there were none
    return {**setup_view(svc, active), "machine": _machine_view(), "active_project": active, "projects": projects}


def create_project(svc, b: dict) -> dict:
    """`evisay project create`: the key check is the service's; a project starts with no settings."""
    name = _str(b, "name")
    if not name:
        raise Invalid("give the project's name")
    p = svc.create_project(_str(b, "key"), name, {})
    return {"project": {"key": p.key, "name": p.name}}


def delete_project(svc, b: dict) -> dict:
    """`evisay project delete`: the key typed again; a backup in ~/.evisay/backups first."""
    from evisay import paths
    from evisay.bundle.delete import delete_project as delete

    return delete(svc, _str(b, "key"), _str(b, "confirm"), paths.home() / "backups")


def make_active(svc, b: dict) -> dict:
    """`evisay project use`: the project Claude Code sessions on this machine work in."""
    from evisay.cli.project import activate

    return activate(svc, _str(b, "key"))
