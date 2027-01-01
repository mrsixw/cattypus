"""Retries, rate limits, cancelling and counts, with HTTP and the clock faked."""

import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
import requests

from cattypus import (
    DEFAULT_MAX_WAIT_SECONDS,
    NEVER_WAIT,
    WAIT_AS_LONG_AS_ASKED,
    CattypusError,
    CattypusGitHubClient,
    ConnectionFailedError,
    ForbiddenError,
    RateLimitError,
    RateLimitStatus,
    RequestCancelledError,
    RetryEvent,
    SecondaryRateLimitError,
    WaitEvent,
)

URL = "https://api.github.com/thing"
OK = {"json": {"ok": True}}
RESET = 1_800_000_000
RESET_AT = datetime.fromtimestamp(RESET, tz=UTC)
PRIMARY = {
    "status_code": 403,
    "headers": {
        "X-RateLimit-Limit": "5000",
        "X-RateLimit-Remaining": "0",
        "X-RateLimit-Reset": str(RESET),
        "X-RateLimit-Resource": "core",
    },
    "json": {"message": "API rate limit exceeded for user ID 1."},
}
SECONDARY_MESSAGE = {"message": "You have exceeded a secondary rate limit."}
DROPPED = {"exc": requests.exceptions.ConnectionError("boom")}


def secondary(retry_after=5, status=403):
    return {
        "status_code": status,
        "headers": {"Retry-After": str(retry_after)},
        "json": SECONDARY_MESSAGE,
    }


@pytest.fixture
def events():
    return []


@pytest.fixture
def client(events):
    return CattypusGitHubClient(token="ghp_secret", on_event=events.append)


def make_client(**options):
    return CattypusGitHubClient(token="ghp_secret", **options)


# --- Temporary failures ------------------------------------------------------


@pytest.mark.parametrize(
    "failure",
    [
        {"status_code": 502},
        {"status_code": 503},
        {"status_code": 504},
        DROPPED,
        {"exc": requests.exceptions.ReadTimeout("slow")},
        {"exc": requests.exceptions.SSLError("cut off mid-handshake")},
        {"exc": requests.exceptions.ChunkedEncodingError("cut off")},
    ],
)
def test_a_read_is_retried_after_a_temporary_failure(
    requests_mock, client, clock, events, failure
):
    requests_mock.get(URL, [failure, failure, OK])
    assert client.rest("GET", "/thing") == {"ok": True}
    assert requests_mock.call_count == 3
    first, second = clock.waits
    assert 1 <= first <= 1.5
    assert 2 <= second <= 2.5
    assert [event.attempt for event in events] == [1, 2]
    assert [event.wait_seconds for event in events] == pytest.approx([first, second])
    assert {event.status_code for event in events} == {failure.get("status_code")}
    assert all(isinstance(event, RetryEvent) for event in events)


@pytest.mark.parametrize(
    ("failure", "error"),
    [({"status_code": 502}, CattypusError), (DROPPED, ConnectionFailedError)],
)
def test_a_read_gives_up_after_three_retries(
    requests_mock, client, clock, failure, error
):
    requests_mock.get(URL, [failure])
    with pytest.raises(error):
        client.rest("GET", "/thing")
    assert requests_mock.call_count == 4
    assert len(clock.waits) == 3


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE", "post"])
@pytest.mark.parametrize("failure", [{"status_code": 502}, DROPPED])
def test_a_write_that_may_have_worked_is_sent_once(
    requests_mock, client, clock, events, method, failure
):
    requests_mock.register_uri(method, URL, [failure, OK])
    with pytest.raises(CattypusError):
        client.rest(method, "/thing")
    assert requests_mock.call_count == 1
    assert clock.waits == []
    assert events == []


@pytest.mark.parametrize(
    "failure",
    [
        {"status_code": 401},
        {"status_code": 403, "json": {"message": "Resource not accessible."}},
        {"status_code": 404},
        {"status_code": 422},
        {"status_code": 500},
        {"exc": requests.exceptions.TooManyRedirects("round and round")},
    ],
)
def test_a_failure_that_will_not_pass_is_not_retried(
    requests_mock, client, clock, failure
):
    requests_mock.get(URL, [failure, OK])
    with pytest.raises(CattypusError):
        client.rest("GET", "/thing")
    assert requests_mock.call_count == 1
    assert clock.waits == []


