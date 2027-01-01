"""The GitHub client."""

import logging
import math
import threading
from collections.abc import Callable
from functools import partial
from http import HTTPStatus
from importlib.metadata import version
from random import uniform
from time import monotonic
from typing import Any
from urllib.parse import SplitResult, urlsplit

import requests

from .errors import (
    AuthenticationError,
    CattypusError,
    ConnectionFailedError,
    ForbiddenError,
    InvalidResponseError,
    NotFoundError,
    RateLimitError,
    RequestCancelledError,
    SecondaryRateLimitError,
    UntrustedUrlError,
)
from .events import ClientEvent, ClientStats, RateLimitStatus, RetryEvent, WaitEvent
from .gate import RequestGate
from .ratelimits import (
    is_primary_limit,
    limit_resource,
    limit_status,
    reset_time,
    secondary_limit_wait,
    time_after,
)
from .tokens import Token

__all__ = [
    "CattypusGitHubClient",
    "DEFAULT_CONNECT_TIMEOUT_SECONDS",
    "DEFAULT_MAX_WAIT_SECONDS",
    "DEFAULT_READ_TIMEOUT_SECONDS",
    "GITHUB_URL",
    "MAX_RETRIES",
    "NEVER_WAIT",
    "WAIT_AS_LONG_AS_ASKED",
]

#: The web address of github.com, and the default for ``github_url``.
GITHUB_URL = "https://github.com"
DEFAULT_CONNECT_TIMEOUT_SECONDS = 5
DEFAULT_READ_TIMEOUT_SECONDS = 30

#: How many times a request is sent again before giving up.
MAX_RETRIES = 3
#: For ``max_rest_wait``: raise at once when GitHub asks for a pause.
NEVER_WAIT = 0
#: For ``max_rest_wait``: pause for however long GitHub asks.
WAIT_AS_LONG_AS_ASKED = math.inf
#: The longest pause GitHub may ask for if the app doesn't choose a limit.
DEFAULT_MAX_WAIT_SECONDS = 60

_BACKOFF_BASE = 2
# Spreads out threads that failed together, so they don't retry together.
_MAX_JITTER_SECONDS = 0.5
# Any other method may have worked even though its reply was lost, and sending
# it again could create a second issue or comment.
_READ_METHODS = {"GET", "HEAD", "OPTIONS"}
_TEMPORARY_STATUSES = {
    HTTPStatus.BAD_GATEWAY,
    HTTPStatus.SERVICE_UNAVAILABLE,
    HTTPStatus.GATEWAY_TIMEOUT,
}
_TEMPORARY_FAILURES = (
    requests.exceptions.ChunkedEncodingError,
    requests.exceptions.ConnectionError,
    requests.exceptions.Timeout,
)
# Older Enterprise servers don't name the limit a request spent from.
_DEFAULT_RESOURCE = "core"

# github.com serves its API from another host; Enterprise uses a path.
_GITHUB_API_URL = "https://api.github.com"
_ENTERPRISE_REST_PATH = "/api/v3"

_ACCEPT = "application/vnd.github+json"
_API_VERSION = "2022-11-28"

# Enough for any message of GitHub's, and a limit on a proxy's HTML page.
_MAX_MESSAGE_LENGTH = 300
_MILLISECONDS_PER_SECOND = 1000
_DEFAULT_PORTS = {"http": 80, "https": 443}

_logger = logging.getLogger("cattypus")
# A library leaves it to the app to decide where its log goes.
_logger.addHandler(logging.NullHandler())


