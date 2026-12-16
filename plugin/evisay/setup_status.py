"""What is set up and what is missing, as named steps: `evisay setup check` prints it, the Settings overview shows it.

Each step has an id, a title, a status (ok, missing, or optional when defaults apply), the hint that fixes it and the
Settings section that holds it. `hints` stays the list `setup check` always printed; hints that belong to no step
(the database, the terminal command, install answers) are `notices`."""
import re
import subprocess
import sys
import sysconfig

from evisay import config, paths, secrets, trackers
from evisay.errors import QAError

STEPS = (  # id, title, Settings section; in the setup skill's order
    ("user", "Who is testing", "who"),
    ("project", "Project", "project"),
    ("tracker", "Tracker", "tracker"),
    ("test_management", "Test management", "test-management"),
    ("apps", "Apps", "apps"),
    ("browser_driver", "Browser driver", "apps"),
    ("playwright_mcp", "Playwright MCP logins", "apps"),
    ("desktop_tools", "Desktop app tools", "apps"),
    ("environments", "Environments", "environments"),
    ("roles", "Roles", "roles"),
    ("exploration", "Exploration limits", "exploration"),
    ("evidence", "Evidence", "evidence"),
    ("code", "Code", "code"),
    ("agents", "Agent models", "agents"),
)
OPTIONAL = {"test_management", "roles", "exploration", "evidence", "code", "agents"}  # defaults apply when unset
_COMMAND = re.compile(r"(?::\s*|\s*\(|\s+)evisay\s")


def plain(hint: str | None) -> str | None:
    """The hint without the CLI command it ends with: the page has a button for that."""
    if not hint:
        return hint
    return _COMMAND.split(hint, 1)[0].rstrip(" :,")


_AVAILABLE: dict[str, tuple[float, bool]] = {}
AVAILABLE_SECONDS = 60  # the Settings page asks after every save; playwright-cli --version is slow


def _cached_available(driver):
    """_driver_available, remembered for a minute: for the Settings page, which asks after every save."""
    import time

    hit = _AVAILABLE.get(driver)
    if hit and time.monotonic() - hit[0] < AVAILABLE_SECONDS:
        return hit[1]
    found = _driver_available(driver)
    _AVAILABLE[driver] = (time.monotonic(), found)
    return found


def _driver_available(driver):
    if driver == "flaui":
        from evisay import winui

        return winui.available()
    if driver == "peekaboo":
        from evisay import peekaboo

        return peekaboo.available()
    if driver in ("cli", "cdp"):  # cdp: desktop apps through playwright-cli
        from evisay import procs

        exe = procs.cli("playwright-cli")
        if not exe:
            return False
        try:
            return subprocess.run([*exe, "--version"], capture_output=True, timeout=20).returncode == 0
        except (OSError, subprocess.SubprocessError):
            return False
    if driver == "mcp":
        from pathlib import Path
        candidates = [Path.home() / ".claude.json", Path.cwd() / ".mcp.json",
                      Path.home() / ".claude" / "settings.json", Path.home() / ".claude" / "plugins"]
        for c in candidates:
            try:
                if c.is_file() and "playwright" in c.read_text(errors="ignore").lower():
                    return True
                if c.is_dir() and any("playwright" in p.name.lower() for p in c.rglob("*") if p.is_dir()):
                    return True
            except OSError:
                continue
        return False
    return False


def _local_db(cfg: dict) -> bool:
    return not cfg.get("database_url")


def _platform() -> str:
    return {"darwin": "macos", "win32": "windows"}.get(sys.platform, "linux")


class _Hints:
    """`setup check`'s hint list, each hint also filed under its step (None: a notice)."""

    def __init__(self, out: dict):
        self.out = out
        self.by_step: dict[str | None, list[str]] = {}

    def add(self, step: str | None, hint: str) -> None:
        self.out["hints"].append(hint)
        self.by_step.setdefault(step, []).append(hint)


