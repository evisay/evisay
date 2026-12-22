"""A subagent's repository writes on a tracker vendor's MCP server (merge and pull requests, branches) are not tracker
writes: they pass, while issue and work-item writes stay denied. A tool another vendor's map does not name passes."""
import copy

import pytest

from evisay import agent_bindings, config, hooks, integrations
from evisay.errors import Unavailable
from evisay.trackers import active

POLICY = hooks.load_policy()
SUB = {"agent_id": "a1", "agent_type": "general-purpose"}
OUTSIDER = {"agent_id": "o1", "agent_type": "general-purpose"}  # the user's own agent: no binding, not evisay:*
GITLAB = "mcp__GitLab__"
AZURE ="mcp__azure-devops__"
GITLAB_DENY = "writing to GitLab is reserved for the main session: return the request to it"
AZURE_DENY = "writing to Azure Boards is reserved for the main session: return the request to it"


def call(server, tool, **tool_input):
    return {"tool_name": server + tool, "tool_input": tool_input}


def decide(payload, svc=None):
    def factory():
        if svc is None:
            raise AssertionError("this call needs no database")
        return svc
    return hooks.pre_tool_use(payload, POLICY, factory)


def bound(agent="explorer", project="ACME"):
    agent_bindings.write("agent-b", {"agent_run_id": "r1", "agent": agent, "item": "ACME-12", "mode": "story",
                                     "project": project})
    return {"agent_id": "agent-b"}


@pytest.fixture(autouse=True)
def _sub_is_one_of_evisays_agents(qa_home):
    """SUB stands for one of Evisay's own agents: a run binding whose agent name is unknown (no item, no project)."""
    agent_bindings.write("a1", {"agent_run_id": "r-sub", "agent": "unknown-agent", "item": None, "mode": None,
                                "project": None})


@pytest.fixture
def jira(qa_home):
    config.set_value("active_project", "ACME")
    active.remember("ACME", "jira")


@pytest.fixture
def gitlab(qa_home):
    config.set_value("active_project", "ACME")
    active.remember("ACME", "gitlab", "acme/notes")


def test_jira_project_subagent_may_write_a_gitlab_merge_request(jira):
    assert decide({**call(GITLAB, "save_merge_request", project_id="acme/notes", title="t"), **bound()}).allow


def test_jira_project_subagent_may_note_a_gitlab_merge_request(jira):
    assert decide({**call(GITLAB, "save_note", project_id="acme/notes", merge_request_iid=7, body="hi"),
                   **bound()}).allow


def test_jira_project_subagent_is_denied_a_gitlab_issue_note(jira):
    d = decide({**call(GITLAB, "save_note", project_id="acme/notes", work_item_iid=5, body="hi"), **bound()})
    assert not d.allow and GITLAB_DENY in d.message


def test_jira_project_subagent_is_denied_a_gitlab_issue_create(jira):
    d = decide({**call(GITLAB, "save_work_item", url="https://gitlab.com/acme/notes", title="Bug"), **bound()})
    assert not d.allow and GITLAB_DENY in d.message


def test_jira_project_subagent_may_write_an_azure_pull_request_thread(jira):
    assert decide({**call(AZURE, "repo_pull_request_thread_write", action="create", pullRequestId=7, content="hi"),
                   **bound()}).allow


def test_jira_project_subagent_is_denied_an_azure_work_item_update(jira):
    d = decide({**call(AZURE, "wit_work_item_write", action="update", id=4521), **bound()})
    assert not d.allow and AZURE_DENY in d.message


def test_jira_project_subagent_passes_a_tool_the_map_does_not_name(jira):
    assert decide({**call(GITLAB, "brand_new_tool", project_id="acme/notes"), **bound()}).allow


def test_gitlab_project_subagent_may_write_a_merge_request(gitlab):
    assert decide({**call(GITLAB, "save_merge_request", project_id="acme/notes", title="t"), **SUB}).allow
    assert decide({**call(GITLAB, "save_note", project_id="acme/notes", merge_request_iid=7, body="hi"),
                   **SUB}).allow


def test_gitlab_project_subagent_is_denied_a_tool_the_map_does_not_name(gitlab):
    d = decide({**call(GITLAB, "brand_new_tool", project_id="acme/notes"), **SUB})
    assert not d.allow and GITLAB_DENY in d.message


def test_gitlab_project_subagent_is_denied_issue_writes_and_creates(gitlab):
    for payload in (call(GITLAB, "save_note", project_id="acme/notes", work_item_iid=5, body="hi"),
                    call(GITLAB, "save_work_item", url="https://gitlab.com/acme/notes", title="Bug"),
                    call(GITLAB, "save_work_item", project_id="acme/notes", work_item_iid=5, state="close")):
        d = decide({**payload, **SUB})
        assert not d.allow and GITLAB_DENY in d.message, payload


