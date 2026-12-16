"""Use a stored secret without ever showing it: fill a browser field, or run a command with it in its environment.
The value goes from Evisay's own process to the child; nothing here prints it, and child output is scrubbed."""
from __future__ import annotations

import os
import re
import shutil
import subprocess

from evisay import procs, secrets
from evisay.errors import Invalid

DRIVER = "playwright-cli"
TIMEOUT = 60  # seconds, for fill and for a command run with a secret in its environment


def _key(alias: str, field: str | None, env: str | None = None) -> str:
    """The stored name of a value: `alias.field` (shared), or `alias@env.field` (only for that environment)."""
    base = f"{alias}@{env}" if env else alias
    return f"{base}.{field}" if field else base


def resolve_key(alias: str, field: str | None, env: str | None = None) -> str:
    """The value to use: the environment's own when it has one, else the shared one."""
    if env:
        own = _key(alias, field, env)
        if secrets.provider().get(own) is not None:
            return own
    return _key(alias, field)


def environments_with(alias: str, field: str | None) -> list[str]:
    """The environments that have their own value of this login field on this machine."""
    suffix = f".{field}" if field else ""
    out = []
    for key in secrets.provider().aliases():
        if key.startswith(f"{alias}@") and key.endswith(suffix):
            env = key[len(alias) + 1:len(key) - len(suffix)] if suffix else key[len(alias) + 1:]
            if env and "." not in env:
                out.append(env)
    return sorted(set(out))


def value_for(alias: str, field: str | None, env: str | None = None) -> str:
    key = resolve_key(alias, field, env)
    value = secrets.provider().get(key)
    if not value:
        others = environments_with(alias, field)
        where = f" for {env}" if env else ""
        hint = ""
        if others:
            hint = (f" (set for {', '.join(others)}" + ("" if env else "; pass --env <environment>") + ")")
        raise Invalid(f"`{_key(alias, field, env)}` is not set on this machine{where}{hint}; record the step: "
                      f"evisay run step <run_id> <n> --status missing_prerequisite --credential {alias} --reason \"…\"",
                      code="missing_credential")
    if field == "totp":  # the stored value is the authenticator secret; what gets typed is the current code
        from evisay import totp
        try:
            return totp.code(value)
        except Invalid as exc:
            raise Invalid(f"`{key}`: {exc.message}", code=exc.code) from None
    return value


def pick_field(alias: str, field: str | None, fields: list[str]) -> str:
    """The field of a registered credential to use. Only the fields the credential registers are allowed."""
    if field is None:
        if len(fields) == 1:
            return fields[0]
        raise Invalid(f"credential `{alias}` has several fields; pass --field (one of {fields})")
    if field not in fields:
        raise Invalid(f"credential `{alias}` has no field `{field}` (fields: {fields})")
    return field


def fill(alias: str, field: str | None, target: str, session: str, fields: list[str], env: str | None = None) -> dict:
    """`fields` are the fields registered for `alias` in the project's credentials; other stored secrets are refused.
    With `env`, that environment's own value is used when it has one."""
    field = pick_field(alias, field, fields)
    value = value_for(alias, field, env)
    cmd = procs.cli(DRIVER)
    if cmd is None:
        if procs.IS_WINDOWS and shutil.which(DRIVER + ".cmd"):
            raise Invalid(f"{DRIVER} is installed in a way Evisay cannot call safely on Windows (reinstall it with npm "
                          "install -g @playwright/cli@latest)")
        raise Invalid(f"{DRIVER} is not installed or not on PATH")
    try:  # `--` so that a value starting with `-` is a positional argument, not an option
        proc = subprocess.run([*cmd, f"-s={session}", "fill", target, "--", value],
                              capture_output=True, timeout=TIMEOUT)
    except FileNotFoundError:
        raise Invalid(f"{DRIVER} is not installed or not on PATH") from None
    except subprocess.TimeoutExpired:
        raise Invalid(f"{DRIVER} timed out filling {target}") from None
    if proc.returncode != 0:  # its output is discarded: it may echo the value
        raise Invalid(f"{DRIVER} could not fill {target} (exit {proc.returncode})")
    return {"alias": alias, "field": field, "target": target, "filled": True}


def fill_desktop(alias: str, field: str | None, session: str, fields: list[str], app: str | None = None,
                 window: str | None = None, env: str | None = None) -> dict:
    """Type a registered credential's value into the field focused in a native app Evisay opened with Peekaboo
    (`evisay browser open`); nothing is printed, and Peekaboo's output is discarded."""
    from evisay import browser_sessions, peekaboo

    record = browser_sessions._read().get(session) or {}
    if record.get("mode") not in ("peekaboo", "flaui"):
        raise Invalid(f"session {session} is not a native app Evisay opened (Peekaboo or FlaUI); evisay browser open "
                      f"--session {session} --env <env> --app <app> first, then focus the field")
    if app is not None and record.get("app") != app:
        raise Invalid(f"session {session} is app {record.get('app')}, not {app}")
    field = pick_field(alias, field, fields)
    if record["mode"] == "flaui":
        from evisay import winui

        result = winui.fill_focused(record["pid"], value_for(alias, field, env), app=record["app"])
        return {"alias": alias, "field": field, "app": record["app"], "filled": True,
                "confirmed": result["confirmed"], "password": result["password"]}
    confirmed = peekaboo.type_literal(record["app_target"], window, value_for(alias, field, env))
    return {"alias": alias, "field": field, "app": record["app"], "filled": True, "confirmed": confirmed}


def _var(alias: str, field: str | None) -> str:
    return re.sub("[^A-Z0-9]", "_", _key(alias, field).replace(".", "_").upper())


def environment_without_secrets(environ) -> dict:
    """The environment for a child process: no secret variable under either prefix (EVISAY_SECRET_*, and
    ASSAY_SECRET_* from before the rename: old name)."""
    from evisay import compat

    return {k: v for k, v in environ.items() if not compat.is_secret_variable(k)}


def run_with_env(alias: str, fields: list[str], command: list[str], env_name: str | None = None) -> dict:
    """Run `command` with every registered field of credential `alias` in its environment."""
    if not command:
        raise Invalid("no command to run; use: evisay secret env <alias> -- <command…>")
    keys = [(alias, f) for f in fields]
    env = environment_without_secrets(os.environ)
    names = []
    for a, f in keys:
        name = _var(a, f)
        env[name] = value_for(a, f, env_name)
        names.append(name)
    try:
        proc = subprocess.run(command, env=env, capture_output=True, text=True, errors="replace", timeout=TIMEOUT)
    except FileNotFoundError:
        raise Invalid(f"command not found: {command[0]}") from None
    except subprocess.TimeoutExpired:
        raise Invalid(f"{command[0]} timed out after {TIMEOUT} seconds") from None
    values = secrets.known_values()
    return {"exit_code": proc.returncode, "stdout": secrets.scrub(proc.stdout, values),
            "stderr": secrets.scrub(proc.stderr, values), "variables": names}
