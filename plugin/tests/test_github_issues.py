import json
from pathlib import Path

import httpx
import pytest

from evisay.connectors.github_issues import GitHubIssuesConnector
from evisay.errors import Invalid, NotFound, Unavailable

FIX = Path(__file__).parent / "fixtures" / "github"
TOKEN = "ghp_SECRET_TOKEN_123"
ISSUE = "/repos/acme/notes/issues/5"


def fx(name):
    return json.loads((FIX / name).read_text())


def routes():
    return {
        ("GET", ISSUE): lambda r: httpx.Response(200, json=fx("issue-5.json")),
        ("GET", f"{ISSUE}/comments"): lambda r: httpx.Response(200, json=fx("comments-5.json")),
        ("GET", f"{ISSUE}/parent"): lambda r: httpx.Response(200, json=fx("parent-5.json")),
        ("GET", f"{ISSUE}/sub_issues"): lambda r: httpx.Response(200, json=fx("sub-issues-5.json")),
        ("GET", f"{ISSUE}/dependencies/blocked_by"): lambda r: httpx.Response(200, json=fx("blocked-by-5.json")),
        ("GET", f"{ISSUE}/dependencies/blocking"): lambda r: httpx.Response(200, json=fx("blocking-5.json")),
        ("GET", f"{ISSUE}/timeline"): lambda r: httpx.Response(200, json=fx("timeline-5.json")),
        ("GET", "/repos/acme/notes/issues/12"): lambda r: httpx.Response(200, json=fx("pull-as-issue-12.json")),
        ("GET", "/search/issues"): lambda r: httpx.Response(200, json=fx("search.json")),
        ("POST", "/graphql"): lambda r: httpx.Response(200, json=fx("graphql-linked-5.json")),
    }


def connector(over=None, calls=None, base_url=None, **kw):
    """A connector over recorded responses; `over` replaces routes (a Response or a callable); requests go to `calls`."""
    table = {**routes(), **(over or {})}
    calls = calls if calls is not None else []

    def handler(request: httpx.Request):
        calls.append(request)
        got = table.get((request.method, request.url.path))
        if got is None:
            return httpx.Response(404, json={"message": "Not Found"})
        return got(request) if callable(got) else got

    kw.setdefault("default_repo", "acme/notes")
    return GitHubIssuesConnector(base_url, TOKEN, transport=httpx.MockTransport(handler), **kw)


def paths(calls):
    return [(c.method, c.url.path) for c in calls]


# --- fetch_issue ------------------------------------------------------------------------------------


def test_fetch_issue_maps_the_issue():
    got = connector().fetch_issue("Acme/Notes#5")
    assert got.key == "acme/notes#5"
    assert got.title == "Checkout fails on empty cart"
    assert got.status == "Closed (completed)"
    assert got.sprint == "Sprint 4" and got.fix_versions == ["Sprint 4"]
    assert got.url == "https://github.com/acme/notes/issues/5"
    assert got.description.startswith("Steps are in the screenshot")
    assert got.raw["number"] == 5


def test_comments_are_mapped_with_login_created_and_text():
    got = connector().fetch_issue("acme/notes#5")
    assert got.comments[0] == {"author": "dev", "created": "2026-12-01T10:00:00Z",
                               "text": "Reproduced. Trace: https://github.com/user-attachments/files/777/second.log"}
    assert got.comments[1]["author"] == "unknown"


def test_comments_are_paged():
    page2 = "https://api.github.com/repos/acme/notes/issues/5/comments?page=2"

    def comments(request):
        if request.url.params.get("page") == "2":
            return httpx.Response(200, json=[{"user": {"login": "z"}, "created_at": "t", "body": "second page"}])
        return httpx.Response(200, json=fx("comments-5.json"), headers={"Link": f'<{page2}>; rel="next"'})

    got = connector({("GET", f"{ISSUE}/comments"): comments}).fetch_issue("acme/notes#5")
    assert [c["text"] for c in got.comments][-1] == "second page" and len(got.comments) == 3


def test_a_paging_link_to_another_host_is_refused_and_never_requested():
    calls = []
    evil = "https://evil.example/repos/acme/notes/issues/5/comments?page=2"

    def comments(request):
        return httpx.Response(200, json=fx("comments-5.json"), headers={"Link": f'<{evil}>; rel="next"'})

    with pytest.raises(Unavailable, match="paging link to another host") as err:
        connector({("GET", f"{ISSUE}/comments"): comments}, calls).fetch_issue("acme/notes#5")
    assert TOKEN not in str(err.value)
    assert all(c.url.host == "api.github.com" for c in calls)


