"""Bash gate rules scoped to the active project's tracker (the mechanism for vendor CLIs)."""
import re

import pytest

from evisay import config, hooks, trackers
from evisay.errors import Unavailable
from evisay.trackers import active
from evisay.trackers.keys import KeyMatch

RULES = r"""
profiles:
  main:
    require:
      - bash: ['\bfaketr-cli\s+comment\b']
        trackers: [faketr]
        predicate: gate_present
        gate: tracker_write
        message: "faketr write on {key} needs the gate"
      - bash: ['\bfaketr-cli\s+create\b']
        trackers: [faketr]
        predicate: deny
        message: "create through faketr-cli is not allowed"
"""


class NumberKeys:
    """Keys are the plain numbers of the story (#12 -> 12), read from a vendor CLI command."""

    def find(self, text, ctx=None):
        return [KeyMatch(m.start(), m.group(), m.group()) for m in re.finditer(r"\b\d+\b", text)]

    def at_start(self, text):
        return None

    def parse(self, raw, ctx=None):
        return raw if raw.isdigit() else None

    def display(self, key):
        return key

    def url(self, base_url, key):
        return base_url

    def from_url(self, url):
        return None

    def branch_pattern(self, key):
        return re.compile(re.escape(key))

    def commit_needle(self, key):
        return key

    def commit_pattern(self, key, repo_host=None, repo=None):
        return re.compile(re.escape(key))

    def cli_key(self, command, ctx=None):
        m = re.search(r"\bfaketr-cli\s+\w+\s+(\d+)\b", command)
        return m.group(1) if m else None


@pytest.fixture
def policy(tmp_path):
    path = tmp_path / "gates.yml"
    path.write_text(RULES, encoding="utf-8")
    return hooks.load_policy(path)


@pytest.fixture
def faketr(qa_home):
    trackers.register(trackers.TrackerType(
        name="faketr", label="Fake", default_token_alias="faketr", default_base_url=None, needs_email=False,
        mcp_hints=(), keys=NumberKeys(), make_connector=lambda settings, token: None, api=False))
    try:
        config.set_value("active_project", "ACME")
        active.remember("ACME", "faketr")
        yield
    finally:
        trackers.unregister("faketr")


def decide(policy, command, svc=None, unavailable=False):
    def factory():
        if unavailable:
            raise Unavailable("local database could not start")
        return svc
    return hooks.pre_tool_use({"tool_name": "Bash", "tool_input": {"command": command}}, policy, factory)


def test_bash_rule_gates_by_the_clis_key(policy, faketr, svc, project):
    svc.open_session("ACME", "12", "A", "analysis")
    d = decide(policy, "faketr-cli comment 12 --body hi", svc)
    assert not d.allow and "faketr write on 12 needs the gate" in d.message
    svc.approve_gate("12", "tracker_write")
    assert decide(policy, "faketr-cli comment 12 --body hi", svc).allow


def test_bash_rule_allows_a_story_without_a_session(policy, faketr, svc, project):
    assert decide(policy, "faketr-cli comment 99", svc).allow
    assert decide(policy, "faketr-cli comment", svc).allow  # no key in the command


def test_deny_predicate_refuses_before_any_backend_call(policy, faketr):
    d = decide(policy, "faketr-cli create --title x", unavailable=True)
    assert not d.allow and "create through faketr-cli is not allowed" in d.message


def test_rules_are_ignored_for_another_tracker(policy, faketr, svc, project):
    svc.open_session("ACME", "12", "A", "analysis")
    active.remember("ACME", "jira")
    assert decide(policy, "faketr-cli comment 12", svc).allow
    assert decide(policy, "faketr-cli create", svc).allow


def test_without_a_cache_a_project_without_a_tracker_is_not_gated(policy, qa_home, svc, project):
    config.set_value("active_project", "ACME")
    assert decide(policy, "faketr-cli comment 12", svc).allow
    assert decide(policy, "faketr-cli create", svc).allow
    assert active.entry("ACME") is not None  # read from the database once, then remembered


def test_without_a_cache_the_tracker_is_read_from_the_database(policy, faketr, svc, project):
    svc.update_project_settings("ACME", project.settings_version, {"tracker": {"type": "faketr"}})
    active._cache_file().unlink()
    svc.open_session("ACME", "12", "A", "analysis")
    d = decide(policy, "faketr-cli comment 12", svc)
    assert not d.allow and "faketr write on 12 needs the gate" in d.message
    assert active.tracker_type("ACME") == "faketr"
    active._cache_file().unlink()
    d = decide(policy, "faketr-cli create", svc)
    assert not d.allow and "create through faketr-cli is not allowed" in d.message


