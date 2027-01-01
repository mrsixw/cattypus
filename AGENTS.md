# Agent Instructions

## Project Overview
- **cattypus** is a small Python library with one client class, `CattypusGitHubClient`, shared by [breakfast](https://github.com/mrsixw/breakfast), [gh-snitch](https://github.com/mrsixw/gh-snitch) and [grind](https://github.com/mrsixw/grind).
- The design is in [issue 1](https://github.com/mrsixw/cattypus/issues/1). Read it before changing the public API. Record a hard-to-reverse decision as an ADR in [docs/adr/](docs/adr/README.md), in the same PR.
- It is separate from [five-clis](https://github.com/mrsixw/five-clis). Neither depends on the other.

## Scope
- **In:** token lookup, URLs, REST, GraphQL, paging, retries, rate limits, errors and request counts.
- **Out:** the apps' own queries and data shapes, update checks, caching, async and terminal output.
- Don't add an endpoint wrapper or option that no app needs.

## Design rules
- **No global state.** Everything belongs to a client instance. Read nothing from the environment at import.
- **Never print.** Report progress through the app's callback. Log to the `cattypus` logger, and never log a token.
- **Send the token only to the host it was given for.**
- **Safe to share between threads.**
- **Retry writes only when GitHub refused them for a rate limit.** A write that failed any other way may have worked.
- **`requests` is the only runtime dependency.**
- **No magic numbers.** Use named constants, and `http.HTTPStatus` for status codes. Export any constant an app may pass in.

## Commands
- Package manager: **uv** (not pip). Python 3.11 or later.
- `make format`, `make lint`, `make test`, `make integration`, `make bats`, `make build`. See the [README](README.md#developing).
- **Before every commit:** `make format && make lint && make test`. Run `make bats` too when a script in `utils/` changes, and `make build` when packaging does.

## Testing
- Write the failing test first, and see it fail.
- `make test` fails below 95% line and branch coverage. Add a test that checks behaviour, never one that only runs the lines.
- **Unit tests** in `tests/` cover every branch. Fake only HTTP, with `requests-mock`, never cattypus's own functions. Check the request sent as well as the result.
- **Integration tests** in `integration/` run the client against `fake-github` from [fake-backends](https://github.com/mrsixw/fake-backends). Keep them few: add one only for what faked HTTP can't show, such as real connection failures and GitHub's own paging links.
- Every script in `utils/` is tested in `tests/bats/`.

## Module API contract
- Every module declares `__all__`, sorted. A leading `_` means internal to that module, and siblings must not import it.
- Apps import from `cattypus` itself, so anything public is re-exported there.
- `tests/test_public_api.py` enforces the first point.

## Work Items
- **A GitHub issue must exist before any work begins.** One issue = one branch = one PR.
- Branches are named `issue-<N>_<short_description>`. PR titles start with `Issue N:`, and PR bodies include `Closes #N`.
- **Agents never merge PRs** and never force-push. `main` is protected.

## Commit Messages
- Use Conventional Commits (`feat:`, `fix:`, `chore:`, `docs:`, `refactor:`, `test:`, `ci:`).
- **A `!` after the type, or the breaking-change footer anywhere in a body, releases a new MAJOR version.** mkver matches these as substrings on every line, so a message that only mentions one counts as using it. Break the string when you need to write about them.
- The `version` CI job shows the version a merge would release. Check it before merging.

## Code Quality
- Never use bare `except Exception`. Catch specific types.
- British English in prose, comments and our own names. Names someone else chose keep their spelling, such as the HTTP `Authorization` header.

## Agent Instruction Files
`AGENTS.md` is the single source of truth. `CLAUDE.md`, `GEMINI.md` and `.github/copilot-instructions.md` are symlinks to it.
