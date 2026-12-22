"""The tracker MCP gate for GitHub's MCP server in a GitHub-tracker project: the user's session (main) and the user's
own agents (the outsider) write freely: key writes, creates, scope writes (pull requests, repository, labels...) and
writes whose issue cannot be read all pass, gate or no gate. Evisay's own agents never write or create issues, and
their scope writes pass except for tech-analyst and in CI. The decision for every tool of each class is pinned against
the catalog's own lists."""
import json
from pathlib import Path

import pytest

from evisay import agent_bindings, config, hooks, integrations, plugin_config
from evisay.errors import Unavailable
from evisay.trackers import active

REAL_MCP_SERVERS = plugin_config._mcp_servers  # conftest hides this machine's servers from every test
POLICY = hooks.load_policy()
FIXTURE = Path(__file__).parent / "fixtures" / "mcp" / "github-mcp-2.3.0.json"
SUB = {"agent_id": "a1", "agent_type": "general-purpose"}
OUTSIDER = {"agent_id": "o1", "agent_type": "general-purpose"}  # the user's own agent: no binding, not evisay:*
SERVER = "mcp__github__"
SERVERS = ("mcp__github__", "mcp__plugin_github_github__")
LABEL_DENY = "writing to GitHub Issues is reserved for the main session: return the request to it"
REPO_DENY = ("writing to GitHub is reserved for the main session: return the request to it (repository writes are not "
             "available to this agent)")
KEY = "evisay/acme-notes#5"
APPROVE = "evisay gate approve evisay/acme-notes#5 tracker_write"
REPO = {"owner": "evisay", "repo": "acme-notes"}


def _entry() -> dict:
    (s,) = [s for s in integrations.servers("trackers", "github") if s["id"] == "github-mcp"]
    return s


def _fixture_tools() -> set[str]:
    return {t["name"] for t in json.loads(FIXTURE.read_text(encoding="utf-8"))["tools"]}


ENTRY = _entry()
# a tool whose key paths include a bare argument name (comment_id, sub_issue_id): never an issue key, so refused
REFUSED = sorted(t for t, paths in ENTRY["key_args"].items() if any(isinstance(p, str) for p in paths))
KEY_WRITES = sorted(t for t in ENTRY["key_args"] if t not in REFUSED and t not in ENTRY["create_tools"]) + [
    "issue_write"]
SCOPE = sorted(ENTRY["scope_tools"])


def mcp(tool, server=SERVER, **tool_input):
    return {"tool_name": server + tool, "tool_input": tool_input}


def decide(payload, svc=None, unavailable=False):
    def factory():
        if unavailable:
            raise Unavailable("local database could not start")
        if svc is None:
            raise AssertionError("this call needs no database")
        return svc
    return hooks.pre_tool_use(payload, POLICY, factory)


def bound(agent="explorer", project="GHT"):
    agent_bindings.write("agent-b", {"agent_run_id": "r1", "agent": agent, "item": KEY, "mode": "story",
                                     "project": project})
    return {"agent_id": "agent-b"}


def key_write_input(tool, number=5):
    ti = {**REPO, "issue_number": number}
    if tool == "issue_write":
        ti["method"] = "update"
    if tool == "issue_dependency_write":
        ti.update(method="add", type="blocked_by", related_issue_number=number)
    return ti


def refused_input(tool):
    if "sub_issue" in tool:
        return {**REPO, "issue_number": 5, "sub_issue_id": 123456789}
    return {**REPO, "comment_id": 123456789, "body": "hi"}


@pytest.fixture(autouse=True)
def _sub_is_one_of_evisays_agents(qa_home):
    """SUB stands for one of Evisay's own agents: a run binding whose agent name is unknown (no item, no project)."""
    agent_bindings.write("a1", {"agent_run_id": "r-sub", "agent": "unknown-agent", "item": None, "mode": None,
                                "project": None})


@pytest.fixture
def ght(qa_home):
    config.set_value("active_project", "GHT")
    active.remember("GHT", "github", "evisay/acme-notes")


@pytest.fixture
def session(ght, svc):
    svc.create_project("GHT", "Acme Notes", {})
    svc.open_session("GHT", KEY, "A", "analysis")
    return svc


# --- the catalog lists the parametrised tests use -------------------------------------------------------------------

