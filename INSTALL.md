# Installing Linux-Hantype

## Quick start

```bash
git clone https://github.com/feove/Linux-Hantype.git
cd Linux-Hantype
./install.sh
```

Then:

```bash
ime on       # start typing Chinese with Linux-Hantype
ime off      # back to your normal keyboard
ime status   # is it on?
ime update   # get the latest version (ime upgrade does the same)
```

You never need to run `ibus` commands yourself.

## What the installer does

```text
Linux-Hantype Installer

  ✓ Checking environment       [████████████████████] 100%  Arch Linux, Hyprland
  ✓ Checking dependencies      [████████████████████] 100%  all found
  ✓ Installing packages        [████████████████████] 100%  none needed
  ✓ Installing application     [████████████████████] 100%  11 files, 68 MB
  ✓ Registering IBus           [████████████████████] 100%  registered
  ✓ Installing CLI             [████████████████████] 100%  ~/.local/bin/ime
  ✓ Verifying installation     [████████████████████] 100%  self-check passed

Installation complete.

  Installed in:  ~/.local/share/linux-hantype
```

The bars show real work: checks finished, bytes copied. Work of unknown length, such as the
engine self-check, shows a spinner instead of an invented percentage. A failed stage shows `✗`
with the reason and a way to recover, and **Installation complete.** is printed only when
everything worked. Prompts and the package manager's own output appear on their own lines. In
a pipe or log file only the final line of each stage is printed. Colour is off when `NO_COLOR`
is set, and plain ASCII is used when the terminal is not UTF-8.

The installer asks first, and shows the exact command, before anything that changes your
system:

| Question | When | What runs if you answer `y` |
| --- | --- | --- |
| Install missing packages? | Something is missing | Arch: `sudo pacman -S --needed …` · Debian/Ubuntu/Mint: `sudo apt install …` · Fedora: `sudo dnf install …` |
| Register the engine with IBus? | First install, or after the engine moved | `sudo install -m 0644 … /usr/share/ibus/component/linux-hantype.xml`. This is the only folder IBus searches; there is no per-user alternative. |
| Add `~/.local/bin` to your PATH? | Only if it is not already in your PATH | Appends a marked block to `~/.bashrc` or `~/.zshrc`, or creates `~/.config/fish/conf.d/linux-hantype.fish` |

Answering `n` (or just pressing Enter) is always safe. If the first install stops before the
IBus step, everything it created in that run is undone.

It **never**:
- removes or disables Fcitx5, IBus or other input methods
- edits Hyprland, GNOME or KDE settings, keyboard layouts or shortcuts
- adds autostart entries
- runs downloaded scripts
- overwrites a program it did not create (if `ime` is taken, the command is installed as `hantype-ime`)

### Where files go

| What | Where |
| --- | --- |
| Engine, `ime` program, dictionaries | `~/.local/share/linux-hantype/` (`$XDG_DATA_HOME/linux-hantype` if that is set). Change the folder with `./install.sh --dest DIR`; later runs and `ime update` keep using it. |
| `ime` launcher | `~/.local/bin/ime` |
| IBus registration | `/usr/share/ibus/component/linux-hantype.xml` |
| Where it is installed, and `ime` state and log | `~/.local/state/linux-hantype/` |

Every installed file is listed in `install-manifest.json` inside the install folder. The
installer never writes into the folder you cloned, and refuses any folder it did not create.
An installation that an earlier version made in `~/Documents/Linux-Hantype` is moved to the
new location the next time you run `./install.sh`. It is recognised by its manifest only, so a
clone in that folder is never touched.

## Dependencies

You need IBus, the Python GObject bindings and the IBus introspection data (the typelib). The
installer checks for them and offers to install what is missing:

| Family | Packages |
| --- | --- |
| Arch, Manjaro, EndeavourOS, ML4W | `ibus python-gobject` |
| Debian, Ubuntu, Mint | `ibus python3-gi gir1.2-ibus-1.0` |
| Fedora | `ibus python3-gobject ibus-libs` |

`orjson` is optional. It speeds up loading and is never installed automatically.

