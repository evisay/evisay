"""GitHub Issues setup: plugin options, the setup check, the skills and the version."""
import json
from pathlib import Path

from evisay import plugin_config, trackers

PLUGIN = Path(__file__).resolve().parents[1]
ROOT = PLUGIN.parent


def _skill(name: str) -> str:
    return (PLUGIN / "skills" / name / "SKILL.md").read_text(encoding="utf-8")


def _set(run_cli, settings: dict) -> None:
    run_cli("project", "create", "ACME", "--name", "Acme")
    run_cli("project", "use", "ACME")
    v = 1
    for path, value in settings.items():
        v = run_cli("project", "set", "ACME", path, value, "--base-version", v)["project"]["settings_version"]


def _github_project(run_cli, access: str) -> None:
    _set(run_cli, {"tracker.type": "github", "tracker.base_url": "https://github.com", "tracker.access": access,
                   "tracker.default_repo": "evisay/acme-notes"})


# --- plugin options -------------------------------------------------------------------------------------------------

def test_plugin_json_matches_registry_and_names_github():
    fields = json.loads((PLUGIN / ".claude-plugin" / "plugin.json").read_text())["userConfig"]
    assert tuple(fields["tracker"]["options"]) == trackers.names()
    assert "github" in fields["tracker"]["options"]
    assert "GitHub" in fields["tracker_url"]["description"]
    assert "GitHub" in fields["tracker_repo"]["description"] and "owner/repo" in fields["tracker_repo"]["description"]
    token = fields["tracker_token"]["description"]
    assert "GitHub" in token and "Issues" in token and "repo" in token
    assert "GitHub" in fields["tracker_access"]["description"]


def _github_env(**extra):
    env = {"CLAUDE_PLUGIN_OPTION_TRACKER": "github", "CLAUDE_PLUGIN_OPTION_TRACKER_ACCESS": "api",
           "CLAUDE_PLUGIN_OPTION_TRACKER_TOKEN": "t0ken", "CLAUDE_PLUGIN_OPTION_PROJECT_KEY": "ACME"}
    return plugin_config.read_options({**env, **extra})


def test_apply_github_lowercases_the_repository_and_stores_no_default_url(svc):
    out = plugin_config.apply(_github_env(CLAUDE_PLUGIN_OPTION_TRACKER_REPO="Evisay/Acme-Notes"), lambda: svc)
    assert "tracker_url" not in out.get("missing", [])
    assert svc.get_project("ACME").settings["tracker"] == {
        "type": "github", "access": "api", "default_repo": "evisay/acme-notes", "token_alias": "github"}


def test_a_blank_url_on_create_leaves_the_connector_on_github_com(svc):
    from evisay import connectors

    plugin_config.apply(_github_env(CLAUDE_PLUGIN_OPTION_TRACKER_REPO="acme/notes"), lambda: svc)
    connector = connectors.for_project(svc.get_project("ACME"))
    assert connector.host == "github.com" and connector.api.api == "https://api.github.com"


def test_a_blank_url_on_update_keeps_the_saved_enterprise_url_without_a_conflict(svc):
    plugin_config.apply(_github_env(CLAUDE_PLUGIN_OPTION_TRACKER_URL="https://ghe.example",
                                    CLAUDE_PLUGIN_OPTION_TRACKER_REPO="acme/notes"), lambda: svc)
    out = plugin_config.apply(_github_env(CLAUDE_PLUGIN_OPTION_TRACKER_REPO="acme/notes"), lambda: svc)
    assert "pending" not in out
    assert svc.get_project("ACME").settings["tracker"]["base_url"] == "https://ghe.example"
    plugin_config.apply(_github_env(CLAUDE_PLUGIN_OPTION_TRACKER_REPO="acme/notes"), lambda: svc, replace=True)
    assert svc.get_project("ACME").settings["tracker"]["base_url"] == "https://ghe.example"


def test_setup_check_default_repo_hint_names_owner_repo_for_github(run_cli):
    _set(run_cli, {"tracker.type": "github", "tracker.access": "api"})
    hints = run_cli("setup", "check")["hints"]
    assert any("tracker.default_repo owner/repo " in h for h in hints)


def test_setup_check_default_repo_hint_keeps_group_project_for_gitlab(run_cli):
    _set(run_cli, {"tracker.type": "gitlab", "tracker.access": "api"})
    hints = run_cli("setup", "check")["hints"]
    assert any("tracker.default_repo group/project " in h for h in hints)


