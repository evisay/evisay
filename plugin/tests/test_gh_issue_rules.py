"""`gh issue …` and `gh api …` writes are tracker writes in a GitHub-tracker project: the parser reads which issues a
`gh` line writes to (or says it cannot), the main session needs each issue's tracker_write approval, subagents are
refused. In any other project `gh` is decided exactly as before."""
import time

import pytest

from evisay import agent_bindings, config, hooks
from evisay.errors import Unavailable
from evisay.trackers import active
from evisay.trackers.github_keys import GitHubKeys
from evisay.trackers.keys import KeyContext

K = GitHubKeys()
CTX = KeyContext(default_repo="o/r")
POLICY = hooks.load_policy()
SUB = {"agent_id": "a1", "agent_type": "general-purpose"}
NEED_KEY = "could not read which issue this command writes to"
CREATE = "Create issues through bug triage"
SUB_DENY = "Writing to GitHub issues is reserved for the main session"

CASES = [  # command, keys, readable
    ("gh issue comment 5 -b hi", ["o/r#5"], True),
    ("gh issue comment 5 -b 'close 6 and #7'", ["o/r#5"], True),
    ("gh -R X/Y issue close 5", ["x/y#5"], True),
    ("gh issue close 5 --repo=github.com/X/Y", ["x/y#5"], True),
    ("gh issue close 5 -R gitlab.com/x/y", [], False),
    ("GH_REPO=x/y gh issue reopen 5", ["x/y#5"], True),
    ("gh issue edit 5 6 --add-label bug", ["o/r#5", "o/r#6"], True),
    ("gh issue edit 5 --parent 3 --add-blocked-by 8,9", ["o/r#5", "o/r#3", "o/r#8", "o/r#9"], True),
    ("gh issue close 5 --duplicate-of https://github.com/x/y/issues/2", ["o/r#5", "x/y#2"], True),
    ("gh issue comment https://github.com/x/y/issues/7 -b ok", ["x/y#7"], True),
    ("gh issue comment https://github.com/x/y/pull/7 -b ok", [], False),
    ("gh issue transfer 5 other/repo", ["o/r#5"], True),
    ("gh issue develop 5 --name 5-fix", ["o/r#5"], True),
    ("gh issue view 5", [], True), ("gh issue list --label close", [], True),
    ("gh pr comment 5 -b x", [], True),
    ("gh issue comment 5 -b \"unbalanced", [], False),
    ("gh issue comment $(cat n) -b x", [], False),
    ("gh issue close 5 && gh issue close 6", ["o/r#5", "o/r#6"], True),
    ("echo gh issue close 9; gh issue close 5", ["o/r#5"], True),
    ("gh api -X PATCH repos/x/y/issues/5 -f state=closed", ["x/y#5"], True),
    ("gh api repos/{owner}/{repo}/issues/5/comments -f body=hi", ["o/r#5"], True),
    ("gh api repos/x/y/issues/5", [], True),
    ("gh api repos/x/y/issues -f title=t", [], False),
    ("gh api -X PATCH repos/x/y/issues/comments/99 -f body=b", [], False),
    ("gh api graphql -f query='mutation { addComment(input: {}) { clientMutationId } }'", [], False),
    ("gh api graphql -f query='query { viewer { login } }'", [], True),
]


@pytest.mark.parametrize("command,keys,readable", CASES)
def test_cli_keys(command, keys, readable):
    got_keys, got_readable = K.cli_keys(command, CTX)
    assert got_readable is readable, command
    if readable:
        assert got_keys == keys, command


def test_without_a_default_repository_a_number_cannot_be_read():
    assert K.cli_keys("gh issue close 5", KeyContext()) == ([], False)
    assert K.cli_keys("gh issue close 5 -R x/y", KeyContext()) == (["x/y#5"], True)
    assert K.cli_keys("gh issue close https://github.com/x/y/issues/5", KeyContext()) == (["x/y#5"], True)