## How `ime` works

- **`ime on`**:
  - Starts IBus if it is not running, with `ibus start --type wayland` on Wayland or
    `ibus-daemon --daemonize --xim` on X11.
  - Waits up to 15 s until IBus actually answers. Warnings printed while IBus starts, such as
    `Can't connect to IBus`, `GLib-CRITICAL`, `Gdk-CRITICAL` or `No global engine`, are normal
    and are kept in `~/.local/state/linux-hantype/ibus.log`. They are shown only if IBus never
    comes up.
  - If IBus was already running from before the installation, it reloads IBus **once** so that
    IBus finds Linux-Hantype.
  - Switches to Linux-Hantype and checks that the switch really happened.
- **`ime off`**: switches back to the input method you had before. If `ime on` started IBus,
  it stops IBus again; an IBus started by your desktop is left running.
- **`ime status`**: shows whether Linux-Hantype is active. The exit code is 0 when it is
  active and 1 when it is not.

## Desktop notes

| Desktop | Status | Notes |
| --- | --- | --- |
| Hyprland (Wayland) | Tested by the author on Arch Linux / ML4W OS (IBus 1.5.34): typing, `install.sh`, `uninstall.sh`, `ime on/off/status`. `ime update` is covered by automated tests only so far. | `ime on` starts IBus itself when needed. If your config already starts IBus (`exec-once = ibus start --type wayland`), that is fine. |
| GNOME | Not tested | GNOME starts IBus itself; `ime on` only switches engines. Switching input sources with Super+Space may switch it back. To add it permanently, use Settings → Keyboard → Input Sources → Chinese → Linux-Hantype. |
| KDE Plasma (Wayland) | Not tested | Choose **IBus Wayland** in System Settings → Keyboard → Virtual Keyboard, then use `ime on`. |
| Debian/Ubuntu, Fedora | Not tested on a desktop | Package detection and commands are covered by automated tests. |

## Updating

```bash
ime update           # asks before installing anything (ime upgrade is the same)
ime update --check   # only check, install nothing
```

`ime update` updates the installed copy from the `main` branch of
https://github.com/feove/Linux-Hantype. It needs an internet connection; Git is not
needed, and your cloned source folder is never touched. Step by step:

1. It reads the installed version (a Git commit) from `install-manifest.json`.
   Installations made before version tracking show "unknown" and are offered the update.
2. It asks the GitHub API for the latest commit on `main` and stops if you are up to date.
3. After you answer `y`, it downloads the source archive of exactly that commit over HTTPS
   into `~/.local/state/linux-hantype/`.
4. It reads only the application files from the archive (`packaging/files.json` lists
   them) and refuses archives with absolute paths, `..`, links or special files. Python files
   must compile, changed dictionaries must be valid JSON, and the IBus engine name must be
   unchanged.
5. It runs the new engine's self-check before touching the installation.
6. It backs up the files that change, replaces them, and runs the self-check again in the
   installed copy.
7. If anything fails, or the update is interrupted, the backup is restored. If the computer
   stops mid-update, the next `ime update` finishes restoring first.

Unchanged dictionaries are not rewritten. Files you edited after installation are never
overwritten: the update stops and lists them. Downloaded scripts such as `install.sh` are
never run. Only the new engine's `--check` and `ime help` are executed, as part of
verification.

If the update changes the IBus registration file, which is rare, `ime update` shows the exact
`sudo` command and asks first. Your `ime` command, settings and PATH stay as they are.

After an update, only Linux-Hantype's own engine process is restarted, and Hantype is
switched back on if it was on. The IBus daemon keeps running, and no reboot is needed.

If you installed from a clone with your own unpushed changes, `ime update` replaces them
with the version on `main`; the confirmation prompt shows both commits first.

You can also update from a clone with `git pull` followed by `./install.sh`. The installer
updates the existing installation in place, and never creates a second copy.
If you installed with the earlier version, which used `~/.local/share/linux-hantype`, the files
move to the new location and the old copy is removed. If you edited an installed file, such as
a dictionary, the installer stops and lists the file instead of overwriting it. Back the file
up, then run `./install.sh --force`.

