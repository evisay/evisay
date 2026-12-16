"""`gh issue …` and `gh api …` writes are tracker writes in a GitHub-tracker project: the parser reads which issues a
`gh` line writes to (or says it cannot), the main session needs each issue's tracker_write approval, subagents are
refused. In any other project `gh` is decided exactly as before."""
import time

import pytest

from evisay import agent_bindings, config, hooks
from evisay.errors import Unavailable
from evisay.trackers import active, github_keys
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
    ("gh$'' issue close 5", ["o/r#5"], True),                          # ANSI-C quoting is read (round 2)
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
    ("echo \"$(gh issue close 6)\"", ["o/r#6"], True),                       # round 2: a substitution's commands
    ("echo `gh issue close 6`", ["o/r#6"], True),                            # are read as runs of their own
    ("echo \"$(echo gh issue close 6)\" | sh", [], False),
    ("sh -c \"$(echo gh issue close 6)\"", [], False),                       # captured text that names gh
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
    ("gh issue comment 5 -b \"$(gh issue close 6)\"", ["o/r#6", "o/r#5"], True),  # the substitution's run is read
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


LITERAL_PR = "gh pr create --title t --body \"$(cat <<'EOF'\n## Summary\n- run gh issue close 6 after merge\nEOF\n)\""
LITERAL_COMMIT = "git commit -m \"$(cat <<'EOF'\nFix: gh issue close 6 is done by hand\n\nBody.\nEOF\n)\""