def test_a_refusal_does_not_stop_the_next_request(requests_mock, client):
    requests_mock.get(URL, [{"status_code": 403, "json": {"message": "No."}}, OK])
    with pytest.raises(ForbiddenError):
        client.rest("GET", "/thing")
    assert client.rest("GET", "/thing") == {"ok": True}


# --- Primary rate limit --------------------------------------------------------


@pytest.mark.parametrize("status", [403, 429])
def test_a_used_up_limit_raises_at_once(requests_mock, client, clock, status):
    requests_mock.get(URL, [{**PRIMARY, "status_code": status}, OK])
    with pytest.raises(RateLimitError, match="2027-01-15 08:00:00 UTC") as caught:
        client.rest("GET", "/thing")
    assert type(caught.value) is RateLimitError
    assert caught.value.reset_at == RESET_AT
    assert caught.value.resource == "core"
    assert caught.value.status_code == status
    assert clock.waits == []


def test_a_used_up_limit_wins_over_a_retry_after(requests_mock, client, clock):
    headers = {**PRIMARY["headers"], "Retry-After": "5"}
    requests_mock.get(URL, [{**PRIMARY, "headers": headers}, OK])
    with pytest.raises(RateLimitError) as caught:
        client.rest("GET", "/thing")
    assert type(caught.value) is RateLimitError
    assert clock.waits == []


@pytest.mark.parametrize("reset", [None, "soon", "9" * 30])
def test_a_limit_without_a_usable_reset_time_still_raises(requests_mock, client, reset):
    headers = {} if reset is None else {"X-RateLimit-Reset": reset}
    requests_mock.get(URL, [{**PRIMARY, "headers": headers}])
    with pytest.raises(RateLimitError) as caught:
        client.rest("GET", "/thing")
    assert type(caught.value) is RateLimitError
    assert caught.value.reset_at is None


def test_a_used_up_limit_stops_every_later_request(requests_mock, client):
    requests_mock.get(URL, [PRIMARY, OK])
    with pytest.raises(RateLimitError) as first:
        client.rest("GET", "/thing")
    with pytest.raises(RateLimitError) as second:
        client.rest("GET", "/thing")
    assert requests_mock.call_count == 1
    assert second.value.reset_at == RESET_AT
    assert str(second.value) == str(first.value)
    assert second.value is not first.value, "a shared one would mix up tracebacks"


def test_the_last_allowed_request_is_not_an_error(requests_mock, client):
    requests_mock.get(URL, headers=PRIMARY["headers"], json={"ok": True})
    assert client.rest("GET", "/thing") == {"ok": True}


# --- Secondary rate limit --------------------------------------------------------


@pytest.mark.parametrize("method", ["GET", "POST"])
@pytest.mark.parametrize(
    ("refusal", "wait"),
    [
        (secondary(5), 5),
        (secondary(5, status=429), 5),
        ({"status_code": 429}, 60),
        ({"status_code": 403, "json": SECONDARY_MESSAGE}, 60),
        (secondary("later"), 60),
        (secondary(0), 1),
        (secondary(-5), 1),
    ],
)
def test_it_waits_as_asked_then_retries(
    requests_mock, client, clock, events, method, refusal, wait
):
    requests_mock.register_uri(method, URL, [refusal, OK])
    assert client.rest(method, "/thing") == {"ok": True}
    assert clock.waits == [wait]
    assert events == [WaitEvent(wait_seconds=wait)]


def test_the_default_allows_a_wait_of_exactly_its_limit(requests_mock, client, clock):
    requests_mock.get(URL, [secondary(DEFAULT_MAX_WAIT_SECONDS), OK])
    client.rest("GET", "/thing")
    assert clock.waits == [DEFAULT_MAX_WAIT_SECONDS]


@pytest.mark.parametrize(
    ("options", "retry_after"),
    [
        ({}, DEFAULT_MAX_WAIT_SECONDS + 1),
        ({"max_rest_wait": 10}, 11),
        ({"max_rest_wait": NEVER_WAIT}, 1),
        ({"max_rest_wait": NEVER_WAIT}, 0),
    ],
)
def test_a_wait_over_the_limit_raises_and_stops(
    requests_mock, clock, options, retry_after
):
    client = make_client(**options)
    requests_mock.get(URL, [secondary(retry_after), OK])
    before = datetime.now(UTC)
    with pytest.raises(SecondaryRateLimitError) as caught:
        client.rest("GET", "/thing")
    due = before + timedelta(seconds=max(retry_after, 1))
    assert due <= caught.value.reset_at <= due + timedelta(seconds=10)
    with pytest.raises(SecondaryRateLimitError):
        client.rest("GET", "/thing")
    assert requests_mock.call_count == 1
    assert clock.waits == []


