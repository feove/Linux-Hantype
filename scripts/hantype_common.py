"""Shared helpers for scripts/install.py and scripts/uninstall.py.

Standard library only. Nothing in this module changes the system by itself.

No module-level XML import: Python's XML parser (pyexpat) can be broken by a
libexpat/Python mismatch on the system, and the uninstaller must still work
then. See read_component() and xml_parser_problem().
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import re
import shlex
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

APP_DIR_NAME = "linux-hantype"
# Default install location: $XDG_DATA_HOME/linux-hantype (~/.local/share/linux-hantype).
# Other folders can be chosen with ./install.sh --dest DIR.
# Earlier versions could install into <Documents>/Linux-Hantype; an installation
# found there (recognised by its manifest only) is moved to the new location.
LEGACY_DOCUMENTS_SUBDIR = "Linux-Hantype"
STATE_RECORD = "install.json"                           # in the state dir
COMPONENT_NAME = "org.freedesktop.IBus.Hantype"   # == IBUS_COMPONENT_NAME in engine.py
ENGINE_NAME = "hantype"                            # == IBUS_ENGINE_NAME in engine.py
COMPONENT_FILENAME = "linux-hantype.xml"
# IBus only scans its compiled-in data dir (or $IBUS_COMPONENT_PATH, which
# *replaces* it). There is no per-user component directory.
SYSTEM_COMPONENT_DIR = Path("/usr/share/ibus/component")

MANIFEST_NAME = "install-manifest.json"
MANIFEST_VERSION = 2
IME_COMMAND = "ime"
IME_FALLBACK_COMMAND = "hantype-ime"
IME_MARKER = "# managed-by: linux-hantype"
PATH_BLOCK_START = "# >>> linux-hantype: add ~/.local/bin to PATH >>>"
PATH_BLOCK_END = "# <<< linux-hantype <<<"
EXEC_PLACEHOLDER = "@HANTYPE_EXEC@"

# Repository-relative files installed with the same relative layout, so the
# engine finds data/json/ next to src/ exactly as in the repository. The list
# lives in packaging/files.json (data only) so that `ime update` can read the
# list of a newer version without running any of its code.
FILES_LIST = "packaging/files.json"
_FILES = json.loads((REPO_ROOT / FILES_LIST).read_text(encoding="utf-8"))
CODE_FILES = tuple(_FILES["code"])
DATA_FILES = tuple(_FILES["data"])
EXECUTABLE_FILES = frozenset(_FILES["executable"])
ENGINE_FILE = "src/ibus_engine/engine.py"
IME_FILE = "src/ime.py"
TEMPLATE_FILE = _FILES["component_template"]

# Where `ime update` gets new versions (also recorded in the manifest).
SOURCE_REPOSITORY = "feove/Linux-Hantype"
SOURCE_BRANCH = "main"
STAGED_COMPONENT = "ibus/" + COMPONENT_FILENAME   # inside the install dir

# Distribution package names, per package family.
PACKAGES = {
    "arch": {
        # -S without -y: never a partial system upgrade.
        "install": "sudo pacman -S --needed",
        "python": ["python"],
        "ibus": ["ibus"],
        "python-ibus": ["python-gobject"],
        "orjson": ["python-orjson"],
    },
    "debian": {
        "install": "sudo apt install",
        "python": ["python3"],
        "ibus": ["ibus"],
        "python-ibus": ["python3-gi", "gir1.2-ibus-1.0"],
        # Not packaged on Debian 12 / Ubuntu 24.04 / Mint 22: optional.
        "orjson": ["python3-orjson"],
    },
    "fedora": {
        "install": "sudo dnf install",
        "python": ["python3"],
        "ibus": ["ibus"],
        "python-ibus": ["python3-gobject", "ibus-libs"],
        "orjson": ["python3-orjson"],
    },
}


class HantypeError(Exception):
    """A clear, user-facing error that stops the script."""


# --------------------------------------------------------------------------
# Environment
# --------------------------------------------------------------------------

def running_as_root() -> bool:
    return os.geteuid() == 0


def dir_writable(path: Path) -> bool:
    return os.access(path, os.W_OK | os.X_OK)


def home_dir(environ=None) -> Path:
    environ = os.environ if environ is None else environ
    return Path(environ.get("HOME") or str(Path.home()))


def _xdg_dir(environ, var: str, fallback: str) -> Path:
    value = environ.get(var, "")
    if value and os.path.isabs(value):
        return Path(value)
    return home_dir(environ) / fallback


def documents_dir(environ=None) -> Path:
    """The XDG Documents directory (may be localised), else ~/Documents."""
    environ = os.environ if environ is None else environ
    home = home_dir(environ)
    config = _xdg_dir(environ, "XDG_CONFIG_HOME", ".config") / "user-dirs.dirs"
    try:
        for line in config.read_text(encoding="utf-8").splitlines():
            if line.strip().startswith("XDG_DOCUMENTS_DIR="):
                value = shlex.split(line.split("=", 1)[1])[0]
                value = value.replace("$HOME", str(home))
                path = Path(value)
                # xdg-user-dirs points a disabled directory at $HOME itself.
                if path.is_absolute() and path != home:
                    return path
    except (OSError, ValueError, IndexError):
        pass
    return home / "Documents"


def default_install_dir(environ=None) -> Path:
    """$XDG_DATA_HOME/linux-hantype, normally ~/.local/share/linux-hantype."""
    environ = os.environ if environ is None else environ
    return _xdg_dir(environ, "XDG_DATA_HOME", ".local/share") / APP_DIR_NAME


def legacy_install_dirs(environ=None) -> list[Path]:
    """Folders earlier versions installed into (only used if they hold our manifest)."""
    return [home_dir(environ) / ".local" / "share" / APP_DIR_NAME,
            documents_dir(environ) / LEGACY_DOCUMENTS_SUBDIR]


def state_dir(environ=None) -> Path:
    environ = os.environ if environ is None else environ
    return _xdg_dir(environ, "XDG_STATE_HOME", ".local/state") / APP_DIR_NAME


def display_path(path, environ=None) -> str:
    """Path for messages: the home folder is shown as ~ (keeps usernames out of
    screenshots and recordings; still valid when pasted into a shell)."""
    text = str(path)
    home = str(home_dir(environ)).rstrip("/")
    if home and home != "/" and (text == home or text.startswith(home + "/")):
        return "~" + text[len(home):]
    return text


def shell_path(path, environ=None) -> str:
    """A path for a command line shown to the user: ~ for home, quoted if needed."""
    text = display_path(path, environ)
    if text.startswith("~/"):
        return "~/" + shlex.quote(text[2:])
    return shlex.quote(text)


def hide_home(text: str, environ=None) -> str:
    """Replace the home folder with ~ anywhere in a message."""
    home = str(home_dir(environ)).rstrip("/")
    return text.replace(home + "/", "~/") if home and home != "/" else text


def bin_dir(environ=None) -> Path:
    return home_dir(environ) / ".local" / "bin"


def read_install_record(environ=None) -> dict | None:
    """Where the current installation lives (written by install.py)."""
    try:
        data = json.loads((state_dir(environ) / STATE_RECORD).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) and data.get("install_dir") else None


def write_install_record(record: dict, environ=None) -> None:
    directory = state_dir(environ)
    directory.mkdir(parents=True, exist_ok=True)
    write_json_atomic(directory / STATE_RECORD, record)


def known_install_dirs(environ=None) -> list[Path]:
    """Every location that may hold an installation, most authoritative first."""
    found = []
    record = read_install_record(environ)
    if record:
        found.append(Path(record["install_dir"]))
    found.append(default_install_dir(environ))
    found.extend(legacy_install_dirs(environ))
    unique = []
    for path in found:
        if path not in unique:
            unique.append(path)
    return unique


def detect_session(environ=None) -> dict:
    """Desktop and session type, from the standard environment variables."""
    environ = os.environ if environ is None else environ
    desktop = environ.get("XDG_CURRENT_DESKTOP", "").lower()
    if environ.get("HYPRLAND_INSTANCE_SIGNATURE") or "hyprland" in desktop:
        name = "hyprland"
    elif "gnome" in desktop:
        name = "gnome"
    elif "kde" in desktop:
        name = "kde"
    elif environ.get("SWAYSOCK") or "sway" in desktop:
        name = "sway"
    else:
        name = desktop.split(":")[0] or "unknown"
    if environ.get("WAYLAND_DISPLAY") or environ.get("XDG_SESSION_TYPE") == "wayland":
        kind = "wayland"
    elif environ.get("DISPLAY"):
        kind = "x11"
    else:
        kind = "none"
    return {"desktop": name, "session": kind}


def read_os_release(paths=("/etc/os-release", "/usr/lib/os-release")) -> dict:
    for path in paths:
        try:
            text = Path(path).read_text(encoding="utf-8")
        except OSError:
            continue
        return parse_os_release(text)
    return {}


def parse_os_release(text: str) -> dict:
    info = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        try:
            parts = shlex.split(value)
        except ValueError:
            parts = [value]
        info[key.strip()] = parts[0] if parts else ""
    return info


def detect_family(info: dict) -> str | None:
    """Return 'arch', 'debian', 'fedora' or None (unsupported/unknown)."""
    ids = [info.get("ID", "").lower()] + info.get("ID_LIKE", "").lower().split()
    if "arch" in ids:
        return "arch"
    if "debian" in ids or "ubuntu" in ids:
        return "debian"
    if "fedora" in ids:
        return "fedora"
    return None


def package_names(family: str, missing: list[str]) -> list[str]:
    names = []
    for key in missing:
        for pkg in PACKAGES[family][key]:
            if pkg not in names:
                names.append(pkg)
    return names


def install_command(family: str, missing: list[str]) -> list[str]:
    """Exact argv of the package-manager command for the missing keys."""
    return shlex.split(PACKAGES[family]["install"]) + package_names(family, missing)


def install_hint(family: str | None, missing: list[str]) -> str:
    """Command line that installs the given dependency keys, or a generic hint."""
    if family in PACKAGES:
        return " ".join(install_command(family, missing))
    return ("Install IBus, the Python GObject bindings (PyGObject) and the IBus "
            "GObject-introspection typelib (IBus-1.0) with your package manager.")


# --------------------------------------------------------------------------
# Files
# --------------------------------------------------------------------------

def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


_SHA = re.compile(r"[0-9a-f]{40}")


def git_head(repo: Path) -> tuple[str | None, str | None]:
    """(commit, branch) of a Git checkout, read from .git without running git.

    Returns (None, None) when repo is not a plain checkout or it cannot be read.
    """
    git = repo / ".git"
    try:
        head = (git / "HEAD").read_text(encoding="utf-8").strip()
    except OSError:
        return None, None
    branch = None
    if head.startswith("ref: "):
        ref = head[5:].strip()
        if ref.startswith("refs/heads/"):
            branch = ref[len("refs/heads/"):]
        try:
            commit = (git / ref).read_text(encoding="utf-8").strip()
        except OSError:
            commit = None
            try:
                for line in (git / "packed-refs").read_text(encoding="utf-8").splitlines():
                    parts = line.split()
                    if len(parts) == 2 and parts[1] == ref:
                        commit = parts[0]
            except OSError:
                pass
    else:
        commit = head
    if not commit or not _SHA.fullmatch(commit):
        return None, branch
    return commit, branch


def source_metadata(repo: Path) -> dict:
    """Version information recorded in the manifest for `ime update`."""
    commit, branch = git_head(repo)
    return {"repository": SOURCE_REPOSITORY, "branch": branch, "commit": commit,
            "method": "install.sh"}


def load_manifest(install_dir: Path) -> dict | None:
    path = install_dir / MANIFEST_NAME
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as exc:
        raise HantypeError(f"Cannot read {path}: {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("files"), dict):
        raise HantypeError(f"{path} is not a Linux-Hantype manifest")
    return data


def write_json_atomic(path: Path, data: dict) -> None:
    tmp = path.with_name("." + path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.chmod(tmp, 0o644)
    os.replace(tmp, path)


def write_manifest(install_dir: Path, manifest: dict) -> None:
    write_json_atomic(install_dir / MANIFEST_NAME, manifest)


def is_inside(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


def remove_manifest_files(dest: Path, manifest: dict, remove_modified: bool,
                          out=print) -> dict:
    """Remove the files a manifest lists. Return {rel: hash} of files kept."""
    kept = {}
    for rel, digest in sorted(manifest.get("files", {}).items()):
        target = dest / rel
        # Only plain relative paths inside dest (defends against a bad manifest).
        if os.path.isabs(rel) or ".." in Path(rel).parts or not is_inside(target, dest):
            out(f"Skipping suspicious manifest entry: {rel}")
            continue
        if not target.exists() and not target.is_symlink():
            continue
        if not target.is_file() or target.is_symlink():
            out(f"Kept (not a regular file): {target}")
            kept[rel] = digest
            continue
        if file_sha256(target) != digest and not remove_modified:
            out(f"Kept (modified since installation): {target}")
            kept[rel] = digest
            continue
        target.unlink()
        out(f"Removed {target}")
    return kept


def remove_empty_dirs(dest: Path, rel_paths, out=print) -> None:
    """rmdir the parents of rel_paths and dest itself, deepest first, if empty."""
    dirs = {dest}
    for rel in rel_paths:
        parent = (dest / rel).parent
        while parent != dest and is_inside(parent, dest):
            dirs.add(parent)
            parent = parent.parent
    for directory in sorted(dirs, key=lambda p: len(p.parts), reverse=True):
        try:
            directory.rmdir()           # only succeeds if empty
            out(f"Removed empty directory {directory}")
        except FileNotFoundError:
            pass
        except OSError:
            if directory.exists():
                out(f"Left in place (not empty): {directory}")


def remove_installation_files(dest: Path, manifest: dict, remove_modified: bool,
                              out=print) -> dict:
    """Remove an installation's files and its manifest. Returns kept files."""
    all_files = list(manifest.get("files", {}))
    kept = remove_manifest_files(dest, manifest, remove_modified, out)
    if kept:
        manifest = dict(manifest, files=kept)
        write_manifest(dest, manifest)
    else:
        try:
            (dest / MANIFEST_NAME).unlink()
            out(f"Removed {dest / MANIFEST_NAME}")
        except FileNotFoundError:
            pass
    remove_empty_dirs(dest, all_files + [MANIFEST_NAME], out)
    return kept


