"""Keeping other people's text short enough for an error message."""

__all__ = ["one_line"]


def one_line(text: object, max_length: int) -> str:
    """Return *text* on one line, cut short if it is over *max_length*."""
    line = " ".join(str(text).split())
    if len(line) > max_length:
        return f"{line[:max_length]}…"
    return line
