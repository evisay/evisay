"""The tracker MCP gate for GitHub's MCP server in a GitHub-tracker project: a key write needs the story's
tracker_write gate, creates and scope writes (pull requests, repository, labels...) pass in the main session; a
subagent never writes or creates issues, and its scope writes pass except for tech-analyst and in CI. A write whose
issue cannot be read is refused. The decision for every tool of each class is pinned against the catalog's own lists."""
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
def test_every_key_write_is_gated(session, tool):
    """The main session needs the story's approval for the exact key (the related issue of a dependency is #99,
    which has no QA session); a subagent is refused."""
    call = mcp(tool, **key_write_input(tool))
    if tool == "issue_dependency_write":
        call["tool_input"]["related_issue_number"] = 99
    d = decide(call, session)
    assert not d.allow and APPROVE in d.message, d.message
    session.approve_gate(KEY, "tracker_write")
    assert decide(call, session).allow
    d = decide({**call, **SUB})
    assert not d.allow and subagent_denial(tool) in d.message, d.message


@pytest.mark.parametrize("tool", KEY_WRITES)
def test_every_key_write_is_refused_with_the_database_down(ght, tool):
    d = decide(mcp(tool, **key_write_input(tool)), unavailable=True)
    assert not d.allow and "local database could not start" in d.message, d.message


@pytest.mark.parametrize("tool", REFUSED)
def test_every_unreadable_tool_is_refused(ght, tool):
    call = mcp(tool, **refused_input(tool))
    d = decide(call, unavailable=True)  # refused before any database call
    assert not d.allow and f"could not read the issue in {SERVER}{tool}" in d.message, d.message
    assert "work item" not in d.message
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


@pytest.mark.parametrize("approved", [KEY, KEY6])
@pytest.mark.parametrize("tool, ti", TWO_ISSUES)
def test_a_call_naming_two_issues_needs_an_approval_for_each(session, tool, ti, approved):
    """QA sessions on #5 and #6: with one approved the call is refused naming the other; with both it passes."""
    session.open_session("GHT", KEY6, "A", "analysis")
    call = mcp(tool, **ti)
    session.approve_gate(approved, "tracker_write")
    d = decide(call, session)
    other = APPROVE6 if approved == KEY else APPROVE
    assert not d.allow and other in d.message, d.message
    session.approve_gate(KEY6 if approved == KEY else KEY, "tracker_write")
    assert decide(call, session).allow


@pytest.mark.parametrize("approved", [KEY, KEY6])
@pytest.mark.parametrize("tool, extra", [("issue_write", {"method": "create"}), ("create_issue", {})])
def test_a_create_with_a_parent_needs_the_parents_approval(session, tool, extra, approved):
    """A create names one existing issue, its parent (#6): the gate checks #6 only. With #5 approved and #6 not, the
    call is refused naming #6; with #6 approved it passes, whatever #5's state."""
    session.open_session("GHT", KEY6, "A", "analysis")
    call = mcp(tool, **REPO, title="Bug", parent_issue_number=6, **extra)
    session.approve_gate(approved, "tracker_write")
    d = decide(call, session)
    if approved == KEY:
        assert not d.allow and APPROVE6 in d.message and APPROVE not in d.message, d.message
    else:
        assert d.allow, d.message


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
def test_a_comment_needs_the_gate_until_approved(session, server):
    call = mcp("add_issue_comment", server, **REPO, issue_number=5, body="hi")
    d = decide(call, session)
    assert not d.allow and APPROVE in d.message
    session.approve_gate(KEY, "tracker_write")
    assert decide(call, session).allow
    assert not decide({**call, **SUB}).allow


def test_owner_case_is_the_same_key(session):
    call = mcp("add_issue_comment", owner="Evisay", repo="Acme-Notes", issue_number=5, body="hi")
    d = decide(call, session)
    assert not d.allow and APPROVE in d.message
    session.approve_gate(KEY, "tracker_write")
    assert decide(call, session).allow
    assert not decide({**call, **SUB}).allow


def test_an_issue_without_a_qa_session_passes_for_main(session):
    call = mcp("add_issue_comment", **REPO, issue_number=99, body="hi")
    assert decide(call, session).allow
    assert not decide({**call, **SUB}).allow


def test_no_owner_or_repo_reads_the_default_repository(session):
    call = mcp("add_issue_comment", issue_number=5, body="hi")
    d = decide(call, session)
    assert not d.allow and APPROVE in d.message
    session.approve_gate(KEY, "tracker_write")
    assert decide(call, session).allow
    assert not decide({**call, **SUB}).allow


def test_repo_without_owner_is_refused_with_the_fix(ght):
    call = mcp("add_issue_comment", repo="acme-notes", issue_number=5, body="hi")
    d = decide(call, unavailable=True)
    assert not d.allow and "pass owner and repo" in d.message
    assert not decide({**call, **SUB}).allow