def test_a_wait_beyond_any_calendar_still_raises_cleanly(requests_mock, client):
    requests_mock.get(URL, [secondary(10**15)])
    with pytest.raises(SecondaryRateLimitError) as caught:
        client.rest("GET", "/thing")
    assert caught.value.reset_at is None


def test_waiting_as_long_as_asked_has_no_limit(requests_mock, clock):
    client = make_client(max_rest_wait=WAIT_AS_LONG_AS_ASKED)
    requests_mock.get(URL, [secondary(86_400), OK])
    assert client.rest("GET", "/thing") == {"ok": True}
    assert clock.waits == [86_400]


def test_an_absurd_wait_is_slept_in_pieces_python_can_manage(requests_mock, clock):
    client = make_client(max_rest_wait=WAIT_AS_LONG_AS_ASKED)
    asked = int(threading.TIMEOUT_MAX) * 2
    requests_mock.get(URL, [secondary(asked), OK])
    client.rest("GET", "/thing")
    assert max(clock.waits) <= threading.TIMEOUT_MAX
    assert sum(clock.waits) == pytest.approx(asked)


def test_a_limit_that_outlasts_the_retries_raises_and_stops(
    requests_mock, client, clock
):
    requests_mock.get(URL, [secondary(5)])
    with pytest.raises(SecondaryRateLimitError):
        client.rest("GET", "/thing")
    assert requests_mock.call_count == 4
    assert clock.waits == [5, 5, 5]
    with pytest.raises(SecondaryRateLimitError):
        client.rest("GET", "/thing")
    assert requests_mock.call_count == 4


@pytest.mark.parametrize("limit", [-1, float("nan")])
def test_an_impossible_wait_limit_is_refused(limit):
    with pytest.raises(ValueError, match="max_rest_wait"):
        make_client(max_rest_wait=limit)


# --- Counts, and keeping clients apart -------------------------------------------


def test_stats_count_every_call_and_keep_each_limit(requests_mock, client):
    def limits(resource, remaining):
        return {
            **PRIMARY["headers"],
            "X-RateLimit-Resource": resource,
            "X-RateLimit-Remaining": str(remaining),
        }

    requests_mock.get(
        URL, [{"status_code": 502}, {"json": {}, "headers": limits("core", 4999)}]
    )
    requests_mock.get(f"{URL}/search", json={}, headers=limits("search", 29))
    assert client.stats().rest_calls == 0
    assert client.stats().limits == {}
    client.rest("GET", "/thing")
    client.rest("GET", "/thing/search")
    stats = client.stats()
    assert (stats.rest_calls, stats.graphql_calls) == (3, 0)
    assert stats.limits == {
        "core": RateLimitStatus(remaining=4999, reset_at=RESET_AT),
        "search": RateLimitStatus(remaining=29, reset_at=RESET_AT),
    }


def test_two_clients_do_not_affect_each_other(requests_mock):
    first, second = make_client(), make_client()
    requests_mock.get(URL, [PRIMARY, OK, OK])
    with pytest.raises(RateLimitError):
        first.rest("GET", "/thing")
    second.rest("GET", "/thing")
    assert first.stats().rest_calls == second.stats().rest_calls == 1
    first.cancel()
    assert second.rest("GET", "/thing") == {"ok": True}


def test_nothing_is_printed(requests_mock, client, capsys):
    requests_mock.get(URL, [{"status_code": 502}, secondary(5), PRIMARY])
    with pytest.raises(RateLimitError):
        client.rest("GET", "/thing")
    assert capsys.readouterr() == ("", "")


# --- Cancelling ------------------------------------------------------------------


def test_cancelling_stops_later_requests(requests_mock, client):
    requests_mock.get(URL, json={})
    client.cancel()
    with pytest.raises(RequestCancelledError):
        client.rest("GET", "/thing")
    assert not requests_mock.called


