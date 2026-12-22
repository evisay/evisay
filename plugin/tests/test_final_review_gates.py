"""Final review of the GitHub Issues branch: the refusal of an unreadable gh line says how to run it, a tech-analyst's
repository write on GitHub is refused as a repository write, tech-analyst and CI keep main's decision for a tool another
vendor's map does not name, and an Azure project's subagent scope write passes while tech-analyst's is denied."""
import pytest

from evisay import agent_bindings, config, hooks
from evisay.errors import Unavailable
from evisay.trackers import active

POLICY = hooks.load_policy()
SUB = {"agent_id": "a1", "agent_type": "general-purpose"}
OUTSIDER = {"agent_id": "o1", "agent_type": "general-purpose"}  # the user's own agent: no binding, not evisay:*
NEED_KEY = "could not read which issue this command writes to"
GITLAB = "mcp__GitLab__"
AZURE = "mcp__azure-devops__"
GITHUB = "mcp__github__"
GITLAB_DENY = "writing to GitLab is reserved for the main session: return the request to it"
AZURE_DENY = "writing to Azure Boards is reserved for the main session: return the request to it"
GITHUB_ISSUES_DENY = "writing to GitHub Issues is reserved for the main session"
REPO_DENY = "repository writes are not available to this agent"


def decide(payload, svc=None):
    def factory():
        if svc is None:
            raise Unavailable("local database could not start")
        return svc
    return hooks.pre_tool_use(payload, POLICY, factory)


def bash(cmd, **extra):
    return {"tool_name": "Bash", "tool_input": {"command": cmd}, **extra}


def call(server, tool, **tool_input):
    return {"tool_name": server + tool, "tool_input": tool_input}


@pytest.fixture(autouse=True)
def _sub_is_one_of_evisays_agents(qa_home):
    """SUB stands for one of Evisay's own agents: a run binding whose agent name is unknown (no item, no project)."""
    agent_bindings.write("a1", {"agent_run_id": "r-sub", "agent": "unknown-agent", "item": None, "mode": None,
                                "project": None})


def bound(agent="explorer", project="ACME"):
    agent_bindings.write("agent-b", {"agent_run_id": "r1", "agent": agent, "item": "ACME-12", "mode": "story",
                                     "project": project})
    return {"agent_id": "agent-b"}


def use(kind, repo=None):
    config.set_value("active_project", "ACME")
    active.remember("ACME", kind, *([repo] if repo else []))


# --- I3: the refusal of an unreadable gh line --------------------------------------------------------------------------

NOT_ABOUT_ISSUES = ["./scripts/gh-release.sh", "sudo apt install gh", "find . | xargs grep -l gh",
                    "echo 'use gh' > notes.txt", "bash x.sh && gh pr list"]


@pytest.mark.parametrize("command", NOT_ABOUT_ISSUES)
def test_a_line_that_is_not_about_issues_passes_in_main_and_the_hint_says_how_to_run_it(qa_home, svc, project, command):
    """Main and the user's own agent are not gated, so no gh line is refused; the hint a policy rule with need_key
    would give for an unreadable line is unchanged."""
    use("github", "o/r")
    assert decide(bash(command), svc).allow, command
    assert decide(bash(command, **OUTSIDER), svc).allow, command
    message = hooks._need_key_msg(command, [("github", None)])
    assert NEED_KEY in message
    assert "mentions gh and could not be read as written" in message
    assert "run the gh command on its own line with literal arguments" in message
    assert "if it writes to an issue, give the issue number and -R owner/repo" in message


def test_the_over_cap_refusal_keeps_its_body_file_hint():
    """(the decision is pinned by test_gh_issue_rules.py::test_a_line_over_the_cap_is_refused_at_once)"""
    assert hooks._need_key_msg("x" * (hooks.CLI_MAX_LINE + 1), [("github", None)]) == hooks.TOO_LONG_HINT
    assert "--body-file" in hooks.TOO_LONG_HINT


def test_a_variable_is_refused_only_in_gh_issue_gh_api_and_gh_s_first_word():
    """The module docstring's sentence (M13), checked against the parser."""
    from evisay.trackers.github_keys import GitHubKeys
    from evisay.trackers.keys import KeyContext

    keys, ctx = GitHubKeys(), KeyContext(default_repo="o/r")
    assert keys.cli_keys("gh pr view $PR", ctx) == ([], True)
    assert keys.cli_keys("FOO=$X gh pr list", ctx) == ([], True)
    for line in ("gh issue close $N", "gh api repos/o/r/issues/$N -X PATCH -f body=x", "gh $CMD list",
                 "gh -R $R pr list", "GH_REPO=$R gh pr list", "GIT_DIR=$D gh pr list", "$PRE gh pr list"):
        assert keys.cli_keys(line, ctx)[1] is False, line


