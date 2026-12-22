import ast
import json
import subprocess
import sys
from pathlib import Path

import pytest

from evisay import agent_bindings, dispatch, hooks
from evisay.errors import Unavailable

POLICY = hooks.load_policy()
SUB = {"agent_id": "a1", "agent_type": "general-purpose"}
OUTSIDER = {"agent_id": "o1", "agent_type": "general-purpose"}  # the user's own agent: no binding, not evisay:*


@pytest.fixture(autouse=True)
def _sub_is_one_of_evisays_agents(qa_home):
    """SUB stands for one of Evisay's own agents: a run binding whose agent name is unknown (no item, no project).
    A test that wants it unbound removes the binding file first (see _unbind)."""
    agent_bindings.write("a1", {"agent_run_id": "r-sub", "agent": "unknown-agent", "item": None, "mode": None,
                                "project": None})


def _unbind(agent_id):
    agent_bindings._file(agent_id).unlink(missing_ok=True)


def bash(cmd, **extra):
    return {"tool_name": "Bash", "tool_input": {"command": cmd}, **extra}


def decide(payload, svc=None, unavailable=False):
    def factory():
        if unavailable:
            raise Unavailable("local database could not start")
        return svc
    return hooks.pre_tool_use(payload, POLICY, factory)


def test_subagent_cannot_approve():
    for cmd in ['"${CLAUDE_PLUGIN_ROOT}/bin/evisay" gate approve ACME-12 analysis',
                "evisay test approve ACME-T1 --version 1", "evisay kb confirm abc --base-version 1",
                "python -m evisay gate approve ACME-12 x"]:
        d = decide(bash(cmd, **SUB))
        assert not d.allow, cmd
    assert decide(bash("evisay gate approve ACME-12 analysis")).allow  # main session may


def test_review_skip_is_main_session_only_and_reviewer_may_record():
    for cmd in ("evisay test review-skip ACME-T1", 'evisay test review-skip ACME-T1 ACME-T2 --note "skip it"'):
        assert not decide(bash(cmd, **SUB)).allow, cmd
        assert decide(bash(cmd)).allow, cmd  # the main session, on the user's word
    assert decide(bash("evisay test reviewed ACME-T1 --agent-run 1234", **SUB)).allow


def test_anomaly_decisions_are_main_session_only():
    for cmd in ("evisay anomaly dismiss ACME-N1 --note x", "evisay anomaly bug ACME-N1 --bug ACME-B2",
                "evisay anomaly reopen ACME-N1"):
        assert not decide(bash(cmd, **SUB)).allow, cmd
        assert decide(bash(cmd)).allow, cmd
    for cmd in ("evisay anomaly record --file a.json --agent-run 1", "evisay anomaly list", "evisay anomaly show ACME-N1"):
        assert decide(bash(cmd, **SUB)).allow, cmd


def test_tracker_write_needs_no_gate_in_main_and_is_refused_to_evisays_agents(svc, project):
    call = {"tool_name": "mcp__youtrack__add_issue_comment", "tool_input": {"issueId": "ACME-12", "text": "hi"}}
    svc.open_session("ACME", "ACME-12", "A", "analysis")  # a QA session, no tracker_write gate
    assert decide(call, svc).allow
    assert decide({**call, **OUTSIDER}, svc).allow  # the user's own agent writes to its tracker like main
    svc.approve_gate("ACME-12", "tracker_write")
    assert decide(call, svc).allow
    assert not decide({**call, **SUB}, svc).allow  # Evisay's own agents never write to the tracker
    assert not decide(bash("evisay story comment ACME-12 --body-file q.md", **SUB), svc).allow


def test_the_users_own_agent_may_transition_a_story_that_has_a_qa_session_without_the_gate(svc, project):
    call = {"tool_name": "mcp__plugin_atlassian_atlassian__transitionJiraIssue",
            "tool_input": {"issueIdOrKey": "ACME-12"}}
    svc.open_session("ACME", "ACME-12", "A", "analysis")
    assert decide({**call, **OUTSIDER}, svc).allow
    assert decide(call, svc).allow
    assert not decide({**call, **SUB}, svc).allow


def test_tracker_write_gate_reads_only_story_sessions(svc, project):
    """A key whose only session is a pull request review has no story session: the write is not gated (nor is a
    story session's, in main)."""
    call = {"tool_name": "mcp__youtrack__add_issue_comment", "tool_input": {"issueId": "ACME-12", "text": "hi"}}
    svc.open_session("ACME", "ACME-12", "pr", "pr", subject_kind="pr")
    assert decide(call, svc).allow


def _bound(agent_id, agent, item="ACME-12", run_id="r-" + "0" * 34):
    """A binding file, as the hook writes it after `evisay dispatch bind` (no database needed)."""
    agent_bindings.write(agent_id, {"agent_run_id": run_id, "agent": agent, "item": item, "mode": None,
                                    "project": "ACME"})


def test_browser_allowed_for_bound_runner_only():
    click = {"tool_name": "mcp__plugin_playwright_playwright__browser_click", "tool_input": {}}
    assert not decide({**click, **SUB}).allow
    assert not decide(bash("playwright-cli click e12", **SUB)).allow
    _bound("a1", "test-executor")
    assert decide({**click, **SUB}).allow
    assert decide(bash("playwright-cli click e12", **SUB)).allow
    _bound("a2", "test-reviewer")
    assert not decide({**click, "agent_id": "a2", "agent_type": "evisay:test-reviewer"}).allow
    _bound("a3", "explorer")
    assert decide({**click, "agent_id": "a3", "agent_type": "evisay:explorer"}).allow
    assert not decide({**click, "agent_id": "a9", "agent_type": "evisay:explorer"}).allow  # not bound


def test_main_browser_is_unrestricted():
    assert decide({"tool_name": "mcp__playwright__browser_navigate", "tool_input": {"url": "http://x"}}).allow


def test_backend_unavailable_blocks_nothing_in_main():
    """The user's session has no database-checked gate: a tracker write needs no backend."""
    call = {"tool_name": "mcp__youtrack__update_issue", "tool_input": {"issueId": "ACME-12"}}
    assert decide(call, unavailable=True).allow
    assert decide({**call, **OUTSIDER}, unavailable=True).allow
    assert not decide({**call, **SUB}, unavailable=True).allow
    assert decide({"tool_name": "Read", "tool_input": {"file_path": "/tmp/x"}}, unavailable=True).allow
    assert decide({"tool_name": "mcp__playwright__browser_click", "tool_input": {}}, unavailable=True).allow


def test_hook_module_imports_on_py39_syntax():
    root = Path(hooks.__file__).parent
    for name in ("hooks.py", "dispatch.py", "paths.py", "errors.py", "_yaml.py", "__main__.py"):
        ast.parse((root / name).read_text(), feature_version=(3, 9))


def test_hook_cli_exit_codes(tmp_path):
    plugin = Path(hooks.__file__).parent.parent
    env = {"EVISAY_HOME": str(tmp_path), "PATH": "/usr/bin:/bin"}
    allow = subprocess.run([sys.executable, "-m", "evisay", "hook", "pre-tool-use"], cwd=plugin, env=env,
                           input=json.dumps({"tool_name": "Read", "tool_input": {}}), capture_output=True, text=True)
    assert allow.returncode == 0, allow.stderr
    deny = subprocess.run([sys.executable, "-m", "evisay", "hook", "pre-tool-use"], cwd=plugin, env=env,
                          input=json.dumps(bash("evisay gate approve ACME-12 x", **SUB)), capture_output=True, text=True)
    assert deny.returncode == 2 and "[evisay gate]" in deny.stderr


def test_user_prompt_hint():
    assert "orchestrator" in hooks.user_prompt_submit({"prompt": "ACME-12"})
    assert hooks.user_prompt_submit({"prompt": "refactor the parser"}) == ""


def test_policy_ships_inside_the_package():
    # A non-editable install copies only the package; the policy must be inside it.
    import evisay
    pkg = Path(evisay.__file__).resolve().parent
    assert hooks.POLICY_FILE.is_relative_to(pkg) and hooks.POLICY_FILE.is_file()


def test_official_youtrack_mcp_write_tools_are_tracker_writes():
    # Write tools of YouTrack's built-in MCP server (2025.3+), as registered with `claude mcp add ... youtrack`.
    for tool in ("add_issue_comment", "update_issue", "create_issue", "link_issues", "manage_issue_tags",
                 "change_issue_assignee", "add_attachment", "log_work", "update_work_item", "publish_draft_issue"):
        d = decide({"tool_name": f"mcp__youtrack__{tool}", "tool_input": {"issueId": "ACME-12"}, **SUB})
        assert not d.allow, tool
    assert decide({"tool_name": "mcp__youtrack__get_issue", "tool_input": {"issueId": "ACME-12"}, **SUB}).allow


def test_only_the_main_session_creates_bugs():
    assert not decide(bash("evisay bug create --file bug.json", **SUB)).allow
    assert decide(bash("evisay bug create --file bug.json")).allow


def test_subagent_cannot_approve_or_post_artifacts_or_link_bugs():
    for cmd in ("evisay artifact approve ACME-D1 --version 1",
                "evisay artifact posted ACME-D1 --version 1 --file f.md --target o/r#1",
                "evisay artifact import-drafts --dry-run",
                "evisay run bugs r-1 add X-1"):
        assert not decide(bash(cmd, **SUB)).allow, cmd
        assert decide(bash(cmd)).allow, cmd
    assert decide(bash("evisay artifact save --session ACME-W1 --kind note --title T --file f.md", **SUB)).allow


