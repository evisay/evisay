"""A subagent's repository writes on a tracker vendor's MCP server (merge and pull requests, branches) are not tracker
writes: they pass, while issue and work-item writes stay denied. A tool another vendor's map does not name passes."""
import pytest

from evisay import agent_bindings, config, hooks, integrations
from evisay.errors import Unavailable
from evisay.trackers import active

POLICY = hooks.load_policy()
SUB = {"agent_id": "a1", "agent_type": "general-purpose"}
GITLAB = "mcp__GitLab__"
AZURE = "mcp__azure-devops__"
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


def test_main_session_is_unchanged(gitlab, svc, project):
    assert decide(call(GITLAB, "save_merge_request", project_id="acme/notes", title="t")).allow
    svc.open_session("ACME", "acme/notes#5", "A", "analysis")
    d = decide(call(GITLAB, "save_note", project_id="acme/notes", work_item_iid=5, body="hi"), svc)
    assert not d.allow and "evisay gate approve acme/notes#5 tracker_write" in d.message


def test_tracker_names_tool(qa_home):
    assert integrations.tracker_names_tool(GITLAB + "save_note", "gitlab") is True
    assert integrations.tracker_names_tool(GITLAB + "brand_new_tool", "gitlab") is False
    assert integrations.tracker_names_tool("mcp__nothing__save_note", "gitlab") is False
    assert integrations.tracker_names_tool("Bash", "gitlab") is False
