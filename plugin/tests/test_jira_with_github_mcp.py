"""A project whose tracker is not GitHub (Jira, YouTrack, GitLab), with GitHub's MCP server connected as the code host.

The main session is decided as on origin/main (0.16.0), where GitHub's server was no tracker server; decisions
recorded there: in a Jira project, add_issue_comment is a tracker_write glob, so the glob rule asks for the gate of
the Jira story its input names (ACME-12 in the body) and passes once it is approved, or when it names no Jira key;
issue_write and create_pull_request are not globbed and pass with no database call.

A subagent: its repository writes (create_pull_request, push_files, create_branch) pass; its issue writes
(add_issue_comment, issue_write create and update, update_issue_state) are denied; a tool GitHub's map does not name
passes. add_issue_comment is a tracker write in every project, although it also posts pull request conversation
comments: the gate cannot tell them apart without a network call."""
import pytest

from evisay import agent_bindings, config, hooks
from evisay.trackers import active

POLICY = hooks.load_policy()
SUB = {"agent_id": "a1", "agent_type": "general-purpose"}
OUTSIDER = {"agent_id": "o1", "agent_type": "general-purpose"}  # the user's own agent: no binding, not evisay:*
pytestmark = pytest.mark.usefixtures("sub_is_evisays_agent")  # SUB is one of Evisay's own agents (see conftest)
SERVERS = ("mcp__github__", "mcp__plugin_github_github__")
LABEL_DENY = "writing to GitHub Issues is reserved for the main session: return the request to it"
REPO_DENY = ("writing to GitHub is reserved for the main session: return the request to it (repository writes are not "
             "available to this agent)")
REPO = {"owner": "evisay", "repo": "acme-notes"}


def mcp(tool, server="mcp__github__", **tool_input):
    return {"tool_name": server + tool, "tool_input": tool_input}


def decide(payload, svc=None):
    def factory():
        if svc is None:
            raise AssertionError("this call needs no database")
        return svc
    return hooks.pre_tool_use(payload, POLICY, factory)


def bound(project="ACME", agent="explorer"):
    agent_bindings.write("agent-b", {"agent_run_id": "r1", "agent": agent, "item": "ACME-12", "mode": "story",
                                     "project": project})
    return {"agent_id": "agent-b"}


REPO_WRITES = [("create_pull_request", {**REPO, "title": "t", "head": "b", "base": "main"}),
               ("push_files", {**REPO, "branch": "b", "files": [], "message": "m"}),
               ("create_branch", {**REPO, "branch": "b"})]
ISSUE_WRITES = [("add_issue_comment", {**REPO, "issue_number": 5, "body": "hi"}),
                ("issue_write", {**REPO, "method": "create", "title": "Bug"}),
                ("issue_write", {**REPO, "method": "update", "issue_number": 5, "state": "closed"}),
                ("update_issue_state", {**REPO, "issue_number": 5, "state": "closed"})]


def use(ttype, default_repo=None):
    config.set_value("active_project", "ACME")
    active.remember("ACME", ttype, default_repo)


@pytest.fixture
def jira(qa_home):
    use("jira")


# --- main session, Jira project: as on origin/main ----------------------------------------------------------------

@pytest.mark.parametrize("server", SERVERS)
def test_main_comment_needs_no_gate_on_the_jira_story(jira, svc, project, server):
    svc.open_session("ACME", "ACME-12", "A", "analysis")  # a QA session with no tracker_write gate
    call = mcp("add_issue_comment", server, **REPO, issue_number=5, body="Fixes ACME-12")
    assert decide(call, svc).allow
    assert decide({**call, **OUTSIDER}, svc).allow  # nor does the user's own agent
    d = decide({**call, **SUB}, svc)
    assert not d.allow  # Evisay's own agents never write to the tracker


def test_main_comment_without_a_jira_key_passes(jira, svc, project):
    assert decide(mcp("add_issue_comment", **REPO, issue_number=5, body="hi"), svc).allow


@pytest.mark.parametrize("server", SERVERS)
@pytest.mark.parametrize("tool, ti", [("issue_write", {**REPO, "method": "update", "issue_number": 5,
                                                      "body": "Fixes ACME-12"}),
                                      ("issue_write", {**REPO, "method": "create", "title": "ACME-12"}),
                                      ("create_pull_request", {**REPO, "title": "ACME-12", "head": "b",
                                                               "base": "main"})])