def test_subagent_cannot_post_a_pr_check(monkeypatch):
    monkeypatch.delenv("EVISAY_CI", raising=False)
    for cmd in ("evisay pr post --repo o/r --pr 1 --artifact ACME-D1", "evisay ci publish --repo o/r --pr 1",
                "evisay ci outdated --repo o/r --pr 1", "evisay ci react --repo o/r --comment-id 9 --kind inline",
                "evisay ci cleanup"):
        assert not decide(bash(cmd, **SUB)).allow, cmd
    assert decide(bash("evisay pr post --repo o/r --pr 1 --artifact ACME-D1")).allow  # the main session may
    assert decide(bash("evisay pr discussion --repo o/r --pr 1 --out d.md", **SUB)).allow


def test_ci_main_session_cannot_approve_or_post(monkeypatch):
    monkeypatch.setenv("EVISAY_CI", "1")
    for cmd in ("evisay pr post --repo o/r --pr 1 --artifact ACME-D1", "evisay ci publish --repo o/r --pr 1",
                "gh pr comment 1 --repo o/r --body-file f.md", "evisay artifact posted ACME-D1 --version 1",
                "evisay gate approve ACME-12 analysis", "evisay ci react --repo o/r --comment-id 9 --kind conversation",
                "evisay ci outdated --repo o/r --pr 1"):
        d = decide(bash(cmd))
        assert not d.allow and "profile=main" in d.message, cmd
    assert decide(bash("gh pr view 1 --repo o/r --json title")).allow
    assert decide(bash("evisay artifact save --session ACME-W1 --kind pr_check --title T --file f.md")).allow
    assert not decide(bash("gh pr comment 1 -b hi", **SUB)).allow


def test_ci_claude_cannot_rerun_the_discussion_collector(monkeypatch):
    # the action's own step collects the discussion; Claude must not re-run it with other trust settings
    monkeypatch.setenv("EVISAY_CI", "1")
    for cmd in ("evisay pr discussion --repo o/r --pr 1 --out d.md --authors all",
                "evisay pr discussion --repo o/r --pr 1 --out d.md --on-reply accept"):
        assert not decide(bash(cmd)).allow, cmd
        assert not decide(bash(cmd, **SUB)).allow, cmd
    monkeypatch.delenv("EVISAY_CI")
    assert decide(bash("evisay pr discussion --repo o/r --pr 1 --out d.md")).allow


def test_subagent_import_dry_run_flag_cannot_be_faked_by_redirect_or_heredoc():
    assert decide(bash("evisay import x.evisay --map A=B --dry-run", **SUB)).allow
    for cmd in ("evisay import x.evisay --map A=B > --dry-run", "evisay import x.evisay --map A=B << --dry-run",
                "evisay import x.evisay --map A=B < --dry-run", "evisay import x.evisay --map A=B >--dry-run"):
        assert not decide(bash(cmd, **SUB)).allow, cmd
        assert decide(bash(cmd)).allow, cmd


@pytest.mark.parametrize("tool", ["mcp__plugin_atlassian_atlassian__createConfluenceContent",
                                  "mcp__atlassian__updateConfluenceContent"])
def test_confluence_writes_denied_to_subagents_not_main(tool):
    call = {"tool_name": tool, "tool_input": {"title": "Notes"}}
    assert not decide({**call, **SUB}).allow
    assert decide(call).allow


def test_subagent_denied_set_plan_execution_writes():
    for cmd in ["evisay set add ACME-S1 ACME-T1", "evisay plan create --name X",
                "evisay execution start ACME-P1 --env local", "evisay execution rerun ACME-E1",
                "evisay execution finish ACME-E1", "evisay plan link ACME-P1 ACME-12"]:
        assert not decide(bash(cmd, **SUB)).allow, cmd


def test_subagent_denied_set_plan_rename_main_allowed():
    for cmd in ["evisay set rename ACME-S1 --name X", "evisay plan rename ACME-P1 --name X"]:
        assert not decide(bash(cmd, **SUB)).allow, cmd
        assert decide(bash(cmd)).allow, cmd


def test_subagent_may_read_sets_plans_executions():
    for cmd in ["evisay set show ACME-S1", "evisay plan show ACME-P1", "evisay execution show ACME-E1",
                "evisay set suggest"]:
        assert decide(bash(cmd, **SUB)).allow, cmd


def test_subagent_run_start_needs_execution_or_trial():
    base = "evisay run start ACME-T1 --version 1 --env local"
    assert not decide(bash(base, **SUB)).allow
    assert decide(bash(base + " --execution ACME-E1", **SUB)).allow
    assert decide(bash(base + " --trial", **SUB)).allow


def test_run_start_lookahead_does_not_span_lines():
    cmd = "evisay run start ACME-T1 --version 1 --env local\necho --trial"
    assert not decide(bash(cmd, **SUB)).allow


def test_main_session_may_write_sets():
    for cmd in ["evisay set add ACME-S1 ACME-T1", "evisay execution start ACME-P1 --env local",
                "evisay run start ACME-T1 --version 1 --env local"]:
        assert decide(bash(cmd)).allow, cmd


CLICK = {"tool_name": "mcp__plugin_playwright_playwright__browser_click", "tool_input": {}}
EXECUTOR = {"agent_id": "a4", "agent_type": "evisay:test-executor"}


def test_bound_executor_may_use_browser():
    _bound("a4", "test-executor")
    assert decide({**CLICK, **EXECUTOR}).allow


def test_registered_executor_without_binding_is_unbound():
    assert not decide({**CLICK, **EXECUTOR}).allow
    assert hooks.resolve_profile(EXECUTOR) == "unbound"
    dispatch.write_marker("test-executor", "ACME-12", None)  # an old marker never grants an evisay:* agent
    try:
        assert hooks.resolve_profile(EXECUTOR) == "unbound"
    finally:
        dispatch.clear_marker()


def test_registered_executor_cannot_spawn_agents():
    _bound("a4", "test-executor")
    assert hooks.resolve_profile(EXECUTOR) == "test-executor"
    d = decide({**EXECUTOR, "tool_name": "Agent", "tool_input": {}})
    assert not d.allow and "not available to the test-executor agent" in d.message


def test_fallback_general_purpose_keeps_marker_profile():
    _unbind("a1")  # the legacy marker applies to an agent with no binding
    dispatch.write_marker("explorer", "ACME-12", None)
    try:
        assert decide({**CLICK, **SUB}).allow
        assert not decide({**SUB, "tool_name": "Agent", "tool_input": {}}).allow
    finally:
        dispatch.clear_marker()


def test_subagent_denied_test_marks():
    for cmd in ["evisay test obsolete ACME-T1", "evisay test needs-change ACME-T1 --note x", "evisay test restore ACME-T1"]:
        assert not decide(bash(cmd, **SUB)).allow, cmd
        assert decide(bash(cmd)).allow, cmd


def test_subagent_denied_ui_command_and_local_curl():
    for cmd in ["evisay ui", '"${CLAUDE_PLUGIN_ROOT}/bin/evisay" ui --project ACME', "evisay ui --stop",
                "curl -s http://127.0.0.1:51234/api/projects", "wget localhost:51234/", "nc 127.0.0.1 51234"]:
        assert not decide(bash(cmd, **SUB)).allow, cmd
    assert decide(bash("evisay ui")).allow  # the person's own session may open the UI
    for cmd in ["python -m evisay.ui.server", "python3 -m evisay.ui.server --port 5000", "../.venv/bin/python -m evisay.ui.server"]:
        assert not decide(bash(cmd, **SUB)).allow, cmd
    assert decide(bash("curl -s https://staging.app.local/health", **SUB)).allow
    assert decide(bash("evisay test show ACME-T1", **SUB)).allow


def test_browser_navigation_to_ui_denied_for_all():
    from evisay import paths

    f = paths.ui_state_file()
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"port": 51234, "pid": 1, "control": "x"}))
    nav = "mcp__plugin_playwright_playwright__browser_navigate"
    _bound("a1", "test-executor")  # even the agents allowed a browser
    _bound("a3", "explorer")
    try:
        for who in ({}, SUB, {"agent_id": "a3", "agent_type": "evisay:explorer"}):
            for url in ("http://127.0.0.1:51234/", "http://localhost:51234/login#k", "localhost:51234",
                        "HTTP://LOCALHOST:51234/#/p/ACME/tests"):
                d = decide({"tool_name": nav, "tool_input": {"url": url}, **who})
                assert not d.allow and "the Evisay UI is for the person, not for agents" in d.message, (who, url)
            for cmd in ("playwright-cli open http://127.0.0.1:51234/", "playwright-cli goto localhost:51234/login"):
                d = decide(bash(cmd, **who))
                assert not d.allow and "the Evisay UI is for the person, not for agents" in d.message, (who, cmd)
            assert decide({"tool_name": nav, "tool_input": {"url": "http://127.0.0.1:3000/"}, **who}).allow
            assert decide({"tool_name": nav, "tool_input": {"url": "http://localhost:512345/"}, **who}).allow
            assert decide({"tool_name": nav, "tool_input": {"url": "https://staging.app.local:51234/"}, **who}).allow
        assert decide(bash("playwright-cli open http://127.0.0.1:3000/")).allow
    finally:
        agent_bindings.remove_for_run("r-" + "0" * 34)
    f.unlink()
    assert decide({"tool_name": nav, "tool_input": {"url": "http://127.0.0.1:51234/"}}).allow  # no UI running