def remove_wrapper(path: Path, expected_sha256: str | None, out=print) -> bool:
    """Remove our ime launcher only (marker or recorded hash must match)."""
    if not path.is_file() or path.is_symlink():
        return False
    ours = is_our_wrapper(path) or (expected_sha256 and file_sha256(path) == expected_sha256)
    if not ours:
        out(f"Left {path} in place: it is not the Linux-Hantype launcher.")
        return False
    path.unlink()
    out(f"Removed {path}")
    return True


# --------------------------------------------------------------------------
# IBus component
# --------------------------------------------------------------------------

def build_exec(python: str, engine_path: Path) -> str:
    """Command line for <exec>. IBus splits it with shell quoting rules.

    -B: do not write __pycache__ into the install dir, so the uninstaller only
    ever has to remove files listed in the manifest.
    """
    return " ".join([shlex.quote(python), "-B", shlex.quote(str(engine_path)), "--ibus"])


def xml_escape(text: str) -> str:
    # Same result as xml.sax.saxutils.escape, without importing the XML stack.
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def xml_unescape(text: str) -> str:
    return (text.replace("&lt;", "<").replace("&gt;", ">")
            .replace("&quot;", '"').replace("&apos;", "'").replace("&amp;", "&"))


def render_component(template: str, exec_command: str) -> str:
    if template.count(EXEC_PLACEHOLDER) != 1:
        raise HantypeError(f"{TEMPLATE_FILE} must contain {EXEC_PLACEHOLDER} exactly once")
    return template.replace(EXEC_PLACEHOLDER, xml_escape(exec_command))


