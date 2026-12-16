"""The Settings page: the project's settings and this machine's, with the same checks the install and the CLI use.

Secret values never leave: the page sees whether each one is set, and may replace or forget it. Only the tracker's
token and the fields of the project's registered credentials can be written here; the database password, the
secrets store and the active database stay with `evisay db` and setup.
"""
from __future__ import annotations

import copy
import re

from evisay import config, integrations, secrets, trackers
from evisay.tm import settings as tm_settings
from evisay.errors import Invalid
from evisay.service.exploration import EXPLORATION_FLAGS, origin_of

ENV_NAME = re.compile(r"^[A-Za-z0-9_-]{1,40}$")
TRACKER_FIELDS = ("base_url", "project", "default_repo", "email")
TRACKER_ACCESS = ("api", "mcp")
AGENTS = ("tech-analyst", "explorer", "test-reviewer", "test-executor")
MACHINE_SETTINGS = ("browser_driver", "user.name", "user.email", "ui.base_url",
                    *(f"agents.{a}.{x}" for a in AGENTS for x in ("model", "effort")))


def _env_rows(svc, settings: dict) -> list[dict]:
    rows = []
    for name, value in sorted((settings.get("environments") or {}).items()):
        url, flag = (value.get("url"), value.get("exploration")) if isinstance(value, dict) else (value, None)
        apps = sorted((value.get("apps") or {}) if isinstance(value, dict) else {})
        rows.append({"name": name, "url": url, "exploration": flag or svc._default_exploration_flag(name),
                     "exploration_set": bool(flag), "apps": apps})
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
            "choices": {k: [c for c in (config.ALLOWED.get(k) or ()) if c is not None] for k in MACHINE_SETTINGS}}


def show(svc, project: str) -> dict:
    p = svc.get_project(project)
    settings = p.settings or {}
    tracker = _tracker_view(settings)
    rows = []
    if tracker["type"]:
        rows.append({"alias": tracker["type"], "kind": "tracker", "label": f"{tracker['type']} token",
                     "fields": [{"field": None, "set": tracker["token"] == "set"}]})
    for c in svc.list_credentials(project):
        rows.append({"alias": c.alias, "kind": "credential", "label": c.description or c.type, "type": c.type,
                     "fields": [{"field": f, "set": bool(c.set_here.get(f))} for f in c.fields]})
    tm = {k: v for k, v in (settings.get("test_management") or {}).items() if "token" not in k and "secret" not in k}
    tm_choices = {"tools": list(integrations.tools(tm_settings.CATEGORY)),
                  "servers": {t: tm_settings._server_ids(t) for t in integrations.tools(tm_settings.CATEGORY)},
                  "evidence": {k: list(v) for k, v in tm_settings.EVIDENCE_CHOICES.items()}}
    return {"settings_version": p.settings_version, "environments": _env_rows(svc, settings), "tracker": tracker,
            "test_management": tm, "tm_choices": tm_choices, "apps": settings.get("apps") or {}, "secrets": rows, "machine": _machine_view(),
            "exploration_flags": list(EXPLORATION_FLAGS)}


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
    alias, field = _str(b, "alias"), _str(b, "field") or None
    kind = ((svc.get_project(project).settings or {}).get("tracker") or {}).get("type")
    if field is None:
        if kind and alias == kind:
            return alias
        raise Invalid(f"'{alias}' cannot be changed here: only the tracker token and registered credentials")
    cred = next((c for c in svc.list_credentials(project) if c.alias == alias), None)
    if cred is None:
        raise Invalid(f"'{alias}' is not a credential registered in {project}")
    if field not in cred.fields:
        raise Invalid(f"credential '{alias}' has no field '{field}' (fields: {', '.join(cred.fields)})")
    return f"{alias}.{field}"


def set_secret(svc, b: dict, project: str) -> dict:
    value = b.get("value")
    if not isinstance(value, str) or not value.strip():
        raise Invalid("the new value is empty")
    alias = _secret_alias(svc, b, project)
    secrets.provider().set(alias, value.strip("\n"))
    return {"alias": alias, "set": True}  # never the value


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
    if "evidence" in b:
        if not isinstance(b["evidence"], dict):
            raise Invalid("evidence must be a mapping: passed, failed, video")
        tm["evidence"] = {**(tm.get("evidence") or {}), **b["evidence"]}
    if "statuses" in b:
        if not isinstance(b["statuses"], dict):
            raise Invalid("statuses must be a mapping of results to the tool's status names")
        tm["statuses"] = {k: v for k, v in b["statuses"].items() if v}
    checked = tm_settings.validate(tm, complete=True)
    after = copy.deepcopy(before)
    after["test_management"] = checked
    _refuse_orphaning_links(svc, project, before, after)
    updated = svc.update_project_settings(project, _int(b, "base_version"), after)
    integrations.remember_tm_server(updated.settings)
    return {"project": updated.to_dict()}
