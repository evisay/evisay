"""A GitHub default repository saved in mixed case (`evisay project set` keeps it as typed) is the same repository as
the plugin option, which is lower-cased: no conflict. Another repository still is one, and GitLab compares as typed."""
from evisay import plugin_config


def _opts(tracker, repo):
    return plugin_config.read_options({"CLAUDE_PLUGIN_OPTION_TRACKER": tracker,
                                       "CLAUDE_PLUGIN_OPTION_TRACKER_ACCESS": "api",
                                       "CLAUDE_PLUGIN_OPTION_TRACKER_TOKEN": "t0ken",
                                       "CLAUDE_PLUGIN_OPTION_PROJECT_KEY": "ACME",
                                       "CLAUDE_PLUGIN_OPTION_TRACKER_REPO": repo})


def _saved(svc, tracker, repo):
    svc.create_project("ACME", "Acme", {"tracker": {"type": tracker, "access": "api", "default_repo": repo}})


def test_a_mixed_case_saved_github_repository_is_no_conflict(svc):
    _saved(svc, "github", "Evisay/Acme-Notes")
    out = plugin_config.apply(_opts("github", "Evisay/Acme-Notes"), lambda: svc)
    assert "tracker_repo" not in out.get("pending", [])
    out = plugin_config.apply(_opts("github", "evisay/acme-notes"), lambda: svc)
    assert "tracker_repo" not in out.get("pending", [])


def test_another_github_repository_is_still_a_conflict(svc):
    _saved(svc, "github", "Evisay/Acme-Notes")
    out = plugin_config.apply(_opts("github", "evisay/other"), lambda: svc)
    assert "tracker_repo" in out.get("pending", [])


def test_gitlab_compares_as_typed(svc):
    _saved(svc, "gitlab", "Acme/Web")
    out = plugin_config.apply(_opts("gitlab", "acme/web"), lambda: svc)
    assert "tracker_repo" in out.get("pending", [])