def test_subagent_local_app_browsing_allowed_but_not_the_ui():
    _unbind("a1")  # SUB is the legacy-marker test-executor here
    from evisay import paths

    f = paths.ui_state_file()
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"port": 51234, "pid": 1, "control": "x"}))
    dispatch.write_marker("test-executor", "ACME-12", None)
    try:
        assert decide(bash("playwright-cli open http://localhost:3000/", **SUB)).allow
        d = decide(bash("playwright-cli open http://localhost:51234/", **SUB))
        assert not d.allow and "the Evisay UI is for the person, not for agents" in d.message
        d = decide(bash("playwright-cli open http://127.0.0.1:51234/login", **SUB))
        assert not d.allow and "the Evisay UI is for the person, not for agents" in d.message
        assert not decide(bash("curl http://127.0.0.1:5000/", **SUB)).allow
    finally:
        dispatch.clear_marker()



def _ui_running(port=51234):
    from evisay import paths

    f = paths.ui_state_file()
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"port": port, "pid": 1, "control": "x"}))
    return f


REAL_BROWSER_TOOLS = ["mcp__claude-in-chrome__navigate", "mcp__claude-in-chrome__computer",
                      "mcp__claude-in-chrome__javascript_tool", "mcp__claude-in-chrome__tabs_create_mcp",
                      "mcp__computer-use__screenshot", "mcp__remote-devices__computer_click",
                      "mcp__Claude_Browser__navigate", "mcp__remote-devices__Claude_Browser__navigate"]


@pytest.mark.parametrize("tool", REAL_BROWSER_TOOLS)
def test_real_browser_tools_denied_to_subagents(tool):
    assert not decide({"tool_name": tool, "tool_input": {}, **SUB}).allow
    dispatch.write_marker("test-executor", "ACME-12", None)
    try:
        assert not decide({"tool_name": tool, "tool_input": {}, **SUB}).allow
    finally:
        dispatch.clear_marker()
    assert decide({"tool_name": tool, "tool_input": {"url": "https://staging.app.local/"}}).allow  # main may


def test_any_tool_naming_the_ui_url_is_denied_for_all():
    _ui_running()
    calls = [("mcp__claude-in-chrome__navigate", {"url": "http://127.0.0.1:51234/"}),
             ("mcp__claude-in-chrome__javascript_tool", {"text": "location.href = 'http://localhost:51234/#/'"}),
             ("mcp__Claude_Browser__navigate", {"args": {"target": ["http://localhost:51234/login"]}}),
             ("Bash", {"command": "open http://127.0.0.1:51234/"}),
             ("Bash", {"command": "curl -s http://localhost:51234/api/projects"})]
    for who in ({}, SUB):
        for tool, ti in calls:
            d = decide({"tool_name": tool, "tool_input": ti, **who})
            assert not d.allow and "the Evisay UI is for the person, not for agents" in d.message, (who, tool, ti)
    assert decide({"tool_name": "mcp__claude-in-chrome__navigate", "tool_input": {"url": "http://127.0.0.1:3000/"}}).allow


def test_ui_url_spellings_all_denied():
    _ui_running()
    nav = "mcp__plugin_playwright_playwright__browser_navigate"
    for url in ("http://127.1:51234/", "http://127.0.0.1:051234/", "http://2130706433:51234/",
                "http://localhost.:51234/", "http://0x7f000001:51234/", "http://0:51234/", "http://[::1]:51234/",
                "http://app.localhost:51234/", "http://user@127.0.0.1:51234/"):
        d = decide({"tool_name": nav, "tool_input": {"url": url}})
        assert not d.allow, url
    for url in ("http://10.0.0.5:51234/", "https://staging.app.local:51234/", "http://127.0.0.1:5123/"):
        assert decide({"tool_name": nav, "tool_input": {"url": url}}).allow, url


def test_subagent_everyday_commands_mentioning_state_are_allowed():
    _unbind("a1")  # SUB is the legacy-marker test-executor here
    dispatch.write_marker("test-executor", "ACME-12", None)
    try:
        for cmd in ['evisay run evidence 7 ~/.evisay/tmp/7/step-4.png --label "step 4: empty state"',
                    "cd .. && ls ~/.evisay/tmp/run-1", "cat src/locales/ui.json", "git show main:src/locales/ui.json",
                    "playwright-cli -s=x screenshot --filename ~/.evisay/tmp/run-1/step-1.png"]:
            assert decide(bash(cmd, **SUB)).allow, cmd
    finally:
        dispatch.clear_marker()


def test_state_load_only_takes_saved_browser_sessions():
    _unbind("a1")  # SUB is the legacy-marker test-executor here
    from evisay import paths

    state = paths.home() / "state"
    dispatch.write_marker("test-executor", "ACME-12", None)
    try:
        for cmd in ["playwright-cli -s=x state-load ~/.evisay/state/ui.json",
                    f"playwright-cli -s=x state-load {state}/ui.json",
                    f"playwright-cli -s=x state-load {state}/browser/../ui.json",
                    "playwright-cli -s=x state-load ~/.evisay/secrets.yml",
                    "playwright-cli -s=x state-load ~/.evisay/state/browser/x.json$(cat ~/.evisay/state/ui.json)",
                    "playwright-cli -s=x state-load ~/.evisay/state/browser/x.json`cat ~/.evisay/state/ui.json`",
                    "playwright-cli -s=x state-load $HOME/.evisay/state/browser/x.json",
                    "playwright-cli -s=x state-load ~/.evisay/state/browser/${X}.json",
                    f"playwright-cli -s=x state-load {state}/browser/a.json;sort<{state}/browser/ACME/s/m.json",
                    f"playwright-cli -s=x state-load {state}/browser/a.json;jq<{state}/browser/ACME/s/m.json",
                    f"playwright-cli -s=x state-load {state}/browser/a.json&&cat {state}/browser/ACME/s/m.json",
                    f"playwright-cli -s=x state-load {state}/browser/a.json|cat",
                    f"playwright-cli -s=x state-load {state}/browser/a.json>{state}/browser/b.json",
                    f"playwright-cli -s=x state-load {state}/browser/a.json<{state}/browser/b.json",
                    f"playwright-cli -s=x state-load {state}/browser/a.json\ncat {state}/browser/b.json",
                    f"playwright-cli -s=x\ncat {state}/browser/b.json\nplaywright-cli state-load {state}/browser/a.json",
                    f"playwright-cli -s=x state-load '{state}/browser/a.json\"",
                    f"playwright-cli -s=x state-load {state}/browser/a.json\n",
                    f"cat<{state}/browser/b.json;playwright-cli -s=x state-load {state}/browser/a.json",
                    f"playwright-cli -s=x state-load '{state}/browser/a b/../../ui.json'"]:
            assert not decide(bash(cmd, **SUB)).allow, cmd
        for cmd in ["playwright-cli -s=x state-load ~/.evisay/state/browser/ACME/staging/member.json",
                    f"playwright-cli -s=evisay-member state-load {state}/browser/ACME/staging/member.json",
                    f"playwright-cli -s=evisay-member state-load '{state}/browser/ACME/staging/member.json'",
                    f'playwright-cli -s=evisay-member state-load "{state}/browser/ACME/staging/member.json"  ']:
            assert decide(bash(cmd, **SUB)).allow, cmd
    finally:
        dispatch.clear_marker()


def test_percent_encoded_ui_address_denied():
    _ui_running()
    nav = "mcp__plugin_playwright_playwright__browser_navigate"
    for url in ("http://127.0.0.1%3A51234/", "http://%31%32%37.0.0.1:51234/", "http://localhost%253A51234/"):
        assert not decide({"tool_name": nav, "tool_input": {"url": url}}).allow, url


def test_subagent_may_suggest_but_not_manage_areas():
    for cmd in ['evisay area suggest ACME-T1 ACME-A1 --reason "touches it"', 'evisay area propose "Billing"',
                'evisay area suggest ACME-T1 --new "Billing" --reason x', "evisay area suggestions"]:
        assert decide(bash(cmd, **SUB)).allow, cmd
    for cmd in ["evisay area retire ACME-A1 --base-version 1", "evisay area merge ACME-A1 --into ACME-A2 --base-version 1",
                "evisay area accept 1234", "evisay area dismiss 1234", "evisay area revise ACME-A1 --base-version 1",
                "evisay area confirm ACME-A1 --base-version 1", "evisay area policy ACME-A1 --policy all --base-version 1"]:
        assert not decide(bash(cmd, **SUB)).allow, cmd
        assert decide(bash(cmd)).allow, cmd


def test_subagent_denied_test_area_writes():
    for cmd in ["evisay test area-add ACME-T1 ACME-A1", "evisay test area-remove ACME-T1 ACME-A1",
                "evisay test area-move ACME-T1 --from ACME-A1 --to ACME-A2"]:
        assert not decide(bash(cmd, **SUB)).allow, cmd
        assert decide(bash(cmd)).allow, cmd
    assert decide(bash("evisay test areas ACME-T1", **SUB)).allow


