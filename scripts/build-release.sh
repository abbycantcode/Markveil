#!/usr/bin/env bash
# The index contains either the PR preview or the exact checked-out release.
set -euo pipefail
version=$1
mkdir -p build/package
git archive --format=tar.gz --prefix="Markveil-$version/" "$(git write-tree)" \
    > "build/package/markveil-$version.tar.gz"
docker build -t markveil-release:check - < packaging/aur/Dockerfile
docker run --rm --network none -v "$PWD/build/package:/release" \
    -v "$PWD/packaging/aur/build-release.sh:/build.sh:ro" markveil-release:check bash /build.sh "$version"