def test_a_paging_link_that_repeats_a_page_ends_with_an_error():
    calls = []
    again = "https://api.github.com/repos/acme/notes/issues/5/comments?page=2"

    def comments(request):
        return httpx.Response(200, json=fx("comments-5.json"), headers={"Link": f'<{again}>; rel="next"'})

    with pytest.raises(Unavailable, match="GitHub paging did not end"):
        connector({("GET", f"{ISSUE}/comments"): comments}, calls).fetch_issue("acme/notes#5")
    assert len(calls) < 10


@pytest.mark.parametrize("body, status", [
    ({"state": "open", "state_reason": None}, "Open"),
    ({"state": "open", "state_reason": "reopened"}, "Open"),
    ({"state": "open", "status": {"name": "In review"}}, "Open · In review"),
    ({"state": "open", "status": "weird"}, "Open"),
    ({"state": "closed", "state_reason": "completed"}, "Closed (completed)"),
    ({"state": "closed", "state_reason": "not_planned"}, "Closed (not planned)"),
    ({"state": "closed", "state_reason": "duplicate"}, "Closed (duplicate)"),
    ({"state": "closed", "state_reason": None}, "Closed"),
])
def test_status_names_the_state_and_reason(body, status):
    issue = {**fx("issue-5.json"), **body}
    got = connector({("GET", ISSUE): httpx.Response(200, json=issue)}).fetch_issue("acme/notes#5")
    assert got.status == status


def test_no_milestone_means_no_sprint():
    issue = {**fx("issue-5.json"), "milestone": None}
    got = connector({("GET", ISSUE): httpx.Response(200, json=issue)}).fetch_issue("acme/notes#5")
    assert got.sprint is None and got.fix_versions == []


def test_a_pull_request_is_refused_with_a_pointer():
    with pytest.raises(Invalid, match="acme/notes#12 is a pull request, not an issue; pull requests go to the PR check"):
        connector().fetch_issue("acme/notes#12")


def test_a_transferred_issue_names_where_it_went_and_is_not_followed():
    calls = []
    moved = "https://api.github.com/repositories/77/issues/5"
    over = {("GET", ISSUE): httpx.Response(301, headers={"Location": moved}),
            ("GET", "/repositories/77/issues/5"):
                httpx.Response(200, json={**fx("issue-5.json"), "html_url": "https://github.com/acme/new-home/issues/5"})}
    with pytest.raises(Invalid, match="acme/notes#5 was transferred to https://github.com/acme/new-home/issues/5"):
        connector(over, calls).fetch_issue("acme/notes#5")
    assert paths(calls) == [("GET", ISSUE), ("GET", "/repositories/77/issues/5")]


def test_a_transfer_whose_target_cannot_be_read_names_the_location():
    moved = "https://api.github.com/repositories/77/issues/5"
    over = {("GET", ISSUE): httpx.Response(301, headers={"Location": moved})}  # the target answers 404
    with pytest.raises(Invalid, match=f"was transferred to {moved}"):
        connector(over).fetch_issue("acme/notes#5")


def test_a_location_on_another_host_is_not_requested():
    calls = []
    over = {("GET", ISSUE): httpx.Response(301, headers={"Location": "https://elsewhere.example/x"})}
    with pytest.raises(Invalid, match="https://elsewhere.example/x"):
        connector(over, calls).fetch_issue("acme/notes#5")
    assert len(calls) == 1


def test_404_and_410_are_not_found():
    with pytest.raises(NotFound, match=r"issue acme/notes#5 not found in GitHub \(or the token cannot see it\)"):
        connector({("GET", ISSUE): httpx.Response(404)}).fetch_issue("acme/notes#5")
    with pytest.raises(NotFound, match="issue acme/notes#5 was deleted"):
        connector({("GET", ISSUE): httpx.Response(410)}).fetch_issue("acme/notes#5")


@pytest.mark.parametrize("bad", ["acme#5", "5", "acme/notes", "a/b/c#5", "acme/notes#0x"])
def test_a_key_that_is_not_owner_repo_n_is_invalid(bad):
    with pytest.raises(Invalid):
        connector().fetch_issue(bad)


# --- links and attachments ----------------------------------------------------------------------------


def test_links_come_from_parent_sub_issues_dependencies_and_timeline_mentions():
    got = connector().fetch_issue("acme/notes#5")
    assert got.links == [
        {"type": "parent", "key": "acme/epics#1"},
        {"type": "sub-issue", "key": "acme/notes#6"},
        {"type": "blocked by", "key": "acme/notes#3"},
        {"type": "blocks", "key": "acme/other#9"},
        {"type": "mentioned in", "key": "acme/notes#7"},  # the pull request event is not a link
    ]