def check(backend=None, project: str | None = None, cached: bool = False) -> dict:
    """`project`: the project to check instead of the active one (the Settings page of that project); `cached`: driver
    availability may be up to a minute old."""
    available = _cached_available if cached else _driver_available
    if backend is None:
        from evisay.cli._common import backend
    cfg = config.load()
    out = {"python": sys.version.split()[0], "platform": _platform(), "venv": paths.venv_dir().is_dir(),
           "database": "ok", "project": project or cfg.get("active_project"), "tracker": "not_configured",
           "browser_driver": cfg.get("browser_driver"), "driver_available": False, "hints": []}
    hints = _Hints(out)
    # the interpreter's own build, not platform.machine(): under x64 emulation that names the hardware (ARM64)
    if out["platform"] == "windows" and sysconfig.get_platform().lower().endswith(("arm64", "aarch64")) \
            and _local_db(cfg):
        hints.add(None, "Evisay's Python is ARM64; the local database needs x64 Python 3.12 (run /evisay:setup "
                        "again, or set database_url to another Postgres)")
    try:
        from evisay import launcher

        if (command := launcher.hint()):
            hints.add(None, command)
    except Exception:  # never fail the check over the terminal command
        pass
    try:
        svc = backend()
    except QAError as exc:
        out["database"] = f"error: {exc.message}"
        hints.add(None, "database: run /evisay:setup")
        return _with_steps(out, hints, cfg, None)
    from evisay import plugin_config

    existing = plugin_config.existing_install(svc)
    if existing:
        out["existing_install"] = existing
    pending = plugin_config.pending_changes()
    if pending:
        out["pending_changes"] = pending
        hints.add(None, "install answers differ from your saved settings: ask the user, then "
                        "evisay setup reuse --keep or evisay setup reuse --replace")
    settings = None
    if not out["project"]:
        hints.add("project", "project: evisay project create KEY --name NAME, then evisay project use KEY")
    else:
        settings = svc.get_project(out["project"]).settings or {}
        from evisay import apps

        out["browser_driver"] = apps.effective_driver(cfg, settings, apps.default_app(settings))
        out["apps"] = []
        peekaboo_checked = flaui_checked = False
        for name, entry in apps.apps_of(settings).items():
            driver = apps.effective_driver(cfg, settings, name)
            out["apps"].append({"name": name, "kind": entry["kind"], "driver": driver,
                                "driver_available": bool(driver) and available(driver),
                                "machines": {e: config.machine_for(out["project"], e, name)
                                             for e in sorted((settings or {}).get("environments") or {})}})
            if entry["kind"] == "desktop" and not driver:
                hints.add("apps", f"app {name}: set its driver to drive it (evisay app set {name} --driver cdp for "
                                  "an Electron or WebView2 app)")
            if driver == "peekaboo" and out["apps"][-1]["driver_available"] and not peekaboo_checked:
                from evisay import peekaboo

                peekaboo_checked = True
                hint = peekaboo.permission_hint(name)
                if hint:
                    hints.add("desktop_tools", hint)
                for server in peekaboo.misnamed_servers():
                    hints.add("desktop_tools", f"the MCP server {server} runs Peekaboo: add it again named peekaboo "
                                               f"(claude mcp remove {server}; claude mcp add peekaboo -- peekaboo mcp), "
                                               "so Evisay's gates recognise its tools")
            if driver == "flaui" and not flaui_checked:
                from evisay import winui

                flaui_checked = True
                hint = winui.setup_hint(name)
                if hint:
                    hints.add("desktop_tools", hint)
            for env_name, machine in out["apps"][-1]["machines"].items():
                if machine != "local" and driver == "mcp":
                    hints.add("browser_driver", f"app {name} on {env_name} runs on {machine}: that needs the "
                                                "Playwright CLI driver (evisay config set browser_driver cli)")
        from evisay import integrations

        tm = settings.get("test_management")
        if isinstance(tm, dict) and tm.get("tool"):
            integrations.remember_tm_server(settings)  # the publish gate knows the project's server on this machine
            out["test_management"] = integrations.status_line(tm)
        tracker = settings.get("tracker") or {}
        if tracker.get("type") and tracker.get("access") == "mcp":
            out["tracker"] = "mcp"
            hints.add("tracker", f"tracker: {tracker['type']} through its MCP server; check that /mcp lists it as "
                                 "connected")
            if tracker["type"] in integrations.mapped_tracker_types():
                # a tracker with a catalog map: say which server Claude Code has, and what it can do
                out["tracker_server"] = integrations.status_line(tracker, "trackers")
            ttype = trackers.for_settings({"tracker": tracker})
            unsupported = ttype.mcp_unsupported(tracker) if ttype and ttype.mcp_unsupported else None
            if unsupported:
                hints.add("tracker", unsupported)
        elif tracker.get("type"):
            ttype = trackers.for_settings({"tracker": tracker})
            alias = tracker.get("token_alias") or (ttype.default_token_alias if ttype else "youtrack")
            out["tracker"] = "ok" if secrets.provider().get(alias) else "missing_token"
            if out["tracker"] == "missing_token" and plugin_config.tracker_mcp_available(tracker["type"]):
                out["tracker"] = "mcp_available"  # Claude Code already reaches the tracker: no token needed
                hints.add("tracker", f"tracker: Claude Code has the {tracker['type']} MCP server; use it instead of "
                                     f"a token: evisay project set {out['project']} tracker.access mcp "
                                     "--base-version N")
            elif out["tracker"] == "missing_token":
                hints.add("tracker", f"tracker token: evisay secret set {alias} (paste the token on stdin)")
            if tracker["type"] in ("gitlab", "github") and not tracker.get("default_repo"):
                form = "owner/repo" if tracker["type"] == "github" else "group/project"
                hints.add("tracker", "tracker: `#12` and bug filing need tracker.default_repo "
                                     f"(evisay project set {out['project']} tracker.default_repo {form} "
                                     "--base-version N)")
        else:
            hints.add("tracker", "tracker: evisay project set KEY tracker.type youtrack, tracker.base_url, "
                                 "tracker.token_alias")
    if not out["browser_driver"]:
        hints.add("browser_driver", "browser_driver: choose mcp (Playwright MCP plugin) or cli (playwright-cli): "
                                    "evisay project set KEY browser_driver mcp|cli or evisay config set "
                                    "browser_driver mcp|cli")
    else:
        out["driver_available"] = available(out["browser_driver"])
        if not out["driver_available"]:
            hints.add("browser_driver", "mcp: install the Playwright plugin in Claude Code (/plugin install "
                                        "playwright)" if out["browser_driver"] == "mcp" else
                                        "cli: npm install -g @playwright/cli@latest, then playwright-cli "
                                        "install-browser")
    if out["browser_driver"] == "mcp" or any(a["driver"] == "mcp" for a in out.get("apps") or []):
        from evisay import mcp_secrets

        mcp_secrets.write()  # it must exist before Claude Code passes its path: Playwright MCP does not start without it
        out["playwright_mcp_secrets"] = "ok" if mcp_secrets.configured() else "not_configured"
        if out["playwright_mcp_secrets"] != "ok":
            hints.add("playwright_mcp", f"playwright_mcp: so the MCP driver can log in by itself, add  \"env\": "
                                        f"{{\"{mcp_secrets.ENV}\": \"{mcp_secrets.path().as_posix()}\"}}  to "
                                        "~/.claude/settings.json (merge it into an existing env block), then start a "
                                        "new Claude Code session; Evisay keeps that file up to date from your "
                                        "stored credentials")
    return _with_steps(out, hints, cfg, settings)


