<img src="docs/images/banner.png" alt="cattypus: a small, sturdy GitHub API client. A black and white cat looks out from a shelf.">

# 🐱🐙 cattypus

A small, sturdy GitHub API client for Python: REST, GraphQL, retries and rate limits. Half cat, half octopus.

It is being built to replace the separate GitHub clients in [breakfast](https://github.com/mrsixw/breakfast), [gh-snitch](https://github.com/mrsixw/gh-snitch) and [grind](https://github.com/mrsixw/grind).

> **Not ready for the apps yet.** REST calls, retries and rate limits work. GraphQL and paging ([issue 6](https://github.com/mrsixw/cattypus/issues/6)) are still to come. The design is in [issue 1](https://github.com/mrsixw/cattypus/issues/1).

## Installing

Python 3.11 or later. Pin a [release](https://github.com/mrsixw/cattypus/releases) tag:

```toml
dependencies = [
  "cattypus @ git+https://github.com/mrsixw/cattypus@v0.1.0",
]
```

## Using it

```python
from cattypus import CattypusError, CattypusGitHubClient, token_from_env

client = CattypusGitHubClient(
    token=token_from_env(),  # GH_TOKEN, then GITHUB_TOKEN
    user_agent="my-app/1.0",
)

try:
    print(client.rest("GET", "/user")["login"])
except CattypusError as error:
    print(f"GitHub said no: {error}")
```

- **GitHub Enterprise:** pass `github_url="https://ghe.example.com"`. If you have the address of the REST API instead, pass `api_url="https://ghe.example.com/api/v3"`.
- **Raw responses:** `client.request(...)` takes the same arguments as `client.rest(...)` and returns the `requests` response.
- **Errors:** every failed call raises a `CattypusError`. Its subclasses are `AuthenticationError`, `ForbiddenError`, `NotFoundError`, `RateLimitError`, `SecondaryRateLimitError`, `RequestCancelledError`, `ConnectionFailedError`, `InvalidResponseError` and `UntrustedUrlError`.
- **Your token** is only ever sent to the host you gave. It is never logged, and never appears in an error.

### Retries and rate limits

| What happens | What the client does |
| --- | --- |
| GitHub answers 502, 503 or 504, or the connection fails | Retries a read up to 3 times, after about 1, 2, then 4 seconds. A write is never repeated, because it may have worked |
| GitHub asks for a pause | Waits as long as it asks, then retries reads and writes, up to 3 times |
| The pause is longer than you allow, or GitHub keeps asking | Raises `SecondaryRateLimitError` and stops |
| Your rate limit is used up | Raises `RateLimitError`, with `reset_at`, and stops |

Once stopped, a client raises the same error for every later request without sending it. Make a new client to start again.

You choose the longest pause to accept. It is 60 seconds unless you say otherwise:

```python
from cattypus import NEVER_WAIT, WAIT_AS_LONG_AS_ASKED

client = CattypusGitHubClient(
    token=token_from_env(),
    max_rest_wait=NEVER_WAIT,  # or WAIT_AS_LONG_AS_ASKED, or a number of seconds
    on_event=print,  # told about each retry and pause; the client prints nothing
)
```

- **Threads:** share one client, and they pause and stop together.
- **Cancelling:** `client.cancel()` wakes any waiting threads and stops the client.
- **Counts:** `client.stats()` gives the calls made, counting retries, and what is left of each rate limit.

## Developing

You need [uv](https://docs.astral.sh/uv/), and Node for the shell tests.

| Command | What it does |
| --- | --- |
| `make format` | Fix formatting and lint |
| `make lint` | Check lint, formatting, shell scripts, workflows and spelling |
| `make test` | Run the tests and check they cover at least 95% of the code (`PYTHON=3.14` picks another version) |
| `make bats` | Test the release scripts |
| `make build` | Build the package and check it installs |

Decisions are recorded in [docs/adr](docs/adr/README.md), and contributor rules are in [AGENTS.md](AGENTS.md).

## Licence

[MIT](LICENSE)