def test_tech_analyst_is_denied_scope_writes_in_both_kinds_of_project(jira):
    mr = call(GITLAB, "save_merge_request", project_id="acme/notes", title="t")
    d = decide({**mr, **bound("tech-analyst")})
    assert not d.allow and GITLAB_DENY in d.message
    active.remember("GL", "gitlab", "acme/notes")
    d = decide({**mr, **bound("tech-analyst", "GL")})
    assert not d.allow and GITLAB_DENY in d.message


def test_ci_denies_scope_writes_to_every_subagent(jira, monkeypatch):
    monkeypatch.setenv("EVISAY_CI", "1")
    mr = call(GITLAB, "save_merge_request", project_id="acme/notes", title="t")
    d = decide({**mr, **bound()})
    assert not d.allow and GITLAB_DENY in d.message
    d = decide({**mr, **SUB})
    assert not d.allow and GITLAB_DENY in d.message


def test_unreadable_issue_write_is_denied_to_subagents_in_a_jira_project(jira):
    d = decide({**call(GITLAB, "save_note", project_id=123, work_item_iid=5, body="hi"), **bound()})
    assert not d.allow and GITLAB_DENY in d.message


@pytest.mark.parametrize("who", [{}, OUTSIDER], ids=["main", "outsider"])
def test_main_and_the_users_own_agents_write_freely(gitlab, svc, project, who):
    assert decide({**call(GITLAB, "save_merge_request", project_id="acme/notes", title="t"), **who}).allow
    svc.open_session("ACME", "acme/notes#5", "A", "analysis")  # a QA session with no tracker_write gate
    for payload in (call(GITLAB, "save_note", project_id="acme/notes", work_item_iid=5, body="hi"),
                    call(GITLAB, "save_work_item", url="https://gitlab.com/acme/notes", title="Bug"),
                    call(GITLAB, "brand_new_tool", project_id="acme/notes")):
        assert decide({**payload, **who}, svc).allow, payload


def test_tracker_names_tool(qa_home):
    assert integrations.tracker_names_tool(GITLAB + "save_note", "gitlab") is True
    assert integrations.tracker_names_tool(GITLAB + "brand_new_tool", "gitlab") is False
    assert integrations.tracker_names_tool("mcp__nothing__save_note", "gitlab") is False
    assert integrations.tracker_names_tool("Bash", "gitlab") is False


def test_tracker_names_tool_raises_when_the_catalog_cannot_be_read(qa_home, monkeypatch):
    def boom(category):
        raise ValueError("catalog unreadable")
    monkeypatch.setattr(integrations, "tools", boom)
    with pytest.raises(ValueError):
        integrations.tracker_names_tool(GITLAB + "save_note", "gitlab")


def test_a_subagent_write_is_denied_when_the_map_cannot_be_read(jira, monkeypatch):
    def boom(*a, **k):
        raise ValueError("catalog unreadable")
    monkeypatch.setattr(integrations, "tracker_names_tool", boom)
    d = decide({**call(GITLAB, "brand_new_tool", project_id="acme/notes"), **bound()})
    assert not d.allow and GITLAB_DENY in d.message


def test_a_subagent_note_on_a_merge_request_url_is_allowed(jira, qa_home):
    mr = call(GITLAB, "save_note", url="https://gitlab.com/acme/notes/-/merge_requests/7", body="hi")
    assert decide({**mr, **bound()}).allow
    active.remember("GL", "gitlab", "acme/notes")
    assert decide({**mr, **bound("explorer", "GL")}).allow
    assert decide({**mr, **SUB}).allow


def test_an_azure_scope_write_passes_in_the_main_session_of_an_azure_project(qa_home):
    config.set_value("active_project", "ACME")
    active.remember("ACME", "azure")
    thread = call(AZURE, "repo_pull_request_thread_write", action="create", pullRequestId=7, content="hi")
    assert decide(thread).allow


def test_a_pass_still_lets_the_glob_rules_apply(jira):
    policy = copy.deepcopy(POLICY)
    policy["profiles"]["_subagent"]["deny_tools"] = (policy["profiles"]["_subagent"].get("deny_tools") or []) + [
        "mcp__*__save_merge_request"]
    payload = {**call(GITLAB, "save_merge_request", project_id="acme/notes", title="t"), **bound()}
    d = hooks.pre_tool_use(payload, policy, lambda: (_ for _ in ()).throw(AssertionError("no database")))
    assert not d.allow and GITLAB_DENY not in d.message


def test_a_classification_error_is_denied_to_a_subagent(jira, monkeypatch):
    def boom(*a, **k):
        raise ValueError("cannot classify")
    monkeypatch.setattr(integrations, "tracker_classify", boom)
    d = decide({**call(GITLAB, "save_merge_request", project_id="acme/notes", title="t"), **bound()})
    assert not d.allow
