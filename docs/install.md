# Install Markveil on Linux

Choose the [Arch package](#arch-package) or install from source. The desktop app uses GTK 3, WebKit2GTK 4.1 and GtkSourceView.

## System packages

For a source install, run the command for your distribution.

### Ubuntu or Debian

```bash
sudo apt install git python3-venv python3-gi python3-gi-cairo gir1.2-gtk-3.0 gir1.2-webkit2-4.1 gir1.2-gtksource-3.0 librsvg2-common
```

### Fedora

```bash
sudo dnf install git gtk3 webkit2gtk4.1 gtksourceview3 rsvg-pixbuf-loader python3-gobject python3-cairo python3-pip
```

### Arch Linux

```bash
sudo pacman -S git gtk3 webkit2gtk-4.1 gtksourceview3 librsvg python-gobject python-cairo python-pip
```

## Install from source

```bash
git clone https://github.com/abbycantcode/Markveil.git
cd Markveil
bash setup.sh
./mdv --live-clipboard
```

Keep the checkout in place. The script links `markveil`, `mdv`, `md-viewer` and `md-viewer-clipboard` in `~/.local/bin` to this folder. Add that directory to your `PATH` if your shell can't find the commands.

The script uses `uv` or `python3 -m venv` to create `.venv` and installs the [pinned Python packages](../requirements.txt). It needs network access unless those packages are cached. It checks the GTK bindings and offline assets, installs launchers and icons, and tries to make Markveil the default Markdown viewer.

On GNOME, setup registers `Super+Shift+M` for Clipboard Studio and tries to assign `Super+V` to Clipboard History if the shortcut is free. [Background capture](clipboard.md#enable-capture) is optional.

## Arch package

Download the `.pkg.tar.zst` and `SHA256SUMS` from the [same release](https://github.com/abbycantcode/Markveil/releases/latest). Verify the checksum and install the package in a directory containing just those two files.

```bash
sha256sum -c SHA256SUMS && sudo pacman -U ./markveil-*.pkg.tar.zst
```

To build the tagged release yourself, run `cd packaging/aur && makepkg -si` in the checkout. The [PKGBUILD](https://github.com/abbycantcode/Markveil/blob/main/packaging/aur/PKGBUILD) uses distribution packages for Python dependencies. Skip `setup.sh` for either package install.

Open Markveil from your application menu or run `mdv --boards`. See [commands and shortcuts](usage.md) for other starting points.
