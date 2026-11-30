#!/usr/bin/env python3
"""Remove Linux-Hantype (normally run via ./uninstall.sh).

Stages, each with a progress bar:
  Finding installation    reads the install record and manifests
  Switching Hantype off   best effort; the IBus daemon is never stopped
  Removing IBus entry     /usr/share/ibus/component/linux-hantype.xml, only if it
                          is ours (recorded hash or component name); needs root,
                          so the exact sudo command is shown and asked first
  Removing CLI            the ime launcher (only with the Linux-Hantype marker)
                          and exactly the PATH block the installer added
  Removing application    the files in install-manifest.json that are unchanged
                          since installation (edited files are kept unless
                          --remove-modified), then folders that became empty
  Verifying removal       checks that nothing installer-owned is left

Works when Python's XML parser is broken or the installation is only partly
present; reports "not installed" when there is nothing to remove. Never
touches IBus itself, other input methods, packages, desktop settings or the
source repository. Safe to run repeatedly.
"""

from __future__ import annotations

import argparse
import importlib.util
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import hantype_common as hc  # noqa: E402
from install import termui  # noqa: E402  (src/termui.py, loaded by install.py)

STATE_FILES = (hc.STATE_RECORD, "ime-state.json", "ibus.log", "update.lock")
# Left in an install folder only by an interrupted `ime update` (fixed names).
UPDATE_LEFTOVERS = (".update-journal.json", ".update-backup")


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description="Uninstall Linux-Hantype for the current user.")
    parser.add_argument("--dest", type=Path,
                        help="install directory (default: found automatically)")
    parser.add_argument("--component-dir", type=Path, default=None,
                        help=f"IBus component directory (default: {hc.SYSTEM_COMPONENT_DIR})")
    parser.add_argument("--no-sudo", action="store_true",
                        help="never run sudo; only print the command")
    parser.add_argument("--remove-modified", action="store_true",
                        help="also remove installed files you modified after installation")
    return parser.parse_args(argv)


def remove_component(target: Path, *, allow_sudo: bool, interactive: bool,
                     input_fn=input, run=subprocess.run, expected_sha256=None,
                     out=print) -> str:
    """Returns 'absent', 'removed', 'foreign', 'manual', 'declined' or 'failed'."""
    if not target.exists():
        return "absent"
    if not hc.is_our_component(target, expected_sha256):
        out(f"{hc.display_path(target)} is not the Linux-Hantype component; leaving it "
            "untouched.")
        return "foreign"
    if hc.dir_writable(target.parent):
        target.unlink()
        return "removed"
    command = ["sudo", "rm", "-f", "--", str(target)]
    out("The IBus registration file is in a system folder; removing it needs\n"
        f"administrator rights:\n\n    sudo rm -f -- {hc.shell_path(target)}\n")
    if not (allow_sudo and interactive):
        return "manual"
    if not hc.confirm("      Run this command now?", input_fn):
        return "declined"
    if run(command).returncode != 0 or target.exists():
        return "failed"
    return "removed"


