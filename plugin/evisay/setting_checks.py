"""One check for every project setting, used by `evisay project set` and by the Settings page, so both refuse the
same values. Sections that hang together (code and automation, roles, evidence) are checked whole, as they would be
after the change."""
import copy
import re

from evisay.errors import Invalid

NAME_RE = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")  # a new role's name, like an app's
REPO_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")  # a new repo's name, as code hosts allow
EVIDENCE = {"video": ("failures", "always", "off"), "steps": ("light", "full")}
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
    elif section in ("evidence", "roles", "code", "automation"):
        from evisay.cli._common import set_dotted

        after = set_dotted(copy.deepcopy(settings or {}), path, value)
        if section == "evidence":
            check_evidence(after.get("evidence"))
        elif section == "roles":
            check_roles(after.get("roles"), (settings or {}).get("roles"))
        else:
            check_code(after.get("code"), after.get("automation"), (settings or {}).get("code"))
    return value


def check_evidence(evidence) -> None:
    if evidence is None:
        return
    if not isinstance(evidence, dict):
        raise Invalid("evidence must be a mapping: video, steps")
    for key, v in evidence.items():
        if key not in EVIDENCE:
            raise Invalid(f"evidence.{key} is not a setting; set evidence.video or evidence.steps")
        if v not in EVIDENCE[key]:
            raise Invalid(f"evidence.{key} must be one of {list(EVIDENCE[key])}")


def _known(section, key: str = None) -> set:
    node = section.get(key) if isinstance(section, dict) and key else section
    return set(node) if isinstance(node, dict) else set()


def check_roles(roles, before=None) -> None:
    """Names are checked on roles added now, so a project with an older name can still change its other roles."""
    if roles is None:
        return
    if not isinstance(roles, dict):
        raise Invalid("roles must be a mapping of role name to description and login_url")
    for name, entry in roles.items():
        if name not in _known(before) and not NAME_RE.match(name):
            raise Invalid(f"role name '{name}': lower-case letters, digits, '-' or '_', starting with a letter")
        if not isinstance(entry, dict):
            raise Invalid(f"roles.{name} must be a mapping: description, login_url")
        for key, v in entry.items():
            if key not in ROLE_FIELDS:
                raise Invalid(f"roles.{name}.{key} is not a setting; set {' or '.join(ROLE_FIELDS)}")
            if key == "login_url" and v is not None and not re.match(r"^https?://", str(v)):
                raise Invalid(f"roles.{name}.login_url must start with http:// or https://")


def check_code(code, automation, before=None) -> None:
    repos = ((code or {}).get("repos") if isinstance(code, dict) else None) or {}
    if code is not None and not isinstance(code, dict) or not isinstance(repos, dict):
        raise Invalid("code.repos must be a mapping of repo name to path, remote and host")
    for name, entry in repos.items():
        if name not in _known(before, "repos") and not REPO_NAME_RE.match(name):
            raise Invalid(f"repo name '{name}': letters, digits, '.', '-' or '_'")
        if not isinstance(entry, dict):
            raise Invalid(f"code.repos.{name} must be a mapping: {', '.join(REPO_FIELDS)}")
        for key, v in entry.items():
            if key not in REPO_FIELDS:
                raise Invalid(f"code.repos.{name}.{key} is not a setting; set {', '.join(REPO_FIELDS)}")
        if entry.get("host") is not None and entry["host"] not in CODE_HOSTS:
            raise Invalid(f"code.repos.{name}.host must be one of {list(CODE_HOSTS)}")
        remote = entry.get("remote")
        if remote is not None and (not isinstance(remote, str) or "/" not in remote or "://" in remote):
            raise Invalid(f"code.repos.{name}.remote is the repo's path on its host, like owner/repo "
                          "(no https://)")
    if automation is not None and not isinstance(automation, dict):
        raise Invalid("automation must be a mapping: repo (the automation code's local path), paths")
    repo = (automation or {}).get("repo")
    if repo is not None and (not isinstance(repo, str) or not repo.strip()):
        raise Invalid("automation.repo is the local path of the automation code")
