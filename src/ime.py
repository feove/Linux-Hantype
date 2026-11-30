#!/usr/bin/env python3
"""ime - turn Linux-Hantype on and off, and update it.

    ime on       start IBus if needed and switch to Hantype
    ime off      switch back to the previous input method
    ime status   show whether Hantype is active
    ime update   update the installed copy from GitHub (see updater.py)
    ime upgrade  same as ime update

Standard library only. Talks to IBus through the `ibus` command with English
messages forced, and decides success from real checks (can IBus be reached,
is the engine listed, is it the active engine) rather than from warnings.

It never edits configuration files, never kills IBus it did not start and
never touches Fcitx5 or other input methods.
"""

from __future__ import annotations

import functools
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ENGINE = "hantype"
FALLBACK_ENGINE = "xkb:us::eng"
INSTALL_DIR = Path(__file__).resolve().parents[1]
MANIFEST = INSTALL_DIR / "install-manifest.json"
DEFAULT_COMPONENT = Path("/usr/share/ibus/component/linux-hantype.xml")
CONNECT_TIMEOUT = 15.0       # seconds to wait for a starting/restarting daemon
SWITCH_TIMEOUT = 5.0
POLL_INTERVAL = 0.25

USAGE = """usage: ime on | off | status | update [--check] | upgrade

  ime on              start Linux-Hantype (starts IBus if needed)
  ime off             stop Linux-Hantype and return to your previous input method
  ime status          show whether Linux-Hantype is active
  ime update          update Linux-Hantype from GitHub main (asks first)
  ime update --check  only check whether an update is available
  ime upgrade         same as ime update
"""


class ImeError(Exception):
    """A failure the user should see, with what to do next."""


def state_dir(environ=None) -> Path:
    environ = os.environ if environ is None else environ
    base = environ.get("XDG_STATE_HOME", "")
    if not (base and os.path.isabs(base)):
        base = os.path.join(environ.get("HOME") or str(Path.home()), ".local", "state")
    return Path(base) / "linux-hantype"


def detect_session(environ=None) -> dict:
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


def _processes_named(name: str):
    uid = os.getuid()
    try:
        entries = os.listdir("/proc")
    except OSError:
        return
    for entry in entries:
        if not entry.isdigit():
            continue
        try:
            if os.stat(f"/proc/{entry}").st_uid != uid:
                continue
            with open(f"/proc/{entry}/comm", encoding="utf-8") as handle:
                if handle.read().strip() == name:
                    yield int(entry)
        except OSError:
            continue


def process_running(name: str) -> bool:
    return next(_processes_named(name), None) is not None


def component_path() -> Path:
    try:
        recorded = json.loads(MANIFEST.read_text(encoding="utf-8")).get("component")
    except (OSError, ValueError, AttributeError):
        recorded = None
    return Path(recorded) if recorded else DEFAULT_COMPONENT


class Ibus:
    """Thin wrapper around the `ibus` command line tool."""

    def __init__(self, executable=None, runner=subprocess.run):
        self.executable = executable or shutil.which("ibus")
        self.runner = runner

    @property
    def available(self) -> bool:
        return bool(self.executable)

    def run(self, *args, timeout=10) -> subprocess.CompletedProcess:
        env = dict(os.environ, LC_ALL="C", LANGUAGE="")
        try:
            return self.runner([self.executable, *args], capture_output=True, text=True,
                               timeout=timeout, env=env)
        except subprocess.TimeoutExpired:
            return subprocess.CompletedProcess(args, 124, "", "timed out")
        except OSError as exc:
            return subprocess.CompletedProcess(args, 127, "", str(exc))

    def connected(self) -> bool:
        return self.run("list-engine", "--name-only").returncode == 0

    def engines(self) -> set:
        result = self.run("list-engine", "--name-only")
        if result.returncode != 0:
            return set()
        return {line.strip() for line in result.stdout.splitlines() if line.strip()}

    def current(self) -> str | None:
        # "No global engine." (exit 1) is normal right after IBus starts.
        result = self.run("engine")
        name = result.stdout.strip()
        return name if result.returncode == 0 and name else None


