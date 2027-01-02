<img src="https://raw.githubusercontent.com/mrsixw/cattypus/main/docs/images/banner.png" alt="cattypus: a small, sturdy GitHub API client. A black and white cat looks out from a shelf.">

# 🐱🐙 cattypus

A small, sturdy GitHub API client for Python: REST, GraphQL, retries and rate limits.

It is being built to replace the separate GitHub clients in [breakfast](https://github.com/mrsixw/breakfast), [gh-snitch](https://github.com/mrsixw/gh-snitch) and [grind](https://github.com/mrsixw/grind).

## Installing

Python 3.11 or later:

```bash
uv add cattypus  # or: pip install cattypus
```

Until version 1.0, a minor release may change the API, so stay within one: `cattypus>=0.4,<0.5`.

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
- **Errors:** every failed call raises a `CattypusError`. Its subclasses are `AuthenticationError`, `ForbiddenError`, `NotFoundError`, `RateLimitError`, `SecondaryRateLimitError`, `RequestCancelledError`, `GraphQLError`, `ResourceLimitError`, `ConnectionFailedError`, `InvalidResponseError` and `UntrustedUrlError`.
- **Your token** is only ever sent to the host you gave. It is never logged, and never appears in an error.

### Paging

`paginate` yields every item of a list, fetching each page only when it is needed:

```python
for review in client.paginate("/repos/octocat/hello-world/pulls/1/reviews"):
    print(review["state"])

# Some replies wrap the list, so say where it is.
issues = client.paginate("/search/issues", {"q": "is:open"}, items_key="items")
```

### GraphQL

```python
result = client.graphql(
    "query($login: String!) { user(login: $login) { name } }",
    {"login": "octocat"},
)
print(result.data["user"]["name"])
```

- **Errors:** any error in the reply raises `GraphQLError`, or `ResourceLimitError` if the query asked for too much. To accept some, name their types: with `allow_errors={"NOT_FOUND"}`, they come back in `result.errors` beside the data that was found.
- **Queries only:** a mutation is refused, because failed calls are retried and repeating one isn't safe.

### Retries and rate limits

| What happens | What the client does |
| --- | --- |
| GitHub answers 502, 503 or 504, or the connection fails | Retries a read or a GraphQL query up to 3 times, after about 1, 2, then 4 seconds. A write is never repeated, because it may have worked |
| GitHub asks for a pause | Waits as long as it asks, then retries reads and writes, up to 3 times |
| The pause is longer than you allow, or GitHub keeps asking | Raises `SecondaryRateLimitError` and stops |
| Your rate limit is used up | Raises `RateLimitError`, with `reset_at`, and stops |

Once stopped, a client raises the same error for every later request without sending it. Make a new client to start again.

You choose the longest pause to accept. It is 60 seconds unless you say otherwise:

```python
from cattypus import NEVER_WAIT, WAIT_AS_LONG_AS_ASKED

client = CattypusGitHubClient(
    token=token_from_env(),
    max_rest_wait=NEVER_WAIT,  # or a number of seconds
    max_graphql_wait=WAIT_AS_LONG_AS_ASKED,
    on_event=print,  # told about each retry and pause; the client prints nothing
)
```

- **Threads:** share one client, and they pause and stop together. REST and GraphQL pause separately, but a stop covers both.
- **Cancelling:** `client.cancel()` wakes any waiting threads and stops the client.
- **Counts:** `client.stats()` gives the calls made, counting retries, and what is left of each rate limit.

## Developing

You need [uv](https://docs.astral.sh/uv/), and Node for the shell tests.

| Command | What it does |
| --- | --- |
| `make format` | Fix formatting and lint |
| `make lint` | Check lint, formatting, shell scripts, workflows and spelling |
| `make test` | Run the tests and check they cover at least 95% of the code (`PYTHON=3.14` picks another version) |
| `make integration` | Run the client against a fake GitHub server, in Docker |
| `make bats` | Test the release scripts |
| `make build` | Build the package and check it installs |

Decisions are recorded in [docs/adr](https://github.com/mrsixw/cattypus/blob/main/docs/adr/README.md), and contributor rules are in [AGENTS.md](https://github.com/mrsixw/cattypus/blob/main/AGENTS.md).

## Licence

[MIT](https://github.com/mrsixw/cattypus/blob/main/LICENSE)
