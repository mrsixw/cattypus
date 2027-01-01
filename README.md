# 🐱🐙 cattypus

A small, sturdy GitHub API client for Python: REST, GraphQL, retries and rate limits. Half cat, half octopus.

It is being built to replace the separate GitHub clients in [breakfast](https://github.com/mrsixw/breakfast), [gh-snitch](https://github.com/mrsixw/gh-snitch) and [grind](https://github.com/mrsixw/grind).

> **Not ready to use yet.** The package installs, but the client isn't in it. The design is in [issue 1](https://github.com/mrsixw/cattypus/issues/1).

## Installing

Python 3.11 or later. Pin a [release](https://github.com/mrsixw/cattypus/releases) tag:

```toml
dependencies = [
  "cattypus @ git+https://github.com/mrsixw/cattypus@v0.1.0",
]
```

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