# ---------------------------------------------------------------- agent runs: bind, then rules and item come from it

BIND_MSG = "evisay dispatch bind <agent run id>"


def _run(svc, agent="test-executor", item="ACME-12", browser=None):
    return svc.start_agent_run("ACME", agent, item, None, None, browser)


def _bind_cmd(run_id, who):
    return bash(f'"${{CLAUDE_PLUGIN_ROOT}}/bin/evisay" dispatch bind {run_id}', **who)


def test_unbound_evisay_agent_blocked_until_bind():
    _unbind("a1")
    who = {"agent_id": "a1", "agent_type": "evisay:explorer"}
    assert hooks.resolve_profile(who) == "unbound"
    d = decide({**CLICK, **who})
    assert not d.allow and BIND_MSG in d.message
    for tool, ti in (("Read", {"file_path": "/etc/hosts"}), ("Bash", {"command": "ls"})):
        d = decide({"tool_name": tool, "tool_input": ti, **who})
        assert not d.allow and BIND_MSG in d.message, tool


def test_bind_command_binds_and_allows(svc, project):
    run = _run(svc)
    who = {"agent_id": "a1", "agent_type": "evisay:test-executor", "session_id": "claude-s1"}
    d = decide(_bind_cmd(run.id, who), svc)
    assert d.allow, d.message
    row = svc.get_agent_run(run.id)
    assert row.claude_agent_id == "a1" and row.claude_session_id == "claude-s1"
    assert agent_bindings.read("a1")["agent_run_id"] == str(run.id)
    assert hooks.resolve_profile(who) == "test-executor"
    assert decide({**CLICK, **who}, svc).allow
    assert decide(_bind_cmd(run.id, who), svc).allow  # binding again is harmless


def test_two_executors_use_own_items(svc, project):
    import copy

    policy = copy.deepcopy(POLICY)
    policy["profiles"]["test-executor"]["require"] = [
        {"tools": ["mcp__*__gated_write"], "predicate": "gate_present", "gate": "tracker_write",
         "message": "{key} needs tracker_write"}]
    for key in ("ACME-12", "ACME-13"):
        svc.open_session("ACME", key, "A", "analysis")
    r12, r13 = _run(svc, item="ACME-12"), _run(svc, item="ACME-13")
    a1 = {"agent_id": "a1", "agent_type": "evisay:test-executor", "session_id": "s"}
    a2 = {"agent_id": "a2", "agent_type": "evisay:test-executor", "session_id": "s"}
    assert decide(_bind_cmd(r12.id, a1), svc).allow
    assert decide(_bind_cmd(r13.id, a2), svc).allow
    call = {"tool_name": "mcp__x__gated_write", "tool_input": {"text": "no key in here"}}

    def check(who):
        return hooks.pre_tool_use({**call, **who}, policy, lambda: svc)

    d1, d2 = check(a1), check(a2)
    assert not d1.allow and "ACME-12 needs tracker_write" in d1.message
    assert not d2.allow and "ACME-13 needs tracker_write" in d2.message
    svc.approve_gate("ACME-13", "tracker_write")
    assert not check(a1).allow
    assert check(a2).allow


def test_general_purpose_fallback_binds(svc, project):
    run = _run(svc, agent="explorer")
    who = {"agent_id": "g1", "agent_type": "general-purpose", "session_id": "s"}
    assert hooks.resolve_profile(who) == "outsider"  # until it binds
    assert decide({**CLICK, **who}, svc).allow  # the user's own agent may use the browser
    assert decide(_bind_cmd(run.id, who), svc).allow
    assert hooks.resolve_profile(who) == "explorer"
    assert decide({**CLICK, **who}, svc).allow


def test_bind_wrong_agent_type_denied(svc, project):
    run = _run(svc, agent="tech-analyst")
    for i, agent_type in enumerate(("evisay:explorer", "explorer", "evisay:test-executor", "Explore")):
        who = {"agent_id": f"x{i}", "agent_type": agent_type, "session_id": "s"}
        d = decide(_bind_cmd(run.id, who), svc)
        assert not d.allow, agent_type
        assert agent_bindings.read(f"x{i}") is None
    assert "this agent run belongs to tech-analyst" in decide(
        _bind_cmd(run.id, {"agent_id": "x0", "agent_type": "evisay:explorer"}), svc).message
    assert svc.get_agent_run(run.id).claude_agent_id is None
    assert decide(_bind_cmd(run.id, {"agent_id": "t1", "agent_type": "evisay:tech-analyst"}), svc).allow


def test_bind_conflicts_and_finished_runs_denied(svc, project):
    run = _run(svc)
    assert decide(_bind_cmd(run.id, {"agent_id": "a1", "agent_type": "evisay:test-executor"}), svc).allow
    d = decide(_bind_cmd(run.id, {"agent_id": "a2", "agent_type": "evisay:test-executor"}), svc)
    assert not d.allow and "already bound" in d.message
    assert agent_bindings.read("a2") is None
    done = _run(svc)
    svc.finish_agent_run(done.id, "done")
    d = decide(_bind_cmd(done.id, {"agent_id": "a3", "agent_type": "evisay:test-executor"}), svc)
    assert not d.allow and "not running" in d.message
    d = decide(_bind_cmd("0" * 8 + "-0000-0000-0000-" + "0" * 12, {"agent_id": "a4", "agent_type": "evisay:explorer"}),
               svc)
    assert not d.allow


def test_bind_then_rest_of_command_still_checked(svc, project):
    run = _run(svc, agent="test-reviewer")
    who = {"agent_id": "r1", "agent_type": "evisay:test-reviewer"}
    d = decide(bash(f"evisay dispatch bind {run.id} && playwright-cli open https://x.test/", **who), svc)
    assert not d.allow and "profile=test-reviewer" in d.message


def test_unrelated_subagent_not_blocked():
    who = {"agent_id": "e1", "agent_type": "Explore"}
    assert hooks.resolve_profile(who) == "outsider"
    assert decide({"tool_name": "Read", "tool_input": {"file_path": "/etc/hosts"}, **who}).allow
    assert decide(bash("ls -la", **who)).allow
    assert decide({**CLICK, **who}).allow  # the browser too (the Evisay UI's address stays refused)
    d = decide(bash("playwright-cli state-save /tmp/s.json", **who))
    assert not d.allow and "outsider" in d.message and BIND_MSG not in d.message  # saved sessions stay guarded


def test_the_profile_of_the_user_s_own_agent_and_of_evisays_agents():
    """A subagent with no binding whose type does not start with evisay: is the user's own (outsider); an evisay:*
    agent that has not bound yet is held (unbound); a binding for an unknown agent name is Evisay's (subagent-unknown)."""
    assert hooks._subagent({"agent_id": "x", "agent_type": "general-purpose"}) == ("outsider", None)
    assert hooks._subagent({"agent_id": "x", "agent_type": "evisay:explorer"}) == ("unbound", None)
    assert hooks._subagent({}) == ("main", None)
    assert hooks._subagent(SUB)[0] == "subagent-unknown"  # bound by the autouse fixture
    _bound("x", "explorer")
    assert hooks._subagent({"agent_id": "x", "agent_type": "evisay:explorer"})[0] == "explorer"


def test_the_outsider_keeps_evisays_own_approvals_and_secrets_guarded():
    cmds = ["evisay gate approve ACME-1 tracker_write", "evisay secret set jira-token",
            "cat ~/.evisay/secrets.yml", "evisay credential add acme staging"]
    for cmd in cmds:
        assert not decide(bash(cmd, **OUTSIDER)).allow, cmd
        assert not decide(bash(cmd, **SUB)).allow, cmd
    assert decide(bash("evisay gate approve ACME-1 tracker_write")).allow  # the user's session may approve


def test_the_outsider_is_not_held_to_evisays_agent_rules(svc, project):
    """Not denied what Evisay's own agents are: python -c, sh -c and psql, nor a tracker write on a QA session."""
    for cmd in ('python -c "print(1)"', 'sh -c "echo 1"', "psql -c 'select 1'"):
        assert decide(bash(cmd, **OUTSIDER)).allow, cmd
    call = {"tool_name": "mcp__plugin_atlassian_atlassian__transitionJiraIssue",
            "tool_input": {"issueIdOrKey": "ACME-12"}}
    svc.open_session("ACME", "ACME-12", "A", "analysis")  # a QA session without the tracker_write gate
    assert decide({**call, **OUTSIDER}, svc).allow
    assert not decide({**call, **SUB}, svc).allow


def test_legacy_marker_still_honoured_once():
    who = {"agent_id": "g1", "agent_type": "general-purpose"}
    dispatch.write_marker("test-executor", "ACME-12", None)
    try:
        assert hooks.resolve_profile(who) == "test-executor"
        assert decide({**CLICK, **who}).allow
        _bound("g1", "explorer")  # a binding wins over the marker
        assert hooks.resolve_profile(who) == "explorer"
    finally:
        dispatch.clear_marker()