ROUND_2 = [
    # finding 2: a gh word other than issue/api must be one of gh's own commands
    ("gh alias set c 'issue close'; gh c 6", [], False),
    ("gh c 6", [], False),
    ("gh co 12", [], False),                                                  # a user's alias
    ("gh myext close 6", [], False),
    ("gh extension exec myext close 6", [], False),
    ("gh ext install owner/gh-x", [], False),
    ("gh extensions upgrade --all", [], False),
    ("gh alias delete c", [], False),
    ("gh alias import -", [], False),
    ("gh copilot -p 'close issue 6'", [], False),                             # an agent that may run gh itself
    ("gh $X close 6", [], False),
    ("gh alias list", [], True),
    ("gh alias", [], True),
    ("gh extension list", [], True),
    ("gh ext search x", [], True),
    ("gh extension browse", [], True),
    ("gh label create bug -c ff0000", [], True),                              # repository labels: not an issue
    ("gh project item-add 1 --owner o --url https://github.com/o/r/issues/6", [], True),  # Projects: a non-goal
    ("gh search issues bug --state open", [], True),
    ("gh pr comment 5 -b x", [], True),
    ("gh cs list", [], True),
    ("gh help issue", [], True),
    ("gh version", [], True),
    ("gh --version", [], True),
    # finding 3: text with gh written to a file, or piped into anything but a pure reader
    ("echo gh issue close 6 > run.sh; sh run.sh", [], False),
    ("echo gh issue close 6 >> run.sh", [], False),
    ("echo gh issue close 6 >| run.sh", [], False),
    ("echo gh issue close 6 &> run.sh", [], False),
    ("echo gh issue close 6 >&run.sh", [], False),
    ("echo gh issue close 6 > \"$F\"", [], False),
    ("echo gh issue close 6 | tee run.sh; sh run.sh", [], False),
    ("echo gh issue close 6 | dd of=run.sh", [], False),
    ("echo gh issue close 6 | sponge run.sh", [], False),
    ("echo gh issue close 6 | sort -o run.sh; sh run.sh", [], False),
    ("echo gh issue close 6 | uniq - run.sh", [], False),
    ("echo gh issue close 6 | less -o run.sh", [], False),
    ("echo gh issue close 6 | grep gh > run.sh", [], False),
    ("printf 'gh issue close 6' > r.sh && bash r.sh", [], False),
    ("printf -v c 'gh issue close 6'; $c", [], False),
    ("echo \"notes about gh\" >> notes.md", [], False),                       # accepted: refused
    ("cat > f <<EOF\ngh issue close 6\nEOF", [], False),
    ("cat <<'EOF' > f\ngh issue close 6\nEOF", [], False),
    ("cat <<'EOF' | sh\ngh issue close 6\nEOF", [], False),
    ("sh <<'EOF'\ngh issue close 6\nEOF", [], False),
    ("bash <<< 'gh issue close 6'", [], False),
    ("xargs -n1 <<'EOF' gh\nissue\nEOF", [], False),
    ("echo gh issue close 6 > >(sh)", [], False),
    ("{ echo gh issue close 6; } | sh", [], False),
    ("(echo gh issue close 6) | sh", [], False),
    ("for i in 6; do echo gh issue close $i; done | sh", [], False),
    ("GIT_PAGER='gh issue close 6' git log", [], False),
    ("echo gh issue close 6 2>/dev/null", [], True),
    ("echo gh issue close 6 2>&1 | grep gh | sort | uniq -c", [], True),
    ("cat <<'EOF'\ngh issue close 6\nEOF", [], True),
    ("git commit -F - <<'EOF'\nfix: gh issue close 6\nEOF", [], True),
    ("echo gh >/dev/null; gh issue close 5", ["o/r#5"], True),
    # finding 4: endpoints with dot segments, encodings, empty segments, another host
    ("gh api -X PATCH repos/o/r/pulls/../issues/6", [], False),
    ("gh api -X PATCH repos/o/r/labels/../issues/6", [], False),
    ("gh api -X PATCH repos/o/r/pulls/%2e%2e/issues/6", [], False),
    ("gh api -X PATCH repos/o/r/pulls/%2E%2E/issues/6", [], False),
    ("gh api -X PATCH repos/o/r/./issues/6", [], False),
    ("gh api -X PATCH repos/o/r//issues/6", [], False),
    ("gh api -X PATCH //repos/o/r/pulls/6", [], False),
    ("gh api -X PATCH 'repos/o/r/pulls\\6'", [], False),
    ("gh api -X PATCH repos/o/r/pulls/６", [], False),
    ("gh api -X PATCH https://evil.example/repos/o/r/pulls/6", [], False),
    ("gh api --hostname evil.example -X PATCH repos/o/r/pulls/6", [], False),
    ("gh api -X PATCH https://api.github.com/repos/o/r/issues/6", ["o/r#6"], True),
    ("gh api -X PATCH https://api.github.com/repos/o/r/pulls/6", [], True),
    ("gh api -X PATCH repos/o/r/issues/6/", ["o/r#6"], True),
    ("gh api -X PATCH 'repos/o/r/pulls/6?x=../issues/7'", [], True),
    ("gh api -X PATCH repos/o/r/pulls/6?x=1", [], False),                   # round 3: an unquoted `?` may glob
    # finding 5: a literal heredoc as the whole of a double-quoted word
    (LITERAL_PR, [], True),
    (LITERAL_COMMIT, [], True),
    ("gh issue comment 5 --body \"$(cat <<'EOF'\nsee gh issue close 7\nEOF\n)\"", ["o/r#5"], True),
    ("gh issue comment 5 --body \"$(cat <<\"EOF\"\nsee gh issue close 7\nEOF\n)\"", ["o/r#5"], True),
    ("git commit -m \"$(cat <<EOF\nplain text about gh\nEOF\n)\"", [], True),
    ("git commit -m \"$(cat <<EOF\nFix\n$(gh issue close 6)\nEOF\n)\"", [], False),
    ("gh pr create --body \"$(cat <<EOF\ntext `gh issue close 6`\nEOF\n)\"", [], False),
    ("git commit -m \"$(cat <<EOF\nbody $HOME about gh\nEOF\n)\"", [], False),
    ("git commit -m \"$(cat <<'EOF'\nmsg\nEOF)\nEOF\n)\"; gh issue close 6", ["o/r#6"], True),
    ("git commit -m \"$(cat <<'EOF'\nmsg\nEOF\n)\"; gh issue close 6", ["o/r#6"], True),
    ("git commit -m $(cat <<'EOF'\ngh issue close 6\nEOF\n)", [], False),           # not double-quoted: it splits
    ("sh -c \"$(cat <<'EOF'\ngh issue close 6\nEOF\n)\"", [], False),
    ("git commit -m \"x$(cat <<'EOF'\ngh issue close 6\nEOF\n)\"", [], False),       # not the whole value
    ("cat <<-'EOF'\n\tgh issue close 6\n\tEOF\ngh issue close 5", ["o/r#5"], True),
    ("cat <<EOF\nx\\\nEOF\ngh issue close 6\nEOF", [], False),                       # a continued body line
    ("cat <<'EOF'\nno end", [], False),
    # the minor forms: gh as an argument of a command that does not run it
    ("brew install gh", [], True),
    ("which gh", [], True),
    ("command -v gh", [], True),
    ("type gh", [], True),
    ("brew sh gh", [], False),
    # popd, like cd and pushd
    ("popd; gh issue close 6", [], False),
    ("popd; gh issue close 6 -R a/b", ["a/b#6"], True),
    # the hard bound on gh words
    ("echo " + "gh " * 63 + "; gh issue view 5", [], True),                  # 64 gh words
    ("echo " + "gh " * 64 + "; gh issue view 5", [], False),                 # 65
]