## Candidate popup

The candidate popup is IBus's own window, so fonts, colours, spacing and the theme come from
IBus and your desktop. Linux-Hantype provides the candidates (numbered 1-3) and shows the
segmented Pinyin above them, for example `lao'shi'ni'hao`, so that long inputs and partial
selections are easy to follow.

To change the popup's font size or orientation, use IBus's own preferences (`ibus-setup` →
General → "Use custom font" and "Candidates orientation"). These are your personal IBus
settings; Linux-Hantype never changes them.

## Uninstalling

```bash
./uninstall.sh
```

Run it from your cloned source folder. It shows the same kind of progress bars:

```text
Linux-Hantype Uninstaller

  ✓ Finding installation       [████████████████████] 100%  ~/.local/share/linux-hantype
  ✓ Switching Hantype off      [████████████████████] 100%  was not active
  ✓ Removing IBus entry        [████████████████████] 100%  removed
  ✓ Removing CLI               [████████████████████] 100%  ime, PATH line in .bashrc
  ✓ Removing application       [████████████████████] 100%  11 files removed
  ✓ Cleaning up                [████████████████████] 100%  done
  ✓ Verifying removal          [████████████████████] 100%  nothing left

Linux-Hantype was removed.
```

The uninstaller:
- finds the installation wherever it is, including a custom `--dest` folder
- switches away from Linux-Hantype; the IBus daemon keeps running
- removes the IBus registration, asking first because this needs `sudo`
- removes the `ime` launcher and the PATH lines the installer added
- removes the installed files and its own state files
- checks that nothing it owns is left

If Linux-Hantype is not installed, it says "Linux-Hantype is not installed. Nothing to
remove." and exits normally.

Files you modified are kept unless you pass `--remove-modified`. It works even if Python's XML
parser is broken or the installation is only partly present, and you can run it again safely.
It never removes IBus, packages or your source folder.

## Troubleshooting

**`ImportError: ... pyexpat ... undefined symbol` or `No module named expat`**

Python was built against a newer libexpat than the one your system loads. This usually
follows a partial upgrade, or an `LD_LIBRARY_PATH` that points at another libexpat. Linux-Hantype
no longer needs Python's XML parser, so it reports the problem and carries on. Other programs
may still break, so fix it by updating the whole system: on Arch, `sudo pacman -Syu`. Never
update only `python` with `pacman -Sy python`.

**`ime on` says IBus does not list Linux-Hantype**

Log out and back in. If `IBUS_COMPONENT_PATH` is set in your environment, IBus only reads the
folders listed there.

**`ime on` says IBus did not start**

The message ends with the last lines of IBus's own log. Make sure you run `ime on` from a
terminal inside your desktop session.

**`ime update` cannot reach GitHub, or reports an HTTP or rate-limit error**

Check the internet connection and try again later. GitHub allows a limited number of
anonymous API requests per hour from one network address. A failed check or download never
changes the installation.

**`ime update` says files were edited locally**

Move your edited copies (listed in the message) somewhere else, or undo the edits, then run
`ime update` again.

**Nothing happens when typing**

If Fcitx5 is running, it may be handling the keyboard. `ime` tells you, but leaves Fcitx5
alone.

## For developers

```bash
/usr/bin/python3 src/ibus_engine/engine.py          # manual debug engine "hantype-test"
/usr/bin/python3 src/ibus_engine/engine.py --check  # bindings + dictionaries self-check
python3 -m unittest discover -s tests -v            # packaging, ime, update and engine tests
python3 src/tests/segmentation.py                   # backend tests (need data/json/)
python3 src/tests/suggestions.py
```

These tests use temporary folders, a simulated `ibus`, a mocked `sudo` and fake GitHub
responses. They never touch your desktop, IBus, `/usr`, your shell files or the network.

`./install.sh --help` lists the options: `--dest`, `--python`, `--no-sudo`, `--force`,
`--skip-checks`, `--bin-dir` and `--component-dir`.