def test_bind_db_down_fails_closed():
    _unbind("a1")
    who = {"agent_id": "a1", "agent_type": "evisay:test-executor"}
    d = decide(_bind_cmd("12345678-1234-1234-1234-123456789abc", who), unavailable=True)
    assert not d.allow and "Evisay's database is unavailable" in d.message
    assert agent_bindings.read("a1") is None
    d = decide({**CLICK, **who}, unavailable=True)
    assert not d.allow and BIND_MSG in d.message
    assert hooks.resolve_profile(who) == "unbound"


def test_subagent_still_cannot_dispatch_start():
    for who in (SUB, {"agent_id": "a1", "agent_type": "Explore"}):
        for cmd in ("evisay dispatch start test-executor ACME-12", '"${CLAUDE_PLUGIN_ROOT}/bin/evisay" dispatch done x',
                    "evisay dispatch abort 1234", "evisay session init ACME-12", "evisay session close ACME-W1"):
            d = decide(bash(cmd, **who))
            assert not d.allow and "reserved for the main session" in d.message, (who, cmd)
    _bound("a5", "test-executor")
    d = decide(bash("evisay dispatch start explorer ACME-12", agent_id="a5", agent_type="evisay:test-executor"))
    assert not d.allow and "reserved for the main session" in d.message


def test_subagents_cannot_touch_binding_files():
    from evisay import paths

    _bound("a1", "test-executor")
    f = next(paths.agent_bindings_dir().glob("*.json"))
    who = {"agent_id": "a1", "agent_type": "evisay:test-executor"}
    for tool, ti in (("Read", {"file_path": str(f)}), ("Write", {"file_path": str(f), "content": "{}"}),
                     ("Grep", {"path": str(paths.agent_bindings_dir())})):
        assert not decide({"tool_name": tool, "tool_input": ti, **who}).allow, tool
    for cmd in (f"echo '{{}}' > {f}", "cat ~/.evisay/state/agents/x.json", "ls $EVISAY_HOME/state/agents"):
        assert not decide(bash(cmd, **who)).allow, cmd


def test_session_start_imports_legacy_marker(svc, project, monkeypatch):
    import os
    import time

    from evisay import config, paths

    config.set_value("active_project", "ACME")
    dispatch.write_marker("test-executor", "ACME-12", "regression")
    hooks.import_legacy_marker(lambda: svc)
    runs = svc.list_agent_runs("ACME")
    assert len(runs) == 1 and runs[0].agent == "test-executor" and runs[0].item == "ACME-12"
    assert runs[0].session_key is None and runs[0].status == "running"
    assert paths.marker_file().is_file()
    hooks.import_legacy_marker(lambda: svc)  # once only
    assert len(svc.list_agent_runs("ACME")) == 1
    svc.finish_agent_run(runs[0].id, "done")
    hooks.import_legacy_marker(lambda: svc)  # its run is done: the marker goes
    assert not paths.marker_file().exists()

    dispatch.write_marker("explorer", "ACME-13", None)
    old = time.time() - (dispatch.MAX_AGE_HOURS + 1) * 3600
    os.utime(paths.marker_file(), (old, old))
    hooks.import_legacy_marker(lambda: svc)
    assert not paths.marker_file().exists()
    assert len(svc.list_agent_runs("ACME", None)) == 1


def test_legacy_marker_import_never_raises():
    from evisay import config, paths

    config.set_value("active_project", "ACME")
    dispatch.write_marker("test-executor", "ACME-12", None)

    def down():
        raise Unavailable("local database could not start")

    hooks.import_legacy_marker(down)
    assert paths.marker_file().is_file()  # kept: it still serves the running agent
    paths.marker_file().write_text("{not json")
    hooks.import_legacy_marker(down)


def test_finishing_the_imported_run_clears_the_marker():
    dispatch.write_marker("test-executor", "ACME-12", None)
    from evisay import paths

    data = json.loads(paths.marker_file().read_text())
    paths.marker_file().write_text(json.dumps({**data, "agent_run_id": "run-1"}))
    assert dispatch.clear_marker_for_run("run-2") is False and paths.marker_file().is_file()
    assert dispatch.clear_marker_for_run("run-1") is True and not paths.marker_file().exists()


def test_dispatch_done_on_imported_run_clears_the_marker(svc, project, run_cli):
    from evisay import config, paths

    config.set_value("active_project", "ACME")
    dispatch.write_marker("test-executor", "ACME-12", None)
    hooks.import_legacy_marker(lambda: svc)
    assert paths.marker_file().is_file()
    assert run_cli("dispatch", "done", "test-executor", "ACME-12")["agent_run"]["status"] == "done"
    assert not paths.marker_file().exists()


def test_subagent_denied_secret_forget_credential_add_evidence_attach():
    for cmd in ["evisay secret forget acme.password", "evisay secret set acme.password",
                "evisay credential add acme --type login", "evisay credential remove acme",
                "evisay evidence attach run1 ~/.evisay/tmp/run1/step-01.png"]:
        assert not decide(bash(cmd, **SUB)).allow, cmd
        assert decide(bash(cmd)).allow, cmd


FILL = "evisay secret fill acme --field password --target e5 --session evisay-1a2b3c4d"
ENV = "evisay secret env acme-api -- curl -s https://example.test/health"


def test_secret_fill_only_for_browser_profiles_and_env_main_only():
    for cmd in ["evisay secret status acme", "evisay credential list", "evisay evidence sweep"]:
        assert decide(bash(cmd, **SUB)).allow, cmd
    assert decide(bash(FILL)).allow and decide(bash(ENV)).allow  # the main session may use both
    for i, (agent, atype, fill_ok) in enumerate([
            ("test-executor", "evisay:test-executor", True), ("explorer", "evisay:explorer", True),
            ("tech-analyst", "evisay:tech-analyst", False), ("test-reviewer", "evisay:test-reviewer", False),
            ("analyst", "evisay:feature-analyst", False), ("designer", "evisay:test-designer", False)]):
        who = {"agent_id": f"s{i}", "agent_type": atype}
        _bound(who["agent_id"], agent)
        assert decide(bash(FILL, **who)).allow is fill_ok, agent
        assert not decide(bash(ENV, **who)).allow, agent
        assert not decide(bash('evisay secret env acme -- sh -c "echo hi"', **who)).allow, agent
    assert not decide(bash(FILL, **SUB)).allow and not decide(bash(ENV, **SUB)).allow  # unbound / unknown agents


def test_run_void_is_main_session_only():
    cmd = 'evisay run void 1f2e --reason "wrong data" --replaced-by 3a4b'
    assert not decide(bash(cmd, **SUB)).allow
    assert decide(bash(cmd)).allow


def test_origin_set_by_user_main_session_only():
    cmd = 'evisay test origin ACME-T4 --session ACME-W3'
    assert not decide(bash(cmd, **SUB)).allow
    assert decide(bash(cmd)).allow


def test_subagent_may_revise_knowledge():
    assert decide(bash("evisay kb revise X --base-version 2 --body-file f", **SUB)).allow


def test_subagent_cannot_decide_knowledge():
    for cmd in ["evisay kb accept X --version 3", "evisay kb reject X --version 3 --reason r",
                "evisay kb confirm X --base-version 2", "evisay kb dispute X --base-version 2",
                "evisay kb activate X --version 3"]:
        assert not decide(bash(cmd, **SUB)).allow, cmd
        assert decide(bash(cmd)).allow, cmd


def test_subagent_may_log_phase():
    for cmd in ["evisay session phase ACME-12 exploration --step 'survey' --agent-run r-sub",
                "evisay session phase ACME-12 exploration --done --agent-run r-sub"]:
        assert decide(bash(cmd, **SUB)).allow, cmd  # SUB is bound to run r-sub: it must pass it
    assert decide(bash("evisay session phase ACME-12 exploration --done", **OUTSIDER)).allow
    assert not decide(bash("evisay session close ACME-12", **SUB)).allow


# --- the phase rail -----------------------------------------------------------------------------------------------
RAIL = [("evisay test draft ACME-12 --file t.json", "test_design"), ("evisay test revise ACME-T1 --base-version 1", "test_design"),
        ("evisay kb propose --file k.json", "knowledge"), ("evisay kb revise abc --base-version 1", "knowledge"),
        ("evisay run start ACME-T1 --version 1", "execution"), ("evisay bug draft ACME-12", "triage"),
        ('"${CLAUDE_PLUGIN_ROOT}/bin/evisay" bug create ACME-12 --file b.md', "triage"),
        ("evisay source add --kind code --path /x", "tech_analysis"),
        ("evisay artifact save --session ACME-12 --kind analysis --file a.md", "analysis"),
        ("evisay artifact save --session ACME-12 --kind grooming --file a.md", "grooming"),
        ("evisay artifact save --session ACME-12 --kind review --file a.md", "test_review"),
        ("evisay artifact save --session ACME-12 --kind exploration_report --file a.md", "exploration")]


@pytest.mark.parametrize("cmd,phase", RAIL)
def test_implicit_phase_mapping(cmd, phase):
    assert hooks.implicit_phase(cmd) == phase


def test_implicit_phase_unmapped():
    for cmd in ["evisay kb list", "evisay artifact save --kind note --file a.md","evisay test list"]:
        assert hooks.implicit_phase(cmd) is None, cmd


