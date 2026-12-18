"""One check for every project setting, used by `evisay project set` and by the Settings page, so both refuse the
same values. Sections that hang together (code and automation, roles, evidence) are checked whole, as they would be
after the change."""
import re

from evisay.errors import Invalid

NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")  # a new role's or repo's name (Admin, acme-web)
EVIDENCE = {"video": ("failures", "always", "off"), "steps": ("light", "full"), "network": ("full", "off")}
EVIDENCE_LISTS = ("console_ignore",)  # console lines left out of runs' evidence
CODE_HOSTS = ("github", "gitlab", "azure")
REPO_FIELDS = ("path", "remote", "host")
ROLE_FIELDS = ("description", "login_url")
BROWSER_DRIVERS = ("mcp", "cli")


def _section(path: str) -> str:
    return path.split(".", 1)[0]


def check(path: str, value, settings: dict, *, from_cli: bool = False):
    """The value to store at `path`, or Invalid. A CLI value arrives as text and is coerced the CLI's way."""
    section = _section(path)
    if section == "test_management":
        from evisay.tm import settings as tm_settings

        value = tm_settings.coerce_value(path, value) if from_cli else value
        tm_settings.check_setting(path, value, settings)
        return value
    if from_cli and isinstance(value, str):
        from evisay.cli._common import coerce

        value = coerce(value)
    if section == "agents":
        from evisay import agent_models

        agent_models.check_setting(path, value)
    elif section == "exploration":
        from evisay.service.exploration import check_safety_setting, check_slow_setting

        check_slow_setting(path, value)
        check_safety_setting(path, value)
    elif section == "browser_driver":
        if value not in (*BROWSER_DRIVERS, None):
            raise Invalid(f"browser_driver must be one of {list(BROWSER_DRIVERS)}")
    elif section == "evidence":
        _check_evidence(path, value)
    elif section == "roles":
        _check_roles(path, value, settings)
    elif section == "code":
        _check_code(path, value, settings)
    elif section == "automation":
        _check_automation(path, value)
    elif section == "system_integrations":
        from evisay import system_integrations

        system_integrations.check_setting(path, value)
    return value


# Only what is being written is checked: a value stored before these checks existed never blocks a change next to it.

def _parts(path: str) -> list[str]:
    return path.split(".")


def _check_evidence(path: str, value) -> None:
    parts = _parts(path)
    if len(parts) == 1:
        if value is not None and not isinstance(value, dict):
            raise Invalid("evidence must be a mapping: " + ", ".join((*EVIDENCE, *EVIDENCE_LISTS)))
        for key, v in (value or {}).items():
            check_evidence_value(key, v)
    elif len(parts) == 2:
        check_evidence_value(parts[1], value)
    else:
        raise Invalid(f"{path} is not a setting; set evidence.<name>")


def check_evidence_value(key: str, v) -> None:
    if key not in EVIDENCE and key not in EVIDENCE_LISTS:
        raise Invalid(f"evidence.{key} is not a setting; set one of {', '.join((*EVIDENCE, *EVIDENCE_LISTS))}")
    if v is None:
        return
    if key in EVIDENCE and v not in EVIDENCE[key]:
        raise Invalid(f"evidence.{key} must be one of {list(EVIDENCE[key])}")
    if key in EVIDENCE_LISTS and (not isinstance(v, list) or not all(isinstance(x, str) for x in v)):
        raise Invalid(f"evidence.{key} must be a list of texts")


def _known(settings: dict, *keys: str) -> set:
    node = settings or {}
    for key in keys:
        node = node.get(key) if isinstance(node, dict) else None
    return set(node) if isinstance(node, dict) else set()


def _check_roles(path: str, value, settings: dict) -> None:
    parts, known = _parts(path), _known(settings, "roles")
    if len(parts) == 1:
        if value is not None and not isinstance(value, dict):
            raise Invalid("roles must be a mapping of role name to description and login_url")
        for name, entry in (value or {}).items():
            check_role(name, entry, known)
    elif len(parts) == 2:
        check_role(parts[1], value, known)
    elif len(parts) == 3:
        check_role(parts[1], {parts[2]: value}, known)
    else:
        raise Invalid(f"{path} is not a setting; set roles.<name>.description or roles.<name>.login_url")


def check_role(name: str, entry, known: set = frozenset()) -> None:
    """A role being written; names are checked on roles added now, so an older name stays editable."""
    if name not in known and not NAME_RE.match(name):
        raise Invalid(f"role name '{name}': letters, digits, '.', '-' or '_'")
    if entry is None:
        return
    if not isinstance(entry, dict):
        raise Invalid(f"roles.{name} must be a mapping: description, login_url")
    for key, v in entry.items():
        if key not in ROLE_FIELDS:
            raise Invalid(f"roles.{name}.{key} is not a setting; set {' or '.join(ROLE_FIELDS)}")
        if key == "login_url" and v is not None and not re.match(r"^https?://", str(v)):
            raise Invalid(f"roles.{name}.login_url must start with http:// or https://")


def _check_code(path: str, value, settings: dict) -> None:
    parts, known = _parts(path), _known(settings, "code", "repos")
    if len(parts) == 1:
        if value is not None and not isinstance(value, dict):
            raise Invalid("code must be a mapping with repos")
        value = (value or {}).get("repos")
        parts = ["code", "repos"]
    if len(parts) == 2:
        if parts[1] != "repos":
            raise Invalid(f"{path} is not a setting; set code.repos.<name>.path, .remote or .host")
        if value is not None and not isinstance(value, dict):
            raise Invalid("code.repos must be a mapping of repo name to path, remote and host")
        for name, entry in (value or {}).items():
            check_repo(name, entry, known)
    elif len(parts) == 3 and parts[1] == "repos":
        check_repo(parts[2], value, known)
    elif len(parts) == 4 and parts[1] == "repos":
        check_repo(parts[2], {parts[3]: value}, known)
    else:
        raise Invalid(f"{path} is not a setting; set code.repos.<name>.path, .remote or .host")


def check_repo(name: str, entry, known: set = frozenset()) -> None:
    """A code repo being written; names are checked on repos added now, so an older name stays editable."""
    if name not in known and not NAME_RE.match(name):
        raise Invalid(f"repo name '{name}': letters, digits, '.', '-' or '_'")
    if entry is None:
        return
    if not isinstance(entry, dict):
        raise Invalid(f"code.repos.{name} must be a mapping: {', '.join(REPO_FIELDS)}")
    for key, v in entry.items():
        if key not in REPO_FIELDS:
            raise Invalid(f"code.repos.{name}.{key} is not a setting; set {', '.join(REPO_FIELDS)}")
        if v is None:
            continue
        if key == "host" and v not in CODE_HOSTS:
            raise Invalid(f"code.repos.{name}.host must be one of {list(CODE_HOSTS)}")
        if key == "remote" and (not isinstance(v, str) or "/" not in v or "://" in v):
            raise Invalid(f"code.repos.{name}.remote is the repo's path on its host, like owner/repo (no https://)")


def _check_automation(path: str, value) -> None:
    parts = _parts(path)
    if len(parts) == 1:
        if value is not None and not isinstance(value, dict):
            raise Invalid("automation must be a mapping: repo (the automation code's local path), paths")
        value = (value or {}).get("repo")
    elif parts[1] != "repo":
        return  # automation.paths and the like: read by the automation hand-off as written
    if value is not None and (not isinstance(value, str) or not value.strip()):
        raise Invalid("automation.repo is the local path of the automation code")
