"""System Integrations: the other systems a project (or one of its apps) hands work to, and which of their environments
pairs with each of ours. Stored in the project's settings as `system_integrations`, shared like apps and environments.

An entry: {app?, target: {project?, app} | {system, link?}, for?, environments?: {ours: theirs | None}}. An environment
of ours pairs with the target's environment of the same name unless `environments` lists it; None, or no such
environment in the target, means the integration is not followed there."""
import re

from evisay import apps
from evisay.errors import Invalid, NotFound

KEY = "system_integrations"
ENV_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,39}$")
FIELDS = ("app", "target", "for", "environments")


def check_entry(name: str, entry) -> dict:
    """The entry as stored, or Invalid: its shape only (what exists is checked by `check_known`)."""
    if not isinstance(name, str) or not apps.NAME_RE.match(name):
        raise Invalid(f"system integration name '{name}': lower-case letters, digits, '-' or '_', starting with a letter")
    if not isinstance(entry, dict):
        raise Invalid(f"system integration {name} must be a mapping: {', '.join(FIELDS)}")
    extra = set(entry) - set(FIELDS)
    if extra:
        raise Invalid(f"system integration {name}: unknown {', '.join(sorted(extra))}; known: {', '.join(FIELDS)}")
    out: dict = {}
    if entry.get("app") is not None:
        if not isinstance(entry["app"], str) or not apps.NAME_RE.match(entry["app"]):
            raise Invalid(f"system integration {name}: app must be an app name of this project")
        out["app"] = entry["app"]
    out["target"] = _check_target(name, entry.get("target"))
    text = entry.get("for")
    if text is not None:
        if not isinstance(text, str):
            raise Invalid(f"system integration {name}: for must be text")
        if text.strip():
            out["for"] = text.strip()
    envs = entry.get("environments")
    if envs is not None:
        if not isinstance(envs, dict):
            raise Invalid(f"system integration {name}: environments must map ours to theirs (or to null)")
        for ours, theirs in envs.items():
            if not isinstance(ours, str) or not ENV_RE.match(ours):
                raise Invalid(f"system integration {name}: '{ours}' is not an environment name")
            if theirs is not None and (not isinstance(theirs, str) or not ENV_RE.match(theirs)):
                raise Invalid(f"system integration {name}: '{theirs}' (for {ours}) is not an environment name")
        if envs:
            out["environments"] = dict(envs)
    return out


def _check_target(name: str, target) -> dict:
    if not isinstance(target, dict):
        raise Invalid(f"system integration {name}: target must be {{project?, app}} or {{system, link?}}")
    if "system" in target:
        if set(target) - {"system", "link"}:
            raise Invalid(f"system integration {name}: a named system takes system and link only")
        system = target.get("system")
        if not isinstance(system, str) or not system.strip():
            raise Invalid(f"system integration {name}: the system needs a name")
        link = target.get("link")
        if link is not None and (not isinstance(link, str) or not re.match(r"^https?://", link)):
            raise Invalid(f"system integration {name}: the link must start with http:// or https://")
        return {"system": system.strip(), **({"link": link} if link else {})}
    if set(target) - {"project", "app"}:
        raise Invalid(f"system integration {name}: an app target takes project and app only")
    app = target.get("app")
    if not isinstance(app, str) or not apps.NAME_RE.match(app):
        raise Invalid(f"system integration {name}: target app must be an app name")
    project = target.get("project")
    if project is not None and (not isinstance(project, str) or not project.strip()):
        raise Invalid(f"system integration {name}: target project must be a project key")
    return {"app": app, **({"project": project.strip()} if project else {})}


def of(settings: dict | None) -> dict[str, dict]:
    """The project's integrations as stored (no checks: an old value never blocks reading)."""
    found = (settings or {}).get(KEY) or {}
    return dict(found) if isinstance(found, dict) else {}


def check_setting(path: str, value) -> None:
    """For `evisay project set system_integrations[.<name>]`: the shape of what is written."""
    parts = path.split(".")
    if len(parts) == 1:
        if value is not None and not isinstance(value, dict):
            raise Invalid("system_integrations must be a mapping of name to integration")
        for name, entry in (value or {}).items():
            check_entry(name, entry)
    elif len(parts) == 2:
        if value is not None:
            check_entry(parts[1], value)
    else:
        raise Invalid(f"{path} is not a setting; set system_integrations.<name> whole, or use evisay system-integration")


def _target_settings(svc, project: str, target: dict) -> tuple[str, dict]:
    key = target.get("project") or project
    return key, (svc.get_project(key).settings or {})