def test_implicit_phase_commands_exist():
    out = subprocess.run([sys.executable, "-m", "evisay", "--help-json"], capture_output=True, text=True,
                         cwd=Path(hooks.__file__).resolve().parents[1]).stdout
    commands = json.loads(out)["commands"]
    for cmd, _ in RAIL:
        words = cmd.split("evisay", 1)[1].lstrip("\"'").split()
        assert " ".join(words[:2]) in commands, cmd


def _phases(db):
    with db.connect() as conn:
        return conn.execute("select phase, agent_run_id from session_events where kind = 'phase'").fetchall()


def test_phase_rail_logs_once(svc, project, db):
    svc.open_session("ACME", "ACME-12", "A", "analysis")
    for _ in range(2):
        assert decide(bash("evisay test draft ACME-12 --file t.json"), svc).allow
    rows = _phases(db)
    assert [r["phase"] for r in rows] == ["test_design"]


def test_phase_rail_fails_open(svc, project, db):
    assert decide(bash("evisay test draft ACME-12 --file t.json"), unavailable=True).allow
    assert decide(bash("evisay test draft ACME-12 --file t.json"), svc).allow  # no session for the key
    assert decide(bash("evisay test draft --file t.json"), svc).allow  # no key at all
    assert _phases(db) == []


def test_phase_rail_subagent_uses_binding(svc, project, db):
    sess = svc.open_session("ACME", "ACME-12", "A", "analysis")
    run = svc.start_agent_run("ACME", "explorer", "ACME-12", "story", sess.key, None)
    _bound("a7", "explorer", run_id=str(run.id))
    d = decide(bash("evisay kb propose --file k.json", agent_id="a7", agent_type="evisay:explorer"), svc)
    assert d.allow
    (row,) = _phases(db)
    assert row["phase"] == "knowledge" and str(row["agent_run_id"]) == str(run.id)


def test_implicit_phase_command_position_only():
    for cmd in ['echo "evisay test draft"', 'git commit -m "evisay run start x"', "echo evisay kb propose"]:
        assert hooks.implicit_phase(cmd) is None, cmd
    for cmd in ['"${CLAUDE_PLUGIN_ROOT}/bin/evisay" test draft ACME-12 --file t.json', "cd x && evisay run start T --version 1",
                "./bin/evisay kb propose --file k.json", "ls; evisay bug draft ACME-12", "(evisay test revise T --base-version 1)"]:
        assert hooks.implicit_phase(cmd), cmd


def test_phase_rail_bound_agent_logs_on_its_own_item(svc, project, db):
    own = svc.open_session("ACME", "ACME-12", "A", "analysis")
    svc.open_session("ACME", "ACME-99", "B", "analysis")
    run = svc.start_agent_run("ACME", "explorer", "ACME-12", "story", own.key, None)
    _bound("a8", "explorer", run_id=str(run.id))
    cmd = "evisay kb propose --file k.json  # mentions ACME-99"
    assert decide(bash(cmd, agent_id="a8", agent_type="evisay:explorer"), svc).allow
    with db.connect() as conn:
        (row,) = conn.execute("select s.subject_ref as key from session_events e join sessions s on s.id = e.session_id "
                              "where e.kind = 'phase'").fetchall()
    assert row["key"] == "ACME-12"


def test_phase_rail_reuses_gate_backend(svc, project, db):
    import copy

    svc.open_session("ACME", "ACME-12", "A", "analysis")
    policy = copy.deepcopy(POLICY)  # a gated Bash command that also maps to a phase: gate every main Bash call
    policy["profiles"]["main"]["require"] = [
        {"tools": ["Bash"], "predicate": "gate_present", "gate": "tracker_write", "message": "{key} needs tracker_write"}]
    svc.approve_gate("ACME-12", "tracker_write")
    gate_calls, rail_calls = [], []

    def gate():
        gate_calls.append(1)
        return svc

    def rail():
        rail_calls.append(1)
        return svc
    assert hooks.pre_tool_use(bash("evisay test draft ACME-12 --file t.json"), policy, gate, rail).allow
    assert gate_calls == [1] and rail_calls == []  # the rail used the gate's backend: no second factory call
    assert [r["phase"] for r in _phases(db)] == ["test_design"]


def test_rail_database_has_a_time_budget(db):
    from evisay.storage.db import Database

    budgeted = Database(db.uri, None, budget_ms=1500)
    with budgeted.connect() as conn:
        assert conn.execute("show statement_timeout").fetchone()["statement_timeout"] == "1500ms"
        assert conn.execute("show lock_timeout").fetchone()["lock_timeout"] == "1500ms"
    with db.connect() as conn:  # the default for every other caller is untouched
        assert conn.execute("show statement_timeout").fetchone()["statement_timeout"] == "0"


def test_rail_connect_timeout_passed(monkeypatch):
    import psycopg
    from evisay.errors import Unavailable
    from evisay.storage.db import Database

    seen = {}

    def fake(uri, **kw):
        seen.update(kw)
        raise psycopg.OperationalError("down")
    monkeypatch.setattr(psycopg, "connect", fake)
    with pytest.raises(Unavailable):
        with Database("postgresql://x@10.255.255.1/d", None, budget_ms=2000).connect():
            pass
    assert seen["connect_timeout"] == 2
    seen.clear()
    with pytest.raises(Unavailable):
        with Database("postgresql://x@10.255.255.1/d").connect():
            pass
    assert "connect_timeout" not in seen


def test_budgeted_open_never_migrates(monkeypatch):
    from evisay.storage import migrate
    from evisay.storage.db import Database

    monkeypatch.setattr(migrate, "apply", lambda db, upto=None: pytest.fail("a budgeted open must not migrate"))
    db = Database.open({"database_url": "postgresql://x@127.0.0.1:1/d"}, budget_ms=2000)
    assert db.budget_ms == 2000


def test_budgeted_open_neither_starts_the_server_nor_waits_on_its_lock(tmp_path, monkeypatch):
    import fcntl
    import time

    import pgserver
    from evisay import paths
    from evisay.errors import Unavailable
    from evisay.storage.db import Database

    pg = tmp_path / "pg"
    monkeypatch.setattr(paths, "pg_dir", lambda: pg)
    monkeypatch.setattr(pgserver, "get_server", lambda *a, **k: pytest.fail("a budgeted open must not start the server"))
    with open(tmp_path / "pg.lock", "w") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        t = time.monotonic()
        with pytest.raises(Unavailable):
            Database.open({}, budget_ms=2000)
        assert time.monotonic() - t < 1


def test_budgeted_open_attaches_to_a_running_local_server(db, pg_data, monkeypatch):
    from evisay import paths
    from evisay.storage.db import Database

    monkeypatch.setattr(paths, "pg_dir", lambda: pg_data)
    rail = Database.open({}, budget_ms=2000)
    with rail.connect() as conn:
        assert conn.execute("select 1 as one").fetchone()["one"] == 1
        assert conn.execute("show statement_timeout").fetchone()["statement_timeout"] == "2s"


def test_phase_rail_end_to_end_with_the_real_rail_backend(svc, project, db, pg_data, monkeypatch):
    from evisay import paths

    monkeypatch.setattr(paths, "pg_dir", lambda: pg_data)
    svc.open_session("ACME", "ACME-12", "A", "analysis")
    for _ in range(2):
        d = hooks.pre_tool_use(bash("evisay test draft ACME-12 --file t.json"), POLICY, lambda: svc, hooks._rail_backend)
        assert d.allow
    assert [r["phase"] for r in _phases(db)] == ["test_design"]


EXEC = {"agent_id": "ae1", "agent_type": "evisay:test-executor"}


def test_only_the_bound_executor_may_record_observed_flag():
    _bound("ae1", "test-executor")
    ok = "evisay flag set new-sharing on --env staging --observed-run 3f2a --agent-run r1 --note seen"
    assert decide(bash(ok, **EXEC)).allow
    for cmd in ["evisay flag set new-sharing on --env staging", "evisay flag set x off --env prod && echo --observed-run"]:
        assert not decide(bash(cmd, **EXEC)).allow, cmd  # declared states stay with the user
    assert decide(bash("evisay flag set new-sharing on --env staging")).allow  # main may declare
    assert decide(bash("evisay flag list", **EXEC)).allow


@pytest.mark.parametrize("agent", ["tech-analyst", "test-reviewer", "explorer", "analyst", "designer"])
def test_other_agents_cannot_set_flags(agent):
    aid = "af-" + agent
    _bound(aid, agent)
    for cmd in ["evisay flag set x on --env prod --observed-run 3f2a9c", '"${CLAUDE_PLUGIN_ROOT}/bin/evisay" flag set x on --env prod']:
        assert not decide(bash(cmd, agent_id=aid, agent_type="evisay:" + agent)).allow, (agent, cmd)
    assert decide(bash("evisay flag list", agent_id=aid, agent_type="evisay:" + agent)).allow


def test_unknown_subagent_cannot_set_flags():
    assert not decide(bash("evisay flag set x on --observed-run 3f2a9c", **SUB)).allow
    assert decide(bash("evisay flag list", **SUB)).allow


def test_executor_observed_run_needs_a_value():
    _bound("ae1", "test-executor")
    for cmd in ['evisay flag set x on --env prod --note "--observed-run"', "evisay flag set x on --env prod --observed-run"]:
        assert not decide(bash(cmd, **EXEC)).allow, cmd
    assert decide(bash("evisay flag set x on --observed-run=3f2a9c", **EXEC)).allow


