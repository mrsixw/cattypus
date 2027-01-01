"""Everything that can go wrong, as one family of exceptions."""

from datetime import datetime
from typing import Any

__all__ = [
    "AuthenticationError",
    "CattypusError",
    "ConnectionFailedError",
    "ForbiddenError",
    "GraphQLError",
    "InvalidResponseError",
    "NotFoundError",
    "RateLimitError",
    "RequestCancelledError",
    "ResourceLimitError",
    "SecondaryRateLimitError",
    "UntrustedUrlError",
]


class CattypusError(Exception):
    """A GitHub request failed. Every error the client raises is one of these.

    Attributes:
        status_code: The HTTP status GitHub answered with, if it answered.
        github_message: GitHub's own explanation, if it gave one.
    """

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        github_message: str | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.github_message = github_message


class AuthenticationError(CattypusError):
    """There is no token, or GitHub rejected it (HTTP 401).

    Attributes:
        token_source: The environment variable the token came from, if known.
    """

    def __init__(
        self,
        message: str,
        *,
        token_source: str | None = None,
        status_code: int | None = None,
        github_message: str | None = None,
    ) -> None:
        super().__init__(
            message, status_code=status_code, github_message=github_message
        )
        self.token_source = token_source


class ForbiddenError(CattypusError):
    """GitHub understood the request and refused it (HTTP 403)."""


class NotFoundError(CattypusError):
    """It doesn't exist, or this token isn't allowed to see it (HTTP 404)."""


class RateLimitError(CattypusError):
    """One of GitHub's rate limits is used up, and the client has stopped.

    Attributes:
        reset_at: When requests should work again, in UTC, or None if GitHub
            didn't say.
        resource: GitHub's name for the limit, such as ``core`` or ``search``,
            if it gave one.
    """

    def __init__(
        self,
        message: str,
        *,
        reset_at: datetime | None = None,
        resource: str | None = None,
        status_code: int | None = None,
        github_message: str | None = None,
    ) -> None:
        super().__init__(
            message, status_code=status_code, github_message=github_message
        )
        self.reset_at = reset_at
        self.resource = resource


class SecondaryRateLimitError(RateLimitError):
    """GitHub asked for a longer pause than allowed, or kept asking for one."""


class GraphQLError(CattypusError):
    """GitHub answered a GraphQL query with errors that weren't allowed.

    Attributes:
        errors: The first few errors, as GitHub sent them.
        error_count: How many there were in all.
    """

    def __init__(
        self,
        message: str,
        *,
        errors: tuple[Any, ...] = (),
        error_count: int = 0,
        status_code: int | None = None,
        github_message: str | None = None,
    ) -> None:
        super().__init__(
            message, status_code=status_code, github_message=github_message
        )
        self.errors = errors
        self.error_count = error_count


class ResourceLimitError(GraphQLError):
    """The query asked for too much at once. A smaller one may work."""


class RequestCancelledError(CattypusError):
    """The app cancelled the client, so the request wasn't sent or retried."""


class ConnectionFailedError(CattypusError):
    """GitHub could not be reached, or the connection failed part-way."""


class InvalidResponseError(CattypusError):
    """GitHub answered with something that isn't the JSON it should be."""


class UntrustedUrlError(CattypusError):
    """The URL isn't on the client's GitHub host, so nothing was sent to it."""
