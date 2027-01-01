"""The GitHub client."""

import logging
import threading
import time
from http import HTTPStatus
from importlib.metadata import version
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
    UntrustedUrlError,
)
from .tokens import Token

__all__ = [
    "CattypusGitHubClient",
    "DEFAULT_CONNECT_TIMEOUT_SECONDS",
    "DEFAULT_READ_TIMEOUT_SECONDS",
    "GITHUB_URL",
]

#: The web address of github.com, and the default for ``github_url``.
GITHUB_URL = "https://github.com"
DEFAULT_CONNECT_TIMEOUT_SECONDS = 5
DEFAULT_READ_TIMEOUT_SECONDS = 30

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

    One client can be shared between threads.

    Args:
        token: The token to send, as a string or a :class:`Token`. Use
            :func:`token_from_env` to find one in the environment.
        github_url: GitHub's web address. Defaults to github.com.
        api_url: The address of the REST API, such as
            ``https://ghe.example.com/api/v3``. Give this or ``github_url``.
        user_agent: How the app identifies itself to GitHub.
        connect_timeout: Seconds to wait for a connection.
        read_timeout: Seconds to wait for GitHub to send something.

    Raises:
        ValueError: If a URL or the token is unusable, or both URLs are given.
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
    ) -> None:
        self._token = token if isinstance(token, Token) else Token(token)
        self._api_url = _rest_url(github_url, api_url)
        self._origin = _origin(urlsplit(self._api_url))
        self._user_agent = user_agent or f"cattypus/{version('cattypus')}"
        self._timeout = (connect_timeout, read_timeout)
        self._local = threading.local()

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
            ConnectionFailedError: If GitHub couldn't be reached.
            CattypusError: For any other error status.
        """
        url = self._url_for(path)
        started = time.monotonic()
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
            raise ConnectionFailedError(_describe_failure(exc, self._api_url)) from exc
        _logger.debug(
            "request method=%s url=%s status=%d elapsed_ms=%d",
            method,
            url,
            response.status_code,
            (time.monotonic() - started) * _MILLISECONDS_PER_SECOND,
        )
        if response.status_code >= HTTPStatus.BAD_REQUEST:
            raise self._error_for(response)
        return response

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

    def _error_for(self, response: requests.Response) -> CattypusError:
        """Turn an error response into the exception that describes it."""
        status = response.status_code
        message = _github_message(response)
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
