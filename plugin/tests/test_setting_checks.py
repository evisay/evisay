"""One check for every project setting: `evisay project set` and the Settings page refuse the same values."""
import pytest

from evisay import setting_checks
from evisay.errors import Invalid


@pytest.mark.parametrize("path,value", [
    ("evidence.video", "sometimes"), ("evidence.steps", "all"), ("evidence", {"video": "x"}),
    ("exploration.action_policy", "all"), ("exploration.budget_minutes", 0), ("exploration.stale_days", "7"),
    ("exploration.exclude_paths", ["admin"]), ("exploration.slow_page_ms", 50),
    ("code.repos.web.host", "bitbucket"), ("code.repos.web.remote", "https://github.com/acme/web"),
    ("code.repos.my repo.path", "/r/web"), ("automation.repo", ""), ("automation", "x"),
    ("roles.bad name.description", "x"), ("roles.admin.login_url", "ftp://x"), ("roles.admin.colour", "red"),
    ("browser_driver", "selenium"), ("agents.explorer.model", "gpt")])
def test_check_refuses(path, value):
    with pytest.raises(Invalid):
        setting_checks.check(path, value, {})


@pytest.mark.parametrize("path,value", [
    ("evidence.video", "always"), ("evidence.steps", "full"), ("exploration.action_policy", "submit_safe"),
    ("exploration.budget_minutes", 30), ("exploration.sso_origins", ["https://login.acme.test"]),
    ("exploration.exclude_paths", ["/admin"]), ("code.repos.web", {"path": "/r/web", "remote": "acme/web",
                                                                    "host": "github"}),
    ("roles.admin", {"description": "Admins", "login_url": "https://acme.test/login"}),
    ("browser_driver", "cli"), ("browser_driver", None), ("agents.explorer.effort", "high"),
    ("tracker.base_url", "https://acme.youtrack.cloud")])
def test_check_accepts(path, value):
    setting_checks.check(path, value, {})


def test_safety_setting_refuses_bad_origin():
    with pytest.raises(Invalid, match="sso_origins"):
        setting_checks.check("exploration.sso_origins", ["login.acme"], {})


def test_names_are_checked_only_on_new_entries():
    s = {"roles": {"Admin team": {"description": "old"}}, "code": {"repos": {"Acme Web": {"path": "/r/web"}}}}
    setting_checks.check("roles.Admin team.description", "Admins", s)
    setting_checks.check("code.repos.Acme Web.host", "github", s)
    with pytest.raises(Invalid, match="role name"):
        setting_checks.check("roles.Guest user", {"description": "x"}, s)


def test_automation_repo_is_a_local_path():
    assert setting_checks.check("automation.repo", "/r/e2e", {}) == "/r/e2e"


def test_cli_values_are_coerced_only_from_the_cli():
    assert setting_checks.check("exploration.budget_minutes", "30", {}, from_cli=True) == 30
    assert setting_checks.check("roles.admin.description", "null", {}) == "null"


def test_cli_project_set_refuses_what_the_page_refuses(run_cli, svc, project):
    out = run_cli("project", "set", "ACME", "evidence.video", "sometimes", "--base-version", 1, ok=False)
    assert "evidence.video" in str(out)
    out = run_cli("project", "set", "ACME", "exploration.sso_origins", '["login.acme"]', "--base-version", 1, ok=False)
    assert "sso_origins" in str(out)
    run_cli("project", "set", "ACME", "evidence.video", "always", "--base-version", 1)
    assert svc.get_project("ACME").settings["evidence"] == {"video": "always"}


def test_evidence_network_and_console_ignore_are_settings(run_cli, svc, project):
    """Review C1: evidence.network (full|off) and evidence.console_ignore are read by runs; both stay settable."""
    run_cli("project", "set", "ACME", "evidence.network", "off", "--base-version", 1)
    run_cli("project", "set", "ACME", "evidence.console_ignore", '["favicon"]', "--base-version", 2)
    assert svc.get_project("ACME").settings["evidence"] == {"network": "off", "console_ignore": ["favicon"]}
    with pytest.raises(Invalid):
        setting_checks.check("evidence.network", "some", {})


def test_a_stored_value_never_blocks_its_neighbours():
    """Review C1/I4: only what is being written is checked; older stored values elsewhere in the section stand."""
    s = {"evidence": {"legacy": "x"}, "roles": {"guest": "read only"},
         "code": {"repos": {"old": {"remote": "https://h/x/y", "note": "n"}}}}
    setting_checks.check("evidence.video", "always", s)
    setting_checks.check("roles.admin", {"description": "Admins"}, s)
    setting_checks.check("code.repos.web", {"path": "/r/web"}, s)


def test_clearing_a_slow_threshold_is_allowed():
    """Review I1: null removes exploration.slow_page_ms, so its default applies again."""
    assert setting_checks.check("exploration.slow_page_ms", None, {}) is None