def test_without_a_cache_a_database_down_refuses_tracker_rules(policy, faketr):
    active._cache_file().unlink()
    for command in ("faketr-cli comment 12", "faketr-cli create"):
        d = decide(policy, command, unavailable=True)
        assert not d.allow and "Run /evisay:setup" in d.message
    assert decide(policy, "echo hi", unavailable=True).allow


def test_without_an_active_project_tracker_rules_do_not_apply(policy, faketr):
    config.set_value("active_project", None)
    active._cache_file().unlink()
    assert decide(policy, "faketr-cli comment 12", unavailable=True).allow
    assert decide(policy, "faketr-cli create", unavailable=True).allow


def test_database_down_blocks_the_gated_command_only(policy, faketr):
    d = decide(policy, "faketr-cli comment 12", unavailable=True)
    assert not d.allow and "setup" in d.message
    assert decide(policy, "echo hi", unavailable=True).allow


SUBAGENT_RULES = r"""
profiles:
  _subagent:
    require:
      - bash: ['\bfaketr-cli\s+create\b']
        trackers: [faketr]
        predicate: deny
        message: "create through faketr-cli is not allowed"
"""


def test_tracker_rule_uses_subagent_bound_project(tmp_path, faketr):
    from evisay import agent_bindings

    path = tmp_path / "sub.yml"
    path.write_text(SUBAGENT_RULES, encoding="utf-8")
    sub_policy = hooks.load_policy(path)
    config.set_value("active_project", "JIRAPROJ")
    active.remember("JIRAPROJ", "jira")
    active.remember("AZPROJ", "faketr")
    agent_bindings.write("agent-1", {"agent_run_id": "r1", "agent": "explorer", "item": "4521",
                                     "mode": "story", "project": "AZPROJ"})
    agent_bindings.write("agent-2", {"agent_run_id": "r2", "agent": "explorer", "item": "ACME-1",
                                     "mode": "story", "project": "JIRAPROJ"})

    def call(agent_id):
        return hooks.pre_tool_use({"tool_name": "Bash", "agent_id": agent_id,
                                   "tool_input": {"command": "faketr-cli create --title x"}}, sub_policy,
                                  lambda: None)

    d = call("agent-1")  # bound to the faketr project while the active one is jira
    assert not d.allow and "create through faketr-cli is not allowed" in d.message
    assert call("agent-2").allow  # bound to the jira project: the rule does not apply


def test_shipped_policy_loads():
    policy = hooks.load_policy()
    assert policy["profiles"]["main"]["require"]


def test_unknown_bash_pattern_name_is_an_error(tmp_path):
    for block in ("require:\n      - bash: [$no_such]\n        predicate: deny\n", "deny_bash: [$no_such]\n"):
        path = tmp_path / "gates.yml"
        path.write_text("bash_patterns:\n  known: 'x'\nprofiles:\n  main:\n    " + block, encoding="utf-8")
        with pytest.raises(ValueError, match=r"\$no_such"):
            hooks.load_policy(path)


@pytest.mark.skip(reason="superseded by test_shipped_bash_rules_are_scoped_to_azure (Azure DevOps plan)")
def test_shipped_policy_has_no_bash_rules_yet():
    for block in hooks.load_policy()["profiles"].values():
        assert all(not r["bash"] for r in block["require"])


@pytest.mark.skip(reason="superseded by test_shipped_bash_rules_are_scoped_to_one_tracker (GitLab plan)")
def test_shipped_bash_rules_are_scoped_to_azure():
    """The shipped vendor-CLI rules (the Azure CLI's) never apply to a Jira or YouTrack project: each names its
    tracker, and none names tools, so the glob rules are unchanged."""
    rules = [r for block in hooks.load_policy()["profiles"].values() for r in block["require"] if r["bash"]]
    assert len(rules) == 2
    assert all(r.get("trackers") == ["azure"] and not r["tools"] for r in rules)


@pytest.mark.skip(reason="replaced by test_shipped_bash_rules_are_scoped_to_one_tracker_github_too: the gh rules for "
                         "GitHub-tracker projects add three tracker-scoped rules")
def test_shipped_bash_rules_are_scoped_to_one_tracker():
    """The shipped vendor-CLI rules (the Azure CLI's and GitLab's) never apply to a Jira or YouTrack project: each
    names its tracker, and none names tools, so the glob rules are unchanged."""
    rules = [r for block in hooks.load_policy()["profiles"].values() for r in block["require"] if r["bash"]]
    assert len(rules) == 4
    assert all(r.get("trackers") in (["azure"], ["gitlab"]) and not r["tools"] for r in rules)
    assert sorted(r["trackers"][0] for r in rules) == ["azure", "azure", "gitlab", "gitlab"]


