"""The tracker MCP gate: an Azure Boards MCP call is classified from the catalog's tracker map (read, create, scope or
a key write); key writes need the story's tracker_write gate, and subagents never write to the tracker."""
import json
from pathlib import Path

import pytest

from evisay import agent_bindings, config, hooks, integrations, plugin_config
from evisay.errors import Unavailable
from evisay.trackers import active

REAL_MCP_SERVERS = plugin_config._mcp_servers  # conftest hides this machine's servers from every test
POLICY = hooks.load_policy()
SUB = {"agent_id": "a1", "agent_type": "general-purpose"}
OUTSIDER = {"agent_id": "o1", "agent_type": "general-purpose"}  # the user's own agent: no binding, not evisay:*
SERVER = "mcp__azure-devops__"
LABEL_DENY = "writing to Azure Boards is reserved for the main session: return the request to it"


def mcp(tool, **tool_input):
    return {"tool_name": SERVER + tool, "tool_input": tool_input}


def decide(payload, svc=None, unavailable=False):
    def factory():
        if unavailable:
            raise Unavailable("local database could not start")
        if svc is None:
            raise AssertionError("this call needs no database")
        return svc
    return hooks.pre_tool_use(payload, POLICY, factory)


@pytest.fixture(autouse=True)
def _sub_is_one_of_evisays_agents(qa_home):
    """SUB stands for one of Evisay's own agents: a run binding whose agent name is unknown (no item, no project)."""
    agent_bindings.write("a1", {"agent_run_id": "r-sub", "agent": "unknown-agent", "item": None, "mode": None,
                                "project": None})


@pytest.fixture
def azure(qa_home):
    config.set_value("active_project", "ACME")
    active.remember("ACME", "azure")


def test_azure_mcp_update_needs_no_gate_in_main(azure, svc, project):
    """The user's session writes to its tracker freely, with or without a QA session or a tracker_write gate."""
    svc.open_session("ACME", "4521", "A", "analysis")
    call = mcp("wit_work_item_write", action="update", id=4521, updates=[{"path": "/fields/System.State"}])
    assert decide(call, svc).allow
    svc.approve_gate("4521", "tracker_write")
    assert decide(call, svc).allow


def test_azure_mcp_update_without_a_session_passes_in_main(azure, svc, project):
    assert decide(mcp("wit_work_item_write", action="update", id=99), svc).allow
    assert decide(mcp("wit_work_item_write", action="update"), svc).allow  # no key at all


def test_azure_mcp_create_main_ok_subagent_denied(azure, svc, project):
    call = mcp("wit_work_item_write", action="create", project="P", workItemType="Bug", fields=[])
    assert decide(call).allow  # a create needs no database
    d = decide({**call, **SUB})
    assert not d.allow and LABEL_DENY in d.message


@pytest.mark.parametrize("call", [
    mcp("wit_work_item_link_write", updates=[{"id": 1, "linkToId": 4521, "type": "related"}]),
    mcp("wit_work_item_write", action="update", batchUpdates=[{"id": "#1"}, {"id": "4521"}]),
    mcp("wit_work_item_write", action="update", id=4521.0),
    mcp("wit_backlog", action="reorder", ids=[4521.0]),
    mcp("wit_backlog", action="reorder", ids=[4521]),
    mcp("wit_work_item_comment_write", workItemIdentifier=4521, comment="hi"),
    mcp("wit_work_item_write", action="add_child", parentId=4521, title="child"),
    mcp("wit_work_item_write", action="create", project="P", workItemType="Task", parentId=4521),
    mcp("repo_pull_request_write", action="create", repositoryId="r", workItems="4521 77"),
])
def test_main_may_write_to_a_work_item_it_has_a_session_on(azure, svc, project, call):
    """Whatever the call names, with a QA session on 4521 and no tracker_write gate: the user's session is not gated."""
    svc.open_session("ACME", "4521", "A", "analysis")
    assert decide(call, svc).allow, call
    assert decide({**call, **OUTSIDER}, svc).allow, call  # nor the user's own agents
    assert not decide({**call, **SUB}, svc).allow, call  # Evisay's own agents never write to the tracker


