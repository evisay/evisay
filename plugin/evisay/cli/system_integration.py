"""System Integrations of a project (evisay system-integration list/add/set/remove): the other systems it hands work to,
and which of their environments pairs with each of ours. Shared with the project: written to its settings."""
import copy

from evisay import system_integrations as si
from evisay.cli import arg, command
from evisay.cli._common import PROJECT_ARG, backend, project_key
from evisay.errors import Invalid, NotFound

GROUP = "system-integration"
ENV_HELP = ("ours=theirs: pair our environment with the target's (repeatable); ours=none: not followed there; "
            "ours= : back to the same-named environment")


def _env_changes(values: list[str] | None) -> dict:
    out = {}
    for v in values or []:
        ours, sep, theirs = v.partition("=")
        if not sep or not ours.strip():
            raise Invalid(f"--env {v}: give ours=theirs, ours=none or ours=")
        theirs = theirs.strip()
        out[ours.strip()] = ... if theirs == "" else (None if theirs.lower() == "none" else theirs)
    return out


def _target(args, old: dict | None) -> dict | None:
    if args.system is not None and (args.target_app is not None or args.target_project is not None):
        raise Invalid("give --target-app (and maybe --target-project) or --system, not both")
    if args.system is not None:
        return {"system": args.system, **({"link": args.link} if args.link else {})}
    if args.target_app is not None or args.target_project is not None:
        base = dict(old or {}) if old and "app" in old else {}
        if args.target_app is not None:
            base["app"] = args.target_app
        if args.target_project is not None:
            base.pop("project", None)
            if args.target_project:
                base["project"] = args.target_project
        return base
    if args.link is not None:
        if not old or "system" not in old:
            raise Invalid("--link is for a named system (--system)")
        return {**old, "link": args.link} if args.link else {k: v for k, v in old.items() if k != "link"}
    return None


def _save(svc, key: str, base_version: int, name: str, entry: dict | None) -> dict:
    project = svc.get_project(key)
    settings = copy.deepcopy(project.settings or {})
    found = si.of(settings)
    if entry is None:
        found.pop(name, None)
    else:
        entry = si.check_entry(name, entry)
        si.check_known(svc, key, settings, name, entry)
        found[name] = entry
    if found:
        settings[si.KEY] = found
    else:
        settings.pop(si.KEY, None)
    saved = svc.update_project_settings(key, base_version, settings)
    out = {"settings_version": saved.settings_version}
    if entry is not None:
        out["system_integration"] = si.row(svc, key, saved.settings or {}, name, entry)
    return out


TARGET_ARGS = [arg("--target-app", help="the app it hands work to (an app Evisay knows)"),
               arg("--target-project", help="the project of the target app (default: this project)"),
               arg("--system", help="a named system with no UI Evisay can open: checked by hand"),
               arg("--link", help="for a named system: where to look (an http(s) address)")]


@command(GROUP, "list", help="The project's System Integrations, each environment's pair",
         args=[arg("--app", help="only those of this app (and the project's own)"), PROJECT_ARG])
def list_(args):
    svc, key = backend(), project_key(args)
    settings = svc.get_project(key).settings or {}
    rows = [si.row(svc, key, settings, n, e) for n, e in si.of(settings).items() if isinstance(e, dict)]
    if args.app:
        rows = [r for r in rows if r["app"] in (None, args.app)]
    return {"system_integrations": rows}


@command(GROUP, "add", help="Add a System Integration: the project (or --app) hands work to another app or system",
         args=[arg("name"), *TARGET_ARGS, arg("--app", help="only this app of the project uses it (default: all)"),
               arg("--for", dest="for_", default="", help="what flows through it, e.g. order processing"),
               arg("--env", action="append", help=ENV_HELP),
               arg("--base-version", type=int, required=True), PROJECT_ARG])
def add(args):
    svc, key = backend(), project_key(args)
    if args.name in si.of(svc.get_project(key).settings):
        raise Invalid(f"the project already has a system integration {args.name}")
    target = _target(args, None)
    if target is None:
        raise Invalid("give --target-app (and maybe --target-project) or --system")
    envs = {k: v for k, v in _env_changes(args.env).items() if v is not ...}
    entry = {"target": target, "for": args.for_, **({"app": args.app} if args.app else {}),
             **({"environments": envs} if envs else {})}
    return _save(svc, key, args.base_version, args.name, entry)


@command(GROUP, "set", help="Change a System Integration's target, app, purpose or environment pairs",
         args=[arg("name"), *TARGET_ARGS, arg("--app", help="only this app uses it; none: the whole project"),
               arg("--for", dest="for_"), arg("--env", action="append", help=ENV_HELP),
               arg("--base-version", type=int, required=True), PROJECT_ARG])
def set_(args):
    svc, key = backend(), project_key(args)
    found = si.of(svc.get_project(key).settings)
    if args.name not in found:
        raise NotFound(f"the project has no system integration {args.name}; known: {', '.join(found) or 'none'}")
    entry = copy.deepcopy(found[args.name])
    target = _target(args, entry.get("target"))
    if target is not None:
        entry["target"] = target
    if args.app is not None:
        entry.pop("app", None)
        if args.app.lower() not in ("", "none"):
            entry["app"] = args.app
    if args.for_ is not None:
        entry["for"] = args.for_
    envs = dict(entry.get("environments") or {})
    for ours, theirs in _env_changes(args.env).items():
        if theirs is ...:
            envs.pop(ours, None)
        else:
            envs[ours] = theirs
    entry["environments"] = envs
    return _save(svc, key, args.base_version, args.name, entry)


@command(GROUP, "remove", help="Remove a System Integration",
         args=[arg("name"), arg("--base-version", type=int, required=True), PROJECT_ARG])
def remove(args):
    svc, key = backend(), project_key(args)
    if args.name not in si.of(svc.get_project(key).settings):
        raise NotFound(f"the project has no system integration {args.name}")
    return {"removed": args.name, **_save(svc, key, args.base_version, args.name, None)}


@command(GROUP, "follow", help="What to follow on an environment: each System Integration's paired environment, "
                               "address, driver and linked knowledge rules, or why it is not followed",
         args=[arg("--env", required=True), arg("--app", help="only the project's and this app's own"), PROJECT_ARG])
def follow(args):
    return {"environment": args.env, "system_integrations": si.follow(backend(), project_key(args), args.env, args.app)}