MORE_CASES = [  # flags, forms and refusals beyond the brief's table
    ("gh issue comment 5 --body=hi", ["o/r#5"], True),
    ("gh issue comment -b hi 5", ["o/r#5"], True),                      # a flag before the number
    ("gh issue -R x/y comment 5 -b hi", ["x/y#5"], True),               # -R between issue and the verb
    ("gh issue comment 5 -R a/b --repo c/d", ["c/d#5"], True),          # the last repo flag wins
    ("GH_REPO=x/y gh -R a/b issue close 5", ["a/b#5"], True),           # a flag beats the environment
    ("gh issue close 5 -R Evisay/Acme-Notes", ["evisay/acme-notes#5"], True),
    ("gh issue close 5 -R https://github.com/X/Y.git", ["x/y#5"], True),
    ("gh issue close 5 -R https://gitlab.com/x/y", [], False),
    ("gh issue close 5 -R just-a-name", [], False),
    ("gh issue close '#5'", ["o/r#5"], True),
    ("gh issue close 05", ["o/r#5"], True),
    ("gh issue close 0", [], False),
    ("gh issue close 5 -c 'closing' -r 'not planned'", ["o/r#5"], True),
    ("gh issue close 5 -cdone", ["o/r#5"], True),                       # a value glued to its short flag
    ("gh issue develop -c 5", ["o/r#5"], True),                         # develop's -c is --checkout, no value
    ("gh issue develop 5 -b main --branch-repo o/fork -l", ["o/r#5"], True),
    ("gh issue edit 5 --add-sub-issue 7,https://github.com/x/y/issues/8", ["o/r#5", "o/r#7", "x/y#8"], True),
    ("gh issue edit 5 --remove-parent --remove-milestone --remove-type", ["o/r#5"], True),
    ("gh issue edit 5 --add-blocking 7,", [], False),                   # an empty issue in an issue flag
    ("gh issue edit 5 --parent x/y#3", [], False),                      # not a number or URL
    ("gh issue comment 5 --edit-last --create-if-none -b x", ["o/r#5"], True),
    ("gh issue comment 5 --delete-last --yes", ["o/r#5"], True),
    ("gh issue comment 5 --frobnicate x", [], False),                   # an unknown flag may take a value
    ("gh issue comment 5 6 -b x", [], False),                           # comment takes one issue
    ("gh issue comment -b x", [], False),                               # and needs one
    ("gh issue comment 5 -b", [], False),                               # a value flag without its value
    ("gh issue transfer 5", [], False),
    ("gh issue lock 5 -r spam", ["o/r#5"], True),
    ("gh issue pin 5; gh issue unpin 6; gh issue unlock 7", ["o/r#5", "o/r#6", "o/r#7"], True),
    ("gh issue delete 5 --yes", ["o/r#5"], True),
    ("gh issue close 5 6", [], False),
    ("gh issue close -- 5", ["o/r#5"], True),
    ("gh issue comment 5 -b \"$(cat body.md)\"", ["o/r#5"], True),     # a quoted substitution in a free-text value
    ("gh issue comment 5 -b `cat body.md`", [], False),                 # unquoted: it may add words
    ("gh issue close $N", [], False),
    ("gh issue close 5 | tee log; gh pr merge 3", ["o/r#5"], True),
    ("gh issue close 5 2>&1", ["o/r#5"], True),
    ("gh issue comment 5 --body-file - <<'EOF'\nthanks\nEOF", ["o/r#5"], True),
    ("cd x && gh issue close 5", [], False),                            # another directory: not o/r
    ("xargs gh issue close < ids", [], False),
    ("GH_HOST=ghe.example gh issue close 5", [], False),
    ("GH_HOST=github.com GH_TOKEN=t gh issue close 5", ["o/r#5"], True),
    ("env X=1 gh issue close 5", ["o/r#5"], True),
    ("GH issue close 5", ["o/r#5"], True),
    ("\"gh\" issue close 5", ["o/r#5"], True),
    ("gh.exe issue close 5", ["o/r#5"], True),
    ("/opt/homebrew/bin/gh issue close 5", ["o/r#5"], True),
    ("gh$'' issue close 5", [], False),                                # a gh run the splitter cannot read
    ("gh issue create -t x -b 'close 5'", [], False),                   # a create names no issue (cli_creates)
    ("gh issue list -l bug -L 5 --search 'close'", [], True),
    ("gh issue list --frobnicate close", [], False),
    ("gh issue view 5 --comments", [], True),
    ("gh issue status", [], True),
    ("gh pr close 5 -c 'issue close'", [], True),
    ("gh repo view", [], True),
    ("echo 'gh issue close 5'", [], True),
    # gh api
    ("gh api --method=DELETE repos/x/y/issues/5/labels/bug", ["x/y#5"], True),
    ("gh api -XPATCH /repos/X/Y/issues/5 -f state=closed", ["x/y#5"], True),
    ("gh api repos/x/y/issues/5 -X GET -f per_page=5", [], True),        # an explicit GET is a read
    ("gh api repos/x/y/issues/5/comments --input body.json", ["x/y#5"], True),
    ("gh api repos/x/y/issues/5/comments -F body=@note.md", ["x/y#5"], True),
    ("gh api https://api.github.com/repos/x/y/issues/5/comments -f body=x", ["x/y#5"], True),
    ("gh api https://ghe.example/api/v3/repos/x/y/issues/5 -X PATCH", [], False),
    ("gh api --hostname ghe.example -X PATCH repos/x/y/issues/5", [], False),
    ("gh api repos/{owner}/{repo}/issues -X POST -f title=t", [], False),
    ("gh api -X POST repos/x/y/pulls/5/comments -f body=x", [], True),  # a pull request write: not an issue write
    ("gh api -X POST repos/x/y/labels -f name=x", [], True),
    ("gh api -X PUT repos/x/y/issues/5/lock", ["x/y#5"], True),
    ("gh api -X POST repos/x/y/issues/abc/comments", [], False),
    ("gh api --frobnicate x repos/x/y/issues/5 -X PATCH", [], False),
    ("gh api graphql -f query='mutation { updateIssue(input: {}) { clientMutationId } }'", [], False),
    ("gh api graphql -F query=@m.graphql -f q='mutation addLabelsToLabelable'", [], False),
    ("gh api graphql -f query='mutation { createRepository(input: {}) { clientMutationId } }'", [], False),
    ("gh api user", [], True),
]