class CattypusGitHubClient:
    """Talks to GitHub's API, on github.com or an Enterprise server.

    One client can be shared between threads, which then pause and stop
    together. A used-up rate limit stops the client for good: every later
    request raises the same error without being sent, so make a new client to
    start again.

    Args:
        token: The token to send, as a string or a :class:`Token`. Use
            :func:`token_from_env` to find one in the environment.
        github_url: GitHub's web address. Defaults to github.com.
        api_url: The address of the REST API, such as
            ``https://ghe.example.com/api/v3``. Give this or ``github_url``.
        user_agent: How the app identifies itself to GitHub.
        connect_timeout: Seconds to wait for a connection.
        read_timeout: Seconds to wait for GitHub to send something.
        max_rest_wait: The longest pause, in seconds, to accept when GitHub
            asks REST calls to slow down. A longer one raises
            :class:`SecondaryRateLimitError`. :data:`NEVER_WAIT` and
            :data:`WAIT_AS_LONG_AS_ASKED` are the extremes.
        on_event: Called with a :class:`RetryEvent` or :class:`WaitEvent`
            before each retry or pause, on the thread that is making the
            request.

    Raises:
        ValueError: If an argument is unusable, or both URLs are given.
    """

    def __init__(
        self,
        token: str | Token,
        *,
        github_url: str | None = None,
        api_url: str | None = None,
        user_agent: str | None = None,
        connect_timeout: float = DEFAULT_CONNECT_TIMEOUT_SECONDS,
        read_timeout: float = DEFAULT_READ_TIMEOUT_SECONDS,
        max_rest_wait: float = DEFAULT_MAX_WAIT_SECONDS,
        on_event: Callable[[ClientEvent], None] | None = None,
    ) -> None:
        # Written this way round because every comparison with NaN is false.
        if not max_rest_wait >= NEVER_WAIT:
            raise ValueError("max_rest_wait must be a number of seconds, 0 or more.")
        self._token = token if isinstance(token, Token) else Token(token)
        self._api_url = _rest_url(github_url, api_url)
        self._origin = _origin(urlsplit(self._api_url))
        self._user_agent = user_agent or f"cattypus/{version('cattypus')}"
        self._timeout = (connect_timeout, read_timeout)
        self._local = threading.local()
        self._max_rest_wait = max_rest_wait
        self._on_event = on_event
        self._gate = RequestGate()
        self._stats_lock = threading.Lock()
        self._rest_calls = 0
        self._limits: dict[str, RateLimitStatus] = {}

    def rest(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json: Any = None,
    ) -> Any:
        """Make one REST call and return its parsed JSON.

        Takes the same arguments as :meth:`request`. A reply that has no
        content by design (HTTP 204) is returned as None.

        Raises:
            InvalidResponseError: If the reply isn't JSON.
            CattypusError: If the call failed, as for :meth:`request`.
        """
        response = self.request(method, path, params=params, json=json)
        if response.status_code == HTTPStatus.NO_CONTENT:
            return None
        try:
            return response.json()
        except ValueError as exc:
            raise InvalidResponseError(
                f"GitHub's reply to {method} {path} was not valid JSON.",
                status_code=response.status_code,
            ) from exc

    def request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json: Any = None,
    ) -> requests.Response:
        """Make one REST call and return the raw, successful response.

        A read that meets a temporary failure is retried. A write is retried
        only when GitHub refused it for a rate limit, because one that failed
        any other way may have worked.

        Args:
            method: The HTTP method.
            path: The API path, starting with a slash. An absolute URL is
                accepted if it is on the client's own host, so that links
                GitHub returns can be followed.
            params: Query parameters.
            json: A body to send as JSON.

        Raises:
            UntrustedUrlError: If *path* is on another host. Nothing is sent.
            AuthenticationError: If GitHub rejected the token.
            ForbiddenError: If the token isn't allowed to do this.
            NotFoundError: If it doesn't exist, or the token can't see it.
            RateLimitError: If a rate limit is used up, here or in an earlier
                request.
            SecondaryRateLimitError: If GitHub asked for too long a pause, or
                kept asking.
            RequestCancelledError: If :meth:`cancel` was called.
            ConnectionFailedError: If GitHub couldn't be reached.
            CattypusError: For any other error status.
        """
        url = self._url_for(path)
        can_repeat = method.upper() in _READ_METHODS
        retry = 0  # Which retry comes next, should this attempt need one.
        while True:
            retry += 1
            self._gate.wait_until_open()
            try:
                response = self._send(method, url, params=params, json=json)
            except _TEMPORARY_FAILURES as exc:
                if not can_repeat or retry > MAX_RETRIES:
                    raise self._connection_error(exc) from exc
                self._back_off(retry, status_code=None)
                continue
            except requests.exceptions.RequestException as exc:
                raise self._connection_error(exc) from exc

            status = response.status_code
            if status < HTTPStatus.BAD_REQUEST:
                return response
            if status in _TEMPORARY_STATUSES and can_repeat and retry <= MAX_RETRIES:
                self._back_off(retry, status_code=status)
                continue
            message = _github_message(response)
            wait = secondary_limit_wait(status, response.headers, message)
            if wait is not None:
                # Safe for a write too: GitHub refused it, so it did nothing.
                self._slow_down(wait, retry, status, message)
                continue
            if is_primary_limit(status, response.headers, message):
                raise self._stop_for_primary_limit(response, message)
            raise self._error_for(status, message)

    def cancel(self) -> None:
        """Stop the client for good, waking any thread that is waiting.

        Waiting and later requests raise :class:`RequestCancelledError`. One
        already on its way to GitHub finishes as normal.
        """
        self._gate.stop(lambda: RequestCancelledError("The request was cancelled."))

    def stats(self) -> ClientStats:
        """Return how many calls were made and what GitHub says is left."""
        with self._stats_lock:
            return ClientStats(rest_calls=self._rest_calls, limits=dict(self._limits))

    def _send(
        self, method: str, url: str, *, params: dict[str, Any] | None, json: Any
    ) -> requests.Response:
        """Send one request, count it, and note the limits in its response."""
        with self._stats_lock:
            self._rest_calls += 1
        started = monotonic()
        try:
            response = self._session().request(
                method,
                url,
                params=params,
                json=json,
                auth=self._authorise,
                timeout=self._timeout,
            )
        except requests.exceptions.RequestException as exc:
            _logger.warning(
                "request failed method=%s url=%s error=%s",
                method,
                url,
                type(exc).__name__,
            )
            raise
        _logger.debug(
            "request method=%s url=%s status=%d elapsed_ms=%d",
            method,
            url,
            response.status_code,
            (monotonic() - started) * _MILLISECONDS_PER_SECOND,
        )
        limit = limit_status(response.headers)
        if limit is not None:
            resource = limit_resource(response.headers) or _DEFAULT_RESOURCE
            with self._stats_lock:
                self._limits[resource] = limit
        return response

    def _back_off(self, retry: int, *, status_code: int | None) -> None:
        """Wait before a retry: about 1, 2, then 4 seconds."""
        seconds = _BACKOFF_BASE ** (retry - 1) + uniform(0, _MAX_JITTER_SECONDS)
        self._report(
            RetryEvent(attempt=retry, wait_seconds=seconds, status_code=status_code)
        )
        self._gate.back_off(seconds)

    def _slow_down(
        self, wait: int, retry: int, status: int, message: str | None
    ) -> None:
        """Pause every request as GitHub asked, or stop if that isn't allowed."""
        if wait <= self._max_rest_wait and retry <= MAX_RETRIES:
            _logger.warning("secondary rate limit status=%d wait=%ds", status, wait)
            if self._gate.pause(wait):
                self._report(WaitEvent(wait_seconds=wait))
            return
        if retry > MAX_RETRIES:
            reason = f"still in effect after {MAX_RETRIES} retries."
        else:
            reason = f"in effect, and GitHub asked for a wait of {wait} seconds."
        raise self._stop(
            partial(
                SecondaryRateLimitError,
                f"GitHub's secondary rate limit is {reason}",
                reset_at=time_after(wait),
                status_code=status,
                github_message=message,
            )
        )

    def _stop_for_primary_limit(
        self, response: requests.Response, message: str | None
    ) -> CattypusError:
        """Stop the client, and return the error that says when to come back."""
        reset_at = reset_time(response.headers)
        when = f" It resets at {reset_at:%Y-%m-%d %H:%M:%S} UTC." if reset_at else ""
        return self._stop(
            partial(
                RateLimitError,
                f"GitHub's API rate limit is used up.{when}",
                reset_at=reset_at,
                resource=limit_resource(response.headers),
                status_code=response.status_code,
                github_message=message,
            )
        )

    def _stop(self, make_error: Callable[[], CattypusError]) -> CattypusError:
        """Stop the client's other requests, and return this one's error."""
        error = make_error()
        _logger.warning("client stopped error=%s", type(error).__name__)
        self._gate.stop(make_error)
        return error

    def _report(self, event: ClientEvent) -> None:
        if self._on_event is not None:
            self._on_event(event)

    def _connection_error(
        self, exc: requests.exceptions.RequestException
    ) -> ConnectionFailedError:
        return ConnectionFailedError(_describe_failure(exc, self._api_url))

    def _url_for(self, path: str) -> str:
        """Join *path* onto the API URL, refusing any other host."""
        if path.startswith("/"):
            return f"{self._api_url}{path}"
        # Checked as requests will send it. Parsers disagree about malformed
        # URLs, and the one that matters is the one that picks the host.
        try:
            url = requests.Request("GET", path).prepare().url or ""
        except requests.exceptions.RequestException:
            url = ""
        if _origin(urlsplit(url)) != self._origin:
            raise UntrustedUrlError(
                f"Refusing to send the token to {path!r}. Use a path starting "
                f"with a slash, or a URL on {self._api_url}."
            )
        return url

    def _session(self) -> requests.Session:
        """Return this thread's session: requests doesn't promise they share."""
        session = getattr(self._local, "session", None)
        if session is None:
            session = requests.Session()
            session.headers["Accept"] = _ACCEPT
            session.headers["X-GitHub-Api-Version"] = _API_VERSION
            session.headers["User-Agent"] = self._user_agent
            self._local.session = session
        return session

    def _authorise(self, request: requests.PreparedRequest) -> requests.PreparedRequest:
        """Add the token. As ``auth=``, because a netrc entry beats a header."""
        request.headers["Authorization"] = f"Bearer {self._token.value}"
        return request

    def _error_for(self, status: int, message: str | None) -> CattypusError:
        """Turn an error status into the exception that describes it."""
        detail = f": {message}" if message else "."
        details = {"status_code": status, "github_message": message}
        if status == HTTPStatus.UNAUTHORIZED:
            source = self._token.source
            return AuthenticationError(
                f"GitHub rejected {source or 'the token'} (HTTP {status}){detail}",
                token_source=source,
                **details,
            )
        if status == HTTPStatus.FORBIDDEN:
            return ForbiddenError(
                f"GitHub refused the request (HTTP {status}){detail}", **details
            )
        if status == HTTPStatus.NOT_FOUND:
            return NotFoundError(
                f"GitHub couldn't find it, or this token can't see it "
                f"(HTTP {status}){detail}",
                **details,
            )
        return CattypusError(f"GitHub answered HTTP {status}{detail}", **details)


