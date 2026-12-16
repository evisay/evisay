"""Two tracker map mechanisms any vendor can use: an {owner, repo, iid} key entry (a two-part project) and
`action_args` (the argument a tool tells its actions apart with, when it is not `action`). Built here on a small
GitHub server entry; GitHub's own catalog entry is a later task."""
import copy

import pytest

from evisay import config, integrations
from evisay.errors import Invalid
from evisay.trackers import active
from evisay.trackers.github_keys import GitHubKeys

HINT = GitHubKeys.unreadable_hint
OWNER_REPO = {"owner": "owner", "repo": "repo", "iid": "issue_number"}
PARENT = {"owner": "parent_owner", "repo": "parent_repo", "iid": "parent_issue_number"}
ENTRY = {
    "id": "ghtest", "label": "GH test", "level": "known", "install": "none", "recognise": ["ghtest"],
    "read_tools": ["get_thing"],
    "key_args": {"t": [OWNER_REPO], "w": [OWNER_REPO, PARENT]},
    "action_args": {"w": "method"},
    "create_tools": {"w": ["create"]},
}


@pytest.fixture
def github(monkeypatch):
    """The catalog with a `github` tracker type holding one server (the real catalog has none yet)."""
    cat = copy.deepcopy(integrations._catalog())
    cat["trackers"]["github"] = {"label": "GitHub",
                                 "servers": [integrations._server("trackers", "github", ENTRY)]}
    monkeypatch.setattr(integrations, "_catalog", lambda: cat)
    config.set_value("active_project", "ACME")
    active.remember("ACME", "github", "o/r")


def c(tool, **tool_input):
    return integrations.tracker_classify("mcp__ghtest__" + tool, tool_input, "github")


# --- {owner, repo, iid} ----------------------------------------------------------------------------------------------

def test_owner_and_repo_make_the_project(github):
    out = c("t", owner="O", repo="R", issue_number=5)
    assert out["kind"] == "write" and out["keys"] == ["o/r#5"] and "unreadable" not in out


def test_one_of_owner_and_repo_is_unreadable_never_the_default_repo(github):
    out = c("t", repo="R", issue_number=5)
    assert out["kind"] == "write" and out["keys"] == [] and out["unreadable"] is True and out["hint"] == HINT
    out = c("t", owner="O", issue_number=5)
    assert out["unreadable"] is True and out["hint"] == HINT and out["keys"] == []
    out = c("t", owner=7, repo="R", issue_number=5)  # not text
    assert out["unreadable"] is True and out["hint"] == HINT


def test_neither_is_the_default_repository(github):
    out = c("t", issue_number=5)
    assert out["kind"] == "write" and out["keys"] == ["o/r#5"] and "unreadable" not in out


def test_neither_and_no_default_repository_is_unreadable(github):
    active.remember("ACME", "github", None)
    out = c("t", issue_number=5)
    assert out["kind"] == "write" and out["keys"] == [] and out["unreadable"] is True and out["hint"] == HINT


def test_no_issue_number_names_nothing(github):
    out = c("t", owner="O", repo="R")
    assert out["keys"] == [] and "unreadable" not in out


def test_an_owner_that_is_not_a_name_is_unreadable(github):
    out = c("t", owner="a/b", repo="R", issue_number=5)
    assert out["unreadable"] is True and out["hint"] == HINT


# --- fallback ----------------------------------------------------------------------------------------------------------

FALLBACK = {**PARENT, "fallback": {"owner": "owner", "repo": "repo"}}


@pytest.fixture
def fallback(monkeypatch):
    entry = {**ENTRY, "key_args": {"f": [OWNER_REPO, FALLBACK]}}
    cat = copy.deepcopy(integrations._catalog())
    cat["trackers"]["github"] = {"label": "GitHub", "servers": [integrations._server("trackers", "github", entry)]}
    monkeypatch.setattr(integrations, "_catalog", lambda: cat)
    config.set_value("active_project", "ACME")
    active.remember("ACME", "github", "d/default")


def test_fallback_is_the_calls_own_repository_not_the_default(fallback):
    out = c("f", owner="A", repo="B", issue_number=5, parent_issue_number=3)
    assert out["keys"] == ["a/b#5", "a/b#3"] and "unreadable" not in out