def test_the_classes_cover_the_controller_lists():
    assert {"issue_write", "add_issue_comment", "update_issue_state", "issue_dependency_write",
            "set_issue_fields", "assign_copilot_to_issue_with_intent", "issue_artifact_write"} <= set(KEY_WRITES)
    assert set(REFUSED) == {"update_issue_comment", "hide_issue_comment", "unhide_issue_comment",
                            "add_issue_comment_reaction", "remove_issue_comment_reaction", "sub_issue_write",
                            "add_sub_issue", "remove_sub_issue", "reprioritize_sub_issue"}
    assert {"create_pull_request", "label_write", "push_files", "create_branch"} <= set(SCOPE)
    assert not set(KEY_WRITES) & set(SCOPE) and not set(REFUSED) & set(SCOPE)
    assert set(KEY_WRITES) | set(REFUSED) | set(SCOPE) <= _fixture_tools()


# --- every tool of each class ----------------------------------------------------------------------------------------

def subagent_denial(tool):
    """The text a subagent's refusal carries: add_issue_comment is a $tracker_write glob, refused first by the
    subagent's deny_tools with its own text; every other tool by the tracker MCP gate."""
    return "this tool is not available to the" if tool == "add_issue_comment" else LABEL_DENY


@pytest.mark.parametrize("tool", KEY_WRITES)
def test_every_key_write_needs_no_gate_in_main(session, tool):
    """The main session and the user's own agent write to a story with a QA session and no tracker_write gate; one of
    Evisay's own agents is refused."""
    call = mcp(tool, **key_write_input(tool))
    if tool == "issue_dependency_write":
        call["tool_input"]["related_issue_number"] = 99
    assert decide(call, session).allow
    assert decide({**call, **OUTSIDER}, session).allow
    d = decide({**call, **SUB})
    assert not d.allow and subagent_denial(tool) in d.message, d.message


@pytest.mark.parametrize("tool", KEY_WRITES)
def test_a_key_write_needs_no_database_in_main_and_is_refused_to_evisays_agents(ght, tool):
    call = mcp(tool, **key_write_input(tool))
    assert decide(call, unavailable=True).allow  # main is not gated, so nothing reads the database
    assert decide({**call, **OUTSIDER}, unavailable=True).allow
    assert not decide({**call, **SUB}, unavailable=True).allow


@pytest.mark.parametrize("tool", REFUSED)
def test_every_unreadable_tool_is_allowed_in_main_and_refused_to_evisays_agents(ght, tool):
    call = mcp(tool, **refused_input(tool))
    assert decide(call, unavailable=True).allow  # no database call: main is not gated
    assert decide({**call, **OUTSIDER}, unavailable=True).allow
    d = decide({**call, **SUB})
    assert not d.allow and subagent_denial(tool) in d.message, d.message


KEY6 = "evisay/acme-notes#6"
APPROVE6 = "evisay gate approve evisay/acme-notes#6 tracker_write"
TWO_ISSUES = [
    ("issue_write", {**REPO, "method": "update", "issue_number": 5, "state": "closed", "state_reason": "duplicate",
                     "duplicate_of": 6}),
    ("update_issue_state", {**REPO, "issue_number": 5, "state": "closed", "state_reason": "duplicate",
                            "duplicate_of": 6}),
    ("issue_dependency_write", {**REPO, "method": "add", "type": "blocked_by", "issue_number": 5,
                                "related_issue_number": 6}),
    ("issue_write", {**REPO, "method": "update", "issue_number": 5, "parent_issue_number": 6}),
]


@pytest.mark.parametrize("approved", [None, KEY, KEY6])
@pytest.mark.parametrize("tool, ti", TWO_ISSUES + [("issue_write", {"method": "create", "title": "Bug",
                                                                      "parent_issue_number": 6}),
                                                   ("create_issue", {"title": "Bug", "parent_issue_number": 6})])
def test_a_call_naming_two_issues_passes_in_main_whatever_is_approved(session, tool, ti, approved):
    """QA sessions on #5 and #6, with none, one or the other approved: the user's session is not gated, nor is the
    user's own agent; Evisay's own agent is refused."""
    session.open_session("GHT", KEY6, "A", "analysis")
    call = mcp(tool, **{**REPO, **ti})
    if approved:
        session.approve_gate(approved, "tracker_write")
    assert decide(call, session).allow, call
    assert decide({**call, **OUTSIDER}, session).allow, call
    assert not decide({**call, **SUB}, session).allow, call


@pytest.mark.parametrize("tool", SCOPE)
def test_every_scope_tool_passes_for_main_and_subagents(ght, tool):
    call = mcp(tool, **REPO, title="t", method="create", name="bug")
    assert decide(call).allow, tool  # no database
    assert decide({**call, **SUB}).allow, tool
    assert decide({**call, **bound()}).allow, tool