def test_main_other_writes_pass_without_the_database(jira, server, tool, ti):
    assert decide(mcp(tool, server, **ti)).allow


@pytest.mark.parametrize("tool, ti", [("update_issue_comment", {**REPO, "comment_id": 1, "body": "ACME-12"}),
                                      ("update_issue_state", {**REPO, "issue_number": 5, "state": "closed"}),
                                      ("brand_new_tool", {**REPO, "issue_number": 5})])
def test_main_refused_state_and_unnamed_tools_pass_without_the_database(jira, tool, ti):
    """Not globbed on main: no database call, whatever the map says of them in a GitHub-tracker project."""
    assert decide(mcp(tool, **ti)).allow


def test_main_create_issue_passes(jira, svc, project):
    """create_issue is a $tracker_write glob: the glob rule reads the database, finds no Jira key, and passes."""
    assert decide(mcp("create_issue", **REPO, title="Bug"), svc).allow


# --- subagents ------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("ttype", ["jira", "youtrack"])
@pytest.mark.parametrize("server", SERVERS)
@pytest.mark.parametrize("tool, ti", REPO_WRITES)
def test_subagent_repository_writes_pass(qa_home, ttype, server, tool, ti):
    use(ttype)
    assert decide({**mcp(tool, server, **ti), **SUB}).allow
    assert decide({**mcp(tool, server, **ti), **bound()}).allow


@pytest.mark.parametrize("ttype", ["jira", "youtrack"])
@pytest.mark.parametrize("server", SERVERS)
@pytest.mark.parametrize("tool, ti", ISSUE_WRITES)
def test_subagent_issue_writes_are_denied(qa_home, ttype, server, tool, ti):
    use(ttype)
    for sub in (SUB, bound()):
        d = decide({**mcp(tool, server, **ti), **sub})
        assert not d.allow, (tool, ti)
        if tool != "add_issue_comment":  # that one is refused first by the tracker_write glob, with its own text
            assert LABEL_DENY in d.message


def test_subagent_refused_tool_is_denied(jira):
    for sub in (SUB, bound()):
        d = decide({**mcp("update_issue_comment", **REPO, comment_id=1, body="hi"), **sub})
        assert not d.allow and LABEL_DENY in d.message


def test_tech_analyst_and_ci_are_denied_a_pull_request(jira, monkeypatch):
    pr = mcp("create_pull_request", **REPO, title="t", head="b", base="main")
    d = decide({**pr, **bound(agent="tech-analyst")})
    assert not d.allow and REPO_DENY in d.message
    monkeypatch.setenv("EVISAY_CI", "1")
    for sub in (SUB, bound()):
        d = decide({**pr, **sub})
        assert not d.allow and REPO_DENY in d.message


@pytest.mark.parametrize("ttype", ["jira", "youtrack"])
def test_subagent_tool_the_map_does_not_name_passes(qa_home, ttype):
    use(ttype)
    assert decide({**mcp("brand_new_tool", **REPO), **SUB}).allow
    assert decide({**mcp("brand_new_tool", **REPO), **bound()}).allow


@pytest.mark.parametrize("ttype, default_repo", [("jira", None), ("gitlab", "acme/notes"),
                                                 ("github", "evisay/acme-notes")])
def test_subagent_add_issue_comment_is_denied_in_every_project(qa_home, ttype, default_repo):
    """Also a pull request's conversation comment: the gate cannot tell without a network call."""
    use(ttype, default_repo)
    for server in SERVERS:
        assert not decide({**mcp("add_issue_comment", server, **REPO, issue_number=7, body="hi"), **SUB}).allow


def test_gitlab_project_subagent_may_open_a_github_pull_request(qa_home):
    use("gitlab", "acme/notes")
    assert decide({**mcp("create_pull_request", **REPO, title="t", head="b", base="main"), **SUB}).allow
    d = decide({**mcp("issue_write", **REPO, method="update", issue_number=5), **SUB})
    assert not d.allow and LABEL_DENY in d.message