def test_fallback_is_not_used_when_the_entry_names_its_repository(fallback):
    out = c("f", owner="A", repo="B", issue_number=5, parent_owner="X", parent_repo="Y", parent_issue_number=3)
    assert out["keys"] == ["a/b#5", "x/y#3"]


def test_fallback_with_only_one_of_the_entrys_parts_is_unreadable(fallback):
    out = c("f", owner="A", repo="B", issue_number=5, parent_owner="X", parent_issue_number=3)
    assert out["unreadable"] is True and out["keys"] == ["a/b#5"]


def test_fallback_with_neither_pair_is_the_default_repository(fallback):
    out = c("f", issue_number=5, parent_issue_number=3)
    assert out["keys"] == ["d/default#5", "d/default#3"]


def test_fallback_with_one_of_its_own_pair_is_unreadable(fallback):
    out = c("f", owner="A", parent_issue_number=3)
    assert out["unreadable"] is True and out["keys"] == []


def test_fallback_shape_validation_and_round_trip(qa_home):
    ok = integrations._key_args({"t": [FALLBACK]}, "x")
    assert ok["t"] == [FALLBACK]
    for bad in ({**FALLBACK, "fallback": {"owner": "owner"}}, {**FALLBACK, "fallback": "x"},
                {**FALLBACK, "fallback": {"owner": "o w", "repo": "r"}},
                {"project": "p", "iid": "i", "fallback": {"owner": "o", "repo": "r"}}):
        with pytest.raises(Invalid):
            integrations._key_args({"t": [bad]}, "x")
    saved = integrations.save_custom("trackers", "gitlab", "zgl", {}, key_args={"w": [OWNER_REPO, FALLBACK]})
    assert config.load()["integrations"]["custom"]["trackers"]["zgl"] == saved
    assert integrations._custom_tracker_map("zgl", saved)["key_args"]["w"] == [OWNER_REPO, FALLBACK]


# --- action_args -----------------------------------------------------------------------------------------------------

def test_the_action_comes_from_the_tools_own_argument(github):
    out = c("w", method="create", owner="o", repo="r", title="x")
    assert out["kind"] == "create" and out["keys"] == []


def test_a_create_with_a_parent_issue_is_a_write_on_the_parent(github):
    out = c("w", method="create", owner="o", repo="r", title="x",
            parent_owner="o", parent_repo="r", parent_issue_number=3)
    assert out["kind"] == "write" and out["keys"] == ["o/r#3"]


def test_an_update_is_a_write_on_its_issue(github):
    out = c("w", method="update", owner="o", repo="r", issue_number=5)
    assert out["kind"] == "write" and out["keys"] == ["o/r#5"]


def test_no_method_is_a_write_never_a_create(github):
    out = c("w", owner="o", repo="r", issue_number=5)
    assert out["kind"] == "write" and out["keys"] == ["o/r#5"]


def test_the_action_argument_is_per_tool(github):
    # `t` has no action_args: its own `action` still counts as before, and `method` means nothing there
    assert c("t", method="create", owner="o", repo="r", issue_number=5)["kind"] == "write"


def test_read_actions_use_the_per_tool_argument(github, monkeypatch):
    entry = {**ENTRY, "read_actions": {"w": ["get"]}, "create_tools": {}}
    cat = copy.deepcopy(integrations._catalog())
    cat["trackers"]["github"] = {"label": "GitHub", "servers": [integrations._server("trackers", "github", entry)]}
    monkeypatch.setattr(integrations, "_catalog", lambda: cat)
    assert c("w", method="get", owner="o", repo="r", issue_number=5) == {"kind": "read", "keys": [], "server": "ghtest"}
    # a read action under `action` does not read for a tool whose actions live in `method`
    assert c("w", action="get", owner="o", repo="r", issue_number=5)["kind"] == "write"


def test_action_args_do_not_make_a_tool_named():
    assert not integrations._entry_names({"action_args": {"w": "method"}}, "w")


# --- validation ------------------------------------------------------------------------------------------------------

def test_a_mapping_without_repo_is_invalid_and_the_message_names_the_shapes():
    with pytest.raises(Invalid) as err:
        integrations._key_args({"t": [{"owner": "owner", "iid": "n"}]}, "x")
    assert "{project, iid[, group]} or {owner, repo, iid[, fallback]} or {url}" in str(err.value)


MESSAGE = "key_args entries must be a path or {project, iid[, group]} or {owner, repo, iid[, fallback]} or {url}"
BASE = {"id": "t", "level": "known", "recognise": ["t"], "install": "i"}