def _component_from_elementtree(path: Path) -> dict | None:
    import xml.etree.ElementTree as ET   # may raise ImportError (broken pyexpat)
    try:
        root = ET.parse(path).getroot()
    except ET.ParseError:
        return None
    if root.tag != "component":
        return None
    return {
        "name": (root.findtext("name") or "").strip(),
        "exec": (root.findtext("exec") or "").strip(),
        "engines": [(e.findtext("name") or "").strip()
                    for e in root.findall("./engines/engine")],
    }


_COMMENT = re.compile(r"<!--.*?-->", re.S)
_COMPONENT = re.compile(r"<component>(.*)</component>", re.S)
_ENGINES = re.compile(r"<engines>(.*?)</engines>", re.S)
_ENGINE = re.compile(r"<engine>(.*?)</engine>", re.S)


def _child_text(body: str, tag: str) -> str:
    """Text of the first <tag> that is a direct child (nested blocks removed)."""
    shallow = _ENGINES.sub("", body)
    match = re.search(rf"<{tag}>([^<]*)</{tag}>", shallow)
    return xml_unescape(match.group(1).strip()) if match else ""


def _component_from_text(text: str) -> dict | None:
    """Minimal reader for the simple component files IBus uses.

    Used only when Python's XML parser cannot be loaded. It is deliberately
    strict: anything it does not understand is "not ours".
    """
    text = _COMMENT.sub("", text)
    text = re.sub(r"\A\s*<\?xml[^>]*\?>", "", text).strip()
    match = _COMPONENT.fullmatch(text)
    if not match:
        return None
    body = match.group(1)
    engines_block = _ENGINES.search(body)
    engines = []
    if engines_block:
        engines = [_child_text(e, "name") for e in _ENGINE.findall(engines_block.group(1))]
    return {"name": _child_text(body, "name"), "exec": _child_text(body, "exec"),
            "engines": engines}


