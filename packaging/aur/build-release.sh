#!/usr/bin/env bash
# Inside the offline Arch build container, using only the reviewed source tree.
set -euo pipefail
version=$1
work=$(mktemp -d /home/builder/markveil.XXXXXXXX)
cd "$work"
source_file="markveil-$version.tar.gz"
cp "/release/$source_file" .
checksum=$(sha256sum "$source_file" | cut -d' ' -f1)
tar -xOf "$source_file" "Markveil-$version/packaging/aur/PKGBUILD" |
    sed "s/^sha256sums=.*/sha256sums=('$checksum')/" > PKGBUILD
chown -R builder:builder "$work"
runuser -u builder -- makepkg --cleanbuild --noconfirm

# The base image normally skips installing documentation.
sed -i 's| usr/share/doc/\*||' /etc/pacman.conf
packages=(markveil-*.pkg.tar.zst)
test "${#packages[@]}" -eq 1
pacman -U --noconfirm "${packages[0]}"
pacman -Qkk markveil | grep '0 altered files'
test "$(mdv --version)" = "Markveil $version"
(
    cd "src/Markveil-$version"
    for file in README.md docs/{demo/*,screenshots/*,release-media.json,clipboard-history-verification.md,message-boards.md}; do
        cmp "$file" "/usr/share/doc/markveil/$file"
    done
)
install -m644 "${packages[0]}" /release/
cd /release
sha256sum "${packages[0]}" > SHA256SUMS
sha256sum -c SHA256SUMS
