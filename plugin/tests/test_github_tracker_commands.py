"""The story and bug commands in a project whose tracker is GitHub Issues: keys reach the connector unchanged."""
import json

import httpx
import pytest

from pathlib import Path

from evisay import config, connectors
from evisay.connectors.github_issues import GitHubIssuesConnector

FIX = json.loads((Path(__file__).parent / "fixtures" / "github" / "issue-5.json").read_text())
REPO = "/repos/acme/notes"
DEFAULT_REPO_NOTE = "tracker.default_repo"


@pytest.fixture
def gh(run_cli, svc, monkeypatch):
    """A project ACME on GitHub Issues with a connector over recorded responses; `gh.calls` lists the requests."""
    state = {"calls": []}
    table = {
        ("GET", f"{REPO}/issues/5"): httpx.Response(200, json=FIX),
        ("GET", f"{REPO}/issues/5/comments"): httpx.Response(200, json=[]),
        **{("GET", f"{REPO}/issues/5/{tail}"): httpx.Response(200, json=[])
           for tail in ("sub_issues", "dependencies/blocked_by", "dependencies/blocking", "timeline")},
        ("POST", f"{REPO}/issues/5/comments"): httpx.Response(201, json={"id": 4242}),
        ("POST", f"{REPO}/issues/5/labels"): httpx.Response(200, json=[{"name": "checked"}]),
        ("GET", f"{REPO}/labels"): httpx.Response(200, json=[{"name": "bug"}]),
        ("GET", f"{REPO}/milestones"): httpx.Response(200, json=[{"title": "v1", "number": 3}]),
        ("GET", "/orgs/acme/issue-types"): httpx.Response(404),
        ("POST", f"{REPO}/issues"): httpx.Response(201, json={"id": 3003, "number": 31, "labels": [{"name": "bug"}],
                                                              "assignees": [], "type": None}),
    }

    def handler(request):
        state["calls"].append(request)
        return table.get((request.method, request.url.path), httpx.Response(404, json={"message": "Not Found"}))

    svc.create_project("ACME", "Acme Notes", {"tracker": {"type": "github", "default_repo": "acme/notes"},
                                              "bugs": {"labels": ["bug"]}})
    run_cli("project", "use", "ACME")
    monkeypatch.setattr(connectors, "for_project", lambda project: GitHubIssuesConnector(
        None, "tok", default_repo="acme/notes", bugs=project.settings.get("bugs"),
        transport=httpx.MockTransport(handler)))
    return type("GH", (), {"calls": state["calls"], "run_cli": staticmethod(run_cli), "svc": svc})


def test_story_fetch_reads_a_key_in_any_case_and_a_short_number(gh):
    out = gh.run_cli("story", "fetch", "Acme/Notes#5")
    assert out["issue"]["key"] == "acme/notes#5"
    assert gh.run_cli("story", "fetch", "#5")["issue"]["key"] == "acme/notes#5"  # tracker.default_repo
    assert gh.run_cli("story", "fetch", "no-key", ok=False)["error"]["code"] == "invalid"


def test_story_comment_needs_the_gate_then_posts(gh, tmp_path):
    body = tmp_path / "c.md"
    body.write_text("Q1?")
    out = gh.run_cli("story", "comment", "Acme/Notes#5", "--body-file", body, ok=False)
    assert out["error"]["code"] == "not_approved" and gh.calls == []
    gh.svc.open_session("ACME", "acme/notes#5", "A", "analysis")
    gh.svc.approve_gate("acme/notes#5", "tracker_write")
    assert gh.run_cli("story", "comment", "Acme/Notes#5", "--body-file", body)["comment_id"] == "4242"
    assert json.loads([c for c in gh.calls if c.method == "POST"][0].content) == {"body": "Q1?"}


def test_story_tag_posts_the_label(gh):
    gh.svc.open_session("ACME", "acme/notes#5", "A", "analysis")
    gh.svc.approve_gate("acme/notes#5", "tracker_write")
    assert gh.run_cli("story", "tag", "acme/notes#5", "checked")["tagged"] == "checked"
    assert [json.loads(c.content) for c in gh.calls if c.url.path == f"{REPO}/issues/5/labels"] == [
        {"labels": ["checked"]}]


def test_bug_fields_lists_the_repositorys_fields(gh):
    fields = gh.run_cli("bug", "fields")["fields"]
    assert [f["id"] for f in fields] == ["title", "description", "labels", "milestone", "assignees"]


def test_bug_create_files_in_the_default_repository_and_keeps_the_key(gh, tmp_path):
    f = tmp_path / "bug.json"
    f.write_text(json.dumps({"summary": "Cart breaks", "description": "Steps", "fields": {"labels": ["ui"]}}))
    out = gh.run_cli("bug", "create", "--file", f)
    assert out["key"] == "acme/notes#31"
    assert out["bug"]["tracker_url"] == "https://github.com/acme/notes/issues/31"
    posted = [json.loads(c.content) for c in gh.calls if (c.method, c.url.path) == ("POST", f"{REPO}/issues")]
    assert posted == [{"title": "Cart breaks", "body": "Steps", "labels": ["bug", "ui"]}]


def test_story_keys_reads_a_short_reference_in_a_github_repository(gh, tmp_path):
    f = tmp_path / "pr.txt"
    f.write_text("Fixes #7 and Acme/Notes#8")
    out = gh.run_cli("story", "keys", "--text-file", f, "--repo", "o/r", "--host", "github")
    assert out["keys"] == ["o/r#7", "acme/notes#8"]
    assert out["urls"][0] == "https://github.com/o/r/issues/7"


def test_branch_search_counts_a_branch_only_in_the_keys_own_repository():
    from evisay.trackers.github_keys import GitHubKeys

    keys = GitHubKeys()
    assert keys.in_repo("acme/notes#5", "Acme/Notes") and not keys.in_repo("acme/notes#5", "acme/other")


def test_setup_check_asks_for_a_default_repository_as_for_gitlab(run_cli, svc):
    svc.create_project("ACME", "Acme Notes", {"tracker": {"type": "github"}})
    run_cli("project", "use", "ACME")
    config.set_secret("github", "tok")
    assert any(DEFAULT_REPO_NOTE in h for h in run_cli("setup", "check")["hints"])
    run_cli("project", "set", "ACME", "tracker.default_repo", "acme/notes", "--base-version", 1)
    assert not any(DEFAULT_REPO_NOTE in h for h in run_cli("setup", "check")["hints"])
