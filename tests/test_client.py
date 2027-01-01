"""The client, driven through its public methods with only HTTP faked."""

import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
import requests
from requests_mock import ANY

from cattypus import (
    DEFAULT_CONNECT_TIMEOUT_SECONDS,
    DEFAULT_READ_TIMEOUT_SECONDS,
    AuthenticationError,
    CattypusError,
    CattypusGitHubClient,
    ConnectionFailedError,
    ForbiddenError,
    InvalidResponseError,
    NotFoundError,
    Token,
    UntrustedUrlError,
)

SECRET = "ghp_secret"
USER_URL = "https://api.github.com/user"


@pytest.fixture
def client():
    return CattypusGitHubClient(token=SECRET)


# --- Where requests go ---------------------------------------------------


@pytest.mark.parametrize(
    ("options", "expected"),
    [
        ({}, USER_URL),
        ({"github_url": "https://github.com"}, USER_URL),
        ({"github_url": "https://github.com/"}, USER_URL),
        ({"github_url": "https://GitHub.com"}, USER_URL),
        ({"github_url": "https://ghe.test"}, "https://ghe.test/api/v3/user"),
        ({"github_url": "https://ghe.test/"}, "https://ghe.test/api/v3/user"),
        ({"github_url": "http://127.0.0.1:80"}, "http://127.0.0.1:80/api/v3/user"),
        ({"api_url": "https://api.github.com"}, USER_URL),
        ({"api_url": "https://ghe.test/api/v3/"}, "https://ghe.test/api/v3/user"),
    ],
)
def test_requests_go_to_the_right_address(requests_mock, options, expected):
    requests_mock.get(expected, json={"login": "alice"})
    client = CattypusGitHubClient(token=SECRET, **options)
    assert client.rest("GET", "/user") == {"login": "alice"}


def test_both_kinds_of_url_together_are_refused():
    with pytest.raises(ValueError, match="github_url or api_url"):
        CattypusGitHubClient(
            token=SECRET,
            github_url="https://ghe.test",
            api_url="https://ghe.test/api/v3",
        )


@pytest.mark.parametrize("option", ["github_url", "api_url"])
@pytest.mark.parametrize(
    "url",
    [
        "",
        "ghe.test",
        "ftp://ghe.test",
        "https://",
        "https://ghe.test:x",
        "https://me:pw@ghe.test",
    ],
)
def test_an_unusable_base_url_is_refused(option, url):
    with pytest.raises(ValueError, match=option):
        CattypusGitHubClient(token=SECRET, **{option: url})


def test_an_absolute_url_on_the_same_host_is_followed(requests_mock, client):
    requests_mock.get(f"{USER_URL}?page=2", json=[])
    assert client.rest("GET", f"{USER_URL}?page=2") == []


@pytest.mark.parametrize(
    "url",
    [
        "https://evil.test/user",
        "http://api.github.com/user",
        "https://api.github.com:8443/user",
        "https://api.github.com.evil.test/user",
        "https://api.github.com@evil.test/user",
        # urllib.parse reads this host as api.github.com; urllib3, which sends
        # the request, reads it as evil.test.
        "https://evil.test\\@api.github.com/user",
        "@evil.test/user",
        ".evil.test/user",
        "user",
        "",
    ],
)
def test_the_token_never_goes_to_another_host(requests_mock, client, url):
    requests_mock.get(ANY, json={})
    with pytest.raises(UntrustedUrlError):
        client.request("GET", url)
    assert not requests_mock.called


def test_a_path_that_looks_like_a_host_stays_on_github(requests_mock, client):
    requests_mock.get(ANY, json={})
    client.request("GET", "//evil.test/user")
    assert requests_mock.last_request.hostname == "api.github.com"


def test_a_redirect_to_another_host_drops_the_token(requests_mock, client):
    requests_mock.get(
        USER_URL, status_code=302, headers={"Location": "https://evil.test/"}
    )
    requests_mock.get("https://evil.test/", json={})
    client.request("GET", "/user")
    assert "Authorization" not in requests_mock.last_request.headers


# --- What is sent ----------------------------------------------------------


def test_each_request_identifies_itself(requests_mock):
    requests_mock.get(USER_URL, json={})
    CattypusGitHubClient(token=SECRET, user_agent="breakfast/1.0").rest("GET", "/user")
    headers = requests_mock.last_request.headers
    assert headers["Authorization"] == f"Bearer {SECRET}"
    assert headers["Accept"] == "application/vnd.github+json"
    assert headers["X-GitHub-Api-Version"] == "2022-11-28"
    assert headers["User-Agent"] == "breakfast/1.0"


def test_a_netrc_entry_does_not_replace_the_token(
    requests_mock, client, monkeypatch, tmp_path
):
    netrc = tmp_path / "netrc"
    netrc.write_text("machine api.github.com login other password other\n")
    monkeypatch.setenv("NETRC", str(netrc))
    requests_mock.get(USER_URL, json={})
    client.rest("GET", "/user")
    assert requests_mock.last_request.headers["Authorization"] == f"Bearer {SECRET}"


def test_params_and_body_are_passed_on(requests_mock, client):
    requests_mock.post("https://api.github.com/repos/o/r/issues", json={"number": 7})
    issue = client.rest(
        "POST", "/repos/o/r/issues", params={"q": "a b"}, json={"title": "Hi"}
    )
    assert issue == {"number": 7}
    assert requests_mock.last_request.qs == {"q": ["a b"]}
    assert requests_mock.last_request.json() == {"title": "Hi"}


