# 0002. Publish to PyPI with Trusted Publishing

## Status

Accepted, 2027-01-01. Tracked by [issue 14](https://github.com/mrsixw/cattypus/issues/14). Replaces the part of [ADR 0001](0001-release-from-tags.md) that put PyPI off. The rest of it stands.

## Context

The apps could only depend on `cattypus` by git tag. That pins one exact version, needs git to install, and isn't allowed for an app that is itself published to PyPI.

## Decision

- Every release goes to PyPI as well as GitHub, with the same files.
- PyPI trusts this repository's `ci.yml` workflow and its `pypi` environment, through Trusted Publishing. No token is stored.
- A separate `publish` job does the upload, after the tag and GitHub release exist. It is the only job that can ask PyPI for access, and it runs no code from this repository.
- Apps depend on a version range within one minor release, such as `cattypus>=0.4,<0.5`.

## Alternatives considered

- **Keep installing from git tags.** Rejected, for the reasons above. Tags still work.
- **A PyPI API token in a repository secret.** Rejected: it has to be stored and renewed, and would work for anyone who got hold of it.
- **Publish to PyPI before tagging.** Rejected: a version on PyPI can never be uploaded again, so the step that can't be undone goes last.

## Consequences

- Renaming the workflow file or the environment breaks publishing until PyPI's settings match.
- A release can be on GitHub but not PyPI if the upload fails. Re-running the failed job finishes it.
- A bad version on PyPI can be yanked, but not replaced. The fix is a new release.
- Releases before this one are on GitHub only.
