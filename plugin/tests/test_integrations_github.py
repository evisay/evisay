"""The GitHub MCP server's catalog entries, checked against the frozen tool list (github-mcp-server v2.3.0)."""
import json
from pathlib import Path

import pytest

from evisay import _yaml, config, integrations
from evisay.errors import Invalid
from evisay.trackers import active
from evisay.trackers.github_keys import GitHubKeys

FIXTURE = Path(__file__).parent / "fixtures" / "mcp" / "github-mcp-2.3.0.json"
SERVER = "mcp__github__"
HINT = GitHubKeys.unreadable_hint
ISSUE = {"owner": "owner", "repo": "repo", "iid": "issue_number"}
DUPLICATE = {"owner": "owner", "repo": "repo", "iid": "duplicate_of"}
PARENT = {"owner": "parent_owner", "repo": "parent_repo", "iid": "parent_issue_number",
          "fallback": {"owner": "owner", "repo": "repo"}}
RELATED = {"owner": "related_owner", "repo": "related_repo", "iid": "related_issue_number",
           "fallback": {"owner": "owner", "repo": "repo"}}
ISSUE_TOOLS = ["add_issue_comment", "update_issue_assignees", "update_issue_body", "update_issue_labels",
               "update_issue_milestone", "update_issue_title", "update_issue_type", "set_issue_fields",
               "add_issue_reaction", "remove_issue_reaction", "assign_copilot_to_issue",
               "assign_copilot_to_issue_with_intent", "issue_artifact_write"]
REFUSED = {"update_issue_comment": ["comment_id"], "hide_issue_comment": ["comment_id"],
           "unhide_issue_comment": ["comment_id"], "add_issue_comment_reaction": ["comment_id"],
           "remove_issue_comment_reaction": ["comment_id"],
           "sub_issue_write": [ISSUE, "sub_issue_id"], "add_sub_issue": [ISSUE, "sub_issue_id"],
           "remove_sub_issue": [ISSUE, "sub_issue_id"], "reprioritize_sub_issue": [ISSUE, "sub_issue_id"]}


def _fixture() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def _github(server_id="github-mcp") -> dict:
    (s,) = [s for s in integrations.servers("trackers", "github") if s["id"] == server_id]
    return s


def _raw_github() -> dict:
    raw = _yaml.yaml.safe_load((Path(integrations.__file__).parent / "catalog.yml").read_text(encoding="utf-8"))
    (s,) = [s for s in raw["trackers"]["github"]["servers"] if s["id"] == "github-mcp"]
    return s


@pytest.fixture
def github(qa_home):
    config.set_value("active_project", "ACME")
    active.remember("ACME", "github", "default/repo")


def c(tool, server=SERVER, **tool_input):
    return integrations.tracker_classify(server + tool, tool_input, "github")


# --- the catalog entries -------------------------------------------------------------------------------------------

def test_github_entry_matches_the_frozen_fixture():
    fx = _fixture()
    tools = {t["name"]: t for t in fx["tools"]}
    assert len(tools) == 149 and fx["version"] == "2.3.0"
    s = _github()
    assert s["level"] == "recommended" and s["official"] is True and s["label"] == "GitHub MCP server"
    assert s["recognise"] == ["github", "api.githubcopilot.com/mcp", "github-mcp-server"]
    assert s["verified_version"] == "2.3.0"
    assert s["tools"] == {"fetch_issue": "issue_read", "search": "search_issues", "add_comment": "add_issue_comment",
                          "add_tag": "issue_write", "create_issue": "issue_write",
                          "list_projects": "search_repositories"}
    reads = {n for n, t in tools.items() if t["annotations"].get("readOnlyHint")}
    assert len(reads) == 69 and set(s["read_tools"]) == reads
    assert s["read_actions"] == {} and s["action_args"] == {"issue_write": "method"}
    assert s["create_tools"] == {"issue_write": ["create"], "create_issue": []}
    expected = {"issue_write": [ISSUE, PARENT, DUPLICATE], "update_issue_state": [ISSUE, DUPLICATE],
                "issue_dependency_write": [ISSUE, RELATED], **{n: [ISSUE] for n in ISSUE_TOOLS}, **REFUSED}
    expected["create_issue"] = [PARENT]
    assert s["key_args"] == expected
    writes = set(s["key_args"]) | set(s["create_tools"]) | set(s["scope_tools"])
    assert set(tools) - (reads | writes) == set(), "unclassified fixture tools: a new server version needs a decision"
    assert not reads & writes
    assert (reads | writes | set(s["tools"].values())) - set(tools) == set()
    # a scope tool is none that names an issue (Projects boards are a non-goal: projects_write)
    for name in s["scope_tools"]:
        assert "issue_number" not in tools[name]["args"] or name == "projects_write", name
    assert {"create_pull_request", "label_write", "projects_write"} <= set(s["scope_tools"])
    assert not set(s["scope_tools"]) & set(s["key_args"])
    assert s["unlisted_tools"] == []
    assert set(s["capabilities"]) == set(integrations.CONTRACTS["trackers"])


