import dataclasses
import functools

import httpx
import pytest

from evisay import branches, code_hosts
from evisay.code_hosts import github as github_host

REPOS = {"web": {"remote": "acme/web"}}


def node(number, title, head):
    return {"number": number, "title": title, "headRefName": head, "baseRefName": "main",
            "state": "OPEN", "url": f"https://github.com/acme/web/pull/{number}"}


def use_transport(monkeypatch, handler):
    """Every GitHubHost the branch search builds talks to a MockTransport."""
    transport = httpx.MockTransport(handler)
    real = code_hosts.get("github")
    patched = dataclasses.replace(real, make=functools.partial(github_host.GitHubHost, transport=transport))
    monkeypatch.setitem(code_hosts._REGISTRY, "github", patched)


def test_token_without_gh_searches_through_graphql(monkeypatch):
    monkeypatch.setattr(branches, "_gh", lambda: None)
    monkeypatch.setenv("GITHUB_TOKEN", "t")
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json={"data": {"search": {"nodes": [
            node(42, "Share dialog", "feature/ACME-12-share"), node(43, "Other", "ACME-123-other")]}}})

    use_transport(monkeypatch, handler)
    out = branches.search_repos("ACME-12", REPOS)
    prs = [c for c in out if c["kind"] == "pull_request"]
    assert [p["number"] for p in prs] == [42]
    assert prs[0] == {"kind": "pull_request", "repo": "web", "number": 42, "title": "Share dialog",
                      "head_branch": "feature/ACME-12-share", "base_branch": "main", "state": "OPEN",
                      "url": "https://github.com/acme/web/pull/42", "found_by": "pull_request_search"}
    assert len(seen) == 1


def test_no_gh_and_no_token_skips_pr_search(monkeypatch):
    monkeypatch.setattr(branches, "_gh", lambda: None)
    assert branches.search_repos("ACME-12", REPOS) == []


def test_graphql_failure_is_a_search_failed_entry(monkeypatch):
    monkeypatch.setattr(branches, "_gh", lambda: None)
    monkeypatch.setenv("GITHUB_TOKEN", "secret-token")
    use_transport(monkeypatch, lambda request: httpx.Response(502))
    out = branches.search_repos("ACME-12", REPOS)
    assert len(out) == 1 and out[0]["kind"] == "search_failed" and out[0]["found_by"] == "pull_request_search"
    assert out[0]["repo"] == "web" and "502" in out[0]["reason"] and "secret-token" not in out[0]["reason"]


@pytest.mark.skip(reason="superseded by test_code_host_gitlab (GitLab plan)")
def test_unknown_host_is_a_search_failed_entry(monkeypatch):
    monkeypatch.setattr(branches, "_gh", lambda: None)
    out = branches.search_repos("ACME-12", {"web": {"remote": "acme/web", "host": "gitlab"}})
    assert len(out) == 1 and out[0]["kind"] == "search_failed"
    assert out[0]["found_by"] == "pull_request_search" and "gitlab" in out[0]["reason"]


def test_branch_search_reports_an_unknown_host(monkeypatch):
    monkeypatch.setattr(branches, "_gh", lambda: None)
    out = branches.search_repos("ACME-12", {"web": {"remote": "acme/web", "host": "bitbucket"}})
    assert len(out) == 1 and out[0]["kind"] == "search_failed"
    assert out[0]["found_by"] == "pull_request_search" and "bitbucket" in out[0]["reason"]


def _graphql_recorder(monkeypatch):
    monkeypatch.setattr(branches, "_gh", lambda: None)
    monkeypatch.setenv("GITHUB_TOKEN", "t")
    seen = []

    def handler(request):
        seen.append(str(request.url))
        return httpx.Response(200, json={"data": {"search": {"nodes": [node(42, "Share", "feature/ACME-12")]}}})

    use_transport(monkeypatch, handler)
    return seen


def test_search_repos_uses_the_given_github_api(monkeypatch):
    seen = _graphql_recorder(monkeypatch)
    out = branches.search_repos("ACME-12", REPOS, github_api="https://ghe.acme.io/api/v3")
    assert [c["number"] for c in out] == [42]
    assert seen == ["https://ghe.acme.io/api/graphql"]
    seen.clear()
    branches.search_repos("ACME-12", REPOS)  # no API given: github.com, as before
    assert seen == ["https://api.github.com/graphql"]


def test_story_changes_searches_the_projects_github_enterprise(svc, project, run_cli, monkeypatch):
    seen = _graphql_recorder(monkeypatch)
    svc.update_project_settings("ACME", 1, {
        "tracker": {"type": "jira", "access": "mcp"}, "code": {"repos": {"web": {"remote": "acme/web"}}},
        "code_hosts": {"github": {"base_url": "https://ghe.acme.io/api/v3"}}})
    out = run_cli("story", "changes", "ACME-12", "--project", "ACME")
    assert [c["number"] for c in out["changes"] if c["kind"] == "pull_request"] == [42]
    assert seen == ["https://ghe.acme.io/api/graphql"]


def _gh_recorder(monkeypatch):
    import json
    import subprocess
    calls = []

    def run(args, **kw):
        calls.append(kw)
        return subprocess.CompletedProcess(args, 0, stdout=json.dumps([node(42, "Share", "feature/ACME-12")]), stderr="")

    monkeypatch.setattr(subprocess, "run", run)
    return calls


def test_gh_pr_list_gets_the_enterprise_host(monkeypatch):
    calls = _gh_recorder(monkeypatch)
    github_host.GitHubHost(None, api="https://ghe.example/api/v3", gh="/usr/bin/gh").search_pull_requests("acme/web", "x")
    assert calls[0]["env"]["GH_HOST"] == "ghe.example"
    assert calls[0]["env"]["PATH"] == __import__("os").environ["PATH"]  # the rest of the environment is kept


def test_gh_pr_list_on_github_com_has_no_gh_host(monkeypatch):
    calls = _gh_recorder(monkeypatch)
    github_host.GitHubHost(None, gh="/usr/bin/gh").search_pull_requests("acme/web", "x")
    github_host.GitHubHost(None, api="https://api.github.com", gh="/usr/bin/gh").search_pull_requests("acme/web", "x")
    assert all("env" not in kw for kw in calls) and len(calls) == 2
