"""A small, sturdy GitHub API client: REST, GraphQL, retries and rate limits."""

from importlib.metadata import version

from .client import (
    DEFAULT_CONNECT_TIMEOUT_SECONDS,
    DEFAULT_MAX_WAIT_SECONDS,
    DEFAULT_READ_TIMEOUT_SECONDS,
    GITHUB_URL,
    MAX_RETRIES,
    NEVER_WAIT,
    WAIT_AS_LONG_AS_ASKED,
    CattypusGitHubClient,
)
from .errors import (
    AuthenticationError,
    CattypusError,
    ConnectionFailedError,
    ForbiddenError,
    GraphQLError,
    InvalidResponseError,
    NotFoundError,
    RateLimitError,
    RequestCancelledError,
    ResourceLimitError,
    SecondaryRateLimitError,
    UntrustedUrlError,
)
from .events import ClientEvent, ClientStats, RateLimitStatus, RetryEvent, WaitEvent
from .graphql import GraphQLResult
from .tokens import DEFAULT_TOKEN_VARIABLES, Token, token_from_env

__all__ = [
    "AuthenticationError",
    "CattypusError",
    "CattypusGitHubClient",
    "ClientEvent",
    "ClientStats",
    "ConnectionFailedError",
    "DEFAULT_CONNECT_TIMEOUT_SECONDS",
    "DEFAULT_MAX_WAIT_SECONDS",
    "DEFAULT_READ_TIMEOUT_SECONDS",
    "DEFAULT_TOKEN_VARIABLES",
    "ForbiddenError",
    "GITHUB_URL",
    "GraphQLError",
    "GraphQLResult",
    "InvalidResponseError",
    "MAX_RETRIES",
    "NEVER_WAIT",
    "NotFoundError",
    "RateLimitError",
    "RateLimitStatus",
    "RequestCancelledError",
    "ResourceLimitError",
    "RetryEvent",
    "SecondaryRateLimitError",
    "Token",
    "UntrustedUrlError",
    "WAIT_AS_LONG_AS_ASKED",
    "WaitEvent",
    "__version__",
    "token_from_env",
]

__version__ = version("cattypus")
