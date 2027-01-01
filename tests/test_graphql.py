"""GraphQL queries, with HTTP and the clock faked."""

from concurrent.futures import ThreadPoolExecutor

import pytest
import requests

from cattypus import (
    NEVER_WAIT,
    WAIT_AS_LONG_AS_ASKED,
    AuthenticationError,
    CattypusError,
    CattypusGitHubClient,
    ConnectionFailedError,
    ForbiddenError,
    GraphQLError,
    GraphQLResult,
    InvalidResponseError,
    RateLimitError,
    RequestCancelledError,
    ResourceLimitError,
    SecondaryRateLimitError,
    WaitEvent,
)

URL = "https://api.github.com/graphql"
REST_URL = "https://api.github.com/thing"
QUERY = "query($login: String!) { user(login: $login) { name } }"
DATA = {"user": {"name": "Alice"}}
OK = {"json": {"data": DATA}}
SECONDARY = "You have exceeded a secondary rate limit."


def make_client(**options):
    return CattypusGitHubClient(token="ghp_secret", **options)


@pytest.fixture
def client():
    return make_client()


def error(kind, message="Because."):
    return {"type": kind, "message": message}


def failed(*errors, data=None, **options):
    return {"json": {"data": data, "errors": list(errors)}, **options}


# --- Where queries go, and what is sent ------------------------------------------


@pytest.mark.parametrize(
    ("options", "expected"),
    [
        ({}, URL),
        ({"github_url": "https://github.com/"}, URL),
        ({"github_url": "https://ghe.test"}, "https://ghe.test/api/graphql"),
        ({"api_url": "https://api.github.com"}, URL),
        ({"api_url": "https://ghe.test/api/v3/"}, "https://ghe.test/api/graphql"),
        ({"api_url": "https://api.acme.ghe.com"}, "https://api.acme.ghe.com/graphql"),
    ],
)
def test_queries_go_to_the_right_address(requests_mock, options, expected):
    requests_mock.post(expected, **OK)
    result = make_client(**options).graphql(QUERY, {"login": "alice"})
    assert result == GraphQLResult(data=DATA, errors=())


def test_the_query_and_variables_are_sent(requests_mock, client):
    requests_mock.post(URL, **OK)
    client.graphql(QUERY, {"login": "alice"})
    assert requests_mock.last_request.json() == {
        "query": QUERY,
        "variables": {"login": "alice"},
    }
    assert requests_mock.last_request.headers["Authorization"] == "Bearer ghp_secret"
    client.graphql("{ viewer { login } }")
    assert requests_mock.last_request.json()["variables"] == {}


# --- Only queries ----------------------------------------------------------------


@pytest.mark.parametrize(
    "document",
    [
        "mutation { addStar { id } }",
        "mutation Star($id: ID!) { addStar(id: $id) { id } }",
        "  # a comment\n  mutation { addStar { id } }",
        "query A { a } mutation B { b }",
        "fragment F on User { name } mutation { b }",
        'query A($x: I = {y: "}"}) { a(z: """ " } """) } mutation B { b }',
        "{ a }\n,mutation { b }",
        "subscription { a }",
    ],
)
def test_anything_but_a_query_is_refused_unsent(requests_mock, client, document):
    with pytest.raises(ValueError, match="Only GraphQL queries"):
        client.graphql(document)
    assert not requests_mock.called


@pytest.mark.parametrize(
    "document",
    [
        "{ mutation { id } }",
        "query mutation { a }",
        "# mutation { a }\nquery { a }",
        'query { a(text: "} mutation { b }") }',
        'query { a(text: "say \\"} mutation {\\" ") }',
        'query { a(text: """ } mutation { \\""" } mutation { """) }',
        "query A($x: I = {y: 1}) @skip(if: {z: 1}) { a }",
        "query { ...F } fragment F on Mutation { mutation }",
    ],
)
def test_a_query_that_mentions_mutations_is_allowed(requests_mock, client, document):
    requests_mock.post(URL, **OK)
    assert client.graphql(document).data == DATA


# --- Errors in the reply ---------------------------------------------------------


def test_any_error_raises_by_default_even_with_data(requests_mock, client):
    requests_mock.post(URL, **failed(error("NOT_FOUND", "No such user."), data=DATA))
    with pytest.raises(GraphQLError, match="NOT_FOUND=1: No such user.") as caught:
        client.graphql(QUERY)
    assert type(caught.value) is GraphQLError
    assert caught.value.error_count == 1
    assert caught.value.errors == (error("NOT_FOUND", "No such user."),)
    assert requests_mock.call_count == 1