def test_a_missing_link_endpoint_is_skipped_silently():
    over = {("GET", f"{ISSUE}/{p}"): httpx.Response(404) for p in
            ("parent", "sub_issues", "dependencies/blocked_by", "dependencies/blocking")}
    c = connector(over)
    got = c.fetch_issue("acme/notes#5")
    assert got.links == [{"type": "mentioned in", "key": "acme/notes#7"}]
    assert c.warnings == []


def test_attachments_are_the_uploaded_urls_of_body_and_comments_without_duplicates():
    got = connector().fetch_issue("acme/notes#5")
    assert got.attachments == [
        {"name": "3f2a-aa11", "url": "https://github.com/user-attachments/assets/3f2a-aa11"},
        {"name": "trace.txt", "url": "https://github.com/user-attachments/files/123/trace.txt"},
        {"name": "shot.png", "url": "https://user-images.githubusercontent.com/42/shot.png"},
        {"name": "inline.png", "url": "https://github.com/acme/notes/assets/9/inline.png"},
        {"name": "second.log", "url": "https://github.com/user-attachments/files/777/second.log"},
    ]


# --- search ------------------------------------------------------------------------------------------


def test_search_scopes_to_the_repositories_and_asks_for_issues():
    calls = []
    got = connector(calls=calls, repos=["Acme/Other", "acme/notes"]).search("empty cart", limit=5)
    assert [(s.key, s.title) for s in got] == [("acme/notes#5", "Checkout fails on empty cart"),
                                                ("acme/other#21", "Cart badge")]
    (call,) = calls
    assert call.url.path == "/search/issues" and str(call.url).startswith("https://api.github.com/search/issues")
    assert call.url.params["q"] == "empty cart is:issue repo:acme/notes repo:acme/other"
    assert call.url.params["per_page"] == "5"


def test_search_leaves_out_scopes_and_is_issue_the_query_already_has():
    calls = []
    connector(calls=calls).search("is:issue org:acme crash")
    assert calls[0].url.params["q"] == "is:issue org:acme crash"
    calls.clear()
    connector(calls=calls).search("crash repo:x/y")
    assert calls[0].url.params["q"] == "crash repo:x/y is:issue"


def test_search_by_number_tries_the_default_repo_issue_first():
    calls = []
    got = connector(calls=calls).search("5")
    assert paths(calls)[0] == ("GET", ISSUE)
    assert paths(calls)[1] == ("GET", "/search/issues")
    assert [s.key for s in got] == ["acme/notes#5", "acme/other#21"]


def test_search_by_number_without_a_hit_still_searches():
    got = connector({("GET", ISSUE): httpx.Response(404)}).search("5")
    assert [s.key for s in got] == ["acme/notes#5", "acme/other#21"]


def test_search_without_any_scope_asks_for_a_default_repo():
    calls = []
    c = connector(calls=calls, default_repo=None)
    with pytest.raises(Invalid, match="set tracker.default_repo"):
        c.search("crash")
    assert calls == []
    c.search("crash org:acme")  # a scope in the query is enough
    assert len(calls) == 1


def test_search_422_names_the_repos_and_never_the_token():
    over = {("GET", "/search/issues"): httpx.Response(422, json={"message": "Validation Failed"})}
    with pytest.raises(Invalid) as err:
        connector(over, repos=["acme/other"]).search("x")
    assert str(err.value) == ("GitHub refused the search: the token cannot see one of acme/notes, acme/other, "
                              "or the query is malformed")


# --- linked changes ----------------------------------------------------------------------------------


def test_linked_changes_merge_timeline_and_graphql_without_duplicates():
    calls = []
    got = connector(calls=calls).linked_changes("acme/notes#5")
    assert got == [
        {"kind": "pr", "repo": "Acme/Notes", "ref": 8, "url": "https://github.com/acme/notes/pull/8",
         "found_by": "tracker_link"},
        {"kind": "pr", "repo": "Acme/Notes", "ref": 10, "url": "https://github.com/Acme/Notes/pull/10",
         "found_by": "tracker_link"},
        {"kind": "branch", "repo": "acme/notes", "ref": "5-fix-checkout",
         "url": "https://github.com/acme/notes/tree/5-fix-checkout", "found_by": "tracker_link"},
    ]
    (gql,) = [c for c in calls if c.url.path == "/graphql"]
    body = json.loads(gql.content)
    assert str(gql.url) == "https://api.github.com/graphql"
    assert "closedByPullRequestsReferences(first: 50, includeClosedPrs: true)" in body["query"]
    assert "linkedBranches(first: 50)" in body["query"]
    assert body["variables"] == {"owner": "acme", "name": "notes", "number": 5}