def test_shipped_bash_rules_are_scoped_to_one_tracker_github_too():
    """The shipped vendor-CLI rules (the Azure CLI's, GitLab's and GitHub's) never apply to a Jira or YouTrack
    project: each names its tracker, and none names tools, so the glob rules are unchanged. GitHub's: the main
    session's gated write and denied create, and the subagents' denied writes."""
    profiles = hooks.load_policy()["profiles"]
    rules = [r for block in profiles.values() for r in block["require"] if r["bash"]]
    assert len(rules) == 7
    assert all(r.get("trackers") in (["azure"], ["gitlab"], ["github"]) and not r["tools"] for r in rules)
    assert sorted(r["trackers"][0] for r in rules) == ["azure", "azure", "github", "github", "github", "gitlab",
                                                         "gitlab"]
    github = {name: [(r["predicate"], bool(r.get("need_key")), r.get("cli")) for r in block["require"]
                     if r.get("trackers") == ["github"]] for name, block in profiles.items()}
    assert {k: v for k, v in github.items() if v} == {
        "main": [("gate_present", True, None), ("deny", False, "create")], "_subagent": [("deny", False, None)]}


MULTI_RULES = r"""
profiles:
  main:
    require:
      - bash: ['\bmulti-cli\s+(comment|edit)\b']
        trackers: [multitr]
        predicate: gate_present
        gate: tracker_write
        need_key: true
        message: "multi write on {key} needs the gate"
      - bash: ['\bmulti-cli\s+tag\b']
        trackers: [multitr]
        predicate: gate_present
        gate: tracker_write
        message: "multi tag on {key} needs the gate"
      - bash: ['\bmulti-cli\b']
        trackers: [multitr]
        cli: create
        predicate: deny
        message: "multi create goes through bug triage"
  explorer:
    require:
      - bash: ['\bmulti-cli\s+tag\b']
        trackers: [multitr]
        predicate: gate_present
        gate: tracker_write
        message: "multi tag on {key} needs the gate"
      - bash: ['\bmulti-cli\s+edit\b']
        trackers: [multitr]
        predicate: gate_present
        gate: tracker_write
        need_key: true
        message: "multi write on {key} needs the gate"
"""


class MultiKeys(NumberKeys):
    """A format whose CLI lines may name several keys: `multi-cli edit 12 13`; `?` makes the line unreadable, as does
    a create (`multi-cli create`, which cli_creates reports)."""

    def cli_keys(self, command, ctx=None):
        if "?" in command or self.cli_creates(command, ctx):
            return [], False
        m = re.search(r"\bmulti-cli\s+\w+((?:\s+\d+)*)", command)
        return (m.group(1).split() if m else []), True

    def cli_creates(self, command, ctx=None):
        return bool(re.search(r"\bmulti-cli\s+create\b", command))


@pytest.fixture
def multitr(qa_home):
    trackers.register(trackers.TrackerType(
        name="multitr", label="Multi", default_token_alias="multitr", default_base_url=None, needs_email=False,
        mcp_hints=(), keys=MultiKeys(), make_connector=lambda settings, token: None, api=False))
    try:
        config.set_value("active_project", "ACME")
        active.remember("ACME", "multitr")
        yield
    finally:
        trackers.unregister("multitr")


@pytest.fixture
def multi_policy(tmp_path):
    path = tmp_path / "multi.yml"
    path.write_text(MULTI_RULES, encoding="utf-8")
    return hooks.load_policy(path)


def test_a_bash_rule_checks_the_gate_of_every_key(multi_policy, multitr, svc, project):
    for key in ("12", "13"):
        svc.open_session("ACME", key, "A", "analysis")
    svc.approve_gate("12", "tracker_write")
    d = decide(multi_policy, "multi-cli edit 12 13", svc)
    assert not d.allow and "multi write on 13 needs the gate" in d.message
    svc.approve_gate("13", "tracker_write")
    assert decide(multi_policy, "multi-cli edit 12 13", svc).allow


def test_a_key_without_a_session_does_not_hide_the_next(multi_policy, multitr, svc, project):
    svc.open_session("ACME", "13", "A", "analysis")
    d = decide(multi_policy, "multi-cli edit 99 13", svc)
    assert not d.allow and "multi write on 13 needs the gate" in d.message


def test_an_unreadable_line_is_refused_with_need_key(multi_policy, multitr, svc, project):
    d = decide(multi_policy, "multi-cli edit 12 ?", svc)
    assert not d.allow and d.message.endswith(hooks.NEED_KEY_MSG)
    assert decide(multi_policy, "multi-cli tag ?", svc).allow  # without need_key: not a write to a known story


def test_a_line_the_parser_reads_as_writing_to_nothing_is_outside_the_rules(multi_policy, multitr):
    """No backend call either: the database is down here."""
    assert decide(multi_policy, "multi-cli edit", unavailable=True).allow
    assert decide(multi_policy, "multi-cli tag", unavailable=True).allow