def test_timeouts_have_defaults_an_app_can_change(requests_mock, client):
    requests_mock.get(USER_URL, json={})
    client.rest("GET", "/user")
    assert requests_mock.last_request.timeout == (
        DEFAULT_CONNECT_TIMEOUT_SECONDS,
        DEFAULT_READ_TIMEOUT_SECONDS,
    )
    CattypusGitHubClient(token=SECRET, connect_timeout=1, read_timeout=2).rest(
        "GET", "/user"
    )
    assert requests_mock.last_request.timeout == (1, 2)


@pytest.fixture
def cookie_server():
    """A real local server that sets a cookie, and records any sent to it.

    requests-mock doesn't keep cookies on a session, and a cookie is the
    visible sign of which requests share one.
    """
    received = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            received.append(self.headers.get("Cookie"))
            self.send_response(200)
            self.send_header("Set-Cookie", "session=shared")
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"{}")

        def log_message(self, *args):
            """Keep the test output quiet."""

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}", received
    server.shutdown()
    server.server_close()


def test_threads_sharing_a_client_use_separate_sessions(cookie_server):
    url, received = cookie_server
    client = CattypusGitHubClient(token=SECRET, api_url=url)
    client.rest("GET", "/user")
    with ThreadPoolExecutor(max_workers=1) as pool:
        pool.submit(client.rest, "GET", "/user").result()
    client.rest("GET", "/user")
    assert received == [None, None, "session=shared"]


# --- What comes back -------------------------------------------------------


def test_request_returns_the_raw_response(requests_mock, client):
    requests_mock.get(USER_URL, text="hello", headers={"X-Thing": "1"})
    response = client.request("GET", "/user")
    assert response.text == "hello"
    assert response.headers["X-Thing"] == "1"


def test_a_reply_with_no_content_is_none(requests_mock, client):
    requests_mock.delete("https://api.github.com/thing", status_code=204)
    assert client.rest("DELETE", "/thing") is None


@pytest.mark.parametrize(
    ("status", "error"),
    [
        (401, AuthenticationError),
        (403, ForbiddenError),
        (404, NotFoundError),
        (422, CattypusError),
        (502, CattypusError),
    ],
)
def test_an_error_status_raises_with_githubs_message(
    requests_mock, client, status, error
):
    requests_mock.get(USER_URL, status_code=status, json={"message": "Because."})
    with pytest.raises(CattypusError) as caught:
        client.request("GET", "/user")
    assert type(caught.value) is error
    assert caught.value.status_code == status
    assert caught.value.github_message == "Because."
    assert "Because." in str(caught.value)


@pytest.mark.parametrize("body", ["", "[]", '"text"', '{"message": null}'])
def test_an_error_without_a_message_still_says_its_status(requests_mock, client, body):
    requests_mock.get(USER_URL, status_code=500, text=body)
    with pytest.raises(CattypusError, match="500"):
        client.request("GET", "/user")


def test_a_long_error_page_is_cut_short(requests_mock, client):
    requests_mock.get(USER_URL, status_code=502, text="<p>\n" + "x" * 5000)
    with pytest.raises(CattypusError) as caught:
        client.request("GET", "/user")
    assert len(str(caught.value)) < 400
    assert "\n" not in str(caught.value)


def test_a_rejected_token_names_its_variable(requests_mock):
    requests_mock.get(USER_URL, status_code=401, json={"message": "Bad credentials"})
    client = CattypusGitHubClient(token=Token(SECRET, source="GH_TOKEN"))
    with pytest.raises(AuthenticationError, match="GH_TOKEN") as caught:
        client.request("GET", "/user")
    assert caught.value.token_source == "GH_TOKEN"


@pytest.mark.parametrize("body", ["<html>login</html>", '{"items": [{"num', ""])
def test_a_reply_that_is_not_json_raises(requests_mock, client, body):
    requests_mock.get(USER_URL, text=body)
    with pytest.raises(InvalidResponseError) as caught:
        client.rest("GET", "/user")
    assert caught.value.status_code == 200


@pytest.mark.parametrize(
    "failure",
    [
        requests.exceptions.ConnectionError("boom"),
        requests.exceptions.ConnectTimeout("boom"),
        requests.exceptions.ReadTimeout("boom"),
        requests.exceptions.ChunkedEncodingError("boom"),
        requests.exceptions.TooManyRedirects("boom"),
    ],
)
def test_a_connection_failure_raises(requests_mock, client, failure):
    requests_mock.get(USER_URL, exc=failure)
    with pytest.raises(ConnectionFailedError, match="api.github.com") as caught:
        client.rest("GET", "/user")
    assert caught.value.__cause__ is failure


# --- Keeping the token secret ------------------------------------------------


def test_the_token_is_never_logged_or_shown(requests_mock, client, caplog):
    caplog.set_level(logging.DEBUG)
    requests_mock.get(USER_URL, [{"json": {}}, {"status_code": 401, "json": {}}])
    client.request("GET", "/user")
    with pytest.raises(AuthenticationError) as caught:
        client.request("GET", "/user")
    assert any(record.name == "cattypus" for record in caplog.records)
    assert SECRET not in caplog.text
    assert SECRET not in str(caught.value)
    assert SECRET not in repr(client)