def test_reads_pass_including_read_actions(azure, svc, project):
    svc.open_session("ACME", "4521", "A", "analysis")
    assert decide(mcp("wit_work_item", id=4521)).allow
    assert decide(mcp("wit_backlog", action="list", team="T")).allow
    assert decide({**mcp("wit_work_item", id=4521), **SUB}).allow
    assert decide(mcp("wit_backlog", action="reorder", ids=[4521]), svc).allow
    d = decide({**mcp("wit_backlog", action="reorder", ids=[4521]), **SUB})
    assert not d.allow and LABEL_DENY in d.message


@pytest.mark.parametrize("value", [4521.5, "abc", {"x": 1}, True, [[4521]]])
def test_an_unreadable_id_is_allowed_in_main(azure, value):
    """Main is not gated, so a work item id nobody can read is no reason to refuse, and needs no database."""
    call = mcp("wit_work_item_write", action="update", id=value)
    assert decide(call, unavailable=True).allow
    assert decide({**call, **OUTSIDER}, unavailable=True).allow
    assert not decide({**call, **SUB}, unavailable=True).allow


def test_old_server_names_are_writes(azure):
    """Before 2.9.0 the server had other tool names: none is on the map, so every one is a write. This is why setup
    compares the connected server's tool list with the catalog entry before trusting the map."""
    found = integrations.tracker_classify(SERVER + "wit_get_work_item", {"id": 4521}, "azure")
    assert found["kind"] == "write" and found["server"] == "azure-devops-mcp"


def test_classify_shapes_and_keys(azure):
    def c(tool, **ti):
        return integrations.tracker_classify(SERVER + tool, ti, "azure")

    assert c("wit_work_item", id=1) == {"kind": "read", "keys": [], "server": "azure-devops-mcp"}
    # add_child writes the parent's relations: a key write on parentId, not a create
    assert c("wit_work_item_write", action="add_child", parentId=4521) == {
        "kind": "write", "keys": ["4521"], "server": "azure-devops-mcp"}
    assert c("wit_work_item_write", action="create", project="P")["kind"] == "create"
    assert c("wiki_upsert_page", path="/x")["kind"] == "scope"
    assert c("wit_work_item_write", action="update", id=" #4521 ") == {
        "kind": "write", "keys": ["4521"], "server": "azure-devops-mcp"}
    assert c("wit_work_item_write", action="update", id=4521.0)["keys"] == ["4521"]
    assert c("wit_backlog", action="reorder", ids=[4521.0, "77"])["keys"] == ["4521", "77"]
    assert c("repo_pull_request_write", action="update", workItems="4521, 77")["keys"] == ["4521", "77"]
    assert c("repo_pull_request_write", action="update", workItems="")["keys"] == []  # names no work item
    assert c("repo_pull_request_write", action="update")["kind"] == "write"
    assert "unreadable" not in c("wit_work_item_write", action="update", id=4521)
    # a value at a key path that is not a key: the call names work items no one can check
    for bad in ({"id": True}, {"id": 4521.5}, {"id": "abc"}, {"id": {"x": 1}}, {"id": [[4521]]},
                {"parentId": "nope", "id": 4521}, {"batchUpdates": [4521]}, {"workItems": "4521 x"}):
        tool = "repo_pull_request_write" if "workItems" in bad else "wit_work_item_write"
        found = c(tool, action="update", **bad)
        assert found["kind"] == "write" and found.get("unreadable") is True, bad
    assert integrations.tracker_classify("mcp__playwright__browser_click", {}, "azure") == {
        "kind": "unrecognised", "keys": [], "server": None}
    assert integrations.tracker_classify("Bash", {}, "azure")["kind"] == "unrecognised"


def test_a_renamed_id_argument_on_a_mapped_tool_is_still_gated(azure, svc, project):
    """Schema drift: the key_args path (workItemId) finds nothing, so the bare ids under id-like argument names are
    read instead. Text in the comment body is not read as a key there."""
    found = integrations.tracker_classify(SERVER + "wit_work_item_comment_write",
                                          {"workItemIdentifier": 4521, "comment": "fixes #77"}, "azure")
    assert found == {"kind": "write", "keys": ["4521"], "server": "azure-devops-mcp"}
    found = integrations.tracker_classify(SERVER + "wit_work_item_write",
                                          {"action": "update", "updates": [{"id": "4521"}]}, "azure")
    assert found["keys"] == ["4521"]
    # a value at the key_args path that is not a key still fails closed
    bad = integrations.tracker_classify(SERVER + "wit_work_item_comment_write", {"workItemId": "abc"}, "azure")
    assert bad.get("unreadable") is True
    # N2: source*Id names are work item ids too
    for arg in ("sourceId", "sourceWorkItemId"):
        found = integrations.tracker_classify(SERVER + "wit_work_item_link_write", {arg: 4521}, "azure")
        assert found["keys"] == ["4521"], arg