def test_every_fixture_tool_is_in_exactly_one_group():
    s = _github()
    groups = [set(s["read_tools"]), set(s["key_args"]) | set(s["create_tools"]), set(s["scope_tools"])]
    for name in (t["name"] for t in _fixture()["tools"]):
        assert sum(name in g for g in groups) == 1, name


def test_github_entry_validates_against_its_tool_list():
    names = [t["name"] for t in _fixture()["tools"]]
    raw = _raw_github()
    integrations._server("trackers", "github", {**raw, "tool_list_fixture": names})
    bad = {**raw, "key_args": {**raw["key_args"], "update_issue_status": [ISSUE]}, "tool_list_fixture": names}
    with pytest.raises(Invalid, match="update_issue_status"):
        integrations._server("trackers", "github", bad)


def test_github_install_text_and_the_deprecated_server():
    s = _github()
    for part in ("https://api.githubcopilot.com/mcp/", "Authorization", "GITHUB_PERSONAL_ACCESS_TOKEN", "GITHUB_HOST",
                 "ghcr.io/github/github-mcp-server", "badly formatted"):
        assert part in s["install"], part
    assert "@modelcontextprotocol/server-github" in s["install"] and "deprecated" in s["install"]
    # the deprecated server has no entry of its own: `github` recognises it, so it could never be the first match
    assert [x["id"] for x in integrations.servers("trackers", "github")] == ["github-mcp"]


def test_the_deprecated_server_is_matched_as_githubs_and_its_other_tools_are_writes(github):
    found = integrations.match("trackers", [("github", "npx -y @modelcontextprotocol/server-github")])
    assert [(f["tool"], f["server_id"]) for f in found] == [("github", "github-mcp")]
    for tool in ("get_issue", "update_issue"):  # tools only the deprecated server has
        out = c(tool, owner="o", repo="r", issue_number=5)
        assert out["kind"] == "write" and out["keys"] == ["o/r#5"], tool
    assert c("add_issue_comment", owner="o", repo="r", issue_number=5)["keys"] == ["o/r#5"]  # one both servers have


def test_mapped_tracker_types_include_github():
    assert integrations.mapped_tracker_types() == ["azure", "gitlab", "github"]


def test_a_type_without_a_catalog_map_is_still_refused(qa_home):
    """Replaces test_gitlab's pin on (azure, gitlab): jira and youtrack still have no map."""
    for tool in ("jira", "youtrack"):
        with pytest.raises(Invalid, match=r"only for trackers with a catalog map \(azure, gitlab, github\)"):
            integrations.save_custom("trackers", tool, "my-server", {"fetch_issue": "get_issue"}, ["get_issue"])
    assert "trackers" not in ((config.load().get("integrations") or {}).get("custom") or {})


def test_the_verified_map_needs_only_the_contract_tools():
    """The fixture has no toolset field: a sample of everyday tools (the contract's and a few others) stands in for
    one connection's listing."""
    contract = ["issue_read", "search_issues", "add_issue_comment", "issue_write", "search_repositories"]
    sample = contract + ["list_issues", "get_me", "create_pull_request", "get_file_contents"]
    out = integrations.compare_tools("trackers", "github-mcp", sample)
    assert out["matches"] is True and out["required_missing"] == [] and "issue_read" not in out["missing"]
    assert integrations.compare_tools("trackers", "github-mcp", [n for n in contract if n != "issue_read"])[
        "required_missing"] == ["issue_read"]
    names = [t["name"] for t in _fixture()["tools"]]
    full = integrations.compare_tools("trackers", "github-mcp", names)
    assert full == {"missing": [], "extra": [], "required_missing": [], "matches": True}


# --- the gate reads the map ----------------------------------------------------------------------------------------

def test_reads(github):
    assert c("issue_read", method="get", owner="o", repo="r", issue_number=5)["kind"] == "read"
    assert c("search_issues", query="x")["kind"] == "read"