def test_a_cli_create_rule_applies_only_to_a_create(multi_policy, multitr, svc, project):
    d = decide(multi_policy, "multi-cli create --title x", unavailable=True)
    assert not d.allow and "multi create goes through bug triage" in d.message
    svc.open_session("ACME", "12", "A", "analysis")
    d = decide(multi_policy, "multi-cli edit 12 --title create", svc)  # the word alone is not a create
    assert not d.allow and "multi write on 12 needs the gate" in d.message


def _explorer(command, policy, svc):
    from evisay import agent_bindings

    agent_bindings.write("agent-1", {"agent_run_id": "r1", "agent": "explorer", "item": "12", "mode": "story",
                                     "project": "ACME"})
    return hooks.pre_tool_use({"tool_name": "Bash", "agent_id": "agent-1", "tool_input": {"command": command}},
                              policy, lambda: svc)


def test_a_subagents_unreadable_line_is_refused_never_its_own_item(multi_policy, multitr, svc, project):
    svc.open_session("ACME", "12", "A", "analysis")
    svc.approve_gate("12", "tracker_write")  # its own item is approved: still refused
    d = _explorer("multi-cli edit ?", multi_policy, svc)
    assert not d.allow and d.message.endswith(hooks.NEED_KEY_MSG)
    d = _explorer("multi-cli tag ?", multi_policy, svc)
    assert not d.allow and "(the command could not be read)" in d.message
    assert _explorer("multi-cli tag", multi_policy, svc).allow  # readable, no key: outside the rule


def test_a_subagent_on_a_format_without_cli_keys_still_falls_back_to_its_item(faketr, svc, project, tmp_path):
    """Formats without cli_keys (Jira-style, Azure, GitLab) read every line: the item fallback is as before."""
    from evisay import agent_bindings

    path = tmp_path / "explorer.yml"
    path.write_text(RULES.replace("  main:", "  explorer:"), encoding="utf-8")
    policy = hooks.load_policy(path)
    svc.open_session("ACME", "12", "A", "analysis")
    agent_bindings.write("agent-1", {"agent_run_id": "r1", "agent": "explorer", "item": "12", "mode": "story",
                                     "project": "ACME"})
    d = hooks.pre_tool_use({"tool_name": "Bash", "agent_id": "agent-1", "tool_input": {"command": "faketr-cli comment"}},
                           policy, lambda: svc)
    assert not d.allow and "faketr write on 12 needs the gate" in d.message


def test_unknown_tracker_type_a_parsed_read_passes_a_write_is_refused(multi_policy, multitr):
    """The type is not cached and the database is down: a line every listed tracker's parser reads as writing to no
    issue passes; a write or an unreadable line gets the setup message, as any tracker-scoped rule does."""
    active._cache_file().unlink()
    assert decide(multi_policy, "multi-cli edit", unavailable=True).allow
    for command in ("multi-cli edit 12", "multi-cli edit ?"):
        d = decide(multi_policy, command, unavailable=True)
        assert not d.allow and "Run /evisay:setup" in d.message, command


def test_cli_keys_wraps_a_format_without_it(faketr, svc, project):
    assert hooks._cli_keys("faketr-cli comment 12", svc) == (["12"], True)
    assert hooks._cli_keys("faketr-cli comment", svc) == ([], True)
    assert hooks._cli_key("faketr-cli comment 12", svc) == "12"


def test_shipped_glab_write_pattern():
    pattern = hooks.load_policy()["patterns"]["glab_write"]
    for command in ("glab mr create --title x", "glab issue note 5 -m hi", "glab issue create -t x",
                    "glab ci run", "glab repo clone a/b", "glab api projects"):
        assert re.search(pattern, command), command
    for command in ("glab issue view 5", "glab issue list", "glab mr view 7", "glab mr list", "glab mr diff 7",
                    "glab repo view", "glab auth status", "glab ci view", "glab ci list", "glab ci status",
                    "echo xglab qux"):
        assert not re.search(pattern, command), command


def test_shipped_az_write_pattern():
    pattern = hooks.load_policy()["patterns"]["az_write"]
    for command in ("az repos pr create --title x", "az boards work-item update --id 1", "az pipelines run --id 2",
                    "az devops configure --defaults x", "az boards work-item delete --id 1"):
        assert re.search(pattern, command), command
    for command in ("az boards work-item show --id 1", "az boards query --wiql x", "az repos pr show --id 1",
                    "az repos pr list", "az pipelines runs show --id 1", "az pipelines runs list",
                    "az account show", "echo baz qux"):
        assert not re.search(pattern, command), command