def lit(body):
    return "\"$(cat <<'EOF'\n" + body + "\nEOF\n)\""


ROUND_3 = [
    # 2: a literal body only as an argument of another command or a gh free-text flag's value
    ("gh issue " + lit("close") + " 6", [], False),
    ("gh api -X " + lit("PATCH") + " repos/o/r/issues/6", [], False),
    ("gh issue close " + lit("6"), [], False),
    ("gh -R " + lit("a/b") + " issue close 6", [], False),
    ("gh issue comment 5 -F " + lit("body.md"), [], False),                  # --body-file names a file
    (lit("gh") + " issue close 6", [], False),
    ("gh api repos/o/r/issues/5/comments -f body=" + lit("hi"), [], False),
    ("gh issue comment 5 --body " + lit("see gh docs"), ["o/r#5"], True),
    ("gh issue comment 5 --body=" + lit("see gh docs"), ["o/r#5"], True),
    ("gh issue close 5 -c " + lit("done (gh)"), ["o/r#5"], True),
    ("gh release create v1 --notes " + lit("notes (gh)"), [], True),
    # 3: macOS bash 3.2 and sh end the substitution at a balancing `)`
    ("git commit -m \"$(cat <<'EOF'\nx\nEOF)\"; gh issue close 6; echo \"\nEOF\n)\"", [], False),
    ("git commit -m \"$(cat <<'EOF'\nx\nEOF)\"\ngh issue close 6\nEOF\n)\"", [], False),
    ("gh pr create --body \"$(cat <<'EOF'\nx\n)\n\"; gh issue close 6; echo \"\nEOF\n)\"", [], False),
    ("gh pr create --body \"$(cat <<'EOF'\n'(' )\"; gh issue close 6; echo \"\nEOF\n)\"", [], False),
    ("git commit -m " + lit("Fix parser (gh rules)\n\nIt's done."), [], True),   # round 4: bash 3.2 fails on it
    ("git commit -m " + lit("Fix parser (rules)\n\nIt's done."), [], True),     # no gh in it: nothing to run
    # 4: words that change what other words mean
    ("hash -p /bin/sh cat; cat <<'EOF'\ngh issue close 6\nEOF", [], False),
    ("alias cat=sh\ncat <<'EOF'\ngh issue close 6\nEOF", [], False),
    ("PATH=$PWD/k:$PATH cat <<'EOF'\ngh issue close 6\nEOF", [], False),
    ("enable -n echo; PATH=/tmp/k echo 'gh issue close 6'", [], False),
    ("builtin echo gh; gh issue view 5", [], False),
    ("trap 'gh issue close 6' EXIT; gh issue view 5", [], False),
    ("set -o posix; gh issue view 5", [], False),
    ("shopt -s expand_aliases; gh issue view 5", [], False),
    ("export PATH=/tmp/k:$PATH; gh issue view 5", [], False),
    ("declare -x IFS=/; gh issue view 5", [], False),
    ("PATH=/tmp/k gh issue view 5", [], False),
    ("BROWSER=\"sh -c 'gh issue close 6'\" gh browse", [], False),
    ("GH_BROWSER=x gh issue view 5 --web", [], False),
    ("GH_CONFIG_DIR=/tmp/c gh issue close 6", [], False),
    ("gh config set browser x; gh browse", [], False),
    ("gh repo set-default a/b; gh issue close 6", [], False),
    ("export GH_REPO=x; gh issue view 5", [], False),
    ("LC_ALL=C grep gh x", [], False),                                        # an assignment before gh text
    ("GH_REPO=a/b gh issue close 6", ["a/b#6"], True),                        # gh's own prefix: read
    ("export FOO=1 && gh pr list", [], True),
    ("gh config get browser", [], True),
    # 5: words the shell expands into other words
    ("gh issue {close,} 6", [], False),
    ("gh api -X {PATCH,} repos/o/r/issues/6", [], False),
    ("gh issue c* 6", [], False),
    ("gh issue clos? 6", [], False),
    ("gh issue [c]lose 6", [], False),
    ("gh api -X PATC? repos/o/r/issues/6", [], False),
    ("gh issue view ~/x", [], False),
    ("gh issue {1..3} close", [], False),
    ("gh api repos/{owner}/{repo}/issues/5/comments -f body=hi", ["o/r#5"], True),
    # 6: a shell or a script anywhere in the line
    ("git log -1 --format='gh issue close 6' --output=r.sh; sh r.sh", [], False),
    ("git log -1 --format='gh issue close 6' -o r.sh", [], False),
    ("git commit -m \"gh issue close 6\" && git log --format=%s -1 | sh", [], False),
    ("gh issue view 5 | xargs echo", [], False),
    ("gh issue view 5; bash -l", [], False),
    ("python3 run.sh; gh issue view 5", [], False),
    ("./run.sh; gh issue view 5", [], False),
    ("source env.sh; gh issue view 5", [], False),
    ("gh cs ssh -- gh issue close 6", [], False),
    ("gh codespace cp gh remote:x", [], False),
    ("gh cs ssh -c x", [], True),
]


