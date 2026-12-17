import argparse
import sys

from evisay import config, secrets
from evisay.cli import arg, command
from evisay.cli._common import PROJECT_ARG, backend, project_key
from evisay.errors import Invalid, Unavailable


@command("config", "show", help="Show the effective per-user configuration")
def show(args):
    return {"config": config.load()}


@command("config", "set", help="Set a per-user setting (e.g. user.name, browser_driver)",
         args=[arg("key"), arg("value")])
def set_(args):
    return {"config": config.set_value(args.key, args.value)}


@command("secret", "set", help="Store a secret under an alias; the value is read from stdin",
         args=[arg("alias")])
def secret_set(args):
    value = sys.stdin.readline().rstrip("\n")
    if not value:
        raise Invalid("no secret value on stdin")
    if args.alias.endswith(".totp"):  # an authenticator key: the key or its otpauth:// link, stored normalised
        from evisay import totp_capture
        value = totp_capture.key_from_input(value)
    secrets.provider().set(args.alias, value)
    out = {"alias": args.alias}
    from evisay import mcp_secrets

    if mcp_secrets.configured() and "." in args.alias and not args.alias.endswith(".totp"):
        out["playwright_mcp"] = ("Playwright MCP reads its secrets only when it starts: reconnect it (/mcp → "
                                 "playwright → Reconnect) or start a new session")
    return out


@command("secret", "list", help="List stored secret aliases (never values)")
def secret_list(args):
    return {"aliases": secrets.provider().aliases()}


@command("secret", "status", help="Show whether a secret is stored under an alias (never the value)",
         args=[arg("alias"), PROJECT_ARG])
def secret_status(args):
    prov = secrets.provider()
    out = {"alias": args.alias, "status": "present" if prov.get(args.alias) is not None else "missing"}
    project = args.project or config.load().get("active_project")
    try:
        cred = (next((c for c in backend().list_credentials(project) if c.alias == args.alias), None)
                if project else None)
    except Unavailable:  # the database cannot be reached: this command must still answer
        cred = None
        out["note"] = "the database is not reachable, so per-field status is not shown"
    if cred:  # a registered credential: its status is per field
        out["fields"] = {f: "present" if cred.set_here[f] else "missing" for f in cred.fields}
        out["status"] = "present" if all(cred.set_here.values()) else "missing"
    return out


@command("secret", "forget", help="Delete the secret stored under an alias", args=[arg("alias")])
def secret_forget(args):
    prov = secrets.provider()
    existed = args.alias in prov.aliases()
    prov.delete(args.alias)
    return {"alias": args.alias, "forgotten": existed}


ENV_ARG = arg("--env", help="the environment the login is used on: its own values when it has them, else the shared ones")


def _registered_fields(args) -> list[str]:
    """Fields of the credential `alias` registered in the project. Any other stored secret (the database password,
    tracker tokens) is refused; the message names the alias, never a value."""
    project = project_key(args)
    cred = next((c for c in backend().list_credentials(project) if c.alias == args.alias), None)
    if not cred:
        raise Invalid(f"`{args.alias}` is not a credential registered in {project}; this command only uses "
                      f"registered credentials (evisay credential list)")
    return list(cred.fields)


@command("secret", "fill", help="Fill a field with a registered credential's value (never printed): a browser "
         "field (--target, Playwright CLI) or the focused field of a native app (--app, Peekaboo or FlaUI)",
         args=[arg("alias"), arg("--target"), arg("--session", required=True), arg("--field"),
               arg("--app", help="the app of a Peekaboo or FlaUI session: fill its focused field"),
               arg("--window", help="with --app, Peekaboo only: the window title from your latest see"),
               ENV_ARG, PROJECT_ARG])
def secret_fill(args):
    from evisay import browser_sessions, secret_inject
    if args.app and args.target:
        raise Invalid("give --target (a browser field) or --app (a native app's focused field), not both")
    env = args.env or browser_sessions.env_of(args.session)  # the environment the session was opened on
    if args.app:
        return secret_inject.fill_desktop(args.alias, args.field, args.session, _registered_fields(args), args.app,
                                          args.window, env)
    if not args.target:
        raise Invalid("give --target <ref> (a browser field) or --app <app> (the focused field of a native app)")
    return secret_inject.fill(args.alias, args.field, args.target, args.session, _registered_fields(args), env)


@command("secret", "name", help="The name to type for a credential field with the Playwright MCP driver "
         "(browser_type or browser_fill_form); the MCP types the value and never shows it",
         args=[arg("alias"), arg("--field"), ENV_ARG, PROJECT_ARG])
def secret_name(args):
    from evisay import mcp_secrets, secret_inject
    field = secret_inject.pick_field(args.alias, args.field, _registered_fields(args))
    if field == "totp":
        raise Invalid("an authenticator key is never typed: type the code from `evisay secret code "
                      f"{args.alias}` instead")
    key = secret_inject.resolve_key(args.alias, field, args.env)
    if config.stored_secret(key) is None:
        wanted = secret_inject._key(args.alias, field, args.env)
        raise Invalid(f"`{wanted}` is not stored on this machine; ask the user to set it in the UI's Settings or run "
                      f"`! evisay secret set {wanted}`")
    out = {"alias": args.alias, "field": field, "name": mcp_secrets.name_of(args.alias, field, args.env)}
    if not mcp_secrets.configured():
        out["note"] = ("Playwright MCP in this session does not read Evisay's secrets file, so typing the name types "
                       "the name itself; ask the user to run /evisay:setup (browser driver step)")
    return out


@command("secret", "env", help="Run a command with a registered credential in its environment; output is scrubbed",
         args=[PROJECT_ARG, ENV_ARG, arg("alias"), arg("cmd", nargs=argparse.REMAINDER)])
def secret_env(args):
    from evisay import secret_inject
    cmd = args.cmd[1:] if args.cmd[:1] == ["--"] else args.cmd
    return secret_inject.run_with_env(args.alias, _registered_fields(args), cmd, args.env)


@command("secret", "code", help="The current authenticator (TOTP) code of a registered login_totp credential; "
         "the secret itself is never printed", args=[arg("alias"), ENV_ARG, PROJECT_ARG])
def secret_code(args):
    from evisay import secret_inject, totp
    if "totp" not in _registered_fields(args):
        raise Invalid(f"credential `{args.alias}` has no authenticator secret (register it with --type login_totp)")
    return {"alias": args.alias, "code": secret_inject.value_for(args.alias, "totp", args.env),
            "valid_for_seconds": totp.valid_for_seconds()}


@command("secret", "capture-totp", help="Store a login_totp credential's authenticator key, read from the 2FA setup "
         "page of a Playwright CLI session (never printed); --from-text only with the project's opt-in",
         args=[arg("alias"), arg("--session"), arg("--from-text", dest="text"), PROJECT_ARG])
def secret_capture_totp(args):
    from evisay import totp_capture
    if "totp" not in _registered_fields(args):
        raise Invalid(f"credential `{args.alias}` has no authenticator key (register it with --type login_totp)")
    settings = backend().get_project(project_key(args)).settings or {}
    allowed = (settings.get("secrets") or {}).get("allow_visible_totp_capture") in (True, "true")
    return totp_capture.capture(args.alias, args.session, args.text, allowed)