def test_a_create_that_names_a_work_item_is_a_write_on_it(azure, svc, project):
    c = integrations.tracker_classify
    assert c(SERVER + "wit_work_item_write", {"action": "create", "parentId": 4521, "project": "P"}, "azure") == {
        "kind": "write", "keys": ["4521"], "server": "azure-devops-mcp"}
    assert c(SERVER + "wit_work_item_write", {"action": "create", "project": "P",
                                              "fields": [{"name": "System.Description", "value": "see #77"}]},
             "azure")["kind"] == "create"


def test_microsofts_server_under_any_name_is_recognised_by_its_args(azure, svc, project, tmp_path, monkeypatch):
    """Microsoft's own examples register the local server as `ado`: the package name in its args recognises it."""
    home = tmp_path / "home"
    home.mkdir()
    (home / ".claude.json").write_text(json.dumps({"mcpServers": {"ado": {
        "type": "stdio", "command": "npx", "args": ["-y", "@azure-devops/mcp", "acme"]}}}))
    monkeypatch.setattr(Path, "home", lambda: home)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(plugin_config, "_mcp_servers", REAL_MCP_SERVERS)
    assert ("ado", "npx -y @azure-devops/mcp acme") in plugin_config._mcp_servers()
    call = {"tool_name": "mcp__ado__wit_work_item_write", "tool_input": {"action": "update", "id": 4521}}
    found = integrations.tracker_classify(call["tool_name"], call["tool_input"], "azure")
    assert found == {"kind": "write", "keys": ["4521"], "server": "azure-devops-mcp"}
    svc.open_session("ACME", "4521", "A", "analysis")
    assert decide(call, svc).allow  # the user's session
    assert decide({**call, **OUTSIDER}, svc).allow  # the user's own agent
    d = decide({**call, **SUB})
    assert not d.allow and LABEL_DENY in d.message
    assert decide({"tool_name": "mcp__ado__wit_work_item", "tool_input": {"id": 4521}}, svc).allow


def test_the_mcp_server_list_is_parsed_once_per_file_change(tmp_path, monkeypatch):
    """M10: ~/.claude.json is parsed at most once per change ((path, mtime_ns, size)), not on every MCP call."""
    import os

    home = tmp_path / "home"
    home.mkdir()
    claude = home / ".claude.json"
    claude.write_text(json.dumps({"mcpServers": {"aaa": {"url": "https://a.test"}}}))
    monkeypatch.setattr(Path, "home", lambda: home)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(plugin_config, "_mcp_servers", REAL_MCP_SERVERS)
    parsed = []
    real_parse = plugin_config._parse_json_file
    monkeypatch.setattr(plugin_config, "_parse_json_file", lambda f: parsed.append(f.name) or real_parse(f))
    for _ in range(3):
        assert plugin_config._mcp_servers() == [("aaa", "https://a.test")]
    assert parsed == [".claude.json"]
    # same size, newer mtime: read again
    claude.write_text(json.dumps({"mcpServers": {"bbb": {"url": "https://b.test"}}}))
    st = claude.stat()
    os.utime(claude, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))
    assert plugin_config._mcp_servers() == [("bbb", "https://b.test")]
    assert parsed == [".claude.json", ".claude.json"]
    claude.unlink()
    assert plugin_config._mcp_servers() == []


def test_a_tool_without_key_args_falls_back_to_the_walk(azure):
    found = integrations.tracker_classify(SERVER + "wit_some_new_tool", {"workItemId": 4521, "text": "see #77"},
                                          "azure")
    assert found["kind"] == "write" and set(found["keys"]) == {"4521", "77"}


def test_unreadable_catalog_makes_a_tracker_named_server_a_write(azure, monkeypatch):
    def boom(category):
        raise ValueError("catalog unreadable")
    monkeypatch.setattr(integrations, "tools", boom)
    found = integrations.tracker_classify("mcp__my-azure__anything", {"id": "#4521"}, "azure")
    assert found == {"kind": "write", "keys": ["4521"], "server": None}
    assert integrations.tracker_classify("mcp__playwright__x", {}, "azure")["kind"] == "unrecognised"