def test_a_comment_is_a_write_on_its_issue(github):
    out = c("add_issue_comment", owner="Evisay", repo="Acme-Notes", issue_number=5, body="see x/y#9")
    assert out["kind"] == "write" and out["keys"] == ["evisay/acme-notes#5"] and "unreadable" not in out


def test_issue_write_create_update_and_duplicate(github):
    out = c("issue_write", method="create", owner="Evisay", repo="Acme-Notes", title="t")
    assert out["kind"] == "create" and out["keys"] == []
    out = c("issue_write", method="update", owner="Evisay", repo="Acme-Notes", issue_number=5)
    assert out["kind"] == "write" and out["keys"] == ["evisay/acme-notes#5"]
    out = c("issue_write", method="update", owner="Evisay", repo="Acme-Notes", issue_number=5, duplicate_of=3)
    assert out["keys"] == ["evisay/acme-notes#5", "evisay/acme-notes#3"]
    out = c("update_issue_state", owner="Evisay", repo="Acme-Notes", issue_number=5, state="closed", duplicate_of=3)
    assert out["kind"] == "write" and out["keys"] == ["evisay/acme-notes#5", "evisay/acme-notes#3"]


@pytest.mark.parametrize("tool", ["issue_write", "create_issue"])
def test_a_create_with_a_parent_is_a_write_on_the_parent(github, tool):
    base = {"owner": "O", "repo": "R", "title": "t"}
    if tool == "issue_write":
        base["method"] = "create"
    # the server puts the parent in the call's own repository when parent_owner and parent_repo are omitted
    out = c(tool, parent_issue_number=3, **base)
    assert out["kind"] == "write" and out["keys"] == ["o/r#3"]  # not the project's default repository
    out = c(tool, parent_owner="X", parent_repo="Y", parent_issue_number=3, **base)
    assert out["keys"] == ["x/y#3"]
    out = c(tool, parent_owner="X", parent_issue_number=3, **base)
    assert out["kind"] == "write" and out["unreadable"] is True
    assert out["hint"] == "pass parent_owner and parent_repo together (as text), or neither"
    assert c(tool, **base)["kind"] == "create"


def test_a_plain_create_issue_is_a_create(github):
    out = c("create_issue", owner="o", repo="r", title="t")
    assert out["kind"] == "create" and out["keys"] == []


def test_a_dependency_writes_both_ends(github):
    kw = {"method": "add", "type": "blocked_by", "owner": "O", "repo": "R", "issue_number": 5}
    out = c("issue_dependency_write", related_issue_number=2, **kw)
    assert out["kind"] == "write" and out["keys"] == ["o/r#5", "o/r#2"]
    out = c("issue_dependency_write", related_owner="X", related_repo="Y", related_issue_number=2, **kw)
    assert out["keys"] == ["o/r#5", "x/y#2"]
    out = c("issue_dependency_write", related_repo="Y", related_issue_number=2, **kw)
    assert out["unreadable"] is True
    assert out["hint"] == "pass related_owner and related_repo together (as text), or neither"
    out = c("issue_dependency_write", related_issue_number=2, **{**kw, "repo": None})  # the call's own pair is half
    assert out["unreadable"] is True and out["hint"] == HINT
    active.remember("ACME", "github", None)
    out = c("issue_dependency_write", **{**kw, "owner": None, "repo": None}, related_issue_number=2)
    assert out["unreadable"] is True


@pytest.mark.parametrize("tool", sorted(REFUSED))
def test_a_tool_that_names_no_issue_number_is_unreadable(github, tool):
    out = c(tool, owner="o", repo="r", comment_id=77, sub_issue_id=1234567, issue_number=5)
    assert out["kind"] == "write" and out["unreadable"] is True


def test_scope_tools(github):
    for tool in ("create_pull_request", "label_write", "projects_write"):
        out = c(tool, owner="o", repo="r", title="t", method="create")
        assert out["kind"] == "scope" and out["keys"] == [], tool


def test_the_plugin_server_name_is_recognised(github):
    out = c("add_issue_comment", server="mcp__plugin_github_github__", owner="o", repo="r", issue_number=5)
    assert out["kind"] == "write" and out["keys"] == ["o/r#5"]
    assert integrations.tracker_names_tool("mcp__plugin_github_github__issue_read", "github", by_name=False)


def test_a_tool_the_entry_does_not_name_is_a_write(github):
    assert not integrations.tracker_names_tool(SERVER + "get_issue", "github", by_name=False)
    out = c("get_issue", owner="o", repo="r", issue_number=5)
    assert out["kind"] == "write"