@pytest.mark.parametrize("command,keys,readable", MORE_CASES)
def test_cli_keys_more_forms(command, keys, readable):
    got_keys, got_readable = K.cli_keys(command, CTX)
    assert got_readable is readable, command
    if readable:
        assert got_keys == keys, command


QUOTED_AND_HIDDEN = [  # review round 1, C1: writes hidden by quoting, variables, xargs, files; M4: case
    ("gh iss''ue close 5", ["o/r#5"], True),
    ("gh issue cl\"\"ose 5", ["o/r#5"], True),
    ("gh issue c\\lose 5", ["o/r#5"], True),
    ("gh api -X PATCH repos/x/y/iss''ues/5 -f state=closed", ["x/y#5"], True),
    ("gh api -X PATCH REPOS/x/y/ISSUES/5 -f state=closed", ["x/y#5"], True),
    ("V=close; gh issue $V 5", [], False),
    ("echo close 5 | xargs gh issue", [], False),
    ("xargs gh issue view < ids", [], False),                                # xargs feeds gh, whatever the verb
    ("echo issue close 5 | xargs gh", [], False),
    ("gh $CMD close 5", [], False),
    ("gh \"$SUB\" close 5", [], False),
    ("G=gh; $G issue close 5", [], False),
    ("EP=repos/x/y/issues/5; gh api -X PATCH $EP -f state=closed", [], False),
    ("EP=repos/x/y/issues/5; gh api -X PATCH \"$EP\" -f state=closed", [], False),
    ("echo repos/x/y/issues/5 | xargs gh api -X PATCH -f state=closed", [], False),
    ("gh api graphql -F query=@m.graphql", [], False),
    ("gh api graphql --input q.json", [], False),
    ("gh api graphql", [], False),
    ("gh api graphql -f query='mutation { lockLockable(input: {}) { clientMutationId } }'", [], False),
    ("gh api graphql -f query='mutation { unlockLockable(input: {}) { clientMutationId } }'", [], False),
    ("gh api graphql -f query='mutation { addAssigneesToAssignable(input: {}) { clientMutationId } }'", [], False),
    ("gh api graphql -f query='mutation { removeAssigneesFromAssignable(input: {}) { clientMutationId } }'", [], False),
    ("gh api graphql -f query='mutation { addReaction(input: {}) { clientMutationId } }'", [], False),
    ("gh api -X PATCH repositories/123/issues/5 -f state=closed", [], False),
    ("gh api -X POST orgs/x/teams -f name=t", [], False),                   # not plainly a non-issue endpoint
    ("gh api -X POST repos/x/y/pulls -f title=t", [], True),                # a repository write, not a tracker write
    ("gh api -X PUT repos/x/y/contents/a.md -f message=m", [], True),
    ("gh api -X PATCH user -f name=n", [], True),
    ("gh api -X POST repos/x/y/issues/5/sub_issues -F sub_issue_id=9", ["x/y#5"], True),
    ("gh api -X DELETE repos/x/y/issues/5/dependencies/blocked_by/9", ["x/y#5"], True),
    ("gh api -X POST repos/x/y/issues/5/assignees -f 'assignees[]=me'", ["x/y#5"], True),
]

