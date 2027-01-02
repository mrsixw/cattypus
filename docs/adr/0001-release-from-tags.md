# 0001. Release from tags, without pushing a version commit

## Status

Accepted, 2027-01-01. Tracked by [issue 2](https://github.com/mrsixw/cattypus/issues/2). Releases also go to PyPI since [ADR 0002](0002-publish-to-pypi.md), and apps install from there.

## Context

The sibling CLIs keep their version in a `VERSION` file, and each release commits a version bump to `main`. `main` is protected, so that push needs an admin's personal access token, which expires every 90 days.

A library doesn't need a version file. Its version can come from the git tag when it is built.

## Decision

- The `v*` tag is the only record of a version. `hatch-vcs` reads it when the package is built.
- On each merge to `main`, `git-mkver` works out the next version from the Conventional Commit messages since the last tag.
- The release job builds the wheel and sdist, then creates the tag and GitHub release together, using the workflow's own token.
- Apps depend on an exact tag: `cattypus @ git+https://github.com/mrsixw/cattypus@v0.1.0`.

## Alternatives considered

- **A `VERSION` file, as in the CLIs.** Rejected: it needs the 90-day token for no gain here.
- **Publishing to PyPI from the start.** Deferred until something other than the sibling apps needs it. A git tag is enough for them.

## Consequences

- The repo needs no `GH_TOKEN` secret.
- A shallow clone has no tags, so a package built from one reports `0.0.0` or a development version. The CI jobs that build fetch the full history.
- If a release fails before its tag is created, running the job again computes the same version.