def test_an_app_can_cancel_from_its_callback(requests_mock):
    client = make_client(on_event=lambda event: client.cancel())
    requests_mock.get(URL, [{"status_code": 502}, OK])
    with pytest.raises(RequestCancelledError):
        client.rest("GET", "/thing")
    assert requests_mock.call_count == 1


def test_a_rate_limit_is_still_reported_after_cancelling(requests_mock, client):
    requests_mock.get(URL, [PRIMARY])
    with pytest.raises(RateLimitError):
        client.rest("GET", "/thing")
    client.cancel()
    with pytest.raises(RateLimitError):
        client.rest("GET", "/thing")


# --- Threads ---------------------------------------------------------------------


@pytest.fixture
def server():
    """A real local server, because requests-mock sends one request at a time.

    ``server.replies`` maps a path to a function returning a status and
    headers. ``server.seen`` lists the paths requested.
    """

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.server.seen.append(self.path)
            status, headers = self.server.replies[self.path]()
            self.send_response(status)
            for name, value in headers.items():
                self.send_header(name, value)
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"{}")

        def log_message(self, *args):
            """Keep the test output quiet."""

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    server.seen = []
    server.replies = {}
    server.url = f"http://127.0.0.1:{server.server_port}"
    threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


def in_turn(*replies):
    remaining = iter(replies)
    return lambda: next(remaining)


def after(event, reply):
    def wait_then_reply():
        assert event.wait(10)
        return reply

    return wait_then_reply


SLOW_DOWN = (429, {"Retry-After": "30"})


def test_one_thread_told_to_wait_holds_up_the_others(server, clock, events):
    client = make_client(api_url=server.url, on_event=events.append)
    server.replies = {"/a": in_turn(SLOW_DOWN, (200, {})), "/b": lambda: (200, {})}
    clock.hold()
    with ThreadPoolExecutor() as pool:
        first = pool.submit(client.rest, "GET", "/a")
        clock.until_sleeping(1)
        second = pool.submit(client.rest, "GET", "/b")
        clock.until_sleeping(1)
        assert server.seen == ["/a"]
        clock.advance(30)
        assert first.result(10) == second.result(10) == {}
    assert sorted(server.seen) == ["/a", "/a", "/b"]


def test_threads_hitting_one_limit_together_report_one_wait(server, clock, events):
    client = make_client(api_url=server.url, on_event=events.append)
    both_sent = threading.Barrier(2)

    def refuse_both_then_allow():
        if len(server.seen) <= 2:
            both_sent.wait(10)
            return SLOW_DOWN
        return 200, {}

    server.replies = {"/a": refuse_both_then_allow}
    clock.hold()
    with ThreadPoolExecutor() as pool:
        calls = [pool.submit(client.rest, "GET", "/a") for _ in range(2)]
        clock.until_sleeping(2)
        clock.advance(30)
        assert [call.result(10) for call in calls] == [{}, {}]
    assert events == [WaitEvent(wait_seconds=30)]


def test_a_used_up_limit_wakes_and_stops_waiting_threads(server, clock):
    client = make_client(api_url=server.url)
    release = threading.Event()
    server.replies = {
        "/spent": after(release, (403, PRIMARY["headers"])),
        "/a": in_turn(SLOW_DOWN),
    }
    clock.hold()
    with ThreadPoolExecutor() as pool:
        spent = pool.submit(client.rest, "GET", "/spent")
        waiting = pool.submit(client.rest, "GET", "/a")
        clock.until_sleeping(1)
        release.set()
        for call in (spent, waiting):
            error = call.exception(10)
            assert type(error) is RateLimitError
            assert error.reset_at == RESET_AT
    assert sorted(server.seen) == ["/a", "/spent"]


@pytest.mark.parametrize("reply", [SLOW_DOWN, (502, {})], ids=["limit", "backoff"])
def test_cancelling_wakes_waiting_threads(server, clock, reply):
    client = make_client(api_url=server.url)
    server.replies = {"/a": in_turn(reply)}
    clock.hold()
    with ThreadPoolExecutor() as pool:
        call = pool.submit(client.rest, "GET", "/a")
        clock.until_sleeping(1)
        client.cancel()
        assert type(call.exception(10)) is RequestCancelledError
    assert server.seen == ["/a"]


def test_counts_survive_many_threads(server):
    client = make_client(api_url=server.url)
    server.replies = {"/a": lambda: (200, {})}
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(lambda _: client.rest("GET", "/a"), range(40)))
    assert client.stats().rest_calls == 40