def test_bound_agent_must_pass_agent_run_to_log_a_phase():
    _bound("ap1", "explorer", run_id="r-phase-1")
    ex = {"agent_id": "ap1", "agent_type": "evisay:explorer"}
    d = decide(bash("evisay session phase ACME-12 exploration --step survey", **ex))
    assert not d.allow and "--agent-run r-phase-1" in d.message
    assert decide(bash("evisay session phase ACME-12 exploration --agent-run r-phase-1", **ex)).allow
    assert decide(bash("evisay session phase ACME-12 exploration")).allow  # the main session logs as itself
    assert decide(bash("evisay session phase ACME-12 exploration", **OUTSIDER)).allow  # the user's own agent is not bound


def test_subagent_may_add_and_sync_evidence():
    assert decide(bash("evisay evidence add s.png --label x", **SUB)).allow
    assert decide(bash("evisay evidence sync", **SUB)).allow
    assert not decide(bash("evisay evidence attach RUN s.png", **SUB)).allow


def test_subagent_denied_db_use_backup_restore():
    for cmd in ["evisay db use remote --url x", "evisay backup --all --out f.evisay", "evisay restore f.evisay"]:
        assert not decide(bash(cmd, **SUB)).allow, cmd
        assert decide(bash(cmd)).allow, cmd
    assert decide(bash("evisay db status", **SUB)).allow


def test_status_line_shows_mode(svc, project, monkeypatch):
    from evisay import config

    monkeypatch.setattr(hooks, "_default_backend", lambda: svc)
    assert hooks._status_line().endswith("database ok (local)")
    cfg = config.load()
    cfg["database_url"] = "postgresql://qa:s3cret@127.0.0.1:5544/evisay"
    monkeypatch.setattr(config, "load", lambda: cfg)
    line = hooks._status_line()
    assert "database ok (remote 127.0.0.1:5544)" in line and "s3cret" not in line and "qa@" not in line


def test_test_reviewer_cannot_propose_or_revise_but_may_open_questions():
    _bound("tr1", "test-reviewer")
    _bound("ta1", "tech-analyst")
    rev = dict(agent_id="tr1", agent_type="evisay:test-reviewer")
    for cmd in ("evisay kb propose domain_rule T --body-file x", "evisay kb revise ITEM --base-version 1 --title t",
                '"${CLAUDE_PLUGIN_ROOT}/bin/evisay" kb propose x'):
        assert not decide(bash(cmd, **rev)).allow, cmd
    for cmd in ("evisay mark list", "evisay mark show M1", "evisay question list", "evisay kb list",
                "evisay mark relabel M1 --contradiction --reason-file r.txt",
                'evisay question open "why?" --agent-run 1', '"${CLAUDE_PLUGIN_ROOT}/bin/evisay" question open x'):
        assert decide(bash(cmd, **rev)).allow, cmd
    # other agents are unchanged
    assert decide(bash("evisay question open x", agent_id="ta1", agent_type="evisay:tech-analyst")).allow


def test_session_start_reminds_pending_undo():
    import json
    from datetime import datetime, timedelta, timezone

    from evisay import paths

    assert hooks.checkin_reminders() == []
    f = paths.home() / "state" / "env-checkins.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc)
    f.write_text(json.dumps({"ACME": {
        "dev1": {"at": now.isoformat(), "done": ["vpn", "reserve"],
                 "open_undo": [{"id": "reserve", "undo": "Remove your reservation."}]},
        "qa": {"at": (now - timedelta(hours=13)).isoformat(), "done": ["x"], "open_undo": [{"id": "x", "undo": "Undo x."}]},
        "dev2": {"at": now.isoformat(), "done": ["vpn"], "open_undo": []}}}))
    lines = hooks.checkin_reminders()
    assert len(lines) == 2
    dev1 = next(line for line in lines if "dev1 (ACME)" in line)
    assert "reserve" in dev1 and "Remove your reservation." in dev1 and "(stale)" not in dev1
    assert "(stale)" in next(line for line in lines if "qa (ACME)" in line)
    f.write_text("{not json")
    assert hooks.checkin_reminders() == []


def test_subagent_cannot_check_in_or_change_env_rules():
    for cmd in ["evisay env checkin dev1 --done reserve", "evisay env checkout dev1 --undone reserve",
                "evisay env rule-add dev1 --id x --when before --do x --local",
                "evisay env rule-remove dev1 reserve --base-version 3",
                "cat ~/.evisay/state/env-checkins.json", "echo '{}' > ~/.evisay/state/env-checkins.json"]:
        assert not decide(bash(cmd, **SUB)).allow, cmd
        assert decide(bash(cmd)).allow, cmd
    for cmd in ["evisay env rules dev1 --kind run", "evisay env status"]:
        assert decide(bash(cmd, **SUB)).allow, cmd


@pytest.mark.parametrize("code", ["evisay secret code editor", "evisay secret name editor --field password"])
def test_secret_code_and_name_only_for_browser_profiles(code):
    assert decide(bash(code)).allow
    for i, (agent, atype, ok) in enumerate([
            ("test-executor", "evisay:test-executor", True), ("explorer", "evisay:explorer", True),
            ("tech-analyst", "evisay:tech-analyst", False), ("test-reviewer", "evisay:test-reviewer", False),
            ("analyst", "evisay:feature-analyst", False), ("designer", "evisay:test-designer", False)]):
        who = {"agent_id": f"c{i}", "agent_type": atype}
        _bound(who["agent_id"], agent)
        assert decide(bash(code, **who)).allow is ok, agent


def test_capture_totp_is_main_session_only():
    for cmd in ["evisay secret capture-totp editor --session evisay-1a2b", "evisay secret capture-totp editor --from-text x"]:
        assert decide(bash(cmd)).allow, cmd
        assert not decide(bash(cmd, **SUB)).allow, cmd
        for i, (agent, atype) in enumerate([("test-executor", "evisay:test-executor"), ("explorer", "evisay:explorer")]):
            who = {"agent_id": f"t{i}", "agent_type": atype}
            _bound(who["agent_id"], agent)
            assert not decide(bash(cmd, **who)).allow, (cmd, agent)


def test_subagent_may_open_browser_not_change_machines():
    for cmd in ["evisay browser open --session evisay-1 --env dev1 --app client", "evisay browser close --session evisay-1"]:
        assert decide(bash(cmd, **SUB)).allow, cmd
    for cmd in ["evisay machine start pw", "evisay machine stop pw", "evisay machine use vm --env dev1 --app web",
                "evisay machine add vm --kind cdp --endpoint http://x:9222", "evisay machine remove vm"]:
        assert decide(bash(cmd)).allow, cmd
        assert not decide(bash(cmd, **SUB)).allow, cmd


def test_subagent_cannot_change_app_addresses():
    cmd = "evisay env app-set dev1 client --build /tmp/evil --base-version 4"
    assert decide(bash(cmd)).allow
    assert not decide(bash(cmd, **SUB)).allow


PEEKABOO_CORE = ["see", "click", "type", "press", "menu", "inspect_ui", "verify_state", "image", "dialog", "set_value",
                 "action", "scroll", "drag", "select_text", "capture", "sleep", "permissions"]
PEEKABOO_RISKY = ["agent", "browser", "analyze", "clipboard", "paste", "space", "app", "window", "dock"]


def _pk(name, **who):
    return {"tool_name": f"mcp__peekaboo__{name}", "tool_input": {"app_target": "Acme Notes"}, **who}


def test_main_session_may_use_peekaboo():
    for name in PEEKABOO_CORE + PEEKABOO_RISKY:
        assert decide(_pk(name)).allow, name


def test_peekaboo_core_tools_only_for_executor_and_explorer():
    for i, (agent, atype, ok) in enumerate([
            ("test-executor", "evisay:test-executor", True), ("explorer", "evisay:explorer", True),
            ("tech-analyst", "evisay:tech-analyst", False), ("test-reviewer", "evisay:test-reviewer", False),
            ("analyst", "evisay:feature-analyst", False), ("designer", "evisay:test-designer", False)]):
        who = {"agent_id": f"pk{i}", "agent_type": atype}
        _bound(who["agent_id"], agent)
        for name in PEEKABOO_CORE:
            assert decide(_pk(name, **who)).allow is ok, (agent, name)
    assert not decide(_pk("see", **SUB)).allow


def test_peekaboo_risky_tools_never_for_subagents():
    for i, (agent, atype) in enumerate([("test-executor", "evisay:test-executor"), ("explorer", "evisay:explorer")]):
        who = {"agent_id": f"pr{i}", "agent_type": atype}
        _bound(who["agent_id"], agent)
        for name in PEEKABOO_RISKY:
            assert not decide(_pk(name, **who)).allow, (agent, name)
            assert not decide({**_pk(name, **who), "tool_name": f"mcp__plugin_x_peekaboo__{name}"}).allow, name


def test_subagents_cannot_run_the_peekaboo_cli():
    who = {"agent_id": "pc1", "agent_type": "evisay:test-executor"}
    _bound(who["agent_id"], "test-executor")
    for cmd in ["peekaboo agent 'delete my files'", "peekaboo clipboard --action get", "/opt/homebrew/bin/peekaboo see",
                'bash -c "peekaboo agent x"', "`Peekaboo see`", "npx -y @steipete/peekaboo see",
                "osascript -e 'tell application \"System Events\" to keystroke \"x\"'", "sh -c 'echo hi'",
                "zsh -c 'ls'", "eval \"$CMD\""]:
        assert not decide(bash(cmd, **who)).allow, cmd
        assert decide(bash(cmd)).allow, cmd
    assert decide(bash("evisay browser open --session s-notes --env dev1 --app notes", **who)).allow