def test_database_down_blocks_azure_writes_of_evisays_agents_only(azure):
    assert not decide({**mcp("wit_work_item_write", action="update", id=4521), **SUB}, unavailable=True).allow
    assert decide(mcp("wit_work_item_write", action="update", id=4521), unavailable=True).allow  # main: no gate
    assert decide({**mcp("wit_work_item_write", action="update", id=4521), **OUTSIDER}, unavailable=True).allow
    assert decide(mcp("wit_work_item", id=4521), unavailable=True).allow
    assert decide(mcp("wit_work_item_write", action="create"), unavailable=True).allow
    assert decide({"tool_name": "mcp__playwright__browser_click", "tool_input": {}}, unavailable=True).allow


def test_without_a_cache_a_database_down_does_not_stop_main(azure):
    active._cache_file().unlink()
    assert decide(mcp("wit_work_item", id=4521), unavailable=True).allow  # main is not gated
    assert decide({"tool_name": "mcp__playwright__browser_click", "tool_input": {}}, unavailable=True).allow
    assert decide({"tool_name": "mcp__atlassian__getJiraIssue", "tool_input": {}}, unavailable=True).allow


def test_without_a_cache_the_tracker_is_read_from_the_database(qa_home, svc, project):
    config.set_value("active_project", "ACME")
    svc.update_project_settings("ACME", project.settings_version, {"tracker": {"type": "azure"}})
    active._cache_file().unlink(missing_ok=True)
    assert active.entry("ACME") is None
    svc.open_session("ACME", "4521", "A", "analysis")
    d = decide({**mcp("wit_work_item_write", action="update", id=4521), **SUB}, svc)
    assert not d.allow and LABEL_DENY in d.message
    assert decide(mcp("wit_work_item_write", action="update", id=4521), svc).allow
    assert active.tracker_type("ACME") == "azure"


def test_subagent_bound_to_an_azure_project_is_denied_while_jira_is_active(qa_home):
    config.set_value("active_project", "JIRAPROJ")
    active.remember("JIRAPROJ", "jira")
    active.remember("AZPROJ", "azure")
    agent_bindings.write("agent-1", {"agent_run_id": "r1", "agent": "explorer", "item": "4521", "mode": "story",
                                     "project": "AZPROJ"})
    d = decide({**mcp("wit_work_item_write", action="update", id=4521), "agent_id": "agent-1"})
    assert not d.allow and LABEL_DENY in d.message


def test_subagent_bound_to_a_jira_project_is_denied_azure_server_writes(qa_home, svc, project):
    """M1: a recognised tracker server's writes are denied to every subagent, whatever its project's tracker."""
    config.set_value("active_project", "ACME")
    active.remember("ACME", "jira")
    agent_bindings.write("agent-j", {"agent_run_id": "r1", "agent": "explorer", "item": "ACME-12", "mode": "story",
                                     "project": "ACME"})
    bound = {"agent_id": "agent-j"}
    d = decide({**mcp("wit_work_item_write", action="update", id=4521), **bound})
    assert not d.allow and LABEL_DENY in d.message
    d = decide({**mcp("wit_work_item_write", action="update", id=4521), **SUB})
    assert not d.allow and LABEL_DENY in d.message
    assert decide({**mcp("wit_work_item", id=4521), **bound}).allow
    # main in a Jira project is not decided by the Azure map
    assert decide(mcp("wit_work_item_write", action="update", id=4521), svc).allow


