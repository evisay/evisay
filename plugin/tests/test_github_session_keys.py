"""A GitHub Issues project's session is stored and approved under the issue's canonical key (owner/repo#n, lower case),
whatever spelling the user typed, so the hooks (which look up the canonical key) find it. Jira and GitLab projects keep
the reference as typed."""
import pytest

from evisay import config, hooks
from evisay.trackers import active

POLICY = hooks.load_policy()
KEY = "evisay/acme-notes#5"
SPELLINGS = ["Evisay/Acme-Notes#5", "#5", "5", "https://github.com/Evisay/Acme-Notes/issues/5"]


def decide(payload, svc):
    return hooks.pre_tool_use(payload, POLICY, lambda: svc)


def bash(cmd):
    return {"tool_name": "Bash", "tool_input": {"command": cmd}}


def comment_mcp():
    return {"tool_name": "mcp__github__add_issue_comment",
            "tool_input": {"owner": "evisay", "repo": "acme-notes", "issue_number": 5, "body": "x"}}


@pytest.fixture
def ght(qa_home, svc, run_cli):
    svc.create_project("GHT", "Acme Notes", {"tracker": {"type": "github", "default_repo": "evisay/acme-notes"}})
    run_cli("project", "use", "GHT")
    active.remember("GHT", "github", "evisay/acme-notes")
    return svc


@pytest.mark.parametrize("spelling", SPELLINGS)
def test_init_stores_the_canonical_key(ght, run_cli, spelling):
    out = run_cli("session", "init", spelling, "--flow", "A", "--mode", "analysis")
    assert out["session"]["subject_ref"] == KEY


@pytest.mark.parametrize("spelling", SPELLINGS)
def test_after_such_an_init_the_hooks_ask_and_the_approval_lets_the_write_pass(ght, run_cli, spelling):
    run_cli("session", "init", spelling, "--flow", "A", "--mode", "analysis")
    for payload in (bash("gh issue comment 5 -b x"), comment_mcp()):
        d = decide(payload, ght)
        assert not d.allow and f"evisay gate approve {KEY} tracker_write" in d.message, d.message
    run_cli("gate", "approve", "Evisay/Acme-Notes#5", "tracker_write")
    assert "tracker_write" in run_cli("gate", "status", "#5")["gates"]
    for payload in (bash("gh issue comment 5 -b x"), comment_mcp()):
        assert decide(payload, ght).allow
    assert run_cli("gate", "clear", "https://github.com/Evisay/Acme-Notes/issues/5", "tracker_write")["cleared"]
    assert not decide(bash("gh issue comment 5 -b x"), ght).allow


def test_a_reference_that_is_not_a_key_is_kept(ght, run_cli):
    out = run_cli("session", "init", "Checkout flow", "--flow", "A", "--mode", "analysis", "--kind", "exploration")
    assert out["session"]["subject_ref"] == "Checkout flow"
    out = run_cli("session", "init", "not a key", "--flow", "A", "--mode", "analysis")
    assert out["session"]["subject_ref"] == "not a key"


def test_jira_project_keeps_the_reference_as_typed(svc, project, run_cli):
    run_cli("project", "use", "ACME")
    out = run_cli("session", "init", "ACME-12", "--flow", "A", "--mode", "analysis")
    assert out["session"]["subject_ref"] == "ACME-12"
    run_cli("gate", "approve", "ACME-12", "tracker_write")
    assert "tracker_write" in run_cli("gate", "status", "ACME-12")["gates"]


def test_gitlab_project_keeps_a_mixed_case_path_as_typed(svc, run_cli, qa_home):
    """GitLab has the same mechanism on main; this branch leaves it unchanged."""
    svc.create_project("GLT", "Acme", {"tracker": {"type": "gitlab", "default_repo": "acme/web"}})
    run_cli("project", "use", "GLT")
    out = run_cli("session", "init", "Acme/Web#5", "--flow", "A", "--mode", "analysis")
    assert out["session"]["subject_ref"] == "Acme/Web#5"
    run_cli("gate", "approve", "Acme/Web#5", "tracker_write")
    assert "tracker_write" in run_cli("gate", "status", "Acme/Web#5")["gates"]


def test_status_shows_the_story_session_that_approve_acts_on(svc, project, run_cli):
    """A closed story session and an open pull request session on one reference: approve lands on the story's, and
    status shows that session."""
    story = svc.open_session("ACME", "acme/web#5", "A", "analysis")
    svc.close_session(story.key)
    pr = svc.open_session("ACME", "acme/web#5", "pr", "pr", subject_kind="pr")
    run_cli("gate", "approve", "acme/web#5", "tracker_write", "--project", "ACME")
    assert "tracker_write" in svc.gate_status(story.key)
    assert "tracker_write" not in svc.gate_status(pr.key)
    assert "tracker_write" in run_cli("gate", "status", "acme/web#5", "--project", "ACME")["gates"]