def test_mapping_entry_validation(qa_home):
    """The GitLab test of the same name, with the shapes message that now names {owner, repo, iid}."""
    pattern = MESSAGE.replace("[", r"\[").replace("]", r"\]")
    for entry in ({"project": "a"}, {"iid": "b", "url": "u"}, {"project": "a", "iid": "b", "x": "c"},
                  {"project": "a[]", "iid": "b"}, {"project": "a", "iid": "b[].c"}, {"url": "u[]"},
                  {"project": "a", "iid": 5}, {"url": "bad path!"}, {}, 5, None, ["a"],
                  {"owner": "o", "iid": "b"}, {"owner": "o", "repo": "r"}, {"owner": "o", "repo": "r[]", "iid": "b"},
                  {"owner": "o", "repo": "r", "iid": "b", "group": "g"}, {"project": "p", "owner": "o", "iid": "b"}):
        with pytest.raises(Invalid, match=pattern):
            integrations._server("trackers", "gitlab", {**BASE, "key_args": {"w": [entry]}})
    ok = integrations._server("trackers", "gitlab", {**BASE, "key_args": {"w": [
        "id", {"project": "a", "iid": "b[]"}, {"project": "a", "iid": "b", "group": "g"}, {"url": "u"},
        {"owner": "o", "repo": "r", "iid": "b[]"}]}})
    assert ok["key_args"]["w"][4] == {"owner": "o", "repo": "r", "iid": "b[]"}
    assert ok["key_args"]["w"][1] == {"project": "a", "iid": "b[]"}
    # a tool may be a scope tool and a key tool; never a scope tool and a create
    ok = integrations._server("trackers", "gitlab", {**BASE, "key_args": {"w": [{"url": "u"}]}, "scope_tools": ["w"]})
    assert ok["scope_tools"] == ["w"]
    with pytest.raises(Invalid, match="overlap"):
        integrations._server("trackers", "gitlab", {**BASE, "create_tools": {"w": []}, "scope_tools": ["w"]})
    with pytest.raises(Invalid, match="unlisted_tools"):
        integrations._server("trackers", "gitlab", {**BASE, "unlisted_tools": "get_issue"})
    with pytest.raises(Invalid, match=pattern):
        integrations.save_custom("trackers", "gitlab", "zgl", {}, key_args={"w": [{"project": "a"}]})


def test_a_mapping_with_a_bad_argument_name_is_invalid():
    with pytest.raises(Invalid):
        integrations._key_args({"t": [{"owner": "o w", "repo": "repo", "iid": "n"}]}, "x")
    assert integrations._key_args({"t": [{"owner": "o", "repo": "r", "iid": "n[]"}]}, "x")


@pytest.mark.parametrize("bad", [{"w": "not an id"}, {"w": ""}, {"w": 3}, {"": "method"}, ["w"], "w"])
def test_action_args_with_a_bad_tool_or_argument_are_invalid(bad):
    with pytest.raises(Invalid):
        integrations._tracker_map("x", {"action_args": bad}, [])


def test_action_args_are_kept_in_the_map():
    assert integrations._tracker_map("x", {"action_args": {"w": "method"}}, [])["action_args"] == {"w": "method"}
    assert integrations._tracker_map("x", {}, [])["action_args"] == {}


# --- map_other and custom entries ------------------------------------------------------------------------------------

SCHEMAS = {
    "comment_on": {"properties": {"owner": {"type": "string"}, "repo": {"type": "string"},
                                  "issueNumber": {"type": "number"}, "body": {"type": "string"}}},
    "label_it": {"properties": {"owner": {"type": "string"}, "repo": {"type": "string"},
                                "number": {"type": "number"}}},
    "issue_write": {"properties": {"method": {"enum": ["create", "update"]}, "owner": {"type": "string"},
                                   "repo": {"type": "string"}, "issue_number": {"type": "number"},
                                   "title": {"type": "string"}}},
    "pr_write": {"properties": {"method": {"enum": ["merge", "update"]}, "owner": {"type": "string"},
                                "repo": {"type": "string"}, "pullNumber": {"type": "number"}}},
}