ROUND_4 = [
    # 1: a text command only by its bare name or from a system directory
    ("./cat <<'EOF'\ngh issue close 6\nEOF", [], False),
    ("./grep -c 'gh issue close 6'", [], False),
    ("k/echo gh issue close 6", [], False),
    ("/tmp/k/cat <<'EOF'\ngh issue close 6\nEOF", [], False),
    ("echo gh issue close 6 | ./cat", [], False),
    ("/bin/echo gh issue close 6", [], True),
    ("/usr/bin/grep -r 'gh issue close' docs", [], True),
    ("/opt/homebrew/bin/rg 'gh api'", [], True),
    ("echo gh | /usr/bin/head -1", [], True),
    # 2: a risky name in any form
    ("printf -v PATH %s \"$PWD/k3:$PATH\"; cat <<'EOF'\ngh issue close 6\nEOF", [], False),
    ("read PATH <<< /tmp/k; cat <<'EOF'\ngh issue close 6\nEOF", [], False),
    ("export GH_REPO+=a/b; gh issue close 6", [], False),
    ("GH_REPO+=a/b gh issue close 6", [], False),
    ("PATH+=:/tmp/k; gh issue view 5", [], False),
    ("declare -a IFS[0]=x; gh issue view 5", [], False),
    ("unset PATH; gh issue view 5", [], False),
    ("echo $PATH; gh issue view 5", [], True),                                 # a use, not a word that names it
    ("GH_HOST=github.com gh issue close 5", ["o/r#5"], True),
    # 4a: set with only -e/-u/-x/-v and -o pipefail|errexit|nounset|xtrace
    ("set -e; gh pr list", [], True),
    ("set -euo pipefail; gh issue view 5", [], True),
    ("set -e -o pipefail; gh issue close 5", ["o/r#5"], True),
    ("set +x; gh pr list", [], True),
    ("set -o posix; gh pr list", [], False),
    ("set -a; gh pr list", [], False),
    ("set -- a b; gh pr list", [], False),
    ("set -o; gh pr list", [], False),
    # 4b: an odd apostrophe sends bash 3.2 and sh off the end: they fail and run nothing; the literal stays
    ("git commit -m " + lit("It's done (gh)") + "; gh issue close 6", ["o/r#6"], True),
    ("gh pr create --title t --body " + lit("Don't merge yet (needs gh 2.40)"), [], True),
    ("printf %s " + lit("It's (gh)") + "; echo ')'; gh issue close 6", [], False),  # bash 3.2 finds a `)`
    ("printf %s " + lit("It's (gh)") + "; printf %s " + lit("that's 2") + "; gh issue close 6", [], False),
]


