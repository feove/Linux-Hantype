#!/usr/bin/env python3
"""Remove Linux-Hantype (normally run via ./uninstall.sh).

Removes only what the installer created:
  * the files listed in <install dir>/install-manifest.json, and only if
    they are unchanged since installation (modified files are kept unless
    --remove-modified is given), then directories that became empty;
  * the ime launcher in ~/.local/bin (only if it carries the Linux-Hantype
    marker) and the PATH block the installer added (only that exact block);
  * the IBus component /usr/share/ibus/component/linux-hantype.xml, only if
    it is ours (recorded hash or component name). That step needs root: the
    exact sudo command is shown and runs only if you answer "y";
  * its own state files in ~/.local/state/linux-hantype.

Works even when Python's XML parser is broken or the installation is only
partly present. Never touches IBus itself, other input methods, packages,
desktop settings or the source repository. Safe to run repeatedly.
"""

from __future__ import annotations

import argparse
import importlib.util
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import hantype_common as hc  # noqa: E402

STATE_FILES = (hc.STATE_RECORD, "ime-state.json", "ibus.log")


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
                     input_fn=input, run=subprocess.run, expected_sha256=None) -> str:
    """Returns 'absent', 'removed', 'foreign', 'manual', 'declined' or 'failed'."""
    if not target.exists():
        return "absent"
    if not hc.is_our_component(target, expected_sha256):
        print(f"{target} is not the Linux-Hantype component; leaving it untouched.")
        return "foreign"
    if hc.dir_writable(target.parent):
        target.unlink()
        print(f"Removed IBus component {target}")
        return "removed"
    command = ["sudo", "rm", "-f", "--", str(target)]
    print(f"\nThe IBus registration file is in a system folder. To remove it:\n\n"
          f"    {' '.join(command)}\n")
    if not (allow_sudo and interactive):
        return "manual"
    if not hc.confirm("Run this command now?", input_fn):
        return "declined"
    if run(command).returncode != 0:
        print("The sudo command failed; you can run it yourself later.")
        return "failed"
    print(f"Removed IBus component {target}")
    return "removed"


def turn_hantype_off() -> None:
    """Best effort: switch IBus away from Hantype before removing it."""
    path = hc.REPO_ROOT / "src" / "ime.py"
    try:
        spec = importlib.util.spec_from_file_location("hantype_ime_for_uninstall", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        ime = module.Ime(out=lambda *_: None)
        if ime.ibus.available and ime.ibus.connected() and ime.ibus.current() == module.ENGINE:
            ime.off()
            print("Switched the input method away from Hantype.")
    except Exception as exc:  # never let this block the uninstall
        print(f"(Could not switch away from Hantype automatically: {exc})")


def find_installations(args) -> list[Path]:
    if args.dest is not None:
        return [args.dest.expanduser().absolute()]
    return [d for d in hc.known_install_dirs() if (d / hc.MANIFEST_NAME).exists()]


def main(argv=None, input_fn=input, interactive=None, switch_off=turn_hantype_off) -> int:
    args = parse_args(argv)
    interactive = sys.stdin.isatty() if interactive is None else interactive
    if hc.running_as_root():
        print("Please run the uninstaller as your normal user (without sudo).\n"
              "It asks before the single step that needs administrator rights.")
        return 1
    print("Linux-Hantype uninstaller\n")
    problem = hc.xml_parser_problem()
    if problem:
        print(problem + "\n  Continuing with the built-in reader for Linux-Hantype's "
              "own registration file.\n")

    record = hc.read_install_record() or {}
    dirs = find_installations(args)
    errors = 0

    manifests = {}
    for dest in dirs:
        if hc.is_inside(hc.REPO_ROOT, dest) or hc.is_inside(dest, hc.REPO_ROOT):
            print(f"Skipping {dest}: it overlaps the source repository.")
            errors += 1
            continue
        try:
            manifests[dest] = hc.load_manifest(dest)
            if manifests[dest] is None:
                print(f"No Linux-Hantype installation in {dest}.")
        except hc.HantypeError as exc:
            print(f"Cannot read the file list in {dest} ({exc});\n"
                  f"  files in {dest} were left untouched. Remove that folder yourself "
                  "after checking it.")
            manifests[dest] = None
            errors += 1

    if switch_off:
        switch_off()

    # Component first: if the files went first, IBus would list a broken engine.
    expected = next((m.get("component_sha256") for m in manifests.values()
                     if m and m.get("component_sha256")), None)
    recorded = next((m.get("component") for m in manifests.values()
                     if m and m.get("component")), None) or record.get("component")
    if args.component_dir is not None:
        component = args.component_dir.expanduser().absolute() / hc.COMPONENT_FILENAME
    elif recorded:
        component = Path(recorded)
    else:
        component = hc.SYSTEM_COMPONENT_DIR / hc.COMPONENT_FILENAME
    status = remove_component(component, allow_sudo=not args.no_sudo,
                              interactive=interactive, input_fn=input_fn,
                              expected_sha256=expected)
    if status == "failed":
        errors += 1

    # Launchers and PATH blocks: from the manifests, plus a marker-based check
    # of the default names so a half-broken installation is still cleaned up.
    wrappers, path_edits = {}, set()
    for manifest in manifests.values():
        if manifest:
            ime = manifest.get("ime") or {}
            if ime.get("path"):
                wrappers[Path(ime["path"])] = ime.get("sha256")
            if manifest.get("path_edit"):
                path_edits.add(Path(manifest["path_edit"]))
    if record.get("ime"):
        wrappers.setdefault(Path(record["ime"]), None)
    for name in (hc.IME_COMMAND, hc.IME_FALLBACK_COMMAND):
        candidate = hc.bin_dir() / name
        if hc.is_our_wrapper(candidate):
            wrappers.setdefault(candidate, None)
    for path, digest in wrappers.items():
        hc.remove_wrapper(path, digest)
    for startup in path_edits:
        if hc.remove_path_block(startup):
            print(f"Removed the Linux-Hantype PATH lines from {startup}")

    kept_any = False
    for dest, manifest in manifests.items():
        if manifest is None:
            continue
        kept = hc.remove_installation_files(dest, manifest, args.remove_modified)
        kept_any = kept_any or bool(kept)
    if not dirs:
        print("No Linux-Hantype installation folder found.")
    if kept_any:
        print("Some files you modified were kept; re-run with --remove-modified to "
              "remove them.")

    if not kept_any:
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

    if status in ("manual", "declined"):
        print("\nUntil the registration file is removed, IBus will still list "
              "Linux-Hantype but cannot start it.")
    if status == "removed":
        print("\nLinux-Hantype was removed. It disappears from IBus menus after you log "
              "out and back in.")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
