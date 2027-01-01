<img src="docs/images/banner.png" alt="cattypus: a small, sturdy GitHub API client. A black and white cat looks out from a shelf.">

# 🐱🐙 cattypus

A small, sturdy GitHub API client for Python: REST, GraphQL, retries and rate limits. Half cat, half octopus.

It is being built to replace the separate GitHub clients in [breakfast](https://github.com/mrsixw/breakfast), [gh-snitch](https://github.com/mrsixw/gh-snitch) and [grind](https://github.com/mrsixw/grind).

> **Not ready for the apps yet.** REST calls and errors work. Retries and rate limits ([issue 5](https://github.com/mrsixw/cattypus/issues/5)), then GraphQL and paging ([issue 6](https://github.com/mrsixw/cattypus/issues/6)), are still to come. The design is in [issue 1](https://github.com/mrsixw/cattypus/issues/1).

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
- **Errors:** every failed call raises a `CattypusError`. Its subclasses are `AuthenticationError`, `ForbiddenError`, `NotFoundError`, `ConnectionFailedError`, `InvalidResponseError` and `UntrustedUrlError`.
- **Your token** is only ever sent to the host you gave. It is never logged, and never appears in an error.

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