@pytest.mark.parametrize("allowed", [{"NOT_FOUND"}, ["NOT_FOUND"], "NOT_FOUND"])
def test_an_allowed_error_comes_back_beside_the_data(requests_mock, client, allowed):
    requests_mock.post(URL, **failed(error("NOT_FOUND"), data=DATA))
    result = client.graphql(QUERY, allow_errors=allowed)
    assert result == GraphQLResult(data=DATA, errors=(error("NOT_FOUND"),))


def test_an_allowed_error_without_data_gives_empty_data(requests_mock, client):
    requests_mock.post(URL, **failed(error("NOT_FOUND")))
    assert client.graphql(QUERY, allow_errors={"NOT_FOUND"}).data == {}


def test_an_allowed_error_does_not_excuse_another(requests_mock, client):
    requests_mock.post(URL, **failed(error("NOT_FOUND"), error("FORBIDDEN")))
    with pytest.raises(GraphQLError) as caught:
        client.graphql(QUERY, allow_errors={"NOT_FOUND"})
    assert caught.value.errors == (error("FORBIDDEN"),)


def test_part_of_an_allowed_name_is_not_allowed(requests_mock, client):
    requests_mock.post(URL, **failed(error("NOT")))
    with pytest.raises(GraphQLError):
        client.graphql(QUERY, allow_errors="NOT_FOUND")


def test_resource_limits_have_their_own_error(requests_mock, client):
    spent = error("RESOURCE_LIMITS_EXCEEDED")
    requests_mock.post(
        URL,
        [
            failed(spent, spent),
            failed(spent, error("NOT_FOUND")),
            failed(spent, error("FORBIDDEN")),
        ],
    )
    with pytest.raises(ResourceLimitError):
        client.graphql(QUERY)
    with pytest.raises(ResourceLimitError):
        client.graphql(QUERY, allow_errors={"NOT_FOUND"})
    with pytest.raises(GraphQLError) as mixed:
        client.graphql(QUERY)
    assert type(mixed.value) is GraphQLError


def test_many_errors_are_summarised(requests_mock, client):
    errors = [error("A", "long\n" + "x" * 500)] * 20
    errors += [error("B"), error("C"), error("D"), "odd", {"message": None}]
    requests_mock.post(URL, **failed(*errors))
    with pytest.raises(GraphQLError) as caught:
        client.graphql(QUERY)
    text = str(caught.value)
    assert caught.value.error_count == 25
    assert len(caught.value.errors) == 10
    assert "A=20: long xxx" in text
    assert "UNKNOWN=2: odd" in text
    assert "2 more kinds of error" in text
    assert len(text) < 600


def test_a_lone_error_object_is_understood(requests_mock, client):
    requests_mock.post(URL, json={"data": None, "errors": error("FORBIDDEN")})
    with pytest.raises(GraphQLError, match="FORBIDDEN=1"):
        client.graphql(QUERY)


@pytest.mark.parametrize("errors", [[], None])
def test_an_empty_error_list_is_no_error(requests_mock, client, errors):
    requests_mock.post(URL, json={"data": DATA, "errors": errors})
    assert client.graphql(QUERY).data == DATA


@pytest.mark.parametrize("body", ["<html>", "[]", "{}", '{"data": null}', "null"])
def test_a_reply_without_data_or_errors_is_invalid(requests_mock, client, body):
    requests_mock.post(URL, text=body)
    with pytest.raises(InvalidResponseError):
        client.graphql(QUERY)


@pytest.mark.parametrize(
    ("status", "kind"),
    [(401, AuthenticationError), (403, ForbiddenError), (400, CattypusError)],
)
def test_an_error_status_raises_as_it_does_for_rest(
    requests_mock, client, status, kind
):
    requests_mock.post(URL, status_code=status, json={"message": "No."})
    with pytest.raises(kind) as caught:
        client.graphql(QUERY)
    assert type(caught.value) is kind
    assert requests_mock.call_count == 1


# --- Retries and rate limits -----------------------------------------------------


@pytest.mark.parametrize(
    "failure",
    [{"status_code": 502}, {"exc": requests.exceptions.ConnectionError("boom")}],
)
def test_a_query_is_retried_though_it_is_a_post(requests_mock, client, clock, failure):
    requests_mock.post(URL, [failure, failure, OK])
    assert client.graphql(QUERY).data == DATA
    assert len(clock.waits) == 2