def test_apply_github_keeps_an_enterprise_server_url(svc):
    opts = plugin_config.read_options({"CLAUDE_PLUGIN_OPTION_TRACKER": "github",
                                       "CLAUDE_PLUGIN_OPTION_TRACKER_ACCESS": "api",
                                       "CLAUDE_PLUGIN_OPTION_TRACKER_TOKEN": "t0ken",
                                       "CLAUDE_PLUGIN_OPTION_TRACKER_URL": "https://ghe.example/",
                                       "CLAUDE_PLUGIN_OPTION_TRACKER_REPO": "acme/notes",
                                       "CLAUDE_PLUGIN_OPTION_PROJECT_KEY": "ACME"})
    plugin_config.apply(opts, lambda: svc)
    assert svc.get_project("ACME").settings["tracker"]["base_url"] == "https://ghe.example"


def test_apply_github_mcp_access_is_accepted(svc):
    opts = plugin_config.read_options({"CLAUDE_PLUGIN_OPTION_TRACKER": "github",
                                       "CLAUDE_PLUGIN_OPTION_TRACKER_ACCESS": "mcp",
                                       "CLAUDE_PLUGIN_OPTION_PROJECT_KEY": "ACME"})
    out = plugin_config.apply(opts, lambda: svc)
    assert "tracker_token" not in out.get("missing", [])
    assert svc.get_project("ACME").settings["tracker"]["access"] == "mcp"


# --- the setup check ---------------------------------------------------------------------------------------------------

def test_setup_check_reports_missing_github_token(run_cli):
    from evisay import secrets

    _github_project(run_cli, "api")
    out = run_cli("setup", "check")
    assert out["tracker"] == "missing_token"
    assert any("evisay secret set github" in h for h in out["hints"])
    secrets.provider().set("github", "t0ken")
    assert run_cli("setup", "check")["tracker"] == "ok"


def test_setup_check_mcp_names_the_github_server(run_cli, monkeypatch):
    _github_project(run_cli, "mcp")
    out = run_cli("setup", "check")
    assert out["tracker"] == "mcp"
    assert out["tracker_server"].startswith("GitHub via ") and "not detected in Claude Code" in out["tracker_server"]
    monkeypatch.setattr(plugin_config, "_mcp_servers", lambda: [("GitHub", "https://api.githubcopilot.com/mcp/")])
    out = run_cli("setup", "check")
    assert out["tracker_server"].startswith("GitHub via github-mcp: ")


# --- the skills --------------------------------------------------------------------------------------------------------

def test_setup_skill_has_the_github_block():
    text = _skill("setup")
    for needle in ("evisay secret set github", "GITHUB_PERSONAL_ACCESS_TOKEN", "tracker.default_repo",
                   "https://github.com", "Issues: Read and write", "Pull requests: Read", "Issue Types",
                   "classic", "`repo`", "--action-args", "github-mcp"):
        assert needle in text, needle
    assert "the alias is `github`" in text


def test_bug_triage_skill_names_the_github_create_tool():
    text = _skill("bug-triage")
    assert "issue_write" in text and "method: create" in text and "owner/repo" in text


def test_tech_analyst_skill_skips_a_pull_request_key():
    text = _skill("tech-analyst")
    assert "owner/repo#7" in text and "pull request" in text


# --- the docs ----------------------------------------------------------------------------------------------------------

def test_integrations_doc_has_the_github_issues_section_with_its_limits():
    """The setup lives in docs/integrations.md like every other tracker's; the README only names GitHub Issues."""
    assert "GitHub Issues" in (ROOT / "README.md").read_text(encoding="utf-8")
    text = (ROOT / "docs" / "integrations.md").read_text(encoding="utf-8")
    section = text.split("## GitHub Issues setup", 1)[1].split("\n## ", 1)[0]
    for needle in ("owner/repo#12", "evisay secret set github", "GITHUB_PERSONAL_ACCESS_TOKEN", "update_issue_comment",
                   "sub_issue_write", "Projects", "*.ghe.com", "-R owner/repo", "tracker.default_repo"):
        assert needle in section, needle


def test_integrations_doc_covers_github_tracker_writes():
    text = (ROOT / "docs" / "integrations.md").read_text(encoding="utf-8")
    assert "update_issue_state" in text and "add_issue_comment" in text and "github-mcp" in text


# --- the version -------------------------------------------------------------------------------------------------------

def test_version_is_bumped_to_0_18_0():
    import evisay

    assert evisay.__version__ == "0.18.0"
    assert 'version = "0.18.0"' in (PLUGIN / "pyproject.toml").read_text()