def read_component(path: Path) -> dict | None:
    """Return the component's name, engine names and exec, or None.

    Uses ElementTree when Python's XML parser works, otherwise falls back to
    a small strict text reader, so a broken system pyexpat cannot stop the
    uninstaller from recognising (only) our own component.
    """
    try:
        return _component_from_elementtree(path)
    except ImportError:
        pass
    except OSError:
        return None
    try:
        return _component_from_text(Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError):
        return None


def is_our_component(path: Path, expected_sha256: str | None = None) -> bool:
    """True if path is the Linux-Hantype component.

    An exact hash match with the file we installed is the strongest proof;
    otherwise the component <name> must be ours.
    """
    try:
        if expected_sha256 and file_sha256(path) == expected_sha256:
            return True
    except OSError:
        return False
    info = read_component(path)
    return bool(info) and info["name"] == COMPONENT_NAME


def xml_parser_problem() -> str | None:
    """None if Python's XML parser loads, else a diagnostic explanation."""
    try:
        import pyexpat  # noqa: F401
        return None
    except ImportError as exc:
        error = str(exc)
    try:
        spec = importlib.util.find_spec("pyexpat")
        origin = spec.origin if spec else "unknown"
    except (ImportError, ValueError):
        origin = "unknown"
    lines = [
        f"Python's XML parser (pyexpat) cannot be loaded: {error}",
        f"  module: {origin}",
        "  This usually means Python was built against a newer libexpat than the",
        "  one loaded at runtime (an older system expat, e.g. after a partial",
        "  upgrade, or another libexpat found through LD_LIBRARY_PATH).",
    ]
    if os.environ.get("LD_LIBRARY_PATH"):
        lines.append(f"  LD_LIBRARY_PATH is set: {os.environ['LD_LIBRARY_PATH']}")
    lines.append("  Linux-Hantype does not need it, but other programs may. To fix it, "
                 "update the whole system")
    lines.append("  (Arch: sudo pacman -Syu; Fedora: sudo dnf upgrade; "
                 "Debian/Ubuntu: sudo apt update && sudo apt upgrade).")
    return "\n".join(lines)