def _rest_url(github_url: str | None, api_url: str | None) -> str:
    """Return the REST API's address, without a trailing slash."""
    if github_url is not None and api_url is not None:
        raise ValueError("Give github_url or api_url, not both.")
    if api_url is not None:
        return _checked_url("api_url", api_url)
    if github_url is None:
        return _GITHUB_API_URL
    web_url = _checked_url("github_url", github_url)
    if _origin(urlsplit(web_url)) == _origin(urlsplit(GITHUB_URL)):
        return _GITHUB_API_URL
    return f"{web_url}{_ENTERPRISE_REST_PATH}"


def _checked_url(option: str, url: str) -> str:
    """Return *url* without a trailing slash, or raise ValueError."""
    problem = f"{option} must be an http:// or https:// address."
    parts = urlsplit(url)
    try:
        scheme, host, _ = _origin(parts)
    except ValueError as exc:  # The port isn't a number, or is out of range.
        raise ValueError(problem) from exc
    if scheme not in _DEFAULT_PORTS or not host:
        raise ValueError(problem)
    if parts.username is not None:
        raise ValueError(f"{option} must not contain a user name or password.")
    return url.rstrip("/")


def _origin(parts: SplitResult) -> tuple[str, str | None, int | None]:
    """Return what makes two URLs the same place: scheme, host and port."""
    return (
        parts.scheme,
        parts.hostname,
        parts.port or _DEFAULT_PORTS.get(parts.scheme),
    )


def _github_message(response: requests.Response) -> str | None:
    """Return the explanation in an error body, on one line and cut short."""
    try:
        body = response.json()
    except ValueError:
        text = response.text
    else:
        text = body.get("message") if isinstance(body, dict) else None
    line = " ".join(str(text or "").split())
    if len(line) > _MAX_MESSAGE_LENGTH:
        line = f"{line[:_MAX_MESSAGE_LENGTH]}…"
    return line or None


def _describe_failure(exc: requests.exceptions.RequestException, api_url: str) -> str:
    """Say what went wrong in a sentence. The exception itself is chained."""
    if isinstance(exc, requests.exceptions.Timeout):
        return f"GitHub at {api_url} did not answer in time."
    if isinstance(exc, requests.exceptions.TooManyRedirects):
        return f"GitHub at {api_url} redirected the request too many times."
    return f"Could not reach GitHub at {api_url}, or the connection was lost."