def turn_hantype_off() -> str:
    """Best effort: switch IBus away from Hantype before removing it."""
    path = hc.REPO_ROOT / "src" / "ime.py"
    try:
        spec = importlib.util.spec_from_file_location("hantype_ime_for_uninstall", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        ime = module.Ime(out=lambda *_: None)
        if ime.ibus.available and ime.ibus.connected() and ime.ibus.current() == module.ENGINE:
            ime.off()
            return "switched off"
        return "was not active"
    except Exception as exc:  # never let this block the uninstall
        return f"skipped ({exc})"


def find_installations(args) -> list[Path]:
    if args.dest is not None:
        return [args.dest.expanduser().absolute()]
    return [d for d in hc.known_install_dirs() if (d / hc.MANIFEST_NAME).exists()]


class Uninstaller:
    def __init__(self, args, input_fn, interactive, switch_off, ui):
        self.args, self.input_fn, self.interactive = args, input_fn, interactive
        self.switch_off = switch_off
        self.ui = ui
        self.errors = 0
        self.kept_any = False
        self.notes = []

    # ---------------------------------------------------------------- stages
    def find(self, st):
        self.record = hc.read_install_record() or {}
        dirs = find_installations(self.args)
        self.manifests = {}
        for index, dest in enumerate(dirs):
            st.progress(index / max(1, len(dirs)), hc.display_path(dest))
            if hc.is_inside(hc.REPO_ROOT, dest) or hc.is_inside(dest, hc.REPO_ROOT):
                self.ui.note(f"Skipping {hc.display_path(dest)}: it overlaps the source folder.")
                self.errors += 1
                continue
            try:
                manifest = hc.load_manifest(dest)
                if manifest is None:
                    self.ui.note(f"No Linux-Hantype installation in {hc.display_path(dest)}.")
                    continue
                self.manifests[dest] = manifest
            except hc.HantypeError as exc:
                self.ui.note(f"Cannot read the file list in {hc.display_path(dest)} ({exc});\n"
                             "its files were left untouched. Check that folder and remove it "
                             "yourself.")
                self.manifests[dest] = None
                self.errors += 1

        manifests = [m for m in self.manifests.values() if m]
        self.expected = next((m.get("component_sha256") for m in manifests
                              if m.get("component_sha256")), None)
        recorded = next((m.get("component") for m in manifests if m.get("component")),
                        None) or self.record.get("component")
        if self.args.component_dir is not None:
            self.component = (self.args.component_dir.expanduser().absolute()
                              / hc.COMPONENT_FILENAME)
        else:
            self.component = Path(recorded) if recorded else (
                hc.SYSTEM_COMPONENT_DIR / hc.COMPONENT_FILENAME)

        # Launchers and PATH blocks from the manifests, plus marker-based
        # checks of the default names so a half-broken installation is cleaned.
        self.wrappers, self.path_edits = {}, set()
        for manifest in manifests:
            ime = manifest.get("ime") or {}
            if ime.get("path"):
                self.wrappers[Path(ime["path"])] = ime.get("sha256")
            if manifest.get("path_edit"):
                self.path_edits.add(Path(manifest["path_edit"]))
        if self.record.get("ime"):
            self.wrappers.setdefault(Path(self.record["ime"]), None)
        for name in (hc.IME_COMMAND, hc.IME_FALLBACK_COMMAND):
            candidate = hc.bin_dir() / name
            if hc.is_our_wrapper(candidate):
                self.wrappers.setdefault(candidate, None)
        self.wrappers = {p: d for p, d in self.wrappers.items() if p.exists()}

        component_ours = (self.component.exists()
                          and hc.is_our_component(self.component, self.expected))
        state = hc.state_dir()
        self.has_state = any((state / name).exists() for name in STATE_FILES)
        self.installed = bool(self.manifests or self.wrappers or component_ours
                              or self.path_edits or self.has_state)
        if not self.installed:
            return "ok", "nothing found"
        where = [hc.display_path(d) for d in self.manifests] or ["partial installation"]
        return "ok", ", ".join(where)

    def turn_off(self, st):
        if not self.switch_off:
            return "skip", "skipped"
        st.busy()
        return "ok", self.switch_off()

    def remove_registration(self, st):
        # First of the removals: if files went first, IBus would list a broken engine.
        self.component_status = remove_component(
            self.component, allow_sudo=not self.args.no_sudo, interactive=self.interactive,
            input_fn=self.input_fn, expected_sha256=self.expected, out=self.ui.note)
        status = self.component_status
        if status == "failed":
            self.errors += 1
            return "warn", "sudo failed"
        if status in ("manual", "declined"):
            self.notes.append("The IBus registration file was not removed: IBus still lists "
                              "Linux-Hantype but cannot start it. Run ./uninstall.sh again to "
                              "remove it.")
            return "warn", "not removed"
        return "ok", {"absent": "not present", "foreign": "not ours, kept",
                      "removed": "removed"}[status]

    def remove_cli(self, st):
        done = []
        items = list(self.wrappers.items())
        total = max(1, len(items) + len(self.path_edits))
        for index, (path, digest) in enumerate(items):
            st.progress(index / total, path.name)
            if hc.remove_wrapper(path, digest, out=lambda m: self.ui.note(hc.hide_home(m))
                                 if m.startswith("Left") else None):
                done.append(path.name)
        for index, startup in enumerate(sorted(self.path_edits), start=len(items)):
            st.progress(index / total, startup.name)
            if hc.remove_path_block(startup):
                done.append(f"PATH line in {startup.name}")
        return "ok", ", ".join(done) if done else "not present"

    def remove_files(self, st):
        targets = [(d, m) for d, m in self.manifests.items() if m]
        if not targets:
            return "ok", "not present"
        total = sum(len(m["files"]) for _, m in targets) or 1
        removed = [0]

        def out(message):
            if (message.startswith("Removed ") and "empty directory" not in message
                    and not message.endswith(hc.MANIFEST_NAME)):
                removed[0] += 1
                st.progress(removed[0] / total, message.rsplit("/", 1)[-1])
            elif message.startswith(("Kept", "Skipping", "Left in place")):
                self.ui.note(hc.hide_home(message))

        for dest, manifest in targets:
            for name in UPDATE_LEFTOVERS:
                leftover = dest / name
                if leftover.is_dir() and not leftover.is_symlink():
                    shutil.rmtree(leftover)          # our own fixed-name folder
                elif leftover.is_file():
                    leftover.unlink()
            kept = hc.remove_installation_files(dest, manifest, self.args.remove_modified, out)
            self.kept_any = self.kept_any or bool(kept)
        if self.kept_any:
            self.notes.append("Files you edited were kept; run ./uninstall.sh --remove-modified "
                              "to remove them too.")
        return "ok", f"{removed[0]} file{'s' if removed[0] != 1 else ''} removed"

    def clean_state(self, st):
        if self.kept_any:
            return "skip", "kept (edited files remain)"
        state = hc.state_dir()
        for name in STATE_FILES:
            try:
                (state / name).unlink()
            except FileNotFoundError:
                pass
        try:
            state.rmdir()
        except OSError:
            pass
        return "ok", "done"

    def verify(self, st):
        left = []
        st.progress(0.0, "IBus entry")
        if (self.component.exists() and self.component_status != "foreign"
                and hc.is_our_component(self.component, self.expected)):
            left.append("IBus registration file")
        st.progress(0.33, "CLI")
        if any(p.exists() for p in self.wrappers):
            left.append("ime launcher")
        st.progress(0.66, "application")
        if not self.kept_any and any((d / hc.MANIFEST_NAME).exists()
                                     for d, m in self.manifests.items() if m):
            left.append("application files")
        if left:
            return "warn", "left: " + ", ".join(left)
        return "ok", "nothing left" if not self.kept_any else "edited files kept"

    # ------------------------------------------------------------------- run
    def stage(self, title, func):
        stage = self.ui.stage(title)
        status, detail = func(stage)
        if status == "warn":
            stage.warn(detail)
        else:
            stage.done(detail, status=status)

    def main(self) -> int:
        self.ui.header("Linux-Hantype Uninstaller")
        problem = hc.xml_parser_problem()
        if problem:
            self.ui.note(problem + "\n  Continuing with the built-in reader for "
                         "Linux-Hantype's own registration file.\n")
        try:
            self.stage("Finding installation", self.find)
            if not self.installed:
                self.ui.message("\nLinux-Hantype is not installed. Nothing to remove.")
                return 1 if self.errors else 0
            self.stage("Switching Hantype off", self.turn_off)
            self.stage("Removing IBus entry", self.remove_registration)
            self.stage("Removing CLI", self.remove_cli)
            self.stage("Removing application", self.remove_files)
            self.stage("Cleaning up", self.clean_state)
            self.stage("Verifying removal", self.verify)
        except KeyboardInterrupt:
            if self.ui.current:
                self.ui.current.fail("interrupted")
            self.ui.message("\nUninstall interrupted. Run ./uninstall.sh again to finish.", "fail")
            return 130

        if self.errors:
            self.ui.message("\nLinux-Hantype was partly removed.", "warn")
        else:
            self.ui.message("\nLinux-Hantype was removed.", "ok")
        for note in self.notes:
            self.ui.write(f"\n  {note}\n")
        if self.component_status == "removed":
            self.ui.write("\n  It disappears from IBus menus after you log out and back in.\n"
                          "  IBus, Python and your source folder were not touched.\n")
        return 1 if self.errors else 0


def main(argv=None, input_fn=input, interactive=None, switch_off=turn_hantype_off,
         progress=None) -> int:
    args = parse_args(argv)
    interactive = sys.stdin.isatty() if interactive is None else interactive
    if hc.running_as_root():
        print("Please run the uninstaller as your normal user (without sudo).\n"
              "It asks before the single step that needs administrator rights.")
        return 1
    ui = progress or termui.Display()
    return Uninstaller(args, input_fn, interactive, switch_off, ui).main()


if __name__ == "__main__":
    sys.exit(main())
