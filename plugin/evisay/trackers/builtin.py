"""The built-in trackers. Connector classes are imported when a connector is made, not here, so the registry
loads without the connectors."""
from __future__ import annotations

from evisay import integrations, trackers
from evisay.errors import Invalid
from evisay.trackers.github_keys import GitHubKeys, github_mcp_issue_key
from evisay.trackers.keys import AzureKeys, GitLabKeys, JiraStyleKeys


def _youtrack(tracker: dict, token: str):
    from evisay.connectors.youtrack import YouTrackConnector

    return YouTrackConnector(tracker["base_url"], token, tracker.get("fields"),
                             token_alias=tracker.get("token_alias") or "youtrack")


def _jira(tracker: dict, token: str):
    from evisay.connectors.jira import JiraConnector

    return JiraConnector(tracker["base_url"], token, email=tracker.get("email"), fields=tracker.get("fields"),
                         token_alias=tracker.get("token_alias") or "jira")


def _azure(tracker: dict, token: str):
    from evisay.connectors.azure import AzureBoardsConnector

    if not tracker.get("project"):
        raise Invalid(f"project {tracker.get('project_key') or '<KEY>'}: set tracker.project "
                      "(the Azure DevOps team project)")
    return AzureBoardsConnector(tracker["base_url"], token, tracker["project"], fields=tracker.get("fields"),
                                bugs=tracker.get("bugs"), token_alias=tracker.get("token_alias") or "azure",
                                bearer=bool(tracker.get("bearer")))


def _gitlab(tracker: dict, token: str):
    from evisay.connectors.gitlab import GitLabIssuesConnector

    return GitLabIssuesConnector(tracker.get("base_url"), token, default_repo=tracker.get("default_repo"),
                                 repos=tracker.get("repos"), group=tracker.get("group"), bugs=tracker.get("bugs"),
                                 token_alias=tracker.get("token_alias") or "gitlab")


def _github(tracker: dict, token: str):
    from evisay.connectors.github_issues import GitHubIssuesConnector

    return GitHubIssuesConnector(tracker.get("base_url"), token, default_repo=tracker.get("default_repo"),
                                 repos=tracker.get("repos"), bugs=tracker.get("bugs"),
                                 token_alias=tracker.get("token_alias") or "github")


def _azure_mcp_unsupported(tracker: dict) -> str | None:
    from evisay.vendors.azure import is_services

    base_url = tracker.get("base_url")
    if base_url and not is_services(base_url):
        return "Azure DevOps Server: Microsoft's MCP servers support only Azure DevOps Services; use tracker access api"
    return None


def _hints(tracker: str, own: tuple[str, ...]) -> tuple[str, ...]:
    """The tracker's own MCP hints plus the ones the integration catalog recognises for it."""
    try:
        recognised = integrations.recognise_hints("trackers", tracker)
    except Invalid:  # a tracker the integration catalog does not list
        recognised = ()
    return tuple(dict.fromkeys(own + recognised))


trackers.register(trackers.TrackerType(
    name="youtrack", label="YouTrack", default_token_alias="youtrack", default_base_url=None, needs_email=False,
    mcp_hints=_hints("youtrack", ("youtrack",)), keys=JiraStyleKeys("/issue/{key}"), make_connector=_youtrack))
trackers.register(trackers.TrackerType(
    name="jira", label="Jira", default_token_alias="jira", default_base_url=None, needs_email=True,
    mcp_hints=_hints("jira", ("atlassian", "jira")), keys=JiraStyleKeys("/browse/{key}"), make_connector=_jira))
trackers.register(trackers.TrackerType(
    name="azure", label="Azure Boards", default_token_alias="azure", default_base_url=None, needs_email=False,
    mcp_hints=_hints("azure", ("azure-devops", "azure_devops", "azuredevops", "ado")), keys=AzureKeys(),
    make_connector=_azure, mcp_unsupported=_azure_mcp_unsupported))
trackers.register(trackers.TrackerType(
    name="gitlab", label="GitLab", default_token_alias="gitlab", default_base_url="https://gitlab.com",
    needs_email=False, mcp_hints=_hints("gitlab", ("gitlab",)), keys=GitLabKeys(), make_connector=_gitlab))
trackers.register(trackers.TrackerType(
    name="github", label="GitHub Issues", default_token_alias="github", default_base_url="https://github.com",
    needs_email=False, mcp_hints=_hints("github", ("github",)), keys=GitHubKeys(), make_connector=_github,
    mcp_issue_key=github_mcp_issue_key))
