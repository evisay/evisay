"""The PR check on GitHub with GitHub Issues as the tracker: the job's own token and the pull request's repository
are the defaults; every other tracker, and a GitLab host, is prepared as before."""
import uuid
from pathlib import Path

import psycopg
import pytest
import yaml
from psycopg.conninfo import make_conninfo

from evisay import ci, secrets
from evisay.service import Service
from evisay.storage.db import Database

REPO = "acme/notes"
TOKEN = "ghs_job_token_secret_123"
OWN = "ghp_personal_token_456"
ROOT = Path(__file__).parents[2]
ACTION = ROOT / ".github/actions/pr-check/action.yml"
GH_TRACKER = {"CLAUDE_PLUGIN_OPTION_PROJECT_KEY": "ACME", "CLAUDE_PLUGIN_OPTION_TRACKER": "github"}
JIRA = {"CLAUDE_PLUGIN_OPTION_PROJECT_KEY": "ACME", "CLAUDE_PLUGIN_OPTION_TRACKER": "jira",
        "CLAUDE_PLUGIN_OPTION_TRACKER_URL": "https://acme.atlassian.net",
        "CLAUDE_PLUGIN_OPTION_TRACKER_EMAIL": "a@example.test", "CLAUDE_PLUGIN_OPTION_TRACKER_TOKEN": "jira-tok"}


@pytest.fixture
def local(qa_home, db, monkeypatch):
    svc = Service.for_local_user(db, "tester")
    monkeypatch.setattr(ci, "_backend", lambda: svc)
    return svc


def prepare(env, tmp_path, host="github", host_url=None):
    return ci.prepare(env, tmp_path / "ws", REPO, 7, "abc1234", host=host, host_url=host_url)


def tracker_of(svc):
    return svc.get_project("ACME").settings["tracker"]


def test_github_tracker_uses_the_job_token_and_the_pr_repository(local, tmp_path, capsys):
    state = prepare({**GH_TRACKER, "GITHUB_TOKEN": TOKEN}, tmp_path)
    tracker = tracker_of(local)
    assert tracker["type"] == "github" and tracker["default_repo"] == REPO
    assert tracker["token_alias"] == "github" and "bearer" not in tracker
    assert secrets.provider().get("github") == TOKEN
    assert state["mode"] == "throwaway"
    seen = capsys.readouterr()
    assert TOKEN not in seen.out and TOKEN not in seen.err
    assert TOKEN not in ci.state_file().read_text()
    assert TOKEN not in str(local.get_project("ACME").settings)


def test_explicit_tracker_token_and_repo_win(local, tmp_path):
    env = {**GH_TRACKER, "GITHUB_TOKEN": TOKEN, "CLAUDE_PLUGIN_OPTION_TRACKER_TOKEN": OWN,
           "CLAUDE_PLUGIN_OPTION_TRACKER_REPO": "other/issues"}
    prepare(env, tmp_path)
    assert tracker_of(local)["default_repo"] == "other/issues"
    assert secrets.provider().get("github") == OWN


def test_jira_on_a_github_host_is_prepared_as_before(local, tmp_path):
    state = prepare({**JIRA, "GITHUB_TOKEN": TOKEN}, tmp_path)
    assert {k: v for k, v in state.items() if k != "started_at"} == {
        "mode": "throwaway", "reason": "no EVISAY_DATABASE_URL", "project": "ACME", "repo": REPO, "pr": 7,
        "head_sha": "abc1234"}
    tracker = tracker_of(local)
    assert tracker["type"] == "jira" and "default_repo" not in tracker
    assert secrets.provider().get("github") is None
    assert secrets.provider().get(tracker["token_alias"]) == "jira-tok"


def test_gitlab_host_with_a_github_tracker_gets_no_shared_token(local, tmp_path):
    env = {**GH_TRACKER, "GITHUB_TOKEN": TOKEN, "EVISAY_GITLAB_TOKEN": "glpat-x",
           "CLAUDE_PLUGIN_OPTION_TRACKER_REPO": "other/issues"}
    prepare(env, tmp_path, host="gitlab", host_url="https://gitlab.example.test")
    assert tracker_of(local)["default_repo"] == "other/issues"
    assert secrets.provider().get("github") is None


def test_gitlab_host_with_a_github_tracker_does_not_default_the_repo(local, tmp_path):
    prepare({**GH_TRACKER, "GITHUB_TOKEN": TOKEN}, tmp_path, host="gitlab", host_url="https://gitlab.example.test")
    assert "default_repo" not in tracker_of(local)


