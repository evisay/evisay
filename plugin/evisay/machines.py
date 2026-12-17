"""Machines: where this user's drivers and browsers run (local config only; how apps are reached is the user's
business, never the project's). Used by `evisay machine …` and the Settings page."""
from __future__ import annotations

import re

from evisay import config
from evisay.errors import Invalid, NotFound

NAME_RE = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
NEEDS = {"playwright-server": "endpoint", "cdp": "endpoint", "docker": None, "screen": "host", "runner": "host"}
KINDS = tuple(NEEDS)
FIELDS = ("endpoint", "image", "network", "port", "host", "via")
NOT_DRIVABLE = ("screen", "runner")  # stored and listed; driving them comes with EVI-39


def listing() -> list[dict]:
    return ([{"name": "local", "kind": "local", "builtin": True}]
            + [{"name": n, **m, "builtin": False} for n, m in sorted(config.machines().items())])


def add(name: str, kind: str, **fields) -> dict:
    if not NAME_RE.match(name or "") or name == "local":
        raise Invalid("machine name: lower-case letters, digits, '-' or '_', starting with a letter; not 'local'")
    if kind not in KINDS:
        raise Invalid(f"machine kind must be one of {list(KINDS)}")
    if fields.get("via") not in (None, "", "rdp", "vnc"):
        raise Invalid("via must be rdp or vnc")
    if NEEDS[kind] and not fields.get(NEEDS[kind]):
        raise Invalid(f"a {kind} machine needs an {NEEDS[kind]}")
    if name in config.machines():
        raise Invalid(f"you already have a machine {name}")
    entry = {"kind": kind, **{k: fields[k] for k in FIELDS if fields.get(k)}}
    config.set_machine(name, entry)
    return {"name": name, **entry}


def remove(name: str) -> dict:
    if name not in config.machines():
        raise NotFound(f"you have no machine {name}" + (" (local is built in)" if name == "local" else ""))
    uses = [f"{p}/{e}/{a}" for p, e, a, m in config.machine_uses() if m == name]
    if uses:
        raise Invalid(f"{name} is in use for {', '.join(uses)}; evisay machine use local --env E --app A first")
    config.set_machine(name, None)
    return {"removed": name}


def use(project: str, env: str, app: str, name: str) -> dict:
    if name != "local" and name not in config.machines():
        raise NotFound(f"you have no machine {name}; see evisay machine list")
    config.set_machine_for(project, env, app, name)
    return {"project": project, "environment": env, "app": app, "machine": name}


def docker_machine(name: str) -> dict:
    machine = config.machines().get(name)
    if not machine:
        raise NotFound(f"you have no machine {name}")
    if machine.get("kind") != "docker":
        raise Invalid(f"{name} is a {machine.get('kind')} machine; only docker machines are started and stopped by Evisay")
    return machine