@pytest.mark.parametrize("tracker", ["jira", "youtrack"])
def test_cross_project_subagent_check_uses_real_recognition_only(qa_home, svc, project, tmp_path, monkeypatch,
                                                                 tracker):
    """N1: a general Azure server merely named `azure` (@azure/mcp) is not a tracker server for a subagent in a Jira
    or YouTrack project; Microsoft's Azure DevOps server recognised by its args is."""
    home = tmp_path / "home"
    home.mkdir()
    (home / ".claude.json").write_text(json.dumps({"mcpServers": {
        "azure": {"command": "npx", "args": ["-y", "@azure/mcp", "server", "start"]},
        "ado": {"command": "npx", "args": ["-y", "@azure-devops/mcp", "acme"]}}}))
    monkeypatch.setattr(Path, "home", lambda: home)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(plugin_config, "_mcp_servers", REAL_MCP_SERVERS)
    config.set_value("active_project", "ACME")
    active.remember("ACME", tracker)
    general = {"tool_name": "mcp__azure__storage_blob_upload", "tool_input": {"id": 4521}}
    ado = {"tool_name": "mcp__ado__wit_work_item_write", "tool_input": {"action": "update", "id": 4521}}
    with_map = [decide({**general, **SUB}, svc), decide({**ado, **SUB}, svc)]
    monkeypatch.setattr(integrations, "mapped_tracker_types", lambda: [])
    as_on_main = decide({**general, **SUB}, svc)
    assert with_map[0] == as_on_main and with_map[0].allow
    assert not with_map[1].allow and LABEL_DENY in with_map[1].message


JIRA_CALLS = [
    {"tool_name": "mcp__atlassian__createJiraIssue", "tool_input": {"projectKey": "ACME", "summary": "x"}},
    {"tool_name": "mcp__atlassian__editJiraIssue", "tool_input": {"issueIdOrKey": "ACME-12", "fields": {}}},
    {"tool_name": "mcp__atlassian__getJiraIssue", "tool_input": {"issueIdOrKey": "ACME-12"}},
    {"tool_name": "mcp__youtrack__update_issue", "tool_input": {"issueId": "ACME-12"}},
    {"tool_name": SERVER + "wit_work_item_write", "tool_input": {"action": "update", "id": 4521}},
    {"tool_name": SERVER + "update_work_item", "tool_input": {"id": "ACME-12"}},
]


@pytest.mark.parametrize("tracker", ["jira", "youtrack"])
def test_jira_project_unchanged(qa_home, svc, project, monkeypatch, tracker):
    """In a Jira or YouTrack project the new path never decides in main, nor for a subagent's Jira or YouTrack calls:
    those are decided as with no tracker map. (M1: a subagent's Azure-server writes are denied whatever the project's
    tracker, see test_subagent_bound_to_a_jira_project_is_denied_azure_server_writes.)"""
    config.set_value("active_project", "ACME")
    active.remember("ACME", tracker)
    svc.open_session("ACME", "ACME-12", "A", "analysis")
    tracker_calls = [p for p in JIRA_CALLS if not p["tool_name"].startswith(SERVER)]
    payloads = JIRA_CALLS + [{**p, **SUB} for p in tracker_calls]
    with_gate = [decide(p, svc) for p in payloads]
    azure_sub = [decide({**p, **SUB}, svc) for p in JIRA_CALLS if p["tool_name"].startswith(SERVER)]
    monkeypatch.setattr(integrations, "tracker_classify", lambda *a: pytest.fail("the tracker map was consulted"))
    monkeypatch.setattr(integrations, "mapped_tracker_types", lambda: [])
    without = [decide(p, svc) for p in payloads]
    assert with_gate == without
    assert with_gate[1].allow  # main writes to Jira freely
    assert all(d.allow for d in with_gate[:len(JIRA_CALLS)])  # all of main's calls
    assert azure_sub and all(not d.allow and "main session" in d.message for d in azure_sub)


# --- custom entries: recognised like the publish gate, never widening a recommended server ------------------------

def test_custom_entry_never_widens_a_recommended_server(azure):
    """Saved under the recommended server's exact name, a custom mapping that calls a key write a scope tool or a
    read action does not open it: the strictest classification wins and the recommended entry always stays."""
    integrations.save_custom("trackers", "azure", "azure-devops", {"fetch_issue": "wit_work_item"},
                             read_tools=["wit_get_work_item"], scope_tools=["wit_work_item_write"],
                             read_actions={"wit_work_item_link_write": ["list"]})
    found = integrations.tracker_classify(SERVER + "wit_work_item_write", {"action": "update", "id": 4521}, "azure")
    assert found["kind"] == "write" and found["keys"] == ["4521"] and found["server"] == "azure-devops-mcp"
    found = integrations.tracker_classify(SERVER + "wit_work_item_link_write", {"action": "list", "id": 4521},
                                          "azure")
    assert found["kind"] == "write"
    # R17: the recommended entry decides the tools it names (its reads stay reads although the custom entry does not
    # list them); a tool it does not name is decided by the custom entry, which lists wit_get_work_item as a read
    assert integrations.tracker_classify(SERVER + "wit_work_item", {"id": 1}, "azure")["kind"] == "read"
    assert integrations.tracker_classify(SERVER + "core_list_projects", {}, "azure")["kind"] == "read"
    assert integrations.tracker_classify(SERVER + "wit_get_work_item", {"id": 1}, "azure") == {
        "kind": "read", "keys": [], "server": "azure-devops"}