def test_no_token_anywhere_keeps_the_repo_default_and_does_not_fail(local, tmp_path, monkeypatch):
    monkeypatch.setattr("subprocess.run", lambda *a, **k: (_ for _ in ()).throw(OSError("no gh")))
    prepare(dict(GH_TRACKER), tmp_path)
    assert tracker_of(local)["default_repo"] == REPO
    assert secrets.provider().get("github") is None


@pytest.fixture
def remote(pg_uri_b):
    name = f"cigh_{uuid.uuid4().hex[:12]}"
    with psycopg.connect(pg_uri_b, autocommit=True) as conn:
        conn.execute(f"create database {name}")
    uri = make_conninfo(pg_uri_b, dbname=name)
    Database.open({"database_url": uri})
    yield uri
    with psycopg.connect(pg_uri_b, autocommit=True) as conn:
        conn.execute(f"drop database if exists {name} with (force)")


def test_shared_project_with_a_github_tracker_gets_the_job_token(qa_home, remote, tmp_path):
    shared = Service.for_local_user(Database.open({"database_url": remote}), "t")
    shared.create_project("ACME", "Acme", {"tracker": {"type": "github", "access": "api", "token_alias": "team-gh",
                                                       "default_repo": "acme/issues"}})
    before = shared.get_project("ACME")
    state = prepare({**GH_TRACKER, "GITHUB_TOKEN": TOKEN, "EVISAY_DATABASE_URL": remote}, tmp_path)
    assert state["mode"] == "knowledge"
    assert secrets.provider().get("team-gh") == TOKEN
    assert shared.get_project("ACME").settings == before.settings
    assert TOKEN not in ci.state_file().read_text()


def test_shared_project_with_another_tracker_gets_no_job_token(qa_home, remote, tmp_path):
    shared = Service.for_local_user(Database.open({"database_url": remote}), "t")
    shared.create_project("ACME", "Acme", {"tracker": {"type": "jira", "access": "api", "token_alias": "team-jira",
                                                       "base_url": "https://acme.atlassian.net"}})
    env = {**JIRA, "GITHUB_TOKEN": TOKEN, "EVISAY_DATABASE_URL": remote}
    del env["CLAUDE_PLUGIN_OPTION_TRACKER_TOKEN"]
    prepare(env, tmp_path)
    assert secrets.provider().get("team-jira") is None and secrets.provider().get("github") is None


def test_enterprise_server_runner_defaults_the_tracker_url_from_github_api_url(local, tmp_path):
    prepare({**GH_TRACKER, "GITHUB_TOKEN": TOKEN, "GITHUB_API_URL": "https://ghe.example/api/v3"}, tmp_path)
    assert tracker_of(local)["base_url"] == "https://ghe.example/api/v3"


def test_a_ghe_com_api_url_is_not_used_as_the_tracker_url(local, tmp_path):
    prepare({**GH_TRACKER, "GITHUB_TOKEN": TOKEN, "GITHUB_API_URL": "https://api.acme.ghe.com"}, tmp_path)
    assert "base_url" not in tracker_of(local)


def test_github_com_runner_keeps_the_default_url(local, tmp_path):
    prepare({**GH_TRACKER, "GITHUB_TOKEN": TOKEN, "GITHUB_API_URL": "https://api.github.com/"}, tmp_path)
    assert "base_url" not in tracker_of(local)  # the connector's default is github.com


def test_an_explicit_tracker_url_wins_over_github_api_url(local, tmp_path):
    prepare({**GH_TRACKER, "GITHUB_TOKEN": TOKEN, "GITHUB_API_URL": "https://ghe.example/api/v3",
             "CLAUDE_PLUGIN_OPTION_TRACKER_URL": "https://other.example"}, tmp_path)
    assert tracker_of(local)["base_url"] == "https://other.example"


def test_github_api_url_is_not_used_for_another_tracker_or_host(local, tmp_path):
    prepare({**JIRA, "GITHUB_TOKEN": TOKEN, "GITHUB_API_URL": "https://ghe.example/api/v3"}, tmp_path)
    assert tracker_of(local)["base_url"] == "https://acme.atlassian.net"


def test_the_github_token_is_stripped_like_the_host_token():
    assert ci.github_token({"GITHUB_TOKEN": f"  {TOKEN}\n"}) == TOKEN
    assert ci.github_token({"GITHUB_TOKEN": "  ", "GH_TOKEN": f" {OWN} "}) == OWN


def test_action_prepare_step_has_the_token_in_env_only():
    steps = yaml.safe_load(ACTION.read_text())["runs"]["steps"]
    prepare_step = next(s for s in steps if s.get("id") == "prepare")
    assert prepare_step["env"]["GITHUB_TOKEN"] == "${{ inputs.github-token || github.token }}"
    for step in steps:
        run = step.get("run") or ""
        assert "inputs.github-token" not in run and "github.token" not in run, step.get("name")
