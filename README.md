# Linux-Hantype

Linux-Hantype is a lightweight Chinese Pinyin input method (IME) for Linux, written in
Python. It lets you type Chinese by entering Pinyin, for example `nihao`, and choosing the
characters, 你好, from a small candidate window.

Linux-Hantype runs on top of IBus, the input method framework used by most Linux desktops.
The Pinyin conversion is done locally with dictionaries stored on your computer, so typing
works offline.

## Demo

<!-- Remove this comment line and the one below when .github/assets/demo.gif exists:
![Linux-Hantype demonstration](.github/assets/demo.gif)
-->

| You type | First candidate |
| --- | --- |
| `nihao` | 你好 |
| `laoshinihao` | 老师你好 |

## Prerequisites

- Linux with a graphical desktop that supports IBus.
- Python 3.
- IBus.
- The Python GObject bindings and the IBus introspection data:

  | Distribution | Packages |
  | --- | --- |
  | Arch Linux | `ibus python-gobject` |
  | Debian, Ubuntu, Linux Mint | `ibus python3-gi gir1.2-ibus-1.0` |
  | Fedora | `ibus python3-gobject ibus-libs` |

- An internet connection when the dependencies are installed and for updates. Normal typing
  does not need one.

You do not need to install these by hand. The installer detects what is missing, shows the
exact package command and runs it only if you agree.

Tested on Arch Linux / ML4W OS with Hyprland (Wayland). Other distributions and desktops are
not yet verified; see [Supported Platforms](#supported-platforms).

## Installation

```bash
git clone https://github.com/feove/Linux-Hantype.git
cd Linux-Hantype
./install.sh
```

The installer checks your system, shows each step with a progress bar, and asks before any
change that needs administrator rights.

The application is installed separately from the folder you cloned:

```text
~/.local/share/linux-hantype      the application (or $XDG_DATA_HOME/linux-hantype)
~/.local/bin/ime                  the ime command
```

To use another folder, run `./install.sh --dest DIR`.

<!-- Remove this comment line and the one below when .github/assets/installation.gif exists:
![Linux-Hantype installation](.github/assets/installation.gif)
-->

## Usage

```bash
ime on
```

| Command | Description |
| --- | --- |
| `ime on` | Enable Chinese Pinyin input |
| `ime off` | Disable Chinese Pinyin input |
| `ime status` | Show the current status |
| `ime update` | Update from the GitHub `main` branch |
| `ime upgrade` | Alias for `ime update` |

While Linux-Hantype is on, type Pinyin in any text field. A window with up to three
candidates appears:

- Space selects the first candidate.
- 1, 2 or 3 selects that candidate.
- Enter inserts the Latin letters you typed.
- Backspace edits the Pinyin, and Esc cancels it.

## Updating

```bash
ime update
```

This checks the latest version on the `main` branch of the official repository. If there is a
newer version, it asks for confirmation, then downloads, checks and installs it. If anything
goes wrong, the previous version is kept. Updating needs an internet connection.

To only check whether an update is available, run `ime update --check`.

## Uninstallation

Run the uninstaller from your cloned source folder:

```bash
cd Linux-Hantype
./uninstall.sh
```

It removes Linux-Hantype's installed application files, the `ime` command and the IBus
registration. It asks before removing the registration file, because that needs
administrator rights.

It does not remove shared system software such as IBus or Python. It does not delete your
cloned Git repository.

## Supported Platforms

Verified:

- Arch Linux / ML4W OS
- Hyprland on Wayland (IBus 1.5.34)

Intended, but not yet verified:

- Debian, Ubuntu, Linux Mint and Fedora: the installer recognises these and their package
  names.
- GNOME and KDE Plasma.

Linux-Hantype requires IBus and does not work with Fcitx5.

## Development

Run the tests from the repository root:

```bash
python3 -m unittest discover -s tests -v     # installer, ime, updater and engine tests
python3 src/tests/segmentation.py            # Pinyin segmentation
python3 src/tests/suggestions.py             # candidate ranking
```

The `tests/` suite uses temporary folders and mocks; it does not change your system or use
the network. Installation details and troubleshooting are in [INSTALL.md](INSTALL.md).

## License

This repository does not include a license file yet.