def _with_steps(out: dict, hints: _Hints, cfg: dict, settings: dict | None) -> dict:
    """Add `steps` and `notices` to the check's result."""
    user = cfg.get("user") or {}
    has_project = settings is not None
    settings = settings or {}
    ok = {
        "user": bool(user.get("name") and user.get("email")),
        "project": has_project,
        "tracker": out["tracker"] in ("ok", "mcp") and not [  # the "/mcp lists it" reminder is not a problem
            h for h in hints.by_step.get("tracker", []) if not h.endswith("check that /mcp lists it as connected")],
        "test_management": bool(out.get("test_management")),
        "apps": not hints.by_step.get("apps"),
        "browser_driver": bool(out["browser_driver"]) and out["driver_available"]
        and not hints.by_step.get("browser_driver"),
        "playwright_mcp": out.get("playwright_mcp_secrets") == "ok",
        "desktop_tools": not hints.by_step.get("desktop_tools"),
        "environments": bool(settings.get("environments")),
        "roles": bool(settings.get("roles")),
        "exploration": bool(settings.get("exploration")),
        "evidence": bool(settings.get("evidence")),
        "code": bool((settings.get("code") or {}).get("repos")),
        "agents": bool(settings.get("agents")),
    }
    shown = {"user", "project", "browser_driver"}  # with no project, only the machine's steps
    if has_project:
        shown = {sid for sid, _, _ in STEPS} - {"playwright_mcp", "desktop_tools"}
        drivers = {a["driver"] for a in out.get("apps") or []}
        if drivers & {"peekaboo", "flaui"}:
            shown.add("desktop_tools")
    if "playwright_mcp_secrets" in out:
        shown.add("playwright_mcp")
    if out["database"] != "ok":
        shown = set()
    out["steps"] = [{"id": sid, "title": title, "section": section,
                     "status": "ok" if ok[sid] else "optional" if sid in OPTIONAL else "missing",
                     "hint": "; ".join(hints.by_step.get(sid, [])) or None}
                    for sid, title, section in STEPS if sid in shown]
    out["notices"] = list(hints.by_step.get(None, []))
    return out
