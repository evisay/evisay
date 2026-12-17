"""`setup check` as named steps: the Settings overview and the CLI read the same check."""
import pytest

from evisay import setup_status

# `evisay setup check` hints on main before the check moved into setup_status (same fixtures, drivers available)
EXPECTED_HINTS_CONFIGURED = [
    "tracker: youtrack through its MCP server; check that /mcp lists it as connected",
]
EXPECTED_HINTS_FRESH = [
    "project: evisay project create KEY --name NAME, then evisay project use KEY",
    "browser_driver: choose mcp (Playwright MCP plugin) or cli (playwright-cli): "
    "evisay project set KEY browser_driver mcp|cli or evisay config set browser_driver mcp|cli",
]


@pytest.fixture(autouse=True)
def drivers_available(monkeypatch):
    from evisay import launcher

    monkeypatch.setattr(setup_status, "_driver_available", lambda driver: True)
    monkeypatch.setattr(launcher, "hint", lambda: None)  # the terminal command differs per machine


@pytest.fixture
def configured(run_cli, svc, project):
    run_cli("project", "use", "ACME")
    for path, value in (("tracker.type", "youtrack"), ("tracker.access", "mcp"), ("browser_driver", "cli"),
                        ("environments.staging", "https://staging.acme.test")):
        run_cli("project", "set", "ACME", path, value, "--base-version", svc.get_project("ACME").settings_version)


def _status(out):
    return {s["id"]: s["status"] for s in out["steps"]}


def test_steps_for_a_fresh_machine(run_cli):
    out = run_cli("setup", "check")
    ids = [s["id"] for s in out["steps"]]
    assert ids[:2] == ["user", "project"]
    assert _status(out)["project"] == "missing"
    assert out["hints"] == EXPECTED_HINTS_FRESH


def test_steps_for_a_configured_project(run_cli, configured):
    out = run_cli("setup", "check")
    st = _status(out)
    assert st["tracker"] == st["environments"] == st["browser_driver"] == st["project"] == "ok"
    assert st["test_management"] == st["roles"] == st["code"] == st["evidence"] == "optional"
    assert out["hints"] == EXPECTED_HINTS_CONFIGURED
    assert [s["id"] for s in out["steps"]] == ["user", "project", "tracker", "test_management", "apps",
                                               "browser_driver", "environments", "roles", "exploration",
                                               "evidence", "code", "agents"]
    assert {s["id"]: s["section"] for s in out["steps"]}["test_management"] == "test-management"


def test_missing_user_and_tracker(run_cli, svc, project):
    run_cli("project", "use", "ACME")
    from evisay import config

    config.set_value("user.email", None)
    st = _status(run_cli("setup", "check"))
    assert st["user"] == "missing" and st["tracker"] == "missing" and st["environments"] == "missing"


def test_playwright_mcp_step_only_with_the_mcp_driver(run_cli, svc, configured):
    assert "playwright_mcp" not in [s["id"] for s in run_cli("setup", "check")["steps"]]
    run_cli("project", "set", "ACME", "browser_driver", "mcp", "--base-version", svc.get_project("ACME").settings_version)
    assert "playwright_mcp" in [s["id"] for s in run_cli("setup", "check")["steps"]]


def test_plain_hint_drops_the_command():
    assert setup_status.plain("tracker token: evisay secret set youtrack (paste the token on stdin)") == "tracker token"
    assert setup_status.plain("tracker: youtrack through its MCP server; check that /mcp lists it as connected") == \
        "tracker: youtrack through its MCP server; check that /mcp lists it as connected"
