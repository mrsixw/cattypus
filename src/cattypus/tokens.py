"""The token, and where it came from."""

import os
from dataclasses import dataclass, field

from .errors import AuthenticationError

__all__ = [
    "DEFAULT_TOKEN_VARIABLES",
    "Token",
    "token_from_env",
]

#: Tried in order. GH_TOKEN comes first, as it does for GitHub's own gh.
DEFAULT_TOKEN_VARIABLES = ("GH_TOKEN", "GITHUB_TOKEN")


@dataclass(frozen=True)
class Token:
    """A GitHub token. Its value is left out of its ``repr``.

    Attributes:
        value: The token itself, without surrounding whitespace.
        source: The environment variable it came from, so that an error can
            name it. None when unknown.
    """

    value: str = field(repr=False)
    source: str | None = None

    def __post_init__(self) -> None:
        value = self.value.strip()
        # Checked here because http.client would otherwise refuse it later,
        # with an error that quotes the whole header, token included.
        if not value or not value.isascii() or not value.isprintable() or " " in value:
            raise ValueError("The token is empty or contains a character no token has.")
        object.__setattr__(self, "value", value)


def token_from_env(*variables: str) -> Token:
    """Return the token in the first of *variables* that is set.

    Args:
        *variables: Environment variables to try, in order. Defaults to
            :data:`DEFAULT_TOKEN_VARIABLES`.

    Raises:
        AuthenticationError: If none of them is set.
    """
    names = variables or DEFAULT_TOKEN_VARIABLES
    for name in names:
        value = os.environ.get(name, "")
        if value.strip():
            return Token(value, source=name)
    raise AuthenticationError(f"No GitHub token found. Set {' or '.join(names)}.")