UNACCOUNTED_GH = [  # review round 1, C2: a gh the parser does not read in full makes the whole line unreadable
    ("gh issue close 5; sh -c 'gh issue close 6'", [], False),
    ("bash -c \"gh issue comment 6 -b x\"", [], False),
    ("eval 'gh issue close 6'", [], False),
    ("echo 'gh issue close 6' | sh", [], False),
    ("echo 'gh issue close 6' | cat | bash", [], False),
    ("find . -exec gh issue close 6 \\;", [], False),
    ("watch gh issue list", [], False),
    ("parallel gh issue close ::: 6 7", [], False),
    ("ssh h gh issue close 6", [], False),
    ("script -c 'gh issue close 6'", [], False),
    ("npx gh issue close 6", [], False),
    ("V=close; gh issue close 5; gh issue $V 6", [], False),
    ("f(){ gh issue $1 $2; }; gh issue close 5; f close 6", [], False),
    ("f () { gh issue view 1; }; f", [], False),
    ("function f { gh issue close 6; }; f", [], False),
    ("gh issue close 5; echo close 6 | xargs gh issue", [], False),
    ("gh issue close 5; gh api -X PATCH $EP -f state=closed", [], False),
    ("gh issue close 5; gh api graphql -F query=@m.graphql", [], False),
    ("echo \"$(gh issue close 6)\"", [], False),
    ("echo `gh issue close 6`", [], False),
    ("git -c alias.x='!gh issue close 6' x", [], False),
    ("alias c='gh issue close 6'", [], False),
    # accounted for: text in a command that does not run it, a comment, a substitution that is itself a gh run
    ("echo gh issue close 9; gh issue close 5", ["o/r#5"], True),
    ("echo 'gh issue close 6' | grep close | head -1", [], True),
    ("git commit -m 'gh issue close 6'", [], True),
    ("ls # gh issue close 6", [], True),
    ("x=$(gh issue close 6)", ["o/r#6"], True),
    ("sudo -u gh gh issue close 5", ["o/r#5"], True),
    ("gh issue comment 5 -b 'run gh issue close 6 later'", ["o/r#5"], True),
]

MOVED = [  # review round 1, I1: after a change of directory a number alone is not in tracker.default_repo
    ("gh issue close 5; cd ../other && gh issue close 6", [], False),
    ("pushd x; gh issue close 5", [], False),
    ("(cd x; gh issue close 5)", [], False),
    ("git -C ../o status; gh issue close 5", [], False),
    ("GIT_DIR=../o/.git gh issue close 5", [], False),
    ("export GIT_DIR=../o/.git; gh issue close 5", [], False),
    ("env -C ../o gh issue close 5", [], False),
    ("cd x && gh api -X PATCH repos/{owner}/{repo}/issues/5", [], False),
    ("cd x && gh issue close 5 -R a/b", ["a/b#5"], True),
    ("cd x && GH_REPO=a/b gh issue close 5", ["a/b#5"], True),
    ("cd x && gh issue close https://github.com/x/y/issues/5", ["x/y#5"], True),
    ("gh issue close 5; cd x", ["o/r#5"], True),                             # the change comes after
]