@pytest.mark.parametrize("tool", ["create_pull_request", "label_write", "push_files", "merge_pull_request"])
def test_scope_tools_are_denied_to_tech_analyst_and_in_ci(ght, monkeypatch, tool):
    call = mcp(tool, **REPO, title="t", method="create", name="bug")
    d = decide({**call, **bound("tech-analyst")})
    assert not d.allow and REPO_DENY in d.message
    monkeypatch.setenv("EVISAY_CI", "1")
    for sub in (SUB, bound()):
        d = decide({**call, **sub})
        assert not d.allow and REPO_DENY in d.message


# --- the decision table ----------------------------------------------------------------------------------------------

@pytest.mark.parametrize("server", SERVERS)
def test_issue_read_passes(ght, server):
    call = mcp("issue_read", server, method="get", **REPO, issue_number=5)
    assert decide(call).allow
    assert decide({**call, **SUB}).allow


@pytest.mark.parametrize("server", SERVERS)
def test_a_comment_needs_no_gate_in_main(session, server):
    call = mcp("add_issue_comment", server, **REPO, issue_number=5, body="hi")
    assert decide(call, session).allow
    assert decide(call, session).allow
    assert not decide({**call, **SUB}).allow


def test_owner_case_is_the_same_key(session):
    call = mcp("add_issue_comment", owner="Evisay", repo="Acme-Notes", issue_number=5, body="hi")
    assert decide(call, session).allow
    assert decide(call, session).allow
    assert not decide({**call, **SUB}).allow


def test_an_issue_without_a_qa_session_passes_for_main(session):
    call = mcp("add_issue_comment", **REPO, issue_number=99, body="hi")
    assert decide(call, session).allow
    assert not decide({**call, **SUB}).allow


def test_no_owner_or_repo_reads_the_default_repository(session):
    call = mcp("add_issue_comment", issue_number=5, body="hi")
    assert decide(call, session).allow
    assert decide(call, session).allow
    assert not decide({**call, **SUB}).allow


def test_repo_without_owner_is_allowed_in_main(ght):
    call = mcp("add_issue_comment", repo="acme-notes", issue_number=5, body="hi")
    assert decide(call, unavailable=True).allow
    assert decide({**call, **OUTSIDER}, unavailable=True).allow
    assert not decide({**call, **SUB}).allow


def test_a_half_given_parent_is_unreadable_to_the_classifier_and_allowed_in_main(ght):
    c = integrations.tracker_classify(SERVER + "issue_write", {**REPO, "method": "update", "issue_number": 5,
                                                               "parent_owner": "evisay", "parent_issue_number": 7},
                                      "github")
    assert c.get("unreadable") and c.get("hint")
    call = mcp("issue_write", **REPO, method="update", issue_number=5, parent_owner="evisay", parent_issue_number=7)
    assert decide(call, unavailable=True).allow
    assert not decide({**call, **SUB}, unavailable=True).allow


@pytest.mark.parametrize("tool, extra", [("issue_write", {"method": "create"}), ("create_issue", {})])
def test_creates_pass_for_main_and_are_denied_to_subagents(session, tool, extra):
    """create_issue is also a tracker_write glob: the glob rule reads the database, finds no key, and passes."""
    call = mcp(tool, **REPO, title="Bug", **extra)
    assert decide(call, session).allow
    d = decide({**call, **SUB})
    assert not d.allow


def test_issue_write_create_is_denied_with_the_github_message(ght):
    d = decide({**mcp("issue_write", **REPO, method="create", title="Bug"), **SUB})
    assert not d.allow and LABEL_DENY in d.message


def test_issue_write_update_needs_no_gate_in_main(session):
    call = mcp("issue_write", **REPO, method="update", issue_number=5, state="closed")
    assert decide(call, session).allow
    assert decide(call, session).allow
    d = decide({**call, **SUB})
    assert not d.allow and LABEL_DENY in d.message


def test_issue_write_with_a_parent_needs_no_gate_in_main(session):
    call = mcp("issue_write", **REPO, method="update", issue_number=99, parent_issue_number=5)
    assert decide(call, session).allow
    assert decide(call, session).allow
    assert not decide({**call, **SUB}).allow


def test_update_issue_state_needs_no_gate_in_main(session):
    call = mcp("update_issue_state", **REPO, issue_number=5, state="closed")
    assert decide(call, session).allow
    d = decide({**call, **SUB})
    assert not d.allow and LABEL_DENY in d.message


@pytest.mark.parametrize("tool", ["update_issue_comment", "sub_issue_write"])
def test_comment_and_sub_issue_ids_are_allowed_in_main(ght, tool):
    assert decide(mcp(tool, **refused_input(tool)), unavailable=True).allow
    d = decide({**mcp(tool, **refused_input(tool)), **SUB})
    assert not d.allow and LABEL_DENY in d.message