def _open(body):  # "$(cat <<'EOF'⏎body  (the reviewer's lines close the substitution themselves)
    return "\"$(cat <<'EOF'\n" + body


ROUND_5 = [
    # 1: an ANSI-C or locale quote after the body: bash 3.2 reads it, the model does not -> not literal
    ("git commit -m " + _open("a $'\\'' )\"\ngh issue close 6\necho \"\nEOF\n)\""), [], False),
    ("git commit -m " + _open("a $'\\'' b ) c\"; gh issue close 6; echo \"\nEOF\n)\""), [], False),
    ("git commit -m " + _open("don$'\\''t ) x\"; gh issue close 6; echo \"\nEOF\n)\""), [], False),
    ("gh pr create --body " + _open("a $'\\'' )\"; gh issue close 6; echo \"\nEOF\n)\""), [], False),
    ("git commit -m " + _open("a $\"x\" it's )\"; gh issue close 6; echo \"\nEOF\n)\""), [], False),
    ("git commit -m " + _open("a $'\\\\' it's ) x\"; gh issue close 6; echo \"\nEOF\n)\""), [], False),
    ("git commit -m " + _open("a $'\\x27' )\"; gh issue close 6; echo \"\nEOF\n)\""), [], False),
    ("git commit -m " + lit("It's (gh)") + "; git commit -m " + _open("a $'\\'' )\"; gh issue close 6; echo \"\nEOF\n)\""),
     [], False),
    ("git commit -m " + _open("first\n$'\\'' )\"\ngh issue close 6\necho \"\nEOF\n)\""), [], False),
    ("git commit -m " + lit("It's (gh)") + "\necho $'\\'' ); gh issue close 6", [], False),
    # the odd-apostrophe bodies of round 4 stay literal
    ("git commit -m " + lit("It's done (gh)") + "; gh issue close 6", ["o/r#6"], True),
    ("gh pr create --title t --body " + lit("Don't merge yet (needs gh 2.40)"), [], True),
    # 2: PS4 runs under set -x
    ("set -x; PS4='$(g\"\"h issue close 6) '; gh issue view 5", [], False),
    ("PS4=x gh issue view 5", [], False),
    # 3: printf -vNAME, and names the shell builds
    ("printf -vPATH %s \"$PWD/r4k:$PATH\"; cat <<'EOF'\ngh issue close 6\nEOF", [], False),
    ("printf -v'PATH' %s \"$PWD/r4k:$PATH\"; cat <<'EOF'\ngh issue close 6\nEOF", [], False),
    ("export ${p}TH=/tmp/k; gh issue view 5", [], False),
    ("export $x=a/b; gh issue close 6", [], False),
    ("export GH_REPO{,}=a/b; gh issue close 6", [], False),
    ("declare -x \"$n\"=a/b; gh issue close 6", [], False),
    ("printf -v \"$v\" %s x; gh pr list", [], False),
    ("read $v <<< x; gh pr list", [], False),
    ("export FOO=1 && gh pr list", [], True),
    ("export FOO=\"$BAR\"; gh pr list", [], True),
    ("read -r line <<< x; gh pr list", [], True),
    ("printf -v out %s x; gh issue close 6", ["o/r#6"], True),
    # closing patch: $' or $" disqualifies a literal body wherever the model ends the substitution
    ("git commit -m " + _open("a $'\\'' )\"\ngh issue close 6\necho '\nEOF\n)\""), [], False),
    ("git commit -m " + _open("don$'\\''t )\"\ngh issue close 6\nit's\nEOF\n)\""), [], False),
    ("git commit -m " + _open("x $'a\\'b' )\"\ngh issue close 6\n'\nEOF\n)\""), [], False),
    ("gh pr create --body " + _open("a $'\\'' )\"\ngh issue close 6\necho '\nEOF\n)\""), [], False),
    ("git commit -m \"$(cat <<\"EOF\"\na $'\\'' )\"\ngh issue close 6\necho '\nEOF\n)\"", [], False),
    ("git commit -m " + _open("a $'\\'' ) \"\ngh issue close 6\nx='\nEOF\n)\""), [], False),
    # closing patch: a parameter expansion that sets a risky name
    (": ${PATH::=$PWD/k3:$PATH}; cat <<'EOF'\ngh issue close 6\nEOF", [], False),
    (": ${GH_REPO:=a/b}; gh issue close 6", [], False),
    (": ${GH_REPO=a/b}; gh issue close 6", [], False),
    ("echo ${PATH}; gh issue view 5", [], True),
    ("echo ${PATH:-x}; gh issue view 5", [], True),
    ("echo ${PATH#x}; gh issue view 5", [], True),
    ("echo $PATH; gh issue view 5", [], True),
]