def test_an_older_server_under_the_recommended_name_keeps_its_approved_reads(azure, svc, project):
    """An install older than 2.9.0, registered as `azure-devops` and mapped the Other way: its own reads are reads,
    the recommended server's named reads stay reads, and a tool neither names is a write."""
    integrations.save_custom("trackers", "azure", "azure-devops", {"fetch_issue": "wit_get_work_item"},
                             read_tools=["wit_get_work_item"], key_args={"wit_update_work_item": ["id"]})
    c = integrations.tracker_classify
    assert c(SERVER + "wit_get_work_item", {"id": 4521}, "azure")["kind"] == "read"
    assert c(SERVER + "wit_work_item", {"id": 4521}, "azure")["kind"] == "read"
    assert c(SERVER + "wit_update_work_item", {"id": 4521}, "azure") == {
        "kind": "write", "keys": ["4521"], "server": "azure-devops"}
    assert c(SERVER + "wit_brand_new_tool", {"id": 4521}, "azure")["kind"] == "write"
    svc.open_session("ACME", "4521", "A", "analysis")
    assert decide(mcp("wit_get_work_item", id=4521), svc).allow
    assert decide({**mcp("wit_get_work_item", id=4521), **SUB}).allow
    assert decide(mcp("wit_update_work_item", id=4521), svc).allow
    d = decide({**mcp("wit_update_work_item", id=4521), **SUB}, svc)
    assert not d.allow and LABEL_DENY in d.message


def test_an_unnamed_tool_with_no_custom_entry_is_a_write(azure):
    """A newer server's extra tool, with no custom entry: nobody names it, so it is a write (with the walk's keys)."""
    found = integrations.tracker_classify(SERVER + "wit_newer_tool", {"workItemId": 4521}, "azure")
    assert found == {"kind": "write", "keys": ["4521"], "server": "azure-devops-mcp"}


def test_custom_entry_replaces_a_known_server(azure, monkeypatch):
    monkeypatch.setattr(plugin_config, "_mcp_servers", lambda: [("ado", "https://mcp.dev.azure.com/acme")])
    assert integrations.tracker_classify("mcp__ado__wit_get_work_item", {"id": 1}, "azure")["kind"] == "write"
    integrations.save_custom("trackers", "azure", "ado", {"fetch_issue": "wit_get_work_item"},
                             read_tools=["wit_get_work_item"], key_args={"wit_work_item_write": ["id"]})
    assert integrations.tracker_classify("mcp__ado__wit_get_work_item", {"id": 1}, "azure") == {
        "kind": "read", "keys": [], "server": "ado"}
    found = integrations.tracker_classify("mcp__ado__wit_work_item_write", {"id": 4521}, "azure")
    assert found == {"kind": "write", "keys": ["4521"], "server": "ado"}


def test_custom_entry_matched_by_name_or_suffix(azure, monkeypatch):
    integrations.save_custom("trackers", "azure", "acme-boards", {"fetch_issue": "get_item"},
                             read_tools=["get_item"], create_tools={"new_item": []}, key_args={"edit_item": ["id"]})
    c = integrations.tracker_classify
    assert c("mcp__acme-boards__get_item", {}, "azure")["kind"] == "read"
    assert c("mcp__plugin_acme_acme-boards__new_item", {}, "azure")["kind"] == "create"
    assert c("mcp__acme-boards__edit_item", {"id": 9}, "azure")["keys"] == ["9"]
    assert c("mcp__acme-boards__drop_item", {}, "azure")["kind"] == "write"
    assert c("mcp__acme-boards-two__get_item", {}, "azure")["kind"] == "unrecognised"
    assert c("mcp__acme-boards__get_item", {}, "jira")["kind"] == "unrecognised"  # an entry for another tracker


