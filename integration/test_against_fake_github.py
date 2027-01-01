"""The client against a real server, over real connections.

These cover what faked HTTP can't: that the addresses, paging links and reply
shapes are right, and that real network failures are the ones it handles. Every
branch is covered by the unit tests in tests/.
"""

from itertools import islice

import pytest

from cattypus import (
    AuthenticationError,
    CattypusGitHubClient,
    ConnectionFailedError,
    GraphQLError,
    InvalidResponseError,
    NotFoundError,
    RateLimitError,
    RetryEvent,
    WaitEvent,
)

ISSUES = "/repos/acme/widgets/issues"
SEARCH = """
query($text: String!) {
  search(type: ISSUE, query: $text, first: 10) { issueCount }
}
"""
TWO_REPOSITORIES = """
{
  known: repository(owner: "acme", name: "widgets") { pullRequest(number: 99) { url } }
  missing: repository(owner: "acme", name: "nothing") { pullRequest(number: 1) { url } }
}
"""


def paths(fake_github):
    return [request["path"] for request in fake_github.requests()]


# --- Working calls ---------------------------------------------------------------


def test_both_styles_of_address_work(fake_github, client):
    assert client.rest("GET", "/user")["login"] == "alice"
    assert client.graphql(SEARCH, {"text": "is:issue"}).data == {
        "search": {"issueCount": 5}
    }
    like_github_com = CattypusGitHubClient("token-alice", api_url=fake_github.url())
    assert like_github_com.rest("GET", "/user")["login"] == "alice"
    assert like_github_com.graphql(SEARCH, {"text": "is:issue"}).errors == ()
    assert paths(fake_github) == [
        "/api/v3/user",
        "/api/graphql",
        "/user",
        "/graphql",
    ]


def test_a_write_reaches_github(client):
    issue = client.rest("POST", ISSUES, json={"title": "Squeaky"})
    assert client.rest("GET", f"{ISSUES}/{issue['number']}")["title"] == "Squeaky"


def test_paging_follows_githubs_links(fake_github, client):
    issues = list(client.paginate(ISSUES, {"per_page": 2}))
    assert {issue["number"] for issue in issues} == {1, 2, 3, 4, 5}
    assert len(issues) == 5
    assert len(fake_github.requests()) == 3


def test_paging_stops_when_the_caller_does(fake_github, client):
    assert len(list(islice(client.paginate(ISSUES, {"per_page": 2}), 3))) == 3
    assert len(fake_github.requests()) == 2


def test_paging_unwraps_a_search(fake_github, client):
    found = client.paginate(
        "/search/issues", {"q": "is:issue", "per_page": 2}, items_key="items"
    )
    assert {issue["number"] for issue in found} == {1, 2, 3, 4, 5}
    assert len(fake_github.requests()) == 3


def test_stats_match_what_github_saw(client):
    client.rest("GET", "/user")
    client.graphql(SEARCH, {"text": "is:issue"})
    stats = client.stats()
    assert (stats.rest_calls, stats.graphql_calls) == (1, 1)
    assert stats.limits["core"].remaining == stats.limits["graphql"].remaining == 4999


# --- Errors ----------------------------------------------------------------------


def test_a_rejected_token(fake_github):
    client = CattypusGitHubClient("wrong", github_url=fake_github.url())
    with pytest.raises(AuthenticationError, match="Bad credentials"):
        client.rest("GET", "/user")


def test_a_missing_issue(client):
    with pytest.raises(NotFoundError):
        client.rest("GET", f"{ISSUES}/99")


def test_partial_graphql_data(client):
    with pytest.raises(GraphQLError, match="NOT_FOUND"):
        client.graphql(TWO_REPOSITORIES)
    result = client.graphql(TWO_REPOSITORIES, allow_errors={"NOT_FOUND"})
    assert result.data == {"known": {"pullRequest": None}, "missing": None}
    assert len(result.errors) == 2


def test_a_reply_that_is_not_json(fake_github, client):
    fake_github.add_fault({"action": {"type": "malformed_json"}})
    with pytest.raises(InvalidResponseError):
        client.rest("GET", "/user")


# --- Network failures --------------------------------------------------------------


@pytest.mark.parametrize("failure", ["drop", "truncate"])
def test_a_read_survives_a_broken_connection(fake_github, client, events, failure):
    fake_github.add_fault({"fire": {"cap": 1}, "action": {"type": failure}})
    assert client.rest("GET", "/user")["login"] == "alice"
    fake_github.add_fault({"fire": {"cap": 1}, "action": {"type": failure}})
    client.graphql(SEARCH, {"text": "is:issue"})
    assert len(fake_github.requests()) == 4
    assert [type(event) for event in events] == [RetryEvent, RetryEvent]


@pytest.mark.parametrize("failure", ["drop", "truncate"])
def test_a_write_is_not_repeated_after_a_broken_connection(
    fake_github, client, failure
):
    fake_github.add_fault({"match": {"method": "POST"}, "action": {"type": failure}})
    with pytest.raises(ConnectionFailedError):
        client.rest("POST", ISSUES, json={"title": "Once"})
    assert len(fake_github.requests()) == 1


def test_a_slow_reply_times_out(fake_github):
    fake_github.add_fault({"action": {"type": "delay", "seconds": 1}})
    client = CattypusGitHubClient(
        "token-alice", github_url=fake_github.url(), read_timeout=0.2
    )
    with pytest.raises(ConnectionFailedError, match="in time"):
        client.rest("POST", ISSUES, json={"title": "Slow"})


# --- Rate limits -------------------------------------------------------------------


def test_it_waits_out_a_secondary_limit(fake_github, client, events):
    fake_github.add_fault(
        {
            "fire": {"cap": 1},
            "action": {
                "type": "respond",
                "status": 403,
                "headers": {"Retry-After": "1"},
                "body": {"message": "You have exceeded a secondary rate limit."},
            },
        }
    )
    issue = client.rest("POST", ISSUES, json={"title": "Patient"})
    assert issue["title"] == "Patient"
    assert events == [WaitEvent(wait_seconds=1)]


@pytest.mark.parametrize("api", ["core", "graphql"])
def test_a_used_up_limit_stops_the_client(fake_github, client, api):
    fake_github.seed(
        {
            "tokens": {"token-alice": "alice"},
            "rate_limits": {api: {"limit": 1, "window_seconds": 3600}},
        }
    )

    def call():
        if api == "core":
            client.rest("GET", "/user")
        else:
            client.graphql(SEARCH, {"text": "is:issue"})

    call()
    for _ in range(2):
        with pytest.raises(RateLimitError) as caught:
            call()
        assert caught.value.resource == api
        assert caught.value.reset_at is not None
    assert len(fake_github.requests()) == 2, "the third call is never sent"