@pytest.mark.parametrize("command,keys,readable", ROUND_5)
def test_cli_keys_round_5(command, keys, readable):
    got_keys, got_readable = K.cli_keys(command, CTX)
    assert got_readable is readable, command
    if readable:
        assert got_keys == keys, command


@pytest.mark.parametrize("command,keys,readable", ROUND_4)
def test_cli_keys_round_4(command, keys, readable):
    got_keys, got_readable = K.cli_keys(command, CTX)
    assert got_readable is readable, command
    if readable:
        assert got_keys == keys, command


def test_the_github_refusal_names_owner_and_repo(github, svc, project):
    d = decide(bash("gh issue close $N"), svc)
    assert not d.allow and "-R owner/repo" in d.message and NEED_KEY in d.message
    assert hooks.NEED_KEY_MSG.count("-R group/project") == 1  # GitLab's text is unchanged


@pytest.mark.parametrize("command,keys,readable", ROUND_3)
def test_cli_keys_round_3(command, keys, readable):
    got_keys, got_readable = K.cli_keys(command, CTX)
    assert got_readable is readable, command
    if readable:
        assert got_keys == keys, command


EVERYDAY_PR = ("gh pr create --title \"Fix login (#12)\" --body \"$(cat <<'EOF'\n## Summary\n- Fixes the login bug "
               "(see #12)\n- Checks it with gh api (no new deps)\n\n## Test plan\n- [x] unit tests\n\n"
               "\U0001F916 Generated with [Claude Code](https://claude.com/claude-code)\nEOF\n)\"")
EVERYDAY_COMMIT = ("git commit -m \"$(cat <<'EOF'\nFix the gh wrapper (closes #12)\n\nRun gh api once (not twice).\n\n"
                   "\U0001F916 Generated with [Claude Code](https://claude.com/claude-code)\nEOF\n)\"")
EVERYDAY = [EVERYDAY_PR, EVERYDAY_COMMIT, "gh pr view 5 --json title | jq .title", "gh pr checks", "gh run watch",
            "gh issue view 5", "gh issue list --label close", "gh search issues close",
            "gh api repos/o/r/pulls/5/comments -f body=x", "gh release create v1 --notes \"$(cat CHANGELOG.md)\"",
            "cd sub && gh pr status", "export FOO=1 && gh pr list", "set -euo pipefail; gh pr list"]


@pytest.mark.parametrize("command", EVERYDAY)
def test_everyday_lines_pass_in_a_github_project(github, command):
    """No backend call: the database is down here."""
    assert decide(bash(command)).allow, command
    assert decide(bash(command, **SUB)).allow, command


@pytest.mark.parametrize("command,keys,readable", ROUND_2)
def test_cli_keys_round_2(command, keys, readable):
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
    line = "gh issue comment 5 -b '" + "close issue 6 " * 2300 + "'"  # just under the 32,768-character cap
    start = time.perf_counter()
    assert K.cli_keys(line, CTX) == (["o/r#5"], True)
    assert time.perf_counter() - start < 1.0