class Ime:
    def __init__(self, ibus=None, environ=None, spawn=None, daemon_running=None,
                 out=None, sleep=time.sleep, clock=time.monotonic):
        self.ibus = ibus or Ibus()
        self.environ = os.environ if environ is None else environ
        self.spawn = spawn or self._spawn
        self.daemon_running = daemon_running or (lambda: process_running("ibus-daemon"))
        self.out = out or functools.partial(print, flush=True)
        self.sleep = sleep
        self.clock = clock
        self.state_path = state_dir(self.environ) / "ime-state.json"
        self.log_path = state_dir(self.environ) / "ibus.log"

    # ---------------------------------------------------------------- state
    def load_state(self) -> dict:
        try:
            data = json.loads(self.state_path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def save_state(self, state: dict) -> None:
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.state_path.with_name(".ime-state.json.tmp")
        tmp.write_text(json.dumps(state), encoding="utf-8")
        os.replace(tmp, self.state_path)

    def clear_state(self) -> None:
        try:
            self.state_path.unlink()
        except FileNotFoundError:
            pass

    # -------------------------------------------------------------- helpers
    def wait_for(self, predicate, timeout: float) -> bool:
        deadline = self.clock() + timeout
        while True:
            if predicate():
                return True
            if self.clock() >= deadline:
                return False
            self.sleep(POLL_INTERVAL)

    def log_tail(self, lines=12) -> str:
        try:
            text = self.log_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""
        tail = [line for line in text.splitlines() if line.strip()][-lines:]
        return "\n".join("    " + line for line in tail)

    def _spawn(self, command) -> None:
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.log_path, "w", encoding="utf-8") as log:
            subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=log,
                             stderr=subprocess.STDOUT, start_new_session=True)

    def start_command(self, session: dict) -> list:
        if session["session"] == "wayland":
            return [self.ibus.executable, "start", "--type", "wayland"]
        # X11: the classic daemon start; never --replace an existing daemon.
        daemon = shutil.which("ibus-daemon") or "ibus-daemon"
        return [daemon, "--daemonize", "--xim"]

    def engine_missing_error(self) -> ImeError:
        component = component_path()
        lines = ["IBus is running but does not list Linux-Hantype."]
        if not component.exists():
            lines.append(f"  The registration file {component} is missing: run ./install.sh again.")
        if self.environ.get("IBUS_COMPONENT_PATH"):
            lines.append("  IBUS_COMPONENT_PATH is set, so IBus ignores "
                         "/usr/share/ibus/component unless it is listed there.")
        lines.append("  Logging out and back in usually fixes this.")
        return ImeError("\n".join(lines))

    # ------------------------------------------------------------- commands
    def on(self) -> int:
        session = detect_session(self.environ)
        if not self.ibus.available:
            raise ImeError("IBus is not installed. Run ./install.sh again to install it.")
        if not component_path().exists():
            raise ImeError("Linux-Hantype is not registered with IBus. "
                           "Run ./install.sh again.")
        if session["session"] == "none":
            raise ImeError("No graphical session found. Run 'ime on' from a terminal "
                           "inside your desktop session.")
        if process_running("fcitx5"):
            self.out("Note: Fcitx5 is also running. If typing does not change, Fcitx5 "
                     "is handling the keyboard (ime leaves it untouched).")

        state = self.load_state()
        started = False
        if not self.ibus.connected():
            if self.daemon_running():
                raise ImeError("IBus is running but cannot be reached from this terminal.\n"
                               "  Run 'ime on' from a terminal opened inside your desktop.")
            if session["desktop"] == "gnome":
                raise ImeError("IBus is not running. GNOME starts IBus itself: log out and "
                               "back in, and check that an input source is configured.")
            if session["desktop"] == "kde":
                raise ImeError("IBus is not running. On KDE Plasma choose IBus Wayland in\n"
                               "  System Settings > Keyboard > Virtual Keyboard, then run "
                               "'ime on' again.")
            self.out("Starting IBus...")
            self.spawn(self.start_command(session))
            started = True
            # Warnings printed while IBus starts ("Can't connect", GLib/Gdk
            # CRITICAL) go to the log; only a missing connection is a failure.
            if not self.wait_for(self.ibus.connected, CONNECT_TIMEOUT):
                tail = self.log_tail()
                raise ImeError(f"IBus did not start within {int(CONNECT_TIMEOUT)} seconds."
                               + (f"\n  Last messages ({self.log_path}):\n{tail}" if tail else ""))

        if ENGINE not in self.ibus.engines():
            if started:
                raise self.engine_missing_error()
            # The daemon was started before Linux-Hantype was installed.
            self.out("Reloading IBus once so it can find Linux-Hantype...")
            result = self.ibus.run("restart", timeout=30)
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            self.log_path.write_text(result.stdout + result.stderr, encoding="utf-8")
            if not self.wait_for(lambda: ENGINE in self.ibus.engines(), CONNECT_TIMEOUT):
                raise self.engine_missing_error()

        previous = self.ibus.current()
        if previous == ENGINE:
            self.out("Hantype is already on.")
            return 0
        result = self.ibus.run("engine", ENGINE)
        if not self.wait_for(lambda: self.ibus.current() == ENGINE, SWITCH_TIMEOUT):
            detail = (result.stderr or result.stdout).strip()
            raise ImeError("IBus did not switch to Hantype."
                           + (f"\n  ibus said: {detail}" if detail else ""))
        self.save_state({
            "previous_engine": previous or state.get("previous_engine"),
            "started_ibus": started or bool(state.get("started_ibus")),
        })
        self.out("Hantype is on. Type Pinyin; Space or a number key picks a candidate.")
        if session["desktop"] == "gnome":
            self.out("On GNOME, switching input sources (Super+Space) may change it back.")
        return 0

    def off(self) -> int:
        state = self.load_state()
        if not self.ibus.available or not self.ibus.connected():
            self.clear_state()
            self.out("Hantype is off (IBus is not running).")
            return 0
        current = self.ibus.current()
        if current != ENGINE:
            self.out(f"Hantype is not active (current input method: {current or 'none'}).")
            return 0

        engines = self.ibus.engines()
        target = state.get("previous_engine")
        if target not in engines or target == ENGINE:
            target = FALLBACK_ENGINE if FALLBACK_ENGINE in engines else next(
                (e for e in sorted(engines) if e.startswith("xkb:")), None)
        if target:
            self.ibus.run("engine", target)
            if not self.wait_for(lambda: self.ibus.current() == target, SWITCH_TIMEOUT):
                raise ImeError(f"IBus did not switch back to {target}.")

        if state.get("started_ibus"):
            # Only stop IBus when 'ime on' started it.
            self.ibus.run("exit")
            self.wait_for(lambda: not self.ibus.connected(), SWITCH_TIMEOUT)
            self.clear_state()
            self.out("Hantype is off. IBus was stopped (it was started by 'ime on').")
            return 0
        if not target:
            raise ImeError("Hantype stays selected: IBus has no other input method to "
                           "switch to. Add a keyboard layout in your input settings.")
        self.clear_state()
        self.out(f"Hantype is off (back to {target}).")
        return 0

    def status(self) -> int:
        session = detect_session(self.environ)
        if not self.ibus.available:
            ibus_state, current, listed = "not installed", None, False
        elif self.ibus.connected():
            ibus_state, current = "running", self.ibus.current()
            listed = ENGINE in self.ibus.engines()
        else:
            ibus_state, current, listed = "not running", None, False
        active = current == ENGINE
        self.out(f"Linux-Hantype: {'ON' if active else 'off'}")
        self.out(f"  IBus:          {ibus_state}")
        if ibus_state == "running":
            self.out(f"  Input method:  {current or 'none'}")
            self.out(f"  Registered:    {'yes' if listed else 'no (ime on will reload IBus)'}")
        self.out(f"  Session:       {session['desktop']} ({session['session']})")
        shown = str(INSTALL_DIR)
        home = str(self.environ.get("HOME") or "").rstrip("/")
        if home and shown.startswith(home + "/"):
            shown = "~" + shown[len(home):]
        self.out(f"  Installed in:  {shown}")
        return 0 if active else 1


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    command = argv[0] if argv else "help"
    if command in ("update", "upgrade"):          # two names, one operation
        # Imported only here: on/off/status never need the network code.
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import updater
        try:
            return updater.run(argv[1:], ibus=Ibus())
        except KeyboardInterrupt:
            return 130
    if command in ("help", "-h", "--help") or len(argv) > 1:
        print(USAGE, end="")
        return 0 if command in ("help", "-h", "--help") else 2
    ime = Ime()
    try:
        if command == "on":
            return ime.on()
        if command == "off":
            return ime.off()
        if command == "status":
            return ime.status()
    except ImeError as exc:
        print(f"ime: {exc}", file=sys.stderr, flush=True)
        return 1
    except KeyboardInterrupt:
        return 130
    print(f"ime: unknown command '{command}'\n\n{USAGE}", end="", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