def test_map_other_proposes_the_two_part_project_and_the_method_argument(github):
    out = integrations.map_other("trackers", "zgh", list(SCHEMAS), SCHEMAS, tracker_type="github")
    assert out["key_args"]["comment_on"] == [{"owner": "owner", "repo": "repo", "iid": "issueNumber"}]
    assert out["key_args"]["label_it"] == [{"owner": "owner", "repo": "repo", "iid": "number"}]
    assert out["key_args"]["issue_write"] == [OWNER_REPO]
    assert out["action_args"] == {"issue_write": "method"}
    assert out["create_tools"] == {"issue_write": ["create"]}
    assert "pr_write" not in out["create_tools"] and "pr_write" not in out["action_args"]


def test_a_method_enum_with_create_proposes_a_create_only_for_issue_tools(github):
    schemas = {name: {"properties": {"method": {"enum": ["create", "update", "delete"]},
                                     "owner": {"type": "string"}, "repo": {"type": "string"}}}
               for name in ("issue_write", "label_write", "pull_request_review_write")}
    out = integrations.map_other("trackers", "zgh", list(schemas), schemas, tracker_type="github")
    assert out["create_tools"] == {"issue_write": ["create"]}
    assert out["action_args"] == {"issue_write": "method"}


@pytest.mark.parametrize("method", [["create"], 1, "Create"])
def test_a_method_that_is_not_exactly_create_is_a_write(github, method):
    out = c("w", method=method, owner="o", repo="r", title="x")
    assert out["kind"] == "write"


def test_a_tool_with_an_action_enum_keeps_action(github):
    schemas = {"issue_write": {"properties": {"action": {"enum": ["create", "update"]},
                                              "method": {"enum": ["create", "update"]}}}}
    out = integrations.map_other("trackers", "zgh", list(schemas), schemas, tracker_type="github")
    assert out["action_args"] == {} and out["create_tools"] == {"issue_write": ["create"]}


def test_owner_repo_composite_is_only_for_composite_formats(github):
    out = integrations.map_other("trackers", "zgh", list(SCHEMAS), SCHEMAS, tracker_type="azure")
    # the owner + repo composite is proposed only for a composite key format; the method argument is any vendor's
    assert not any(isinstance(p, dict) for paths in out["key_args"].values() for p in paths)
    assert out["action_args"] == {"issue_write": "method"}


def test_the_proposal_round_trips_through_save_custom_and_the_gate(github):
    out = integrations.map_other("trackers", "zgh", list(SCHEMAS), SCHEMAS, tracker_type="github")
    saved = integrations.save_custom("trackers", "github", "zgh", {}, key_args=out["key_args"],
                                     create_tools=out["create_tools"], action_args=out["action_args"])
    stored = config.load()["integrations"]["custom"]["trackers"]["zgh"]
    assert stored == saved and saved["action_args"] == {"issue_write": "method"}
    assert integrations._custom_tracker_map("zgh", stored)["action_args"] == {"issue_write": "method"}
    cls = integrations.tracker_classify
    assert cls("mcp__zgh__issue_write", {"method": "create", "owner": "o", "repo": "r"}, "github")["kind"] == "create"
    got = cls("mcp__zgh__issue_write", {"method": "update", "owner": "O", "repo": "R", "issue_number": 5}, "github")
    assert got["kind"] == "write" and got["keys"] == ["o/r#5"]
    assert cls("mcp__zgh__comment_on", {"owner": "O", "repo": "R", "issueNumber": 9}, "github")["keys"] == ["o/r#9"]


def test_save_custom_refuses_a_bad_action_args(github):
    with pytest.raises(Invalid):
        integrations.save_custom("trackers", "github", "zgh", {}, action_args={"w": "not an id"})


# --- GitLab: unchanged -----------------------------------------------------------------------------------------------

def test_gitlab_project_and_iid_are_classified_as_before(qa_home):
    config.set_value("active_project", "ACME")
    active.remember("ACME", "gitlab", "acme/notes")
    out = integrations.tracker_classify("mcp__GitLab__save_note", {"project_id": "Acme/Notes",
                                                                    "work_item_iid": 3, "body": "x"}, "gitlab")
    assert out["kind"] == "write" and out["keys"] == ["acme/notes#3"]
    assert integrations.tracker_classify("mcp__GitLab__list_work_items", {"project_id": "a/b"},
                                         "gitlab")["kind"] == "read"
    assert integrations.tracker_classify("mcp__GitLab__save_work_item", {"project_id": "a/b", "title": "t"},
                                         "gitlab")["kind"] == "create"