def test_a_query_gives_up_after_three_retries(requests_mock, client):
    requests_mock.post(URL, exc=requests.exceptions.ConnectionError("boom"))
    with pytest.raises(ConnectionFailedError):
        client.graphql(QUERY)
    assert requests_mock.call_count == 4


@pytest.mark.parametrize(
    "errors",
    [
        [error("RATE_LIMITED")],
        [error("NOT_FOUND"), error("RATE_LIMITED")],
        [error(None, "API rate limit exceeded for user ID 1.")],
    ],
)
@pytest.mark.parametrize("headers", [{}, {"Retry-After": "5"}])
def test_a_used_up_limit_in_the_reply_stops_the_client(
    requests_mock, client, clock, errors, headers
):
    requests_mock.post(URL, [failed(*errors, data=DATA, headers=headers), OK])
    requests_mock.get(REST_URL, json={})
    with pytest.raises(RateLimitError) as caught:
        client.graphql(QUERY, allow_errors={"NOT_FOUND", "RATE_LIMITED"})
    assert type(caught.value) is RateLimitError
    assert caught.value.resource == "graphql"
    with pytest.raises(RateLimitError):
        client.rest("GET", "/thing")
    assert requests_mock.call_count == 1
    assert clock.waits == []


@pytest.mark.parametrize(
    ("refusal", "wait"),
    [
        ({"status_code": 403, "headers": {"Retry-After": "5"}}, 5),
        ({"status_code": 429}, 60),
        (failed(error("RATE_LIMITED", SECONDARY), headers={"Retry-After": "7"}), 7),
        (failed(error(None, SECONDARY)), 60),
    ],
)
def test_it_waits_as_asked_then_retries(requests_mock, clock, refusal, wait):
    events = []
    client = make_client(on_event=events.append)
    requests_mock.post(URL, [refusal, OK])
    assert client.graphql(QUERY).data == DATA
    assert clock.waits == [wait]
    assert events == [WaitEvent(wait_seconds=wait)]


def test_a_spent_budget_beats_a_secondary_message(requests_mock, client, clock):
    headers = {"X-RateLimit-Remaining": "0"}
    requests_mock.post(URL, **failed(error(None, SECONDARY), headers=headers))
    with pytest.raises(RateLimitError) as caught:
        client.graphql(QUERY)
    assert type(caught.value) is RateLimitError
    assert clock.waits == []


def test_rest_and_graphql_have_their_own_wait_limits(requests_mock, clock):
    """breakfast's settings: GraphQL waits, and REST falls back to its cache."""
    client = make_client(
        max_rest_wait=NEVER_WAIT, max_graphql_wait=WAIT_AS_LONG_AS_ASKED
    )
    slow_down = {"status_code": 403, "headers": {"Retry-After": "500"}}
    requests_mock.post(URL, [slow_down, OK])
    requests_mock.get(REST_URL, **slow_down)
    assert client.graphql(QUERY).data == DATA
    assert clock.waits == [500]
    with pytest.raises(SecondaryRateLimitError):
        client.rest("GET", "/thing")
    assert clock.waits == [500]


def test_rest_carries_on_while_graphql_waits(requests_mock, clock):
    client = make_client(max_rest_wait=NEVER_WAIT)
    requests_mock.post(URL, [{"status_code": 429}, OK])
    requests_mock.get(REST_URL, json={"ok": True})
    clock.hold()
    with ThreadPoolExecutor() as pool:
        query = pool.submit(client.graphql, QUERY)
        clock.until_sleeping(1)
        assert client.rest("GET", "/thing") == {"ok": True}
        clock.advance(60)
        assert query.result(10).data == DATA


def test_an_impossible_wait_limit_is_refused():
    with pytest.raises(ValueError, match="max_graphql_wait"):
        make_client(max_graphql_wait=-1)


def test_cancelling_stops_queries(requests_mock, client):
    client.cancel()
    with pytest.raises(RequestCancelledError):
        client.graphql(QUERY)
    assert not requests_mock.called


def test_queries_are_counted_apart_from_rest(requests_mock, client):
    headers = {"X-RateLimit-Remaining": "4990"}
    requests_mock.post(URL, [{"status_code": 502}, {**OK, "headers": headers}])
    requests_mock.get(REST_URL, json={})
    client.graphql(QUERY)
    client.rest("GET", "/thing")
    stats = client.stats()
    assert (stats.rest_calls, stats.graphql_calls) == (1, 2)
    assert stats.limits["graphql"].remaining == 4990