def test_a_half_given_parent_is_refused_with_the_classifier_hint(ght):
    c = integrations.tracker_classify(SERVER + "issue_write", {**REPO, "method": "update", "issue_number": 5,
                                                               "parent_owner": "evisay", "parent_issue_number": 7},
                                      "github")
    assert c.get("unreadable") and c.get("hint")
    d = decide(mcp("issue_write", **REPO, method="update", issue_number=5, parent_owner="evisay",
                   parent_issue_number=7), unavailable=True)
    assert not d.allow and c["hint"] in d.message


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


def test_issue_write_update_needs_the_gate(session):
    call = mcp("issue_write", **REPO, method="update", issue_number=5, state="closed")
    d = decide(call, session)
    assert not d.allow and APPROVE in d.message
    session.approve_gate(KEY, "tracker_write")
    assert decide(call, session).allow
    d = decide({**call, **SUB})
    assert not d.allow and LABEL_DENY in d.message


def test_issue_write_with_a_parent_is_gated_on_the_parent(session):
    call = mcp("issue_write", **REPO, method="update", issue_number=99, parent_issue_number=5)
    d = decide(call, session)
    assert not d.allow and APPROVE in d.message
    session.approve_gate(KEY, "tracker_write")
    assert decide(call, session).allow
    assert not decide({**call, **SUB}).allow


def test_update_issue_state_needs_the_gate(session):
    call = mcp("update_issue_state", **REPO, issue_number=5, state="closed")
    d = decide(call, session)
    assert not d.allow and APPROVE in d.message
    d = decide({**call, **SUB})
    assert not d.allow and LABEL_DENY in d.message


@pytest.mark.parametrize("tool", ["update_issue_comment", "sub_issue_write"])
def test_comment_and_sub_issue_ids_are_refused(ght, tool):
    d = decide(mcp(tool, **refused_input(tool)), unavailable=True)
    assert not d.allow and "could not read" in d.message
    d = decide({**mcp(tool, **refused_input(tool)), **SUB})
    assert not d.allow and LABEL_DENY in d.message


MAIN_TEXT = ("could not read the work item id in {tool}; ask the user to approve with evisay gate approve <KEY> "
             "tracker_write after naming the work item")  # as on origin/main
GITHUB_TEXT = ("could not read the issue in {tool}; ask the user to approve with evisay gate approve <KEY> "
               "tracker_write after naming the issue")


@pytest.mark.parametrize("ttype, default_repo, tool, ti, text", [
    ("github", "evisay/acme-notes", SERVER + "update_issue_comment", {**REPO, "comment_id": 1, "body": "hi"},
     GITHUB_TEXT),
    ("gitlab", "acme/notes", "mcp__GitLab__save_note", {"project_id": "acme/notes", "work_item_iid": 5.5,
                                                         "body": "hi"}, MAIN_TEXT),
    ("azure", None, "mcp__azure-devops__wit_work_item_write", {"action": "update", "id": 4521.5}, MAIN_TEXT),
])
def test_only_github_names_the_issue_in_the_unreadable_refusal(qa_home, ttype, default_repo, tool, ti, text):
    config.set_value("active_project", "ACME")
    active.remember("ACME", ttype, default_repo)
    assert "hint" not in integrations.tracker_classify(tool, ti, ttype)  # the generic text, not a hint
    d = decide({"tool_name": tool, "tool_input": ti}, unavailable=True)
    assert not d.allow and d.message.endswith(text.format(tool=tool)), d.message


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


def test_only_the_commented_issue_is_checked(session):
    """The MCP gate reads only #5; after its approval the glob rule (tracker_write on add_issue_comment) reads the
    key with the tracker's mcp_issue_key, also #5: the key named in the body is not gated."""
    session.open_session("GHT", "evisay/acme-notes#6", "A", "analysis")
    call = mcp("add_issue_comment", **REPO, issue_number=5, body="see evisay/acme-notes#6")
    d = decide(call, session)
    assert not d.allow and APPROVE in d.message and "acme-notes#6" not in d.message
    session.approve_gate(KEY, "tracker_write")
    assert decide(call, session).allow


def test_database_down_refuses_a_key_write(ght):
    call = mcp("add_issue_comment", **REPO, issue_number=5, body="hi")
    d = decide(call, unavailable=True)
    assert not d.allow and "local database could not start" in d.message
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


@pytest.mark.xfail(strict=True, reason="two instances of one server: only the first configured name is recognised "
                                       "(follow-up)")
def test_two_renamed_instances_of_the_github_server_are_both_recognised(ght, tmp_path, monkeypatch):
    configure(tmp_path, monkeypatch, {"octo": OCTO, "ghlocal": GHLOCAL})
    for name in ("octo", "ghlocal"):
        call = {"tool_name": f"mcp__{name}__issue_write",
                "tool_input": {**REPO, "method": "update", "issue_number": 5}}
        assert not decide({**call, **SUB}).allow, name