FREE_TEXT = [  # review round 1, body exception: a quoted substitution in a free-text value stays one word
    ("gh issue comment 5 --body \"$VAR\"", ["o/r#5"], True),
    ("gh issue comment 5 --body=\"$VAR\"", ["o/r#5"], True),
    ("gh issue comment 5 -b \"$(cat body.md)\" -R x/y", ["x/y#5"], True),
    ("gh issue comment 5 -F \"$FILE\"", ["o/r#5"], True),
    ("gh issue close 5 -c \"$(cat why)\"", ["o/r#5"], True),
    ("gh issue edit 5 -t \"$T\" -b \"$B\"", ["o/r#5"], True),
    ("gh issue comment 5 --body $VAR", [], False),                           # unquoted: it may become several words
    ("gh issue edit 5 --add-label \"$L\"", [], False),                       # not a free-text flag
    ("gh issue close \"$N\"", [], False),
    ("gh issue close 5 -R \"$R\"", [], False),
    ("gh issue comment 5 -b \"$(gh issue close 6)\"", [], False),            # the substitution runs gh
    ("gh api -X PATCH repos/x/y/issues/5 -f body=\"$B\"", ["x/y#5"], True),
    ("gh api -X PATCH repos/x/y/issues/5 -f body=$B", [], False),
    ("gh api -X PATCH repos/x/y/issues/5 -H \"Authorization: token $T\"", [], False),
    ("gh api graphql -f query=\"$Q\"", [], False),
    ("gh api graphql -f query='query($o: String!) { repository(owner: $o, name: \"y\") { id } }' -F o=\"$O\"", [],
     True),
    ("GH_TOKEN=\"$(cat t)\" gh issue close 5", ["o/r#5"], True),
    ("GH_REPO=\"$R\" gh issue close 5", [], False),
]


@pytest.mark.parametrize("command,keys,readable", QUOTED_AND_HIDDEN + UNACCOUNTED_GH + MOVED + FREE_TEXT)
def test_cli_keys_round_1(command, keys, readable):
    got_keys, got_readable = K.cli_keys(command, CTX)
    assert got_readable is readable, command
    if readable:
        assert got_keys == keys, command


@pytest.mark.parametrize("command,creates", [
    ("gh issue create -t x", True), ("gh issue new", True), ("GH issue create -t x", True),
    ("gh api repos/x/y/issues -f title=t", True), ("gh api -X POST repos/{owner}/{repo}/issues -f title=t", True),
    ("gh issue close 5; gh issue create -t x", True),
    ("gh issue comment 5 -b 'a new bug'", False), ("gh issue list --search new", False),
    ("gh api -X PATCH repos/x/y/issues -f state=closed", False), ("gh issue close $N", False),
])
def test_cli_creates(command, creates):
    assert K.cli_creates(command, CTX) is creates
    if creates:
        assert K.cli_keys(command, CTX) == ([], False)  # a create names no issue


def test_on_an_enterprise_server_the_host_is_the_trackers():
    ghe = KeyContext(default_repo="o/r", base_url="https://ghe.example/api/v3")
    assert K.cli_keys("gh issue close 5 -R ghe.example/x/y", ghe) == (["x/y#5"], True)
    assert K.cli_keys("gh issue close 5 -R github.com/x/y", ghe)[1] is False
    assert K.cli_keys("gh issue close https://ghe.example/x/y/issues/5", ghe) == (["x/y#5"], True)
    assert K.cli_keys("GH_HOST=ghe.example gh issue close 5", ghe) == (["o/r#5"], True)


def test_cli_key_is_the_only_key():
    assert K.cli_key("gh issue close 5", CTX) == "o/r#5"
    assert K.cli_key("gh issue edit 5 6 --add-label x", CTX) is None
    assert K.cli_key("gh issue close 5 -R gitlab.com/x/y", CTX) is None
    assert K.cli_key("gh issue view 5", CTX) is None


def test_a_long_line_is_read_quickly():
    line = "gh issue comment 5 -b '" + "close issue 6 " * 15000 + "'"
    start = time.perf_counter()
    assert K.cli_keys(line, CTX) == (["o/r#5"], True)
    assert time.perf_counter() - start < 1.0


# --- through the hook, with the shipped policy ------------------------------------------------------------------------

def bash(cmd, **extra):
    return {"tool_name": "Bash", "tool_input": {"command": cmd}, **extra}


def decide(payload, svc=None):
    def factory():
        if svc is None:
            raise Unavailable("local database could not start")
        return svc
    return hooks.pre_tool_use(payload, POLICY, factory)


def _bind(agent_id, agent):
    agent_bindings.write(agent_id, {"agent_run_id": "r-" + agent_id.ljust(34, "0")[:34], "agent": agent,
                                    "item": "ACME-12", "mode": None, "project": "ACME"})
    return {"agent_id": agent_id, "agent_type": "evisay:" + agent}


