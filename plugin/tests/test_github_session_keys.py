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
def test_after_such_an_init_the_approval_is_found_under_any_spelling_and_the_hooks_do_not_ask(ght, run_cli, spelling):
    """The user's session is not gated by the hooks (Evisay's own tracker commands check the approval), so the write
    passes before and after; the approval is stored, found and cleared under the canonical key whatever the spelling."""
    run_cli("session", "init", spelling, "--flow", "A", "--mode", "analysis")
    for payload in (bash("gh issue comment 5 -b x"), comment_mcp()):
        assert decide(payload, ght).allow
    assert "tracker_write" not in run_cli("gate", "status", "#5")["gates"]
    run_cli("gate", "approve", "Evisay/Acme-Notes#5", "tracker_write")
    assert "tracker_write" in run_cli("gate", "status", "#5")["gates"]
    for payload in (bash("gh issue comment 5 -b x"), comment_mcp()):
        assert decide(payload, ght).allow
    assert run_cli("gate", "clear", "https://github.com/Evisay/Acme-Notes/issues/5", "tracker_write")["cleared"]
    assert "tracker_write" not in run_cli("gate", "status", "#5")["gates"]
    assert decide(bash("gh issue comment 5 -b x"), ght).allow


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


ENVS = {"environments": {"staging": "https://staging.app.local"}, "roles": {"member": {"description": "user"}}}


def _explore_story(run_cli, project, story):
    out = run_cli("explore", "start", "--project", project, "--env", "staging", "--role", "member", "--story", story)
    return out["session"]


@pytest.mark.parametrize("spelling", ["Evisay/Acme-Notes#5", "#5"])
def test_explore_start_story_stores_the_canonical_key(qa_home, svc, run_cli, spelling):
    svc.create_project("GHT", "Acme Notes", {"tracker": {"type": "github", "default_repo": "evisay/acme-notes"},
                                             **ENVS})
    run_cli("project", "use", "GHT")
    active.remember("GHT", "github", "evisay/acme-notes")
    session = _explore_story(run_cli, "GHT", spelling)
    s = svc.get_session(session)
    assert (s.subject_kind, s.subject_ref) == ("story", KEY)
    assert decide(bash("gh issue comment 5 -b x"), svc).allow  # main is not gated by the hooks
    assert "tracker_write" not in run_cli("gate", "status", KEY)["gates"]


@pytest.mark.parametrize("tracker, story", [("jira", "ACME-12"), ("gitlab", "Acme/Web#5")])
def test_explore_start_story_keeps_other_trackers_references_as_typed(qa_home, svc, run_cli, tracker, story):
    svc.create_project("ACME", "Acme", {"tracker": {"type": tracker, "default_repo": "acme/web"}, **ENVS})
    run_cli("project", "use", "ACME")
    s = svc.get_session(_explore_story(run_cli, "ACME", story))
    assert s.subject_ref == story


def test_session_commands_find_the_session_under_the_typed_spelling(ght, run_cli):
    s = run_cli("session", "init", "#5", "--flow", "A", "--mode", "analysis")["session"]
    shown = run_cli("session", "show", "#5")["session"]
    assert shown["key"] == s["key"] and shown["subject_ref"] == KEY
    run_cli("session", "set", "Evisay/Acme-Notes#5", "--base-version", shown["version"], "x=1")
    run_cli("session", "phase", "5", "analysis")
    assert run_cli("session", "close", "#5")["session"]["lifecycle"] == "closed"


PR_REF = "Evisay/Acme-Notes#5"  # a pull request session as pr_subject stores a mixed-case PR URL


def test_a_mixed_case_pr_session_is_still_found_as_typed(ght, run_cli):
    pr = ght.open_session("GHT", PR_REF, "pr", "pr", subject_kind="pr")
    assert run_cli("session", "show", PR_REF)["session"]["key"] == pr.key
    run_cli("session", "set", PR_REF, "--base-version", pr.version, "x=1")
    run_cli("session", "phase", PR_REF, "analysis")
    run_cli("gate", "approve", PR_REF, "tracker_write")
    assert "tracker_write" in run_cli("gate", "status", PR_REF)["gates"]
    assert "tracker_write" in ght.gate_status(pr.key)
    assert run_cli("gate", "clear", PR_REF, "tracker_write")["cleared"] is True
    assert run_cli("session", "close", PR_REF)["session"]["lifecycle"] == "closed"


def test_a_mixed_case_pr_session_can_be_cancelled_as_typed(ght, run_cli):
    pr = ght.open_session("GHT", PR_REF, "pr", "pr", subject_kind="pr")
    assert run_cli("session", "cancel", PR_REF)["session"]["key"] == pr.key


def test_with_a_story_and_a_mixed_case_pr_session_the_gate_lands_on_the_story(ght, run_cli):
    story = ght.open_session("GHT", KEY, "A", "analysis")
    pr = ght.open_session("GHT", PR_REF, "pr", "pr", subject_kind="pr")
    run_cli("gate", "approve", PR_REF, "tracker_write")
    assert "tracker_write" in ght.gate_status(story.key)
    assert "tracker_write" not in ght.gate_status(pr.key)
    assert "tracker_write" in run_cli("gate", "status", PR_REF)["gates"]


@pytest.mark.parametrize("argv", [("session", "show"), ("session", "close"), ("gate", "status")])
def test_when_both_miss_the_error_is_the_one_for_the_reference_as_typed(ght, run_cli, argv):
    from evisay.errors import NotFound

    typed = "Evisay/Acme-Notes#9"
    with pytest.raises(NotFound) as exc:
        ght.get_session(typed)
    out = run_cli(*argv, typed, ok=False)
    assert out["error"]["code"] == "not_found"
    assert out["error"]["message"] == getattr(exc.value, "message", str(exc.value))
    assert "evisay/acme-notes#9" not in out["error"]["message"]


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
