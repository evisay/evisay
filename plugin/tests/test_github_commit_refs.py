"""A code.repos entry with no `host` is a GitHub repository: a plain `#12` in its commits is the issue of a GitHub
Issues project when the entry's remote is the issue's own repository, and no one's elsewhere."""
import os
import subprocess

from evisay import branches, trackers

ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.test",
       "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.test"}
KEYS = trackers.get("github").keys


def git(*args, cwd=None):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, env={**os.environ, **ENV})


def clone_with(tmp_path, subject):
    origin, work = tmp_path / "o.git", tmp_path / "w"
    git("init", "-q", "--bare", "-b", "main", str(origin))
    git("clone", "-q", str(origin), str(work))
    (work / "f.txt").write_text("x")
    git("add", ".", cwd=work)
    git("commit", "-qm", subject, cwd=work)
    git("push", "-q", "origin", "HEAD:refs/heads/main", cwd=work)
    return work


def commits(key, repo):
    return [c["subject"] for c in branches.search_repos(key, {"app": repo}, use_gh=False, keys=KEYS)
            if c["kind"] == "commit"]


def test_a_plain_number_is_found_in_the_issues_own_repository(tmp_path):
    work = clone_with(tmp_path, "Fixes #12")
    assert commits("acme/notes#12", {"path": str(work), "remote": "acme/notes"}) == ["Fixes #12"]


def test_a_plain_number_is_not_found_in_another_repository(tmp_path):
    work = clone_with(tmp_path, "Fixes #12")
    assert commits("acme/notes#12", {"path": str(work), "remote": "acme/other"}) == []