@pytest.mark.parametrize("ttype, default_repo, tool, ti", [
    ("github", "evisay/acme-notes", SERVER + "update_issue_comment", {**REPO, "comment_id": 1, "body": "hi"}),
    ("gitlab", "acme/notes", "mcp__GitLab__save_note", {"project_id": "acme/notes", "work_item_iid": 5.5,
                                                         "body": "hi"}),
    ("azure", None, "mcp__azure-devops__wit_work_item_write", {"action": "update", "id": 4521.5}),
])
def test_an_unreadable_write_passes_in_main_for_every_tracker(qa_home, ttype, default_repo, tool, ti):
    config.set_value("active_project", "ACME")
    active.remember("ACME", ttype, default_repo)
    call = {"tool_name": tool, "tool_input": ti}
    assert decide(call, unavailable=True).allow
    assert decide({**call, **OUTSIDER}, unavailable=True).allow
    assert not decide({**call, **SUB}, unavailable=True).allow


@pytest.mark.parametrize("tool", ["create_pull_request", "label_write"])
def test_pull_requests_and_labels_pass(ght, tool):
    call = mcp(tool, **REPO, title="t", head="b", base="main", method="create", name="bug")
    assert decide(call).allow
    assert decide({**call, **SUB}).allow


def test_a_tool_the_fixture_does_not_have(ght):
    assert "brand_new_tool" not in _fixture_tools()
    call = mcp("brand_new_tool", **REPO)
    assert decide(call).allow  # no keys: nothing to gate
    d = decide({**call, **SUB})
    assert not d.allow and LABEL_DENY in d.message


def test_a_comment_naming_another_issue_passes_in_main(session):
    """The MCP gate reads only #5; after its approval the glob rule (tracker_write on add_issue_comment) reads the
    key with the tracker's mcp_issue_key, also #5: the key named in the body is not gated."""
    session.open_session("GHT", "evisay/acme-notes#6", "A", "analysis")
    call = mcp("add_issue_comment", **REPO, issue_number=5, body="see evisay/acme-notes#6")
    assert decide(call, session).allow
    assert decide(call, session).allow


def test_database_down_does_not_stop_a_key_write_in_main(ght):
    call = mcp("add_issue_comment", **REPO, issue_number=5, body="hi")
    assert decide(call, unavailable=True).allow
    assert decide({**call, **OUTSIDER}, unavailable=True).allow
    assert not decide({**call, **SUB}).allow
    # a read, a create and a scope write need no database
    assert decide(mcp("issue_read", method="get", **REPO, issue_number=5), unavailable=True).allow
    assert decide(mcp("issue_write", **REPO, method="create", title="t"), unavailable=True).allow
    assert decide(mcp("create_pull_request", **REPO, title="t", head="b", base="main"), unavailable=True).allow


# --- a GitHub server the user named something else -------------------------------------------------------------------

OCTO = {"type": "http", "url": "https://api.githubcopilot.com/mcp/"}
GHLOCAL = {"type": "stdio", "command": "docker",
           "args": ["run", "-i", "--rm", "-e", "GITHUB_PERSONAL_ACCESS_TOKEN", "ghcr.io/github/github-mcp-server"]}


def configure(tmp_path, monkeypatch, servers):
    home = tmp_path / "home"
    home.mkdir()
    (home / ".claude.json").write_text(json.dumps({"mcpServers": servers}))
    monkeypatch.setattr(Path, "home", lambda: home)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(plugin_config, "_mcp_servers", REAL_MCP_SERVERS)


@pytest.mark.parametrize("name, server", [("octo", OCTO), ("ghlocal", GHLOCAL)])
def test_a_renamed_github_server_is_recognised_by_its_url_or_image(ght, tmp_path, monkeypatch, name, server):
    """The server name has no "github" in it: its URL or the docker image in its args recognises it."""
    configure(tmp_path, monkeypatch, {name: server})
    call = {"tool_name": f"mcp__{name}__issue_write",
            "tool_input": {**REPO, "method": "update", "issue_number": 5}}
    d = decide({**call, **SUB})
    assert not d.allow and LABEL_DENY in d.message, d.message
    assert decide({"tool_name": f"mcp__{name}__create_pull_request",
                   "tool_input": {**REPO, "title": "t", "head": "b", "base": "main"}, **SUB}).allow


def test_two_renamed_instances_of_the_github_server_are_both_recognised(ght, tmp_path, monkeypatch):
    configure(tmp_path, monkeypatch, {"octo": OCTO, "ghlocal": GHLOCAL})
    for name in ("octo", "ghlocal"):
        call = {"tool_name": f"mcp__{name}__issue_write",
                "tool_input": {**REPO, "method": "update", "issue_number": 5}}
        assert not decide({**call, **SUB}).allow, name
