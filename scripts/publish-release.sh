#!/usr/bin/env bash
set -euo pipefail
version=$1
tag="v$version"
[[ "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]
test "$GITHUB_REF" = refs/heads/main
test "$(git rev-parse HEAD)" = "$GITHUB_SHA"
test "$(git ls-remote origin refs/heads/main | cut -f1)" = "$GITHUB_SHA"
cd build/package
packages=("markveil-$version-"*.pkg.tar.zst)
test "${#packages[@]}" -eq 1
sha256sum "${packages[0]}" | cmp - SHA256SUMS
if git show-ref --verify --quiet "refs/tags/$tag"; then
    # An interrupted upload can leave this exact tag behind. Never move a tag.
    test "$(git rev-parse "refs/tags/$tag^{commit}")" = "$GITHUB_SHA"
else
    git config user.name 'github-actions[bot]'
    git config user.email '41898282+github-actions[bot]@users.noreply.github.com'
    git tag -a "$tag" "$GITHUB_SHA" -m "Markveil $tag"
    git push origin "refs/tags/$tag"
fi
gh release create "$tag" --verify-tag --title "Markveil $tag" --generate-notes \
    "${packages[0]}" SHA256SUMS