WINDOWS_CORE = ["windows_list_windows", "windows_snapshot", "windows_click", "windows_type", "windows_fill",
                "windows_get_text", "windows_send_keys", "windows_focus", "windows_screenshot", "windows_batch",
                "windows_wait_for"]
WINDOWS_RISKY = ["windows_launch", "windows_close"]


def _win(name, server="flaui", **who):
    return {"tool_name": f"mcp__{server}__{name}", "tool_input": {"handle": "w1"}, **who}


def test_main_session_unaffected_by_windows_gates():
    for name in WINDOWS_CORE + WINDOWS_RISKY:
        assert decide(_win(name)).allow, name


def test_windows_tools_denied_for_reviewer_analyst_designer():
    for i, (agent, atype, ok) in enumerate([
            ("test-executor", "evisay:test-executor", True), ("explorer", "evisay:explorer", True),
            ("tech-analyst", "evisay:tech-analyst", False), ("test-reviewer", "evisay:test-reviewer", False),
            ("analyst", "evisay:feature-analyst", False), ("designer", "evisay:test-designer", False)]):
        who = {"agent_id": f"wn{i}", "agent_type": atype}
        _bound(who["agent_id"], agent)
        for name in WINDOWS_CORE:
            assert decide(_win(name, **who)).allow is ok, (agent, name)
    assert not decide(_win("windows_snapshot", **SUB)).allow


def test_windows_snapshot_fill_allowed_for_executor_explorer_under_any_server_name():
    who = {"agent_id": "wa1", "agent_type": "evisay:test-executor"}
    _bound(who["agent_id"], "test-executor")
    for server in ("flaui", "winpilot", "plugin_x_desk"):
        for name in ("windows_snapshot", "windows_fill"):
            assert decide(_win(name, server=server, **who)).allow, (server, name)


def test_windows_launch_close_denied_for_executor():
    for i, (agent, atype) in enumerate([("test-executor", "evisay:test-executor"), ("explorer", "evisay:explorer")]):
        who = {"agent_id": f"wl{i}", "agent_type": atype}
        _bound(who["agent_id"], agent)
        for name in WINDOWS_RISKY:
            for server in ("flaui", "winpilot"):
                assert not decide(_win(name, server=server, **who)).allow, (agent, server, name)


def test_bash_flaui_denied_for_subagents():
    who = {"agent_id": "wb1", "agent_type": "evisay:test-executor"}
    _bound(who["agent_id"], "test-executor")
    for cmd in ["C:/tools/FlaUI.Mcp.exe", "winpilot-mcp.exe --stdio", "dotnet run --project C:/src/FlaUI-MCP"]:
        assert not decide(bash(cmd, **who)).allow, cmd
        assert decide(bash(cmd)).allow, cmd


def test_powershell_uia_denied_for_subagents():
    who = {"agent_id": "wp1", "agent_type": "evisay:explorer"}
    _bound(who["agent_id"], "explorer")
    for cmd in ['powershell -Command "Add-Type -AssemblyName UIAutomationClient"',
                "pwsh -c '[System.Windows.Forms.SendKeys]::SendWait(\"x\")'",
                'powershell.exe -NoProfile -Command "$w.SetForegroundWindow()"']:
        assert not decide(bash(cmd, **who)).allow, cmd
        assert decide(bash(cmd)).allow, cmd
    assert decide(bash("powershell -Command Get-Date", **who)).allow


def test_powershell_tool_is_gated_like_bash():
    """Claude Code on Windows can offer a PowerShell tool: subagents meet the same command rules there."""
    who = {"agent_id": "ps1", "agent_type": "evisay:test-executor"}
    _bound(who["agent_id"], "test-executor")

    def ps(cmd, **extra):
        return {"tool_name": "PowerShell", "tool_input": {"command": cmd}, **extra}

    for cmd in ["evisay gate approve ACME-12 analysis", "Get-Content $HOME/.evisay/secrets.yml",
                "C:/tools/FlaUI.Mcp.exe", "evisay secret env acme -- env"]:
        assert not decide(ps(cmd, **who)).allow, cmd
    assert decide(ps("evisay browser open --session s --env dev1 --app client", **who)).allow
    assert decide(ps("evisay gate approve ACME-12 analysis")).allow  # the user's own session


def test_subagents_cannot_read_the_playwright_mcp_secrets_file():
    from evisay import mcp_secrets

    f = mcp_secrets.write() and mcp_secrets.path()
    _bound("a1", "test-executor")
    who = {"agent_id": "a1", "agent_type": "evisay:test-executor"}
    assert decide({"tool_name": "Read", "tool_input": {"file_path": "/etc/hosts"}, **who}).allow
    assert decide(bash("ls", **who)).allow
    for tool, ti in (("Read", {"file_path": str(f)}), ("Grep", {"path": str(f)})):
        assert not decide({"tool_name": tool, "tool_input": ti, **who}).allow, tool
    for cmd in (f"cat {f}", "cat ~/.evisay/playwright-mcp-secrets.env", "Get-Content $HOME/.evisay/playwright-mcp-secrets.env",
                "grep . $PLAYWRIGHT_MCP_SECRETS_FILE", "cat \"$PLAYWRIGHT_MCP_SECRETS_FILE\"", "printenv | cat; cat ${PLAYWRIGHT_MCP_SECRETS_FILE}"):
        assert not decide(bash(cmd, **who)).allow, cmd


def test_sync_configuration_is_main_session_only():
    assert not decide(bash("evisay tm sync-set direction both", **SUB)).allow
    assert decide(bash("evisay tm sync-set direction both")).allow
    assert decide(bash("evisay tm sync-show", **SUB)).allow and decide(bash("evisay tm reach", **SUB)).allow


def test_tm_import_apply_is_main_session_only():
    for cmd in ("evisay tm import --apply /tmp/plan.json", "evisay tm import --project ACME --apply plan.json",
                "evisay tm import --ap plan.json", "evisay tm import --apply=plan.json",
                'evisay tm import "--apply" plan.json', "evisay tm import --a plan.json --project ACME",
                "evisay tm import plan.json", 'evisay tm import --plan --out "$(cat x)"'):
        assert not decide(bash(cmd, **SUB)).allow, cmd
    assert decide(bash("evisay tm import --apply /tmp/plan.json")).allow
    assert decide(bash("evisay tm import --plan --out /tmp/plan.json --all", **SUB)).allow


# ---- the old command (old name: assay) is gated like evisay ----

OLD_FORMS = ["assay", "/x/.claude/plugins/cache/assay/assay/cc6d5a3/bin/assay",  # old name
             '"${CLAUDE_PLUGIN_ROOT}/bin/assay"', "python -m assay"]  # old name
DENIED_TO_SUBAGENTS = [
    "evisay gate approve ACME-12 analysis", "evisay test approve ACME-T1 --version 1", "evisay tm approve --scope x",
    "evisay test review-skip ACME-T1", "evisay story comment ACME-1 --file c.md", "evisay secret set acme.password",
    "evisay flag set f on", "evisay area retire ACME-A1 --base-version 1", "evisay test area-add ACME-T1 ACME-A1",
    "evisay dispatch start explorer ACME", "evisay session init ACME-1", "evisay set create Smoke",
    "evisay execution start ACME-P1", "evisay trial start --env s --test ACME-T1", "evisay anomaly dismiss ACME-N1 --note x",
    "evisay tm import --apply plan.json", "evisay run start ACME-T1 --version 1 --env s", "evisay project set ACME a b",
    "evisay tm sync-set direction both", "evisay db use local", "evisay backup --all --out x", "evisay import b.evisay",
    "evisay project archive ACME", "evisay credential add x", "evisay evidence attach r f", "evisay env checkin s",
    "evisay machine add m", "evisay env app-set s a", "evisay ui", "evisay secret fill acme.password"]


@pytest.mark.parametrize("old", OLD_FORMS)
def test_every_rule_blocks_the_old_and_the_new_command(old):
    for cmd in DENIED_TO_SUBAGENTS:
        assert not decide(bash(cmd, **SUB)).allow, cmd  # the new command is denied …
        old_cmd = cmd.replace("evisay", old, 1)
        assert not decide(bash(old_cmd, **SUB)).allow, old_cmd  # … and so is the old one


def test_every_command_pattern_names_both_commands():
    """A pattern that names the command at all names both, so a new rule cannot forget the old command."""
    import re

    text = (Path(hooks.__file__).parent / "policy" / "gates.yml").read_text(encoding="utf-8")
    loose = [line.strip() for line in text.splitlines()
             if re.search(r"\\bevisay|evisay\\\.", line) and "(?:evisay|assay)" not in line]  # old name
    assert loose == []


def test_a_subagent_cannot_search_the_old_home_either():
    for cmd in ("grep -r token ~/.assay", "find ~/.assay -name '*.yml'", "rg pass $ASSAY_HOME"):  # old name
        assert not decide(bash(cmd, **SUB)).allow, cmd