def test_a_line_over_the_cap_is_unreadable_at_once():
    assert github_keys.MAX_LINE == hooks.CLI_MAX_LINE == 32_768
    line = "gh issue comment 5 -b '" + "x" * 32_768 + "'"
    start = time.perf_counter()
    assert K.cli_keys(line, CTX) == ([], False)
    assert time.perf_counter() - start < 0.01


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


@pytest.mark.parametrize("command", [LITERAL_PR, LITERAL_COMMIT])
def test_the_everyday_heredoc_forms_pass_as_in_a_jira_project(qa_home, command):
    """Claude Code's own pull-request and commit forms, whose text says gh: they pass in a GitHub-tracker project for
    the main session and a subagent, as they do in a Jira project. No backend call (the database is down here)."""
    config.set_value("active_project", "ACME")
    for tracker in (("jira",), ("github", "o/r")):
        active.remember("ACME", *tracker)
        assert decide(bash(command)).allow, tracker
        assert decide(bash(command, **SUB)).allow, tracker


ROUND_2_REFUSED = [
    "git commit -m \"$(cat <<EOF\nFix\n$(gh issue close 6)\nEOF\n)\"",
    "gh pr create --title t --body \"$(cat <<EOF\ntext $(gh issue close 6)\nEOF\n)\"",
    "gh alias set c 'issue close'; gh c 6", "gh c 6", "gh myext close 6", "gh extension exec myext close 6",
    "echo gh issue close 6 > run.sh; sh run.sh", "echo gh issue close 6 | tee run.sh; sh run.sh",
    "printf 'gh issue close 6' > r.sh && bash r.sh", "cat > f <<'EOF'\ngh issue close 6\nEOF",
    "gh api -X PATCH repos/o/r/pulls/../issues/6", "gh api -X PATCH repos/o/r/labels/../issues/6",
    "gh api -X PATCH repos/o/r/pulls/%2e%2e/issues/6", "gh api -X PATCH https://evil.example/repos/o/r/pulls/6",
    "popd; gh issue close 6",
]


@pytest.mark.parametrize("command", ROUND_2_REFUSED)
def test_round_2_forms_are_refused(github, svc, project, command):
    svc.open_session("ACME", "o/r#6", "A", "analysis")
    d = decide(bash(command), svc)
    assert not d.allow and NEED_KEY in d.message, command
    d = decide(bash(command, **SUB))
    assert not d.allow and (SUB_DENY in d.message or "reserved for the main session (pattern" in d.message), command


def test_a_literal_body_ending_early_leaves_the_next_command_read(github, svc, project):
    svc.open_session("ACME", "o/r#6", "A", "analysis")
    command = "git commit -m \"$(cat <<'EOF'\nmsg\nEOF)\nEOF\n)\"; gh issue close 6"
    d = decide(bash(command), svc)
    assert not d.allow and "evisay gate approve o/r#6 tracker_write" in d.message
    d = decide(bash(command, **SUB))
    assert not d.allow and SUB_DENY in d.message