def test_gitlabs_refusal_is_unchanged():
    assert hooks.NEED_KEY_MSG == (
        "could not read which issue this command writes to: give the issue number and -R group/project (or set "
        "tracker.default_repo), then approve with evisay gate approve <KEY> tracker_write")


# --- M2: a tech-analyst's repository write on GitHub -------------------------------------------------------------------

@pytest.mark.parametrize("project", ["github", "jira"])
def test_tech_analyst_repository_write_on_github_is_refused_as_one(qa_home, project, monkeypatch):
    use(project, "evisay/acme-notes" if project == "github" else None)
    pr = call(GITHUB, "create_pull_request", owner="evisay", repo="acme-notes", title="t")
    d = decide({**pr, **bound("tech-analyst")})
    assert not d.allow and REPO_DENY in d.message and GITHUB_ISSUES_DENY not in d.message, d.message
    monkeypatch.setenv("EVISAY_CI", "1")
    d = decide({**pr, **SUB})
    assert not d.allow and REPO_DENY in d.message, d.message


def test_an_issue_write_on_github_keeps_the_issues_text(qa_home):
    use("github", "evisay/acme-notes")
    d = decide({**call(GITHUB, "issue_write", owner="evisay", repo="acme-notes", method="update", issue_number=5),
                **bound("tech-analyst")})
    assert not d.allow and GITHUB_ISSUES_DENY in d.message


# --- M1: tech-analyst and CI, a tool another vendor's map does not name ------------------------------------------------

@pytest.mark.parametrize("server, deny", [(GITLAB, GITLAB_DENY), (AZURE, AZURE_DENY)])
def test_tech_analyst_and_ci_are_denied_an_unnamed_tool_on_another_vendors_server(qa_home, monkeypatch, server, deny):
    """Main denied every non-read tool of a recognised tracker server to every subagent; the branch lets other
    subagents call a tool the other vendor's map does not name, but tech-analyst and CI keep main's decision."""
    use("jira")
    tool = call(server, "brand_new_tool", project_id="acme/notes", project="acme")
    d = decide({**tool, **bound("tech-analyst")})
    assert not d.allow and deny in d.message, d.message
    assert decide({**tool, **bound("explorer")}).allow  # the branch's approved change, unchanged
    monkeypatch.setenv("EVISAY_CI", "1")
    for sub in (SUB, bound("explorer")):
        d = decide({**tool, **sub})
        assert not d.allow and deny in d.message, d.message


def test_tech_analyst_and_ci_on_githubs_server_in_a_jira_project(qa_home, monkeypatch):
    """GitHub's server, an unnamed tool: the same rule, tech-analyst and CI are denied, other subagents pass."""
    use("jira")
    tool = call(GITHUB, "brand_new_tool", owner="evisay", repo="acme-notes")
    assert decide({**tool, **bound("explorer")}).allow
    d = decide({**tool, **bound("tech-analyst")})
    assert not d.allow and GITHUB_ISSUES_DENY in d.message, d.message
    monkeypatch.setenv("EVISAY_CI", "1")
    for sub in (SUB, bound("explorer")):
        d = decide({**tool, **sub})
        assert not d.allow and GITHUB_ISSUES_DENY in d.message, d.message


@pytest.mark.parametrize("server", [GITLAB, AZURE, GITHUB])
def test_the_users_own_agent_may_call_an_unnamed_tool_on_any_trackers_server(qa_home, server):
    use("jira")
    tool = call(server, "brand_new_tool", project_id="acme/notes", project="acme", owner="evisay", repo="acme-notes")
    assert decide({**tool, **OUTSIDER}).allow
    assert decide(tool).allow


# --- I4b: an Azure project's subagent scope write ----------------------------------------------------------------------

def test_azure_project_subagent_scope_write_passes_and_tech_analyst_is_denied(qa_home, monkeypatch):
    use("azure")
    thread = call(AZURE, "repo_pull_request_thread_write", action="create", pullRequestId=7, content="hi")
    assert decide({**thread, **SUB}).allow
    assert decide({**thread, **bound("explorer")}).allow
    d = decide({**thread, **bound("tech-analyst")})
    assert not d.allow and AZURE_DENY in d.message, d.message
    monkeypatch.setenv("EVISAY_CI", "1")
    d = decide({**thread, **SUB})
    assert not d.allow and AZURE_DENY in d.message, d.message
