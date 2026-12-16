import re

from evisay import trackers
from evisay.trackers.github_keys import GitHubKeys, github_mcp_issue_key, web_host
from evisay.trackers.keys import KeyContext, slug

K = GitHubKeys()
PR = KeyContext(kind="pr", repo="o/r", repo_host="github")


def test_parse_forms_give_one_key():
    assert K.parse("Evisay/Acme-Notes#0012") == "evisay/acme-notes#12"
    assert K.parse("#12", KeyContext(default_repo="evisay/acme-notes")) == "evisay/acme-notes#12"
    assert K.parse("12", KeyContext(default_repo="o/r")) == "o/r#12"
    assert K.parse("https://github.com/O/R/issues/5") == "o/r#5"
    assert K.at_start("O/R#7 is the one") == "o/r#7"


def test_parse_refuses_what_is_not_a_key():
    assert K.parse("#12") is None and K.parse("a/b/c#1") is None and K.parse("o/r#0") is None
    for raw in ("r#5", "o/r#", "o/r#5x", "PROJ-12", "-o/r#5", "o//r#5", "o/r#1234567890", ""):
        assert K.parse(raw, KeyContext(default_repo="o/r")) is None, raw
    assert K.at_start("a/b/c#1") is None


def test_url_follows_the_web_host():
    assert K.url(None, "o/r#5") == "https://github.com/o/r/issues/5"
    assert K.url("https://ghe.example/api/v3", "o/r#5") == "https://ghe.example/o/r/issues/5"
    assert K.url("https://h.example/org", "a/b#c!d?e") == "https://h.example/a/b/issues/c%21d%3Fe"


def test_web_host():
    for base in (None, "", "https://github.com", "https://api.github.com", "https://GitHub.com/"):
        assert web_host(base) == "github.com"
    assert web_host("https://ghe.example") == "ghe.example"
    assert web_host("https://ghe.example/api/v3") == "ghe.example"


def test_from_url_reads_issues_on_the_tracker_host_only():
    assert K.from_url("https://github.com/O/R/issues/5#issuecomment-1") == "o/r#5"
    assert K.from_url("https://github.com/o/r/issues/5/") == "o/r#5"
    assert K.from_url("https://github.com/o/r/issues/5?x=1") == "o/r#5"
    assert K.from_url("https://github.com/o/r/pull/5") is None and K.foreign_url("https://github.com/o/r/pull/5")
    assert K.from_url("https://github.com/o/r/issues/0") is None
    assert K.from_url("https://gitlab.com/o/r/-/issues/5") is None
    assert not K.foreign_url("https://gitlab.com/o/r/-/issues/5")
    assert K.foreign_url("https://github.com/o/r") and not K.foreign_url("https://github.com/o/r/issues/5")
    ghe = KeyContext(base_url="https://ghe.example/api/v3")
    assert K.from_url("https://ghe.example/o/r/issues/5", ghe) == "o/r#5"
    assert K.from_url("https://github.com/o/r/issues/5", ghe) is None


def test_find_in_pr_text_and_prompts():
    assert [m.key for m in K.find("Fixes #7 and x/y#8", PR)] == ["o/r#7", "x/y#8"]
    assert [m.key for m in K.find("Fixes #7", KeyContext(kind="pr", repo="g/p", repo_host="gitlab"))] == []
    assert [m.key for m in K.find("story #7", KeyContext(kind="prompt", default_repo="o/r"))] == ["o/r#7"]
    assert K.find("see #7 in the long sentence here", KeyContext(kind="prompt", default_repo="o/r")) == []
    assert [m.key for m in K.find("see https://github.com/o/r/issues/9.", KeyContext())] == ["o/r#9"]


def test_an_evisay_key_is_never_a_match():
    assert K.find("PROJ-T1 and PROJ-12", KeyContext(kind="prompt", default_repo="o/r")) == []
    assert K.parse("PROJ-T1", KeyContext(default_repo="o/r")) is None


def test_branch_and_commit_patterns():
    assert K.branch_pattern("o/r#12").match("12-rename") and not K.branch_pattern("o/r#12").match("112-x")
    assert K.commit_needle("o/r#12") == "#12"
    assert K.commit_pattern("o/r#12", "github", "o/r").search("fix (#12)")
    assert not K.commit_pattern("o/r#12", "github", "x/y").search("fix (#12)")
    assert not K.commit_pattern("o/r#12", "gitlab", "o/r").search("fix (#12)")
    assert K.commit_pattern("o/r#12", None, None).search("Fixes O/R#12.")
    assert not K.commit_pattern("o/r#12", "github", "o/r").search("fix #123")
    assert K.commit_pattern("PROJ-12", "github", "o/r").pattern == "(?!)"


def test_walk_keys_reads_issue_number_with_owner_and_repo():
    assert K.walk_keys({"owner": "O", "repo": "R", "issue_number": 5}, text=False) == (["o/r#5"], False)
    assert K.walk_keys({"issue_number": 5}, text=False) == ([], True)
    assert K.walk_keys({"issue_number": 5}, KeyContext(default_repo="o/r"), text=False) == (["o/r#5"], False)
    assert K.walk_keys({"owner": "o", "issue_number": 5}, KeyContext(default_repo="x/y"), text=False) == ([], True)
    assert K.walk_keys({"owner": "o", "repo": "r", "issue_number": "five"}, text=False) == ([], True)
    assert K.walk_keys({"owner": "o", "repo": "r", "issue_number": 0}, text=False) == ([], True)
    assert K.walk_keys({"owner": "o", "repo": "r", "number": 5, "issue": 6}, text=False) == ([], False)
    assert K.walk_keys({"body": "see x/y#9"}, KeyContext()) == (["x/y#9"], False)


def test_mcp_issue_key():
    assert github_mcp_issue_key({"owner": "o", "repo": "r", "issue_number": 5, "body": "see x/y#9"}) == "o/r#5"
    assert github_mcp_issue_key({"owner": "O", "repo": "R", "issue_number": "05"}) == "o/r#5"
    assert github_mcp_issue_key({"owner": "o", "repo": "r"}) is None
    assert github_mcp_issue_key({"owner": "o", "issue_number": 5}) is None
    assert github_mcp_issue_key({"owner": "o", "repo": "r", "issue_number": True}) is None
    assert github_mcp_issue_key({"owner": "o", "repo": "r", "issue_number": 0}) is None


def test_cli_keys_read_gh():  # the gh reader itself: test_gh_issue_rules.py
    assert K.cli_key("gh issue close 5 -R o/r") == "o/r#5"
    assert K.cli_keys("gh issue close 5 -R o/r") == (["o/r#5"], True)


def test_format_attributes_and_slug():
    assert K.example == "owner/repo#123" and K.path_keys is True
    assert K.unreadable_hint == "pass owner and repo (owner/repo) with the issue number"
    assert K.key_project("o/r#5") == "o/r" and K.in_repo("o/r#5", "O/R") and not K.in_repo("o/r#5", "o/x")
    assert re.fullmatch(r"[A-Za-z0-9_-]+", slug("o/r#5"))


def test_registered_as_github_issues():
    t = trackers.get("github")
    assert t.label == "GitHub Issues" and t.default_token_alias == "github"
    assert t.default_base_url == "https://github.com" and not t.needs_email
    assert isinstance(t.keys, GitHubKeys) and t.mcp_issue_key is github_mcp_issue_key