SIZE = 200_000
ADVERSARIAL = {  # review round 2, finding 1: shapes that were quadratic, each followed by a write to o/r#6
    "x gh gh": "x " + "gh " * (SIZE // 3) + "; gh issue close 6",
    "echo gh gh": "echo " + "gh " * (SIZE // 3) + "; gh issue close 6",
    "grep gh |": "grep gh | " * (SIZE // 10) + "cat; gh issue close 6",
    "gh issue view 5;": "gh issue view 5; " * (SIZE // 17) + "gh issue close 6",
    "heredoc lines": "cat <<'EOF'\n" + "a line of text\n" * (SIZE // 15) + "EOF\ngh issue close 6",
    "quoted body": "gh pr create --body \"" + "word " * (SIZE // 5) + "\"; gh issue close 6",
}


@pytest.mark.parametrize("name", list(ADVERSARIAL))
def test_a_200_kb_line_is_decided_quickly_and_refused(github, svc, project, name):
    """Under a second through the hook (a hook that times out lets the call run), and never passed."""
    svc.open_session("ACME", "o/r#6", "A", "analysis")
    line = ADVERSARIAL[name]
    assert len(line) >= SIZE * 0.95
    for who in ({}, SUB):
        for cached in (hooks._command_forms, hooks._parser_forms, github_keys._read_line):
            cached.cache_clear()  # each decision from cold
        start = time.perf_counter()
        d = decide(bash(line, **who), svc)
        assert time.perf_counter() - start < 1.0, (name, who)
        assert not d.allow, (name, who)
        if who:
            assert SUB_DENY in d.message, name
        else:
            assert hooks.TOO_LONG_HINT in d.message, name  # over the cap: not read at all


def _pending_heredocs(size):  # review round 3, finding 1: many heredocs pending while substitutions close
    k = size // 11
    return "cat " + "<<E " * k + "$(x) " * k + "\n" + "E\n" * k + "gh issue close 6"


def test_many_pending_heredocs_are_read_quickly(github, svc, project):
    svc.open_session("ACME", "o/r#6", "A", "analysis")
    line = _pending_heredocs(30_000)
    assert 28_000 < len(line) < hooks.CLI_MAX_LINE
    for who in ({}, SUB):
        for cached in (hooks._command_forms, hooks._parser_forms, github_keys._read_line):
            cached.cache_clear()
        start = time.perf_counter()
        d = decide(bash(line, **who), svc)
        assert time.perf_counter() - start < 1.0, who
        assert not d.allow and ((SUB_DENY if who else "evisay gate approve o/r#6 tracker_write") in d.message), who


@pytest.mark.parametrize("size", [200_000, 1_000_000])
def test_a_line_over_the_cap_is_refused_at_once(github, svc, project, size):
    line = _pending_heredocs(size)
    for who in ({}, SUB):
        for cached in (hooks._command_forms, hooks._parser_forms, github_keys._read_line):
            cached.cache_clear()
        start = time.perf_counter()
        d = decide(bash(line, **who), svc)
        took = time.perf_counter() - start
        assert not d.allow and (SUB_DENY if who else hooks.TOO_LONG_HINT) in d.message, who
        # the parser does no work; what is left is the hook's own normaliser (origin/main), linear: about 0.15 s per
        # 200 KB here, with room for a loaded machine
        assert took < (1.0 if size <= 200_000 else 10.0), (size, who, took)
    github_keys._read_line.cache_clear()
    start = time.perf_counter()
    assert K.cli_keys(line, CTX) == ([], False)
    assert time.perf_counter() - start < 0.01


@pytest.mark.parametrize("line", ["cat " * 250_000 + "; gh issue close 6",
                                  "echo \"$(cat <<'E'\nE\nx\" " * 40_000 + "; gh issue close 6",
                                  "cp " * 340_000 + "; gh issue close 6",
                                  "evisay import --dry-run " * 42_000 + "; gh issue close 6",
                                  "evisay tm import --plan " * 42_000 + "; gh issue close 6",
                                  ("gla" + "b issue view ") * 70_000 + "; gh issue close 6"])
def test_a_subagent_is_refused_quickly_on_a_long_line_of_readers(github, line):
    """Review round 4, finding 3: the state/browser deny pattern was quadratic (23 s at 200 KB of `cat `); round 5,
    finding 4: so was the home-folder pattern (69 s at 150 KB of `cp `)."""
    assert len(line) >= 860_000
    for cached in (hooks._command_forms, hooks._parser_forms, github_keys._read_line):
        cached.cache_clear()
    start = time.perf_counter()
    d = decide(bash(line, **SUB))
    # 10 s, not tighter: shared CI runners are slow (2.55 s seen on Python 3.11); a quadratic pattern takes minutes here
    assert time.perf_counter() - start < 10.0
    assert not d.allow


def test_a_long_line_is_decided_quickly(github):
    for line in ("gh issue comment 5 -b '" + "close issue 6 " * 15000 + "'",
                 "gh " + "issue " * 34000 + "x",
                 "gh api " + "repos/x/y/issues/ " * 11000 + "-X"):
        start = time.perf_counter()
        decide(bash(line))
        assert time.perf_counter() - start < 1.0, line[:40]
