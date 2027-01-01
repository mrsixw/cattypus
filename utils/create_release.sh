#!/usr/bin/env bash
#
# Tag HEAD and create its GitHub release, with the built packages attached.
#
#   utils/create_release.sh 1.4.0 dist/
#
# The directory holds the wheel and sdist to attach.
#
# Needs GH_TOKEN (the workflow's GITHUB_TOKEN, with contents: write).

set -euo pipefail

# shellcheck source=SCRIPTDIR/exit_codes.sh
source "$(dirname "${BASH_SOURCE[0]}")/exit_codes.sh"

readonly TAG_PREFIX="v"

if [[ $# -ne 2 ]]; then
  echo "usage: $0 <version> <dist-dir>" >&2
  exit "${EXIT_USAGE}"
fi
readonly version="$1"
readonly dist_dir="$2"
readonly tag="${TAG_PREFIX}${version}"
target="$(git rev-parse HEAD)"
readonly target

shopt -s nullglob
# Matched by version, so a package built as anything else is never attached.
packages=("${dist_dir}"/*-"${version}"-*.whl "${dist_dir}"/*-"${version}".tar.gz)
readonly EXPECTED_PACKAGES=2
if [[ ${#packages[@]} -ne ${EXPECTED_PACKAGES} ]]; then
  echo "expected a wheel and an sdist for ${version} in ${dist_dir}; refusing to release" >&2
  exit "${EXIT_FAILURE}"
fi

gh release create "${tag}" "${packages[@]}" \
  --title "${tag}" \
  --target "${target}" \
  --generate-notes