@pytest.fixture
def github(qa_home):
    config.set_value("active_project", "ACME")
    active.remember("ACME", "github", "o/r")


@pytest.fixture
def jira(qa_home):
    config.set_value("active_project", "ACME")
    active.remember("ACME", "jira")


def test_main_session_comment_needs_the_issues_approval(github, svc, project):
    svc.open_session("ACME", "o/r#5", "A", "analysis")
    d = decide(bash("gh issue comment 5 -b hi"), svc)
    assert not d.allow and "evisay gate approve o/r#5 tracker_write" in d.message
    svc.approve_gate("o/r#5", "tracker_write")
    assert decide(bash("gh issue comment 5 -b hi"), svc).allow


def test_main_session_edit_of_two_issues_needs_both(github, svc, project):
    svc.open_session("ACME", "o/r#5", "A", "analysis")
    svc.open_session("ACME", "o/r#6", "A", "analysis")
    svc.approve_gate("o/r#5", "tracker_write")
    d = decide(bash("gh issue edit 5 6 --add-label bug"), svc)
    assert not d.allow and "o/r#6" in d.message
    svc.approve_gate("o/r#6", "tracker_write")
    assert decide(bash("gh issue edit 5 6 --add-label bug"), svc).allow


def test_main_session_issue_without_a_session_passes(github, svc, project):
    assert decide(bash("gh issue comment 77 -b hi"), svc).allow


def test_main_session_unreadable_write_is_refused_with_the_fix(github, svc, project):
    for command in ("gh issue comment 5 -b \"unbalanced", "gh issue close 5 -R gitlab.com/x/y",
                    "gh api repos/x/y/issues/comments/9 -X PATCH -f body=x",
                    "gh api graphql -f query='mutation { addComment(input: {}) { clientMutationId } }'"):
        d = decide(bash(command), svc)
        assert not d.allow and NEED_KEY in d.message, command


def test_main_session_create_is_refused_before_any_backend_call(github):
    for command in ("gh issue create -t x -b y", "gh issue new", "gh api repos/x/y/issues -f title=t"):
        d = decide(bash(command))
        assert not d.allow and CREATE in d.message, command


def test_main_session_reads_pass(github):
    for command in ("gh issue view 5", "gh issue list", "gh pr comment 5 -b x", "gh api repos/x/y/issues/5",
                    "gh api graphql -f query='query { viewer { login } }'"):
        assert decide(bash(command)).allow, command


def test_subagents_are_refused_issue_writes(github):
    for command in ("gh issue comment 5 -b hi", "gh issue create -t x", "gh api -X PATCH repos/x/y/issues/5",
                    "gh api repos/x/y/issues -f title=t",
                    "gh api graphql -f query='mutation { addComment(input: {}) { clientMutationId } }'"):
        for who in (SUB, _bind("a2", "explorer")):
            d = decide(bash(command, **who))
            assert not d.allow and SUB_DENY in d.message, (command, who)
    assert decide(bash("gh issue view 5", **SUB)).allow


PARSED_READS = ("gh issue view 5", "gh issue list --label close", "gh api repos/o/r/issues/5",
                "echo 'gh issue close 5'", "git commit -m 'gh issue close 5'", "gh issue list --search 'comment on edit'",
                "gh api -X POST repos/o/r/pulls -f title=t", "gh pr create -t 'issue 5 fix'")


@pytest.mark.parametrize("command", PARSED_READS)
def test_a_line_the_parser_reads_as_no_issue_write_passes_for_everyone(github, command):
    """No backend call: the database is down here."""
    assert decide(bash(command)).allow
    assert decide(bash(command, **SUB)).allow
    assert decide(bash(command, **_bind("a3", "explorer"))).allow


@pytest.mark.parametrize("command", ["gh iss''ue cl\"\"ose 5", "gh issue c\\lose 5",
                                     "gh api -X PATCH repos/o/r/iss''ues/5 -f state=closed"])
def test_quoted_words_do_not_hide_a_write(github, svc, project, command):
    svc.open_session("ACME", "o/r#5", "A", "analysis")
    d = decide(bash(command), svc)
    assert not d.allow and "evisay gate approve o/r#5 tracker_write" in d.message
    d = decide(bash(command, **SUB))
    assert not d.allow and SUB_DENY in d.message


