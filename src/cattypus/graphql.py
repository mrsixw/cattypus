"""Checking GraphQL queries, and making sense of the replies."""

import re
from collections import Counter
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from http import HTTPStatus
from typing import Any

from .errors import GraphQLError, InvalidResponseError, ResourceLimitError
from .text import one_line

__all__ = [
    "GraphQLResult",
    "check_is_query",
    "error_type",
    "errors_in",
    "read_result",
]

_RESOURCE_LIMIT = "RESOURCE_LIMITS_EXCEEDED"
_UNKNOWN_TYPE = "UNKNOWN"

# A reply can hold hundreds of errors, one for each thing a query asked about.
_MAX_STORED_ERRORS = 10
_MAX_SUMMARISED_TYPES = 3
_MAX_SUMMARY_MESSAGE_LENGTH = 120

# Comments and strings come first, so that nothing inside them is read as code.
_GRAPHQL_TOKEN = re.compile(
    r"""
      \#[^\r\n]*                            # a comment
    | \"\"\"(?:\\\"\"\"|.)*?\"\"\"          # a block string
    | "(?:\\.|[^"\\\r\n])*"                 # a string
    | (?P<open>[{(\[])
    | (?P<close>[})\]])
    | (?P<word>[_A-Za-z]\w*)
    """,
    re.VERBOSE | re.DOTALL,
)
_ALLOWED_DEFINITIONS = {"query", "fragment"}


@dataclass(frozen=True)
class GraphQLResult:
    """The reply to a GraphQL query.

    Attributes:
        data: What the query asked for, or empty if GitHub returned none.
        errors: Any errors the caller allowed, as GitHub sent them.
    """

    data: dict[str, Any]
    errors: tuple[Any, ...]


def check_is_query(document: str) -> None:
    """Raise ValueError if *document* does anything but read.

    Queries are retried, and repeating a mutation isn't safe.
    """
    depth = 0
    starts_definition = True
    for token in _GRAPHQL_TOKEN.finditer(document):
        if token["open"]:
            depth += 1
            starts_definition = False
        elif token["close"]:
            depth -= 1
            # A definition ends with the brace that closes its body.
            starts_definition = depth == 0 and token["close"] == "}"
        elif token["word"] and starts_definition:
            if token["word"] not in _ALLOWED_DEFINITIONS:
                raise ValueError(
                    f"Only GraphQL queries are supported, not {token['word']!r}."
                )
            starts_definition = False


def errors_in(body: dict[str, Any]) -> list[Any]:
    """Return the errors in a reply, which may be none."""
    errors = body.get("errors") or []
    return errors if isinstance(errors, list) else [errors]


def error_type(error: Any) -> str:
    """Return GitHub's name for the kind of *error*."""
    kind = error.get("type") if isinstance(error, dict) else None
    return str(kind or _UNKNOWN_TYPE)


def read_result(body: dict[str, Any], allowed: Collection[str]) -> GraphQLResult:
    """Return a reply's data, or raise the error that describes its failure.

    Args:
        body: The parsed reply.
        allowed: The types of error to return beside the data.
    """
    errors = errors_in(body)
    fatal = [error for error in errors if error_type(error) not in allowed]
    if fatal:
        kinds = {error_type(error) for error in fatal}
        error_class = ResourceLimitError if kinds == {_RESOURCE_LIMIT} else GraphQLError
        raise error_class(
            f"GitHub couldn't answer the GraphQL query: {_summary(fatal)}",
            errors=tuple(fatal[:_MAX_STORED_ERRORS]),
            error_count=len(fatal),
            status_code=HTTPStatus.OK,
        )
    data = body.get("data")
    if not isinstance(data, dict):
        if not errors:
            raise InvalidResponseError(
                "GitHub's reply to a GraphQL query had no data.",
                status_code=HTTPStatus.OK,
            )
        data = {}
    return GraphQLResult(data=data, errors=tuple(errors))


def _summary(errors: Sequence[Any]) -> str:
    """Count the errors of each type, with one message for the commonest."""
    counts = Counter(error_type(error) for error in errors)
    parts = []
    for kind, count in counts.most_common(_MAX_SUMMARISED_TYPES):
        first = next(error for error in errors if error_type(error) == kind)
        message = first.get("message") if isinstance(first, dict) else first
        text = one_line(message or "no message", _MAX_SUMMARY_MESSAGE_LENGTH)
        parts.append(f"{kind}={count}: {text}")
    others = len(counts) - len(parts)
    if others:
        parts.append(f"{others} more kinds of error")
    return "; ".join(parts)