def check_known(svc, project: str, settings: dict, name: str, entry: dict) -> None:
    """What the entry names exists: our app and environments, the target project, app and environments."""
    ours = apps.apps_of(settings)
    if entry.get("app") and entry["app"] not in ours:
        raise NotFound(f"system integration {name}: {project} has no app {entry['app']}; known: {', '.join(ours)}")
    our_envs = set(settings.get("environments") or {})
    for env in entry.get("environments") or {}:
        if env not in our_envs:
            raise NotFound(f"system integration {name}: {project} has no environment {env}")
    target = entry["target"]
    if "system" in target:
        if any(v is not None for v in (entry.get("environments") or {}).values()):
            raise Invalid(f"system integration {name}: a named system has no environments to pair; "
                          "only none (not followed there) can be listed")
        return
    key, tsettings = _target_settings(svc, project, target)
    if key == project and target["app"] == entry.get("app"):
        raise Invalid(f"system integration {name}: an app cannot integrate with itself")
    theirs = apps.apps_of(tsettings)
    if target["app"] not in theirs:
        raise NotFound(f"system integration {name}: {key} has no app {target['app']}; known: {', '.join(theirs)}")
    their_envs = set(tsettings.get("environments") or {})
    for env, paired in (entry.get("environments") or {}).items():
        if paired is not None and paired not in their_envs:
            raise NotFound(f"system integration {name}: {key} has no environment {paired} (paired with {env})")


def pair(entry: dict, env: str, their_envs: set) -> str | None:
    """The target's environment for our `env`, or None: not followed there."""
    listed = entry.get("environments") or {}
    if env in listed:
        return listed[env] if listed[env] in their_envs else None
    return env if env in their_envs else None


def pairs(svc, project: str, settings: dict, entry: dict) -> dict[str, str | None]:
    """For each of our environments, the target environment it pairs with (None: not followed there). A named system
    pairs with nothing: each environment where it is not switched off gets "manual"."""
    ours = sorted(settings.get("environments") or {})
    target = entry.get("target") or {}
    if "system" in target:
        listed = entry.get("environments") or {}
        return {e: (None if e in listed and listed[e] is None else "manual") for e in ours}
    try:
        _, tsettings = _target_settings(svc, project, target)
    except NotFound:
        return {e: None for e in ours}
    theirs = set(tsettings.get("environments") or {})
    return {e: pair(entry, e, theirs) for e in ours}


def row(svc, project: str, settings: dict, name: str, entry: dict) -> dict:
    """One integration as the CLI and the page show it."""
    target = dict(entry.get("target") or {})
    if "app" in target:
        target.setdefault("project", project)
    return {"name": name, "app": entry.get("app"), "target": target, "for": entry.get("for") or "",
            "environments": dict(entry.get("environments") or {}),
            "pairs": pairs(svc, project, settings, entry)}


def using_app(settings: dict, project: str, app: str) -> list[str]:
    """This project's integrations that belong to `app` or target it."""
    out = []
    for n, e in of(settings).items():
        target = (e.get("target") or {}) if isinstance(e, dict) else {}
        if isinstance(e, dict) and (e.get("app") == app or
                                    (target.get("app") == app and target.get("project") in (None, project))):
            out.append(n)
    return out


def follow(svc, project: str, env: str, app: str | None = None) -> list[dict]:
    """What the explorer (or a test step) follows on our `env`, for the project's integrations and `app`'s own: each
    one's status (`follow`: open the target there; `manual`: a named system, checked by hand; `not_followed`: no
    pair) with the target's project, app, environment, address and driver, and the knowledge rules linked to it."""
    from evisay import config
    from evisay.cli.env import show_env

    settings = svc.get_project(project).settings or {}
    if env not in (settings.get("environments") or {}):
        raise NotFound(f"environment '{env}' is not set for {project}")
    rules: dict[str, list] = {}
    for r in svc.list_knowledge(project):
        linked = (r.structured or {}).get("integration")
        if linked:
            rules.setdefault(linked, []).append({"item": r.item_id, "version": r.version, "type": r.type,
                                                 "title": r.title, "status": r.status})
    out = []
    for name, entry in of(settings).items():
        if not isinstance(entry, dict) or (app and entry.get("app") not in (None, app)):
            continue
        r = row(svc, project, settings, name, entry)
        paired = r["pairs"].get(env)
        item = {"name": name, "app": r["app"], "for": r["for"], "target": r["target"], "rules": rules.get(name, [])}
        if paired == "manual":
            item.update(status="manual", note=f"{r['target']['system']} has no UI Evisay can open: check by hand"
                        + (f" ({r['target']['link']})" if r["target"].get("link") else ""))
        elif paired is None:
            item.update(status="not_followed", note=f"no environment pairs with {env}: not followed there")
        else:
            tkey, tapp = r["target"]["project"], r["target"]["app"]
            tsettings = svc.get_project(tkey).settings or {}
            item["environment"] = paired
            try:
                info = svc.environment_info(tkey, paired, tapp)
            except (Invalid, NotFound) as e:
                item.update(status="not_followed", note=f"{tkey} {paired}: {e}")
                out.append(item)
                continue
            if info["exploration"] == "forbidden":  # the target environment's own flag: never explored
                item.update(status="not_followed", note=f"exploration is forbidden on {tkey} {paired}")
                out.append(item)
                continue
            address = show_env(svc, tkey, paired)["apps"].get(tapp)
            item.update(status="follow", address=address, exploration=info["exploration"],
                        driver=apps.effective_driver(config.load(), tsettings, tapp),
                        open=f"evisay browser open --session <session> --project {tkey} --env {paired} --app {tapp}",
                        rules_command=f"evisay env rules {paired} --kind explore --project {tkey}")
        out.append(item)
    return out
