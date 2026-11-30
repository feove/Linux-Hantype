#!/usr/bin/env python3
"""Install Linux-Hantype for the current user (normally run via ./install.sh).

Stages, each shown with a progress mark:
  1. Checking Linux environment   distribution, desktop, Python XML parser,
                                  install location (never the source folder)
  2. Checking dependencies        IBus, Python GObject/IBus bindings
  3. Installing required packages shows the exact command, runs it only if you
                                  answer "y" (uses sudo)
  4. Installing Linux-Hantype     engine, ime command and dictionaries, copied to
                                  <Documents>/Linux-Hantype with a manifest
  5. Registering IBus engine      one file in /usr/share/ibus/component (the only
                                  place IBus looks); exact sudo command, asks first
  6. Installing ime command       ~/.local/bin/ime (never overwrites another
                                  program); asks before editing a shell file
  7. Verifying installation       runs the installed engine's self-check

Nothing privileged or persistent happens without a "y". If something fails
before the privileged step on a fresh install, the user-level changes are
rolled back. Safe to run again to update.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import hantype_common as hc  # noqa: E402

CHECK_IBUS_BINDINGS = (
    "import gi; gi.require_version('IBus', '1.0'); "
    "from gi.repository import IBus, GLib"
)
STEP_WIDTH = 36


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description="Install Linux-Hantype for the current user.")
    parser.add_argument("--dest", type=Path, help="install directory "
                        "(default: ~/Documents/Linux-Hantype, or the existing installation)")
    parser.add_argument("--python", help="Python interpreter with the IBus GObject bindings "
                        "(default: /usr/bin/python3)")
    parser.add_argument("--component-dir", type=Path, default=hc.SYSTEM_COMPONENT_DIR,
                        help="IBus component directory (default: %(default)s)")
    parser.add_argument("--bin-dir", type=Path, help="where to put the ime command "
                        "(default: ~/.local/bin)")
    parser.add_argument("--no-sudo", action="store_true",
                        help="never run sudo; print the commands to run yourself")
    parser.add_argument("--force", action="store_true",
                        help="overwrite installed files that were modified after installation")
    parser.add_argument("--skip-checks", action="store_true",
                        help="continue even if dependencies are missing")
    return parser.parse_args(argv)


# --------------------------------------------------------------------------
# Terminal progress (standard library only)
# --------------------------------------------------------------------------

class Progress:
    SYMBOLS = {"ok": ("✓", "+"), "warn": ("!", "!"), "fail": ("✗", "x"), "skip": ("-", "-")}
    COLORS = {"ok": "32", "warn": "33", "fail": "31", "skip": "2"}

    def __init__(self, stream=None):
        self.stream = stream or sys.stdout
        self.tty = hasattr(self.stream, "isatty") and self.stream.isatty()
        encoding = (getattr(self.stream, "encoding", "") or "").lower()
        self.unicode = "utf" in encoding
        self.color = self.tty and not os.environ.get("NO_COLOR")
        self.title = ""
        self.line_open = False

    def write(self, text: str) -> None:
        self.stream.write(text)
        self.stream.flush()

    def header(self, text: str) -> None:
        self.write(f"\n{self._bold(text)}\n\n")

    def begin(self, title: str) -> None:
        self.title = title
        if self.tty:
            self.write(f"  [ ] {title}")
            self.line_open = True

    def pause(self) -> None:
        """Finish the open line before prompts, notes or child processes."""
        if self.line_open:
            self.write("\n")
            self.line_open = False

    def note(self, text: str) -> None:
        self.pause()
        for line in text.splitlines():
            self.write(f"      {line}\n")

    def end(self, status: str, detail: str = "") -> None:
        symbol = self.SYMBOLS[status][0 if self.unicode else 1]
        if self.color:
            symbol = f"\033[{self.COLORS[status]}m{symbol}\033[0m"
        line = f"  [{symbol}] {self.title:<{STEP_WIDTH}} {detail}".rstrip()
        if self.line_open:
            self.write("\r\033[K" + line + "\n")
            self.line_open = False
        else:
            self.write(line + "\n")

    def _bold(self, text: str) -> str:
        return f"\033[1m{text}\033[0m" if self.color else text


class StepFailed(Exception):
    """A stage failed. message: what happened; recovery: what the user can do."""

    def __init__(self, short: str, message: str, recovery: str = ""):
        super().__init__(message)
        self.short, self.message, self.recovery = short, message, recovery


# --------------------------------------------------------------------------
# Checks (read-only)
# --------------------------------------------------------------------------

def default_python() -> str:
    # Distribution Python is where distribution PyGObject/IBus bindings live.
    return "/usr/bin/python3" if os.path.exists("/usr/bin/python3") else sys.executable


def python_can_import(python: str, code: str) -> bool:
    try:
        result = subprocess.run([python, "-c", code], capture_output=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode == 0


def check_dependencies(python: str) -> dict:
    has_python = os.path.isfile(python) and os.access(python, os.X_OK)
    return {
        "python": has_python,
        "ibus": shutil.which("ibus") is not None,
        "python-ibus": has_python and python_can_import(python, CHECK_IBUS_BINDINGS),
        "orjson": has_python and python_can_import(python, "import orjson"),
    }


def process_running(name: str) -> bool:
    try:
        entries = os.listdir("/proc")
    except OSError:
        return False
    for entry in entries:
        if not entry.isdigit():
            continue
        try:
            with open(f"/proc/{entry}/comm", encoding="utf-8") as handle:
                if handle.read().strip() == name:
                    return True
        except OSError:
            continue
    return False


def legacy_services(environ=None) -> list[Path]:
    """Existing user units mentioning hantype (reported, never changed)."""
    environ = os.environ if environ is None else environ
    base = environ.get("XDG_CONFIG_HOME") or os.path.join(environ.get("HOME", ""), ".config")
    unit_dir = Path(base) / "systemd" / "user"
    try:
        return sorted(p for p in unit_dir.iterdir()
                      if "hantype" in p.name.lower() and p.suffix == ".service")
    except OSError:
        return []


def destination_conflict(dest: Path, repo: Path) -> str | None:
    """Why dest is unsafe to install into, or None."""
    if dest.resolve() == repo.resolve():
        return "it is the source folder you are installing from"
    if hc.is_inside(dest, repo):
        return "it is inside the source folder"
    if hc.is_inside(repo, dest):
        return "it contains the source folder"
    if dest.resolve() == hc.home_dir().resolve():
        return "it is your home folder"
    if dest.exists() and not dest.is_dir():
        return "a file with that name already exists"
    if dest.is_dir() and not (dest / hc.MANIFEST_NAME).exists() and any(dest.iterdir()):
        what = "a git repository" if (dest / ".git").exists() else "a folder"
        return f"{what} with that name already exists and was not created by this installer"
    return None


# --------------------------------------------------------------------------
# File installation
# --------------------------------------------------------------------------

def copy_file(src: Path, dst: Path, mode: int) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name("." + dst.name + ".hantype-tmp")
    shutil.copyfile(src, tmp)
    os.chmod(tmp, mode)
    os.replace(tmp, dst)


def write_text(dst: Path, text: str, mode: int) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name("." + dst.name + ".hantype-tmp")
    tmp.write_text(text, encoding="utf-8")
    os.chmod(tmp, mode)
    os.replace(tmp, dst)


def install_files(repo: Path, dest: Path, python: str, force: bool) -> dict:
    """Copy files into dest and return the new manifest. Raises HantypeError."""
    old = hc.load_manifest(dest)
    if old is None and dest.exists() and any(dest.iterdir()):
        raise hc.HantypeError(
            f"{dest} exists, is not empty and has no {hc.MANIFEST_NAME}; "
            "refusing to write into a directory this installer did not create.")
    old_files = (old or {}).get("files", {})

    template = (repo / hc.TEMPLATE_FILE).read_text(encoding="utf-8")
    exec_command = hc.build_exec(python, dest / hc.ENGINE_FILE)
    component_xml = hc.render_component(template, exec_command)

    # Refuse to silently overwrite files the user edited after installing.
    planned = {rel: hc.file_sha256(repo / rel) for rel in hc.CODE_FILES + hc.DATA_FILES}
    conflicts = []
    for rel, new_hash in planned.items():
        target = dest / rel
        if target.exists():
            current = hc.file_sha256(target)
            if current not in (new_hash, old_files.get(rel)):
                conflicts.append(target)
    if conflicts and not force:
        raise hc.HantypeError(
            "These installed files were modified after installation:\n  "
            + "\n  ".join(map(str, conflicts))
            + "\nBack them up, then re-run with --force to overwrite them.")

    dest.mkdir(parents=True, exist_ok=True)
    files = {}
    for rel in hc.CODE_FILES + hc.DATA_FILES:
        mode = 0o755 if rel in hc.EXECUTABLE_FILES else 0o644
        copy_file(repo / rel, dest / rel, mode)
        files[rel] = planned[rel]
    staged = dest / hc.STAGED_COMPONENT
    write_text(staged, component_xml, 0o644)
    files[hc.STAGED_COMPONENT] = hc.file_sha256(staged)

    # Keep tracking files from an older install that are no longer shipped,
    # so the uninstaller can still remove them.
    for rel, digest in old_files.items():
        if rel not in files and (dest / rel).exists():
            files[rel] = digest

    manifest = dict(old or {})
    manifest.update({
        "version": hc.MANIFEST_VERSION,
        "app": hc.APP_DIR_NAME,
        "python": python,
        "exec": exec_command,
        "files": files,
        "component": (old or {}).get("component"),
    })
    hc.write_manifest(dest, manifest)
    return manifest


def install_component(staged: Path, component_dir: Path, *, allow_sudo: bool,
                      interactive: bool, input_fn=input, run=subprocess.run,
                      out=print) -> str:
    """Place the component XML where IBus discovers it.

    Returns 'unchanged', 'installed', 'manual', 'declined', 'failed' or 'conflict'.
    """
    target = component_dir / hc.COMPONENT_FILENAME
    if target.exists():
        if hc.file_sha256(target) == hc.file_sha256(staged):
            return "unchanged"
        if not hc.is_our_component(target):
            out(f"{target} exists but is not a Linux-Hantype component; leaving it untouched.")
            return "conflict"

    if hc.dir_writable(component_dir):
        copy_file(staged, target, 0o644)
        return "installed"

    command = ["sudo", "install", "-m", "0644", str(staged), str(target)]
    out("IBus only looks for input methods in its system folder, so one file\n"
        f"must be copied there with administrator rights:\n\n    {' '.join(command)}\n")
    if not (allow_sudo and interactive):
        return "manual"
    if not hc.confirm("      Run this command now?", input_fn):
        return "declined"
    result = run(command)
    # Trust the result, not the exit code alone.
    if (result.returncode != 0 or not target.exists()
            or hc.file_sha256(target) != hc.file_sha256(staged)):
        return "failed"
    return "installed"


# --------------------------------------------------------------------------
# ime command and PATH
# --------------------------------------------------------------------------

def path_contains(directory: Path, environ=None) -> bool:
    environ = os.environ if environ is None else environ
    wanted = os.path.realpath(directory)
    return any(os.path.realpath(p) == wanted
               for p in environ.get("PATH", "").split(os.pathsep) if p)


def choose_ime_target(bin_dir: Path, previous: str | None, environ=None) -> tuple[Path, str]:
    """Pick the launcher path; never take a name owned by another program."""
    environ = os.environ if environ is None else environ
    notes = []
    for name in (hc.IME_COMMAND, hc.IME_FALLBACK_COMMAND):
        target = bin_dir / name
        if target.exists() or target.is_symlink():
            if hc.is_our_wrapper(target) or str(target) == previous:
                return target, " ".join(notes)
            notes.append(f"{target} belongs to another program;")
            continue
        other = shutil.which(name, path=environ.get("PATH", ""))
        if other and Path(other).resolve() != target.resolve():
            notes.append(f"another '{name}' command exists ({other});")
            continue
        return target, " ".join(notes)
    raise hc.HantypeError(" ".join(notes) + " no free command name for the launcher.")


# --------------------------------------------------------------------------
# Installer
# --------------------------------------------------------------------------

class Installer:
    def __init__(self, args, input_fn=input, interactive=None, run=subprocess.run,
                 progress=None):
        self.args = args
        self.input_fn = input_fn
        self.interactive = sys.stdin.isatty() if interactive is None else interactive
        self.run = run
        self.p = progress or Progress()
        self.repo = hc.REPO_ROOT
        self.python = args.python or default_python()
        self.component_dir = args.component_dir.expanduser().absolute()
        self.bin_dir = (args.bin_dir or hc.bin_dir()).expanduser().absolute()
        self.undo = []                 # user-level changes of this run, newest last
        self.privileged_done = False   # after this, no automatic rollback
        self.fresh = True
        self.manual_commands = []
        self.notes = []

    # -------------------------------------------------------------- helpers
    def ask(self, question: str) -> bool:
        if not self.interactive:
            return False
        self.p.pause()
        return hc.confirm("      " + question, self.input_fn)

    def stage(self, title, func):
        self.p.begin(title)
        status, detail = func()
        self.p.end(status, detail)

    # --------------------------------------------------------------- stages
    def check_environment(self):
        info = hc.read_os_release()
        self.family = hc.detect_family(info)
        self.session = hc.detect_session()
        distro = info.get("PRETTY_NAME") or info.get("NAME") or "unknown Linux"
        detail = f"{distro} · {self.session['desktop']} ({self.session['session']})"
        status = "ok"

        if sys.version_info < (3, 8):
            raise StepFailed("Python too old", "Python 3.8 or newer is required.")
        missing = [rel for rel in hc.CODE_FILES + hc.DATA_FILES + (hc.TEMPLATE_FILE,)
                   if not (self.repo / rel).is_file()]
        if missing:
            raise StepFailed("project files missing",
                             "Required project files are missing:\n  " + "\n  ".join(missing),
                             "Download the complete repository (including data/json/) "
                             "and run ./install.sh again.")
        problem = hc.xml_parser_problem()
        if problem:
            self.p.note(problem)
            status = "warn"
        if not self.family:
            self.p.note("This distribution family is not supported for automatic package "
                        "installation; packages must be installed by hand.")
            status = "warn"

        self.dest, self.migrate_from = self.choose_destination()
        self.fresh = not (self.dest / hc.MANIFEST_NAME).exists()
        if os.environ.get("IBUS_COMPONENT_PATH"):
            self.notes.append("IBUS_COMPONENT_PATH is set; IBus ignores "
                              "/usr/share/ibus/component unless it is listed there.")
        return status, detail

    def choose_destination(self):
        explicit = self.args.dest is not None
        record = hc.read_install_record()
        if explicit:
            dest = self.args.dest.expanduser().absolute()
        elif record and (Path(record["install_dir"]) / hc.MANIFEST_NAME).exists():
            dest = Path(record["install_dir"])          # update in place
        else:
            dest = hc.default_install_dir()
        reason = destination_conflict(dest, self.repo)
        if reason:
            if explicit:
                raise StepFailed("unsafe install folder", f"Cannot install into {dest}: {reason}.",
                                 "Choose another folder with --dest.")
            alt = hc.alternative_install_dir()
            alt_reason = destination_conflict(alt, self.repo)
            self.p.note(f"The default install folder {dest} cannot be used: {reason}.")
            if alt_reason or not self.ask(f"Install into {alt} instead?"):
                raise StepFailed("install folder conflict",
                                 f"Not installing into {dest}: {reason}.",
                                 "Run ./install.sh again and accept the suggested folder, "
                                 "or choose one with ./install.sh --dest DIR.")
            dest = alt
        migrate = []
        for other in hc.known_install_dirs():
            if other.resolve() == dest.resolve() or not other.exists():
                continue
            try:
                manifest = hc.load_manifest(other)
            except hc.HantypeError as exc:
                self.p.note(f"Ignoring {other}: {exc}")
                continue
            if manifest is not None:
                migrate.append((other, manifest))
        return dest, migrate

    def check_dependencies(self):
        self.deps = check_dependencies(self.python)
        self.missing = [key for key in ("python", "ibus", "python-ibus") if not self.deps[key]]
        if not self.component_dir.is_dir() and "ibus" not in self.missing:
            self.missing.append("ibus")
        if not self.missing:
            return "ok", "all present" + ("" if self.deps["orjson"] else " (orjson optional)")
        names = (hc.package_names(self.family, self.missing) if self.family
                 else self.missing)
        return "warn", "missing: " + ", ".join(names)

    def install_packages(self):
        if not self.missing:
            return "ok", "nothing to install"
        if self.args.skip_checks:
            return "skip", "skipped (--skip-checks)"
        if not self.family:
            raise StepFailed("cannot install packages automatically",
                             "Missing: " + ", ".join(self.missing) + ".\n"
                             + hc.install_hint(None, self.missing),
                             "Install them, then run ./install.sh again.")
        command = hc.install_command(self.family, self.missing)
        names = hc.package_names(self.family, self.missing)
        text = " ".join(command)
        self.p.note("These packages are needed:  " + " ".join(names) + f"\nCommand:  {text}")
        recovery = f"Run this yourself, then run ./install.sh again:\n    {text}"
        if self.family == "debian":
            recovery += "\n(If apt cannot find a package, run 'sudo apt update' first.)"
        if self.args.no_sudo or not self.interactive:
            raise StepFailed("packages missing", "Required packages are not installed.", recovery)
        if not self.ask("Install them now with this command?"):
            raise StepFailed("declined", "Required packages were not installed.", recovery)
        self.p.pause()
        if self.run(command).returncode != 0:
            raise StepFailed("package manager failed",
                             "The package manager did not finish successfully.", recovery)
        self.deps = check_dependencies(self.python)
        still = [k for k in ("python", "ibus", "python-ibus") if not self.deps[k]]
        if still or not self.component_dir.is_dir():
            raise StepFailed("packages still missing",
                             "Still missing after installation: " + ", ".join(still or ["ibus"]),
                             recovery)
        self.missing = []
        return "ok", "installed " + " ".join(names)

    def install_app(self):
        created = not self.dest.exists()
        try:
            self.manifest = install_files(self.repo, self.dest, self.python, self.args.force)
        except hc.HantypeError as exc:
            raise StepFailed("files not installed", str(exc),
                             "Fix the problem above and run ./install.sh again.")
        if self.fresh:
            self.undo.append(("installed files", lambda: hc.remove_installation_files(
                self.dest, self.manifest, False, out=lambda *_: None)))
        self.record_installation()
        detail = f"{self.dest}"
        if created or self.fresh:
            return "ok", detail
        return "ok", f"updated {detail}"

    def record_installation(self):
        previous = hc.read_install_record()
        hc.write_install_record({"install_dir": str(self.dest),
                                 "component": self.manifest.get("component"),
                                 "ime": (self.manifest.get("ime") or {}).get("path")})
        if previous is None or Path(previous["install_dir"]) != self.dest:
            def restore():
                if previous:
                    hc.write_install_record(previous)
                else:
                    try:
                        (hc.state_dir() / hc.STATE_RECORD).unlink()
                        hc.state_dir().rmdir()
                    except OSError:
                        pass
            self.undo.append(("install record", restore))

    def register_component(self):
        if not self.component_dir.is_dir():
            raise StepFailed("IBus folder missing",
                             f"{self.component_dir} does not exist: IBus is not installed.",
                             "Install IBus and run ./install.sh again.")
        status = install_component(
            self.dest / hc.STAGED_COMPONENT, self.component_dir,
            allow_sudo=not self.args.no_sudo, interactive=self.interactive,
            input_fn=self.input_fn, run=self.run, out=self.p.note)
        target = self.component_dir / hc.COMPONENT_FILENAME
        command = f"sudo install -m 0644 {self.dest / hc.STAGED_COMPONENT} {target}"
        if status in ("installed", "unchanged"):
            # A system file now points at this installation: from here on,
            # failures are reported instead of silently rolled back.
            self.privileged_done = self.privileged_done or status == "installed"
            self.manifest["component"] = str(target)
            self.manifest["component_sha256"] = hc.file_sha256(target)
            hc.write_manifest(self.dest, self.manifest)
            self.record_installation()
            return "ok", "already registered" if status == "unchanged" else str(target)
        if status == "manual":
            self.manual_commands.append(command)
            return "warn", "needs one command (shown at the end)"
        if status == "conflict":
            raise StepFailed("conflicting file",
                             f"{target} belongs to another program and was left untouched.",
                             "Remove or rename that file only if you know it is not needed.")
        raise StepFailed("not registered",
                         "Linux-Hantype was not registered with IBus "
                         + ("(you declined)." if status == "declined" else "(sudo failed)."),
                         f"Run ./install.sh again, or run this yourself:\n    {command}")

    def install_ime(self):
        previous = (self.manifest.get("ime") or {}).get("path")
        try:
            target, note = choose_ime_target(self.bin_dir, previous)
        except hc.HantypeError as exc:
            raise StepFailed("no command name", str(exc),
                             f"You can still run: {self.python} {self.dest / hc.IME_FILE} on")
        if note:
            self.p.note(note + f" using '{target.name}' instead.")
        existed = target.exists()
        self.bin_dir.mkdir(parents=True, exist_ok=True)
        write_text(target, hc.ime_wrapper_text(self.python, self.dest / hc.IME_FILE), 0o755)
        if not existed:
            self.undo.append(("ime command", lambda: hc.remove_wrapper(
                target, None, out=lambda *_: None)))
        if previous and previous != str(target):
            hc.remove_wrapper(Path(previous), (self.manifest.get("ime") or {}).get("sha256"),
                              out=self.p.note)
        self.manifest["ime"] = {"path": str(target), "sha256": hc.file_sha256(target)}
        self.command = target.name

        if not path_contains(self.bin_dir):
            self.setup_path(target)
        hc.write_manifest(self.dest, self.manifest)
        self.record_installation()
        return "ok", str(target)

    def setup_path(self, target: Path):
        startup = hc.shell_startup_file()
        default_bin = hc.bin_dir().absolute()
        if self.bin_dir != default_bin or startup is None:
            self.command = str(target)
            self.notes.append(f"{self.bin_dir} is not in your PATH; the full command is shown.")
            return
        already = False
        try:
            already = hc.PATH_BLOCK_START in startup.read_text(encoding="utf-8")
        except OSError:
            pass
        if already:
            self.notes.append("Open a new terminal so that the ime command is found.")
            self.manifest["path_edit"] = str(startup)
            return
        self.p.note(f"{self.bin_dir} is not in your PATH, so '{target.name}' would not be found.")
        if not self.ask(f"Add it to your PATH in {startup}?"):
            self.command = str(target)
            return
        startup.parent.mkdir(parents=True, exist_ok=True)
        with open(startup, "a", encoding="utf-8") as handle:   # append; keeps symlinks
            handle.write("\n" + hc.path_block(startup))
        self.manifest["path_edit"] = str(startup)
        self.undo.append(("PATH line", lambda: hc.remove_path_block(startup)))
        self.notes.append("Open a new terminal so that the ime command is found.")

    def verify(self):
        problems = []
        engine = [self.python, "-B", str(self.dest / hc.ENGINE_FILE), "--check"]
        result = self.run(engine, capture_output=True, text=True, timeout=120)
        if result.returncode != 0:
            problems.append("The engine self-check failed:\n    "
                            + (result.stderr or result.stdout).strip().replace("\n", "\n    "))
        target = self.component_dir / hc.COMPONENT_FILENAME
        if not self.manual_commands:
            if not target.exists() or hc.file_sha256(target) != hc.file_sha256(
                    self.dest / hc.STAGED_COMPONENT):
                problems.append(f"{target} is missing or different from the installed copy.")
        ime = Path(self.manifest["ime"]["path"])
        result = self.run([str(ime), "help"], capture_output=True, text=True, timeout=30)
        if result.returncode != 0:
            problems.append(f"{ime} does not run: {(result.stderr or '').strip()}")
        if problems:
            raise StepFailed("verification failed", "\n".join(problems),
                             "Fix the problem above and run ./install.sh again "
                             "(or ./uninstall.sh to remove Linux-Hantype).")
        return "ok", "engine self-check passed"

    def migrate(self):
        moved = []
        for old_dir, manifest in self.migrate_from:
            kept = hc.remove_installation_files(old_dir, manifest, False, out=lambda *_: None)
            old_ime = (manifest.get("ime") or {}).get("path")
            if old_ime and old_ime != self.manifest["ime"]["path"]:
                hc.remove_wrapper(Path(old_ime), manifest["ime"].get("sha256"),
                                  out=lambda *_: None)
            if kept:
                self.p.note(f"Kept your modified files in {old_dir}: " + ", ".join(kept))
            moved.append(str(old_dir))
        return "ok", "removed " + ", ".join(moved)

    def rollback(self) -> list[str]:
        done = []
        for name, action in reversed(self.undo):
            try:
                action()
                done.append(name)
            except OSError:
                pass
        self.undo.clear()
        return done

    # ----------------------------------------------------------------- run
    def main(self) -> int:
        self.p.header("Linux-Hantype")
        steps = [
            ("Checking Linux environment", self.check_environment),
            ("Checking dependencies", self.check_dependencies),
            ("Installing required packages", self.install_packages),
            ("Installing Linux-Hantype", self.install_app),
            ("Registering IBus engine", self.register_component),
            ("Installing ime command", self.install_ime),
            ("Verifying installation", self.verify),
        ]
        try:
            for title, func in steps:
                self.stage(title, func)
            if self.migrate_from:
                self.stage("Removing previous installation", self.migrate)
        except StepFailed as exc:
            self.p.end("fail", exc.short)
            return self.report_failure(exc)
        except KeyboardInterrupt:
            self.p.end("fail", "interrupted")
            return self.report_failure(StepFailed(
                "interrupted", "interrupted by you.",
                "Run ./install.sh again to finish, or ./uninstall.sh to remove."))

        self.undo.clear()
        if self.manual_commands:
            self.p.write("\nAlmost done: run this command once to finish:\n\n")
            for command in self.manual_commands:
                self.p.write(f"    {command}\n")
            self.p.write("\nthen run ./install.sh again.\n")
            return 1

        for unit in legacy_services():
            self.notes.append(f"Your old service {unit.name} is no longer needed; it was left "
                              f"unchanged (systemctl --user disable --now {unit.name}).")
        if process_running("fcitx5"):
            self.notes.append("Fcitx5 is running. It was left untouched; 'ime on' uses IBus.")
        self.p.write("\nInstallation complete!\n\n")
        self.p.write(f"  Start:   {self.command} on\n")
        self.p.write(f"  Stop:    {self.command} off\n")
        self.p.write(f"  Status:  {self.command} status\n")
        for note in self.notes:
            self.p.write(f"\n  {note}")
        self.p.write("\n" if self.notes else "")
        return 0

    def report_failure(self, exc: StepFailed) -> int:
        self.p.write(f"\nInstallation stopped: {exc.message}\n")
        if not self.privileged_done:
            undone = self.rollback()
            if undone:
                self.p.write("Undid the changes made in this run: " + ", ".join(undone) + ".\n")
            elif self.fresh:
                self.p.write("Nothing was changed.\n")
        else:
            self.p.write("Linux-Hantype is partly installed. Run ./install.sh again after "
                         "fixing the problem, or ./uninstall.sh to remove it.\n")
        if exc.recovery:
            self.p.write("\n" + exc.recovery + "\n")
        return 1


def main(argv=None, input_fn=input, interactive=None, run=subprocess.run, progress=None) -> int:
    args = parse_args(argv)
    if hc.running_as_root():
        print("Please run the installer as your normal user (without sudo).\n"
              "It asks for permission before the few steps that need administrator rights.")
        return 1
    return Installer(args, input_fn, interactive, run, progress).main()


if __name__ == "__main__":
    sys.exit(main())
