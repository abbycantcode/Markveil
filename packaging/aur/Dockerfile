FROM archlinux:base-devel
RUN pacman -Syu --needed --noconfirm gtk3 webkit2gtk-4.1 gtksourceview3 python-gobject \
    python-cairo python-aiohttp python-yaml python-markdown python-pygments librsvg dbus xorg-server-xvfb xorg-xauth \
    ttf-dejavu git && useradd -m builder