def confirm(question: str, input_fn=input) -> bool:
    try:
        answer = input_fn(f"{question} [y/N] ")
    except EOFError:
        print()          # end the prompt line; no answer means "no"
        return False
    return answer.strip().lower() in ("y", "yes")


# --------------------------------------------------------------------------
# ime launcher and PATH
# --------------------------------------------------------------------------

def ime_wrapper_text(python: str, ime_path: Path) -> str:
    return ("#!/bin/sh\n"
            f"{IME_MARKER}\n"
            "# Linux-Hantype input method switcher. Remove with ./uninstall.sh\n"
            f"exec {shlex.quote(python)} -B {shlex.quote(str(ime_path))} \"$@\"\n")


def is_our_wrapper(path: Path) -> bool:
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            head = handle.read(512)
    except OSError:
        return False
    return IME_MARKER in head.splitlines()[:3]


def shell_startup_file(environ=None) -> Path | None:
    """The startup file we would edit to extend PATH, or None if unsupported."""
    environ = os.environ if environ is None else environ
    shell = os.path.basename(environ.get("SHELL", ""))
    home = home_dir(environ)
    if shell == "bash":
        return home / ".bashrc"
    if shell == "zsh":
        return Path(environ.get("ZDOTDIR") or home) / ".zshrc"
    if shell == "fish":
        # A file of our own in conf.d: nothing existing is edited.
        return _xdg_dir(environ, "XDG_CONFIG_HOME", ".config") / "fish/conf.d/linux-hantype.fish"
    return None


def path_block(startup_file: Path) -> str:
    if startup_file.suffix == ".fish":
        body = ("contains -- $HOME/.local/bin $PATH\n"
                "or set -gx PATH $HOME/.local/bin $PATH\n")
    else:
        body = ('case ":$PATH:" in\n'
                '    *":$HOME/.local/bin:"*) ;;\n'
                '    *) export PATH="$HOME/.local/bin:$PATH" ;;\n'
                'esac\n')
    return f"{PATH_BLOCK_START}\n{body}{PATH_BLOCK_END}\n"


def remove_path_block(startup_file: Path) -> bool:
    """Remove exactly our marked block. Returns True if something was removed."""
    try:
        text = startup_file.read_text(encoding="utf-8")
    except OSError:
        return False
    pattern = re.compile(r"\n?" + re.escape(PATH_BLOCK_START) + r"\n.*?"
                         + re.escape(PATH_BLOCK_END) + r"\n?", re.S)
    new_text, count = pattern.subn("\n", text, count=1)
    if not count:
        return False
    if not new_text.strip():
        startup_file.unlink()           # a file that only held our block
        return True
    with open(startup_file, "w", encoding="utf-8") as handle:   # keeps symlinks
        handle.write(new_text.rstrip("\n") + "\n")
    return True
