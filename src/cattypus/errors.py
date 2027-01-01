"""Everything that can go wrong, as one family of exceptions."""

__all__ = [
    "AuthenticationError",
    "CattypusError",
    "ConnectionFailedError",
    "ForbiddenError",
    "InvalidResponseError",
    "NotFoundError",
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


class ConnectionFailedError(CattypusError):
    """GitHub could not be reached, or the connection failed part-way."""


class InvalidResponseError(CattypusError):
    """GitHub answered with something that isn't the JSON it should be."""


class UntrustedUrlError(CattypusError):
    """The URL isn't on the client's GitHub host, so nothing was sent to it."""