def test_malformed_custom_entry_matching_the_server_is_all_writes(azure, monkeypatch):
    monkeypatch.setattr(integrations, "custom", lambda cat: {"acme-boards": {"tool": "azure", "read_tools": "get_x",
                                                                              "scope_tools": ["drop"]}})
    c = integrations.tracker_classify
    assert c("mcp__acme-boards__get_x", {"id": "#4"}, "azure") == {"kind": "write", "keys": ["4"],
                                                                 "server": "acme-boards"}
    assert c("mcp__acme-boards__drop", {}, "azure")["kind"] == "write"


def test_custom_read_names_must_plainly_read(azure, monkeypatch):
    monkeypatch.setattr(integrations, "custom", lambda cat: {"acme-boards": {
        "tool": "azure", "read_tools": ["get_item", "delete_item"], "read_actions": {"items": ["list", "purge"]}}})
    c = integrations.tracker_classify
    assert c("mcp__acme-boards__get_item", {}, "azure")["kind"] == "read"
    assert c("mcp__acme-boards__delete_item", {}, "azure")["kind"] == "write"
    assert c("mcp__acme-boards__items", {"action": "list"}, "azure")["kind"] == "read"
    assert c("mcp__acme-boards__items", {"action": "purge"}, "azure")["kind"] == "write"


# --- the Azure CLI rules -----------------------------------------------------------------------------------------

def bash(command, **extra):
    return {"tool_name": "Bash", "tool_input": {"command": command}, **extra}


def test_az_cli_rules(azure, svc, project):
    svc.open_session("ACME", "4521", "A", "analysis")
    update = bash("az boards work-item update --id 4521 --state Active")
    create = bash("az boards work-item create --title x --type Bug")
    assert decide(update, svc).allow  # main writes to its tracker freely, gate or not
    assert decide(create, unavailable=True).allow
    assert decide(bash("az boards work-item show --id 4521"), svc).allow
    for call in (update, create):
        assert decide({**call, **OUTSIDER}, svc).allow
        d = decide({**call, **SUB}, svc)
        assert not d.allow and "reserved for the main session" in d.message

    active.remember("ACME", "jira")  # the same commands in a Jira project are untouched
    assert decide(update, svc).allow
    assert decide(create, svc).allow


@pytest.mark.parametrize("command", [
    "az boards work-item delete --id 4521 --yes",
    "az boards work-item relation add --id 4521 --relation-type parent --target-id 1",
    "az boards work-item relation remove --id '4521' --relation-type parent --target-id 1",
    "az boards work-item update --id 04521 --state Active",
    'az boards work-item update --id "04521" --state Active',
])
def test_az_cli_deletes_relations_and_padded_ids_are_not_gated_in_main(azure, svc, project, command):
    svc.open_session("ACME", "4521", "A", "analysis")
    assert decide(bash(command), svc).allow, command
    assert decide(bash(command, **OUTSIDER), svc).allow, command
    assert not decide(bash(command, **SUB), svc).allow, command


def test_az_cli_subagent_and_tech_analyst(azure):
    for command in ("az boards work-item update --id 1", "az boards work-item create --title x",
                    "az boards work-item delete --id 1 --yes",
                    "az boards work-item relation add --id 4521 --relation-type parent --target-id 1",
                    "az devops invoke --area wit --resource workitems --http-method PATCH",
                    "az rest --method patch --url https://dev.azure.com/o/_apis/wit/workitems/4521"):
        d = decide(bash(command, **SUB))
        assert not d.allow and "reserved for the main session" in d.message, command
    agent_bindings.write("agent-t", {"agent_run_id": "r1", "agent": "tech-analyst", "item": "4521", "mode": "query",
                                     "project": "ACME"})
    tech = {"agent_id": "agent-t"}
    d = decide(bash("az repos pr create --title x", **tech))
    assert not d.allow and "reserved for the main session" in d.message
    for command in ("az repos pr show --id 3", "az repos pr list", "az boards work-item show --id 4521",
                    "az boards query --wiql x", "az pipelines runs list", "az account show"):
        assert decide(bash(command, **tech)).allow, command


def test_az_write_denied_in_ci(azure, monkeypatch):
    monkeypatch.setenv("EVISAY_CI", "1")
    d = decide(bash("az repos pr update --id 3 --status completed"))
    assert not d.allow and "reserved for the main session" in d.message
    assert decide(bash("az repos pr show --id 3")).allow
