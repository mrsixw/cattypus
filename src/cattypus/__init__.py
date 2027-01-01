"""A small, sturdy GitHub API client: REST, GraphQL, retries and rate limits."""

from importlib.metadata import version

from .client import (
    DEFAULT_CONNECT_TIMEOUT_SECONDS,
    DEFAULT_READ_TIMEOUT_SECONDS,
    GITHUB_URL,
    CattypusGitHubClient,
)
from .errors import (
    AuthenticationError,
    CattypusError,
    ConnectionFailedError,
    ForbiddenError,
    InvalidResponseError,
    NotFoundError,
    UntrustedUrlError,
)
from .tokens import DEFAULT_TOKEN_VARIABLES, Token, token_from_env

__all__ = [
    "AuthenticationError",
    "CattypusError",
    "CattypusGitHubClient",
    "ConnectionFailedError",
    "DEFAULT_CONNECT_TIMEOUT_SECONDS",
    "DEFAULT_READ_TIMEOUT_SECONDS",
    "DEFAULT_TOKEN_VARIABLES",
    "ForbiddenError",
    "GITHUB_URL",
    "InvalidResponseError",
    "NotFoundError",
    "Token",
    "UntrustedUrlError",
    "__version__",
    "token_from_env",
]

__version__ = version("cattypus")