def test_graphql_failure_keeps_the_timeline_result_and_warns():
    c = connector({("POST", "/graphql"): httpx.Response(502)})
    got = c.linked_changes("acme/notes#5")
    assert [(x["kind"], x["ref"]) for x in got] == [("pr", 8)]
    assert len(c.warnings) == 1 and c.warnings[0].startswith("linked branches could not be read (GraphQL): ")
    assert TOKEN not in c.warnings[0]
    c.linked_changes("acme/notes#5")  # warnings describe the last call only
    assert len(c.warnings) == 1


def test_field_changes_is_always_empty():
    assert connector().field_changes("acme/notes#5") == []


# --- Enterprise Server --------------------------------------------------------------------------------


def test_enterprise_server_uses_its_api_and_graphql_urls():
    calls = []

    def handler(request):  # the fixtures served under /api/v3 and /api/graphql
        calls.append(request)
        path = request.url.path
        if request.method == "POST":
            assert str(request.url) == "https://ghe.example/api/graphql"
            return httpx.Response(200, json=fx("graphql-linked-5.json"))
        assert path.startswith("/api/v3/")
        got = routes().get((request.method, path[len("/api/v3"):]))
        return got(request) if got else httpx.Response(404)
    ghe = GitHubIssuesConnector("https://ghe.example", TOKEN, default_repo="acme/notes",
                                transport=httpx.MockTransport(handler))
    assert ghe.fetch_issue("acme/notes#5").key == "acme/notes#5"
    assert any(c.url.path == "/api/v3/repos/acme/notes/issues/5" for c in calls)
    ghe.linked_changes("acme/notes#5")
    assert any(str(c.url) == "https://ghe.example/api/graphql" for c in calls)


# --- rate limits and errors ---------------------------------------------------------------------------


def test_rate_limit_403_with_remaining_zero_says_when_to_retry():
    over = {("GET", ISSUE): httpx.Response(403, headers={"x-ratelimit-remaining": "0",
                                                         "x-ratelimit-reset": "1798000000"})}
    with pytest.raises(Unavailable, match="GitHub rate limit reached; try again after 2026-"):
        connector(over).fetch_issue("acme/notes#5")


def test_rate_limit_429_with_retry_after():
    over = {("GET", "/search/issues"): httpx.Response(429, headers={"retry-after": "60"})}
    with pytest.raises(Unavailable, match="GitHub rate limit reached; try again after 60 seconds"):
        connector(over).search("x")


def test_rate_limit_in_a_paged_call_is_reported_too():
    over = {("GET", f"{ISSUE}/comments"): httpx.Response(403, headers={"retry-after": "5"})}
    with pytest.raises(Unavailable, match="rate limit"):
        connector(over).fetch_issue("acme/notes#5")


def test_a_plain_403_is_an_ordinary_http_error():
    with pytest.raises(Unavailable, match="HTTP 403"):
        connector({("GET", ISSUE): httpx.Response(403, json={"message": "Forbidden"})}).fetch_issue("acme/notes#5")


def test_no_message_contains_the_token():
    cases = [
        (lambda c: c.fetch_issue("acme/notes#5"), {("GET", ISSUE): httpx.Response(500)}),
        (lambda c: c.fetch_issue("acme/notes#5"), {("GET", ISSUE): httpx.Response(404)}),
        (lambda c: c.fetch_issue("acme/notes#12"), {}),
        (lambda c: c.fetch_issue("acme/notes#5"),
         {("GET", ISSUE): httpx.Response(403, headers={"retry-after": "1"})}),
        (lambda c: c.search("x"), {("GET", "/search/issues"): httpx.Response(422)}),
    ]
    for act, over in cases:
        with pytest.raises(Exception) as err:
            act(connector(over))
        assert TOKEN not in str(err.value) and TOKEN not in repr(err.value)


def test_a_network_error_names_no_token():
    def boom(request):
        raise httpx.ConnectError("down", request=request)

    c = GitHubIssuesConnector(None, TOKEN, transport=httpx.MockTransport(boom))
    with pytest.raises(Unavailable) as err:
        c.fetch_issue("acme/notes#5")
    assert TOKEN not in str(err.value)
