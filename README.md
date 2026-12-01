# Linux-Hantype


![Python](https://img.shields.io/badge/Python-3.x-3776AB?style=for-the-badge&logo=python&logoColor=white)
![IBus](https://img.shields.io/badge/IBus-Input_Method-555555?style=for-the-badge)
![Linux](https://img.shields.io/badge/Linux-Arch_Tested-1793D1?style=for-the-badge&logo=archlinux&logoColor=white)
![Offline](https://img.shields.io/badge/Pinyin-Offline-4C9A2A?style=for-the-badge)

Linux-Hantype is a lightweight Chinese Pinyin Input Method Editor (IME) for Linux, written in Python.

It lets you type Chinese by entering Pinyin and selecting the corresponding Chinese characters from a candidate window.

Linux-Hantype integrates with IBus and uses local dictionaries for Pinyin conversion, allowing you to type Chinese entirely offline.

## Demo

![Linux-Hantype demonstration](.github/demo.gif)
![Linux-Hantype demonstration](.github/demo_2.gif)
| You type | First candidate |
|---|---|
| `nihao` | 你好 |
| `laoshinihao` | 老师你好 |
| `zhongguo` | 中国 |

## Prerequisites

- Linux with a graphical desktop supporting IBus.
- Python 3.
- IBus.
- Python GObject bindings and IBus introspection data.

Required packages depend on your distribution:

| Distribution | Packages |
|---|---|
| Arch Linux | `ibus python-gobject` |
| Debian / Ubuntu / Linux Mint | `ibus python3-gi gir1.2-ibus-1.0` |
| Fedora | `ibus python3-gobject ibus-libs` |

You do not need to install these dependencies manually. The installer detects missing packages and asks for permission before installing them.

An internet connection may be required for installing dependencies and downloading updates. Normal Chinese typing works offline.

## Installation

Clone the repository and execute the installer:

```bash
git clone https://github.com/feove/Linux-Hantype.git
cd Linux-Hantype
./install.sh
```

The installer checks your environment, installs missing dependencies with your permission, and registers Linux-Hantype with IBus.

By default, application files are installed in:

```text
~/.local/share/linux-hantype
```

The `ime` command is installed in:

```text
~/.local/bin/ime
```

To specify a different installation directory:

```bash
./install.sh --dest /path/to/directory
```

## Usage

Start Linux-Hantype with:

```bash
ime on
```

Available commands:

| Command | Description |
|---|---|
| `ime on` | Enable Chinese Pinyin input |
| `ime off` | Disable Chinese Pinyin input |
| `ime status` | Display the current status |

Once activated, type Pinyin in a text field to display Chinese character suggestions.

Keyboard controls:

| Key | Action |
|---|---|
| `Space` | Select the first candidate |
| `1`, `2`, `3` | Select a numbered candidate |
| `Enter` | Insert the original Pinyin text |
| `Backspace` | Remove the last character |
| `Escape` | Cancel the current composition |

## Updating

An updater is planned for Linux-Hantype.

The intended commands are:

```bash
ime update
```

or:

```bash
ime upgrade
```

These commands will check the latest available version on the repository's `main` branch and update the installed application.

Until this feature is implemented, update using the latest repository files and the installer.

## Uninstallation

From the cloned repository, run:

```bash
./uninstall.sh
```

The uninstaller removes:

- Linux-Hantype application files.
- The installed `ime` command.
- The Linux-Hantype IBus registration.

It does not uninstall shared system dependencies such as Python or IBus.

Your cloned Git repository is preserved.

## Supported Platforms

**Tested:**

- Arch Linux / ML4W OS
- Hyprland on Wayland
- IBus 1.5.34

**Planned support:**

- Debian / Ubuntu / Linux Mint
- Fedora
- GNOME
- KDE Plasma

Compatibility with other distributions and desktop environments has not yet been verified.

Linux-Hantype requires IBus and does not currently support Fcitx5.

## Development

Run the packaging and CLI tests:

```bash
python3 -m unittest discover -s tests -v
```

Run the Pinyin engine tests:

```bash
python3 src/tests/segmentation.py
python3 src/tests/suggestions.py
```

For additional installation instructions and troubleshooting, see [INSTALL.md](INSTALL.md).

## License

A license has not yet been added to this repository.