@pytest.mark.parametrize("command", ["V=close; gh issue $V 5", "echo close 5 | xargs gh issue",
                                     "echo issue close 5 | xargs gh", "gh $CMD close 5",
                                     "gh issue close 5; sh -c 'gh issue close 6'", "eval 'gh issue close 6'",
                                     "gh api graphql -F query=@m.graphql", "cd ../other && gh issue close 6",
                                     "gh api -X PATCH repositories/123/issues/5 -f state=closed"])
def test_hidden_or_unaccounted_writes_are_refused(github, svc, project, command):
    d = decide(bash(command), svc)
    assert not d.allow and NEED_KEY in d.message, command
    d = decide(bash(command, **SUB))  # sh -c and eval are already refused to subagents by their own patterns
    assert not d.allow and (SUB_DENY in d.message or "reserved for the main session (pattern" in d.message), command


def test_a_body_with_the_word_new_is_not_a_create(github, svc, project):
    svc.open_session("ACME", "o/r#5", "A", "analysis")
    d = decide(bash("gh issue comment 5 -b 'a new bug, create it'"), svc)
    assert not d.allow and "evisay gate approve o/r#5 tracker_write" in d.message


def test_unknown_tracker_type_with_the_database_down(qa_home):
    """No cached type and no database: a gh line the parser reads as no issue write passes (it would pass in any
    project); an issue write gets the setup message; glab lines keep today's decisions."""
    config.set_value("active_project", "ACME")
    for command in ("gh issue view 5", "gh api repos/o/r/issues/5", "gh issue list --label close", "gh pr list"):
        assert decide(bash(command)).allow, command
    for command in ("gh issue close 5", "gh issue create -t x", "gh api -X PATCH repos/x/y/issues/5",
                    "gl" + "ab issue close 5 -R a/b"):
        d = decide(bash(command))
        assert not d.allow and "Run /evisay:setup" in d.message, command
    assert decide(bash("gl" + "ab issue view 5")).allow


@pytest.mark.parametrize("exe", ["GH", '"gh"', "gh.exe", "env X=1 gh"])
def test_the_executable_however_written_is_caught(github, svc, project, exe):
    svc.open_session("ACME", "o/r#5", "A", "analysis")
    d = decide(bash(f"{exe} issue comment 5 -b hi"), svc)
    assert not d.allow and ("o/r#5" in d.message or NEED_KEY in d.message), exe
    d = decide(bash(f"{exe} issue comment 5 -b hi", **SUB))
    assert not d.allow and SUB_DENY in d.message, exe
    d = decide(bash(f"{exe} issue create -t x"))
    assert not d.allow and CREATE in d.message, exe


JIRA_COMMANDS = ["gh issue comment 5 -b hi", "gh issue edit 5 6 --add-label bug", "gh issue create -t x",
                 "GH issue comment 5", '"gh" issue close 5', "gh.exe issue reopen 5", "env X=1 gh issue close 5",
                 "gh api -X PATCH repos/x/y/issues/5 -f state=closed", "gh api repos/x/y/issues -f title=t",
                 "gh api graphql -f query='mutation { addComment(input: {}) { clientMutationId } }'",
                 "gh issue view 5", "gh issue list --label close"]
READS = {"gh issue view 5", "gh issue list --label close"}


@pytest.mark.parametrize("command", JIRA_COMMANDS)
def test_in_a_jira_project_gh_is_decided_as_before(jira, command):
    """On main: no rule gates gh for the main session or a general subagent; the tech-analyst's gh_write denies
    every gh command but the listed reads. No backend call either way (the database is down here)."""
    assert decide(bash(command)).allow
    assert decide(bash(command, **SUB)).allow
    d = decide(bash(command, **_bind("t1", "tech-analyst")))
    if command in READS:
        assert d.allow, command
    else:
        assert not d.allow and "reserved for the main session (pattern" in d.message, command


def test_a_long_line_is_decided_quickly(github):
    for line in ("gh issue comment 5 -b '" + "close issue 6 " * 15000 + "'",
                 "gh " + "issue " * 34000 + "x",
                 "gh api " + "repos/x/y/issues/ " * 11000 + "-X"):
        start = time.perf_counter()
        decide(bash(line))
        assert time.perf_counter() - start < 1.0, line[:40]
