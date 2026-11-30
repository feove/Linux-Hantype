#!/usr/bin/env python3
"""Tests for the IBus component, installer and uninstaller.

Run: python3 -m unittest discover -s tests -v

Everything happens in temporary directories with a fake repository and a
fake home. Root checks, dependency checks, package managers, sudo and the
engine self-check are faked: nothing touches the real desktop, IBus, /usr,
shell startup files or the user's home directory.
"""

import ast
import io
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))

import hantype_common as hc  # noqa: E402
import install  # noqa: E402
import uninstall  # noqa: E402

ALL_DEPS = {"python": True, "ibus": True, "python-ibus": True, "orjson": True}


def engine_constants():
    """Read engine.py constants without importing it (no gi needed)."""
    tree = ast.parse((REPO / hc.ENGINE_FILE).read_text(encoding="utf-8"))
    values = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    values[target.id] = node.value.value
    return values


def snapshot(root: Path) -> dict:
    return {str(p.relative_to(root)): (hc.file_sha256(p) if p.is_file() else "dir")
            for p in sorted(root.rglob("*"))}


class FakeRun:
    """Stands in for subprocess.run: records calls, never executes anything."""

    def __init__(self):
        self.calls = []
        self.results = {}          # first argv word or flag -> returncode
        self.on_packages = None

    def __call__(self, argv, **kwargs):
        argv = [str(a) for a in argv]
        self.calls.append(argv)
        if argv[0] == "sudo" and argv[1] in ("dnf", "apt", "pacman"):
            code = self.results.get("packages", 0)
            if code == 0 and self.on_packages:
                self.on_packages()
            return SimpleNamespace(returncode=code, stdout="", stderr="")
        if "--check" in argv:
            code = self.results.get("check", 0)
            return SimpleNamespace(returncode=code, stdout="OK",
                                   stderr="" if code == 0 else "missing gi")
        if argv[-1] == "help":
            return SimpleNamespace(returncode=self.results.get("help", 0), stdout="", stderr="")
        return SimpleNamespace(returncode=self.results.get(argv[0], 0), stdout="", stderr="")

    def sudo_calls(self):
        return [c for c in self.calls if c[0] == "sudo"]


class TestComponentXml(unittest.TestCase):
    def setUp(self):
        self.template = (REPO / hc.TEMPLATE_FILE).read_text(encoding="utf-8")

    def test_template_is_valid_xml_with_one_placeholder(self):
        root = ET.fromstring(self.template.encode("utf-8"))
        self.assertEqual(root.tag, "component")
        self.assertEqual(self.template.count(hc.EXEC_PLACEHOLDER), 1)

    def test_names_match_engine_and_scripts(self):
        root = ET.fromstring(self.template.encode("utf-8"))
        consts = engine_constants()
        engines = [e.findtext("name") for e in root.findall("./engines/engine")]
        self.assertEqual(root.findtext("name"), consts["IBUS_COMPONENT_NAME"])
        self.assertEqual(root.findtext("name"), hc.COMPONENT_NAME)
        self.assertEqual(engines, [consts["IBUS_ENGINE_NAME"]])
        self.assertEqual(engines, [hc.ENGINE_NAME])
        self.assertNotEqual(consts["ENGINE_NAME"], consts["IBUS_ENGINE_NAME"])
        self.assertNotEqual(consts["DEV_COMPONENT_NAME"], consts["IBUS_COMPONENT_NAME"])
        # ime.py switches to the same engine name.
        ime_src = (REPO / hc.IME_FILE).read_text(encoding="utf-8")
        self.assertIn(f'ENGINE = "{hc.ENGINE_NAME}"', ime_src)

    def test_rendered_exec_survives_spaces_and_xml_characters(self):
        engine = Path("/home/a b&c/Documents/Linux-Hantype") / hc.ENGINE_FILE
        rendered = hc.render_component(self.template, hc.build_exec("/usr/bin/python3", engine))
        exec_text = ET.fromstring(rendered.encode("utf-8")).findtext("exec")
        self.assertEqual(shlex.split(exec_text),
                         ["/usr/bin/python3", "-B", str(engine), "--ibus"])

    def test_render_rejects_template_without_placeholder(self):
        with self.assertRaises(hc.HantypeError):
            hc.render_component("<component/>", "x")


class TestXmlParserFallback(unittest.TestCase):
    """Problem A: a broken pyexpat must not break component recognition."""

    BROKEN = ImportError("pyexpat.cpython-314-x86_64-linux-gnu.so: undefined symbol: "
                         "XML_GetCurrentByteIndex64")

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="hantype-xml-"))
        self.addCleanup(shutil.rmtree, self.tmp)
        template = (REPO / hc.TEMPLATE_FILE).read_text(encoding="utf-8")
        self.ours = self.tmp / "ours.xml"
        self.ours.write_text(hc.render_component(
            template, hc.build_exec("/usr/bin/python3", Path("/h/a&b") / hc.ENGINE_FILE)),
            encoding="utf-8")

    def broken(self):
        return mock.patch.object(hc, "_component_from_elementtree", side_effect=self.BROKEN)

    def test_fallback_reads_our_component_like_elementtree(self):
        expected = hc.read_component(self.ours)
        with self.broken():
            self.assertEqual(hc.read_component(self.ours), expected)
            self.assertTrue(hc.is_our_component(self.ours))

    def test_fallback_rejects_foreign_and_malformed_files(self):
        cases = {
            "other.xml": "<component><name>org.example.Other</name>"
                         "<engines><engine><name>hantype</name></engine></engines></component>",
            "engine-only.xml": "<engines><engine><name>org.freedesktop.IBus.Hantype</name>"
                               "</engine></engines>",
            "broken.xml": "<component><name>org.freedesktop.IBus.Hantype",
            "commented.xml": "<!-- <component><name>org.freedesktop.IBus.Hantype</name>"
                             "</component> --><component><name>x</name></component>",
            "binary.xml": b"\xff\xfe\x00",
        }
        with self.broken():
            for name, content in cases.items():
                path = self.tmp / name
                if isinstance(content, bytes):
                    path.write_bytes(content)
                else:
                    path.write_text(content, encoding="utf-8")
                with self.subTest(name=name):
                    self.assertFalse(hc.is_our_component(path))

    def test_hash_match_proves_ownership_without_any_parser(self):
        digest = hc.file_sha256(self.ours)
        with self.broken(), mock.patch.object(hc, "_component_from_text", return_value=None):
            self.assertTrue(hc.is_our_component(self.ours, digest))
            self.assertFalse(hc.is_our_component(self.ours, "0" * 64))

    def test_diagnostic_explains_the_cause(self):
        with mock.patch.dict(sys.modules, {"pyexpat": None}):
            text = hc.xml_parser_problem()
        self.assertIn("pyexpat", text)
        self.assertIn("libexpat", text)
        self.assertIn("pacman -Syu", text)
        self.assertIsNone(hc.xml_parser_problem())   # this sandbox's parser works

    def test_no_module_level_xml_import(self):
        source = (REPO / "scripts" / "hantype_common.py").read_text(encoding="utf-8")
        top_level = [n for n in ast.parse(source).body
                     if isinstance(n, (ast.Import, ast.ImportFrom))]
        names = [a.name for n in top_level for a in n.names] + [
            n.module for n in top_level if isinstance(n, ast.ImportFrom)]
        self.assertFalse([n for n in names if n and n.startswith("xml")])


class TestEnvironmentHelpers(unittest.TestCase):
    CASES = {
        'ID=arch\n': "arch",
        'ID=manjaro\nID_LIKE=arch\n': "arch",
        'ID=endeavouros\nID_LIKE="arch"\n': "arch",
        'ID=debian\nVERSION_ID="12"\n': "debian",
        'ID=ubuntu\nID_LIKE=debian\n': "debian",
        'ID=linuxmint\nID_LIKE="ubuntu debian"\n': "debian",
        'ID=fedora\n': "fedora",
        'ID=nobara\nID_LIKE="rhel centos fedora"\n': "fedora",
        'ID="opensuse-tumbleweed"\nID_LIKE="opensuse suse"\n': None,
        '': None,
    }

    def test_families(self):
        for text, family in self.CASES.items():
            with self.subTest(text=text):
                self.assertEqual(hc.detect_family(hc.parse_os_release(text)), family)

    def test_exact_package_commands(self):
        self.assertEqual(hc.install_command("arch", ["ibus", "python-ibus"]),
                         ["sudo", "pacman", "-S", "--needed", "ibus", "python-gobject"])
        self.assertEqual(hc.install_hint("debian", ["python-ibus"]),
                         "sudo apt install python3-gi gir1.2-ibus-1.0")
        self.assertEqual(hc.install_hint("fedora", ["python", "python-ibus"]),
                         "sudo dnf install python3 python3-gobject ibus-libs")
        self.assertNotIn("-y", hc.install_command("arch", ["ibus"]))   # no partial upgrade
        self.assertIn("package manager", hc.install_hint(None, ["ibus"]))

    def test_documents_dir_and_default_location(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {"HOME": tmp, "XDG_CONFIG_HOME": f"{tmp}/cfg"}
            self.assertEqual(hc.default_install_dir(env),
                             Path(tmp, ".local", "share", "linux-hantype"))
            self.assertEqual(hc.default_install_dir(dict(env, XDG_DATA_HOME=f"{tmp}/d")),
                             Path(tmp, "d", "linux-hantype"))
            self.assertEqual(hc.legacy_install_dirs(env)[-1], Path(tmp, "Documents", "Linux-Hantype"))
            Path(tmp, "cfg").mkdir()
            Path(tmp, "cfg", "user-dirs.dirs").write_text(
                'XDG_DOCUMENTS_DIR="$HOME/文档"\n', encoding="utf-8")
            self.assertEqual(hc.legacy_install_dirs(env)[-1], Path(tmp, "文档", "Linux-Hantype"))
            Path(tmp, "cfg", "user-dirs.dirs").write_text('XDG_DOCUMENTS_DIR="$HOME/"\n')
            self.assertEqual(hc.documents_dir(env), Path(tmp, "Documents"))
        self.assertEqual(hc.state_dir({"HOME": "/h", "XDG_STATE_HOME": "rel"}),
                         Path("/h/.local/state/linux-hantype"))

    def test_detect_session(self):
        self.assertEqual(hc.detect_session({"HYPRLAND_INSTANCE_SIGNATURE": "x",
                                            "WAYLAND_DISPLAY": "wayland-1"}),
                         {"desktop": "hyprland", "session": "wayland"})
        self.assertEqual(hc.detect_session({"XDG_CURRENT_DESKTOP": "ubuntu:GNOME",
                                            "DISPLAY": ":0"}),
                         {"desktop": "gnome", "session": "x11"})
        self.assertEqual(hc.detect_session({})["session"], "none")

    def test_shell_startup_files(self):
        env = {"HOME": "/h"}
        self.assertEqual(hc.shell_startup_file(dict(env, SHELL="/bin/bash")), Path("/h/.bashrc"))
        self.assertEqual(hc.shell_startup_file(dict(env, SHELL="/usr/bin/zsh", ZDOTDIR="/z")),
                         Path("/z/.zshrc"))
        self.assertEqual(hc.shell_startup_file(dict(env, SHELL="/usr/bin/fish")),
                         Path("/h/.config/fish/conf.d/linux-hantype.fish"))
        self.assertIsNone(hc.shell_startup_file(dict(env, SHELL="/bin/tcsh")))

    def test_path_block_round_trip_keeps_user_content(self):
        with tempfile.TemporaryDirectory() as tmp:
            rc = Path(tmp, ".bashrc")
            original = "alias ll='ls -l'\nexport EDITOR=vim\n"
            rc.write_text(original)
            with open(rc, "a") as handle:
                handle.write("\n" + hc.path_block(rc))
            result = subprocess.run(["bash", "-c", f"PATH=/usr/bin:/bin; . {rc}; echo $PATH"],
                                    capture_output=True, text=True, env={"HOME": tmp})
            self.assertTrue(result.stdout.startswith(f"{tmp}/.local/bin:"))
            self.assertTrue(hc.remove_path_block(rc))
            self.assertEqual(rc.read_text(), original)
            self.assertFalse(hc.remove_path_block(rc))

    def test_wrapper_text(self):
        text = hc.ime_wrapper_text("/usr/bin/python3", Path("/x y/src/ime.py"))
        self.assertEqual(text.splitlines()[1], hc.IME_MARKER)
        self.assertIn("exec /usr/bin/python3 -B '/x y/src/ime.py' \"$@\"", text)


class InstallTestCase(unittest.TestCase):
    """Fake repository + fake home + fake component dir, all temporary."""

    family_id = "fedora"

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="hantype-test-"))
        self.addCleanup(shutil.rmtree, self.tmp)
        self.home = self.tmp / "home"
        self.repo = self.tmp / "src-clone" / "Linux-Hantype"
        self.make_repo(self.repo)
        (self.home / ".config").mkdir(parents=True)
        (self.home / ".config" / "unrelated.conf").write_text("keep me\n")
        self.bin = self.home / ".local" / "bin"
        self.bin.mkdir(parents=True)
        self.dest = self.home / ".local" / "share" / "linux-hantype"     # the default
        self.legacy = self.home / "Documents" / "Linux-Hantype"          # earlier default
        self.component_dir = self.tmp / "usr-share-ibus-component"
        self.component_dir.mkdir()
        (self.component_dir / "pinyin.xml").write_text("<component><name>other</name></component>")
        self.target = self.component_dir / hc.COMPONENT_FILENAME
        self.state = self.home / ".local" / "state" / "linux-hantype"

        self.env = {"HOME": str(self.home), "SHELL": "/bin/bash",
                    "PATH": f"{self.bin}:/usr/bin:/bin"}
        self.deps = dict(ALL_DEPS)
        self.fake_run = FakeRun()
        self.fake_run.on_packages = lambda: self.deps.update(ALL_DEPS)
        for patcher in (
            mock.patch.object(hc, "REPO_ROOT", self.repo),
            mock.patch.object(hc, "running_as_root", return_value=False),
            mock.patch.object(hc, "read_os_release",
                              return_value={"ID": self.family_id, "PRETTY_NAME": "Test Linux"}),
            mock.patch.object(install, "check_dependencies", side_effect=lambda py, on_step=None: dict(self.deps)),
            mock.patch.object(install, "process_running", return_value=False),
            mock.patch.object(install.subprocess, "run",
                              side_effect=AssertionError("real subprocess.run used")),
            mock.patch.object(uninstall.subprocess, "run",
                              side_effect=AssertionError("real subprocess.run used")),
            mock.patch.dict(os.environ, self.env, clear=True),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def make_repo(self, repo: Path):
        for rel in hc.CODE_FILES + (hc.TEMPLATE_FILE,):
            (repo / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(REPO / rel, repo / rel)
        for rel in hc.DATA_FILES:
            (repo / rel).parent.mkdir(parents=True, exist_ok=True)
            (repo / rel).write_text(json.dumps({"ni": ["你"], "src": rel}), encoding="utf-8")
        (repo / "README.md").write_text("user repo file\n", encoding="utf-8")

    def install(self, *extra, answers=(), interactive=True):
        answers = list(answers)
        self.prompts = []

        def answer(question):
            self.prompts.append(question)
            return answers.pop(0) if answers else "n"
        out = io.StringIO()
        argv = ["--component-dir", str(self.component_dir), "--python", "/usr/bin/python3",
                *extra]
        code = install.main(argv, input_fn=answer, interactive=interactive,
                            run=self.fake_run, progress=install.Progress(out))
        return code, out.getvalue()

    def uninstall(self, *extra, answers=(), interactive=True):
        answers = list(answers)
        out = io.StringIO()
        argv = ["--component-dir", str(self.component_dir), *extra]
        with mock.patch("sys.stdout", out):
            code = uninstall.main(argv, input_fn=lambda q: answers.pop(0) if answers else "n",
                                  interactive=interactive, switch_off=None)
        return code, out.getvalue()


class TestInstallUninstall(InstallTestCase):
    def test_full_cycle_is_repeatable_and_clean(self):
        repo_before = snapshot(self.repo)
        config_before = snapshot(self.home / ".config")

        code, out = self.install()
        self.assertEqual(code, 0, out)
        self.assertIn("Installation complete.", out)
        self.assertIn("Installed in:  ~/.local/share/linux-hantype", out)
        self.assertIn("Start:   ime on", out)
        self.assertIn("Update:  ime update", out)
        self.assertIn("Stop:    ime off", out)
        self.assertIn("Status:  ime status", out)
        self.assertEqual(self.prompts, [])          # nothing needed permission
        for rel in hc.CODE_FILES + hc.DATA_FILES:
            self.assertTrue((self.dest / rel).is_file(), rel)
        self.assertEqual((self.dest / hc.ENGINE_FILE).stat().st_mode & 0o777, 0o755)
        self.assertEqual((self.dest / hc.DATA_FILES[0]).stat().st_mode & 0o777, 0o644)

        info = hc.read_component(self.target)
        self.assertEqual(shlex.split(info["exec"]),
                         ["/usr/bin/python3", "-B", str(self.dest / hc.ENGINE_FILE), "--ibus"])
        wrapper = self.bin / "ime"
        self.assertTrue(hc.is_our_wrapper(wrapper))
        self.assertEqual(wrapper.stat().st_mode & 0o777, 0o755)
        self.assertIn(str(self.dest / hc.IME_FILE), wrapper.read_text())
        self.assertEqual(hc.read_install_record()["install_dir"], str(self.dest))
        manifest = hc.load_manifest(self.dest)
        self.assertEqual(manifest["ime"]["path"], str(wrapper))
        self.assertEqual(manifest["component_sha256"], hc.file_sha256(self.target))
        # Verification really ran the installed engine and the ime command.
        self.assertIn(["/usr/bin/python3", "-B", str(self.dest / hc.ENGINE_FILE), "--check"],
                      self.fake_run.calls)
        self.assertIn([str(wrapper), "help"], self.fake_run.calls)
        self.assertEqual(self.fake_run.sudo_calls(), [])

        first = snapshot(self.tmp)
        code, out = self.install()
        self.assertEqual(code, 0, out)
        self.assertIn("already registered", out)
        self.assertEqual(snapshot(self.tmp), first)

        code, out = self.uninstall()
        self.assertEqual(code, 0, out)
        self.assertFalse(self.target.exists())
        self.assertFalse(self.dest.exists())
        self.assertFalse(wrapper.exists())
        self.assertFalse(self.state.exists())
        self.assertTrue((self.home / ".local" / "share").is_dir())  # parent kept
        self.assertTrue((self.component_dir / "pinyin.xml").is_file())
        self.assertEqual(snapshot(self.repo), repo_before)
        self.assertEqual(snapshot(self.home / ".config"), config_before)

        code, out = self.uninstall()
        self.assertEqual(code, 0, out)
        self.assertIn("Linux-Hantype is not installed. Nothing to remove.", out)

    def test_clone_at_the_default_location_is_never_used(self):
        clone = self.dest
        self.make_repo(clone)
        (clone / ".git").mkdir()
        before = snapshot(clone)
        with mock.patch.object(hc, "REPO_ROOT", clone):
            code, out = self.install()
        self.assertEqual(code, 1)
        self.assertIn("it is the source folder", out)
        self.assertIn("--dest", out)
        self.assertIn("Nothing was changed", out)
        self.assertEqual(self.prompts, [])
        self.assertEqual(snapshot(clone), before)

    def test_custom_destination_is_kept_for_updates(self):
        custom = self.home / "apps" / "hantype"
        self.assertEqual(self.install("--dest", str(custom))[0], 0)
        self.assertEqual(self.install()[0], 0)              # reinstall without --dest
        self.assertTrue((custom / hc.ENGINE_FILE).is_file())
        self.assertFalse(self.dest.exists())
        self.assertIn(str(custom), hc.read_component(self.target)["exec"])

    def test_xdg_data_home_is_respected(self):
        os.environ["XDG_DATA_HOME"] = str(self.tmp / "xdg-data")
        code, out = self.install()
        self.assertEqual(code, 0, out)
        self.assertTrue((self.tmp / "xdg-data" / "linux-hantype" / hc.ENGINE_FILE).is_file())

    def test_repeated_install_and_removal(self):
        for round_ in range(3):
            with self.subTest(round=round_):
                code, out = self.install()
                self.assertEqual(code, 0, out)
                code, out = self.uninstall()
                self.assertEqual(code, 0, out)
                self.assertFalse(self.dest.exists())
                self.assertFalse(self.target.exists())
                self.assertFalse((self.bin / "ime").exists())
        self.assertTrue((self.component_dir / "pinyin.xml").is_file())

    def test_unrelated_folder_at_default_location_is_never_used(self):
        self.dest.mkdir(parents=True)
        (self.dest / "notes.txt").write_text("mine")
        code, out = self.install(answers=["n"])
        self.assertEqual(code, 1)
        self.assertIn("was not created by this installer", out)
        self.assertEqual(sorted(os.listdir(self.dest)), ["notes.txt"])

    def test_explicit_unsafe_destination_is_refused(self):
        code, out = self.install("--dest", str(self.repo / "inst"))
        self.assertEqual(code, 1)
        self.assertIn("inside the source folder", out)
        self.assertFalse((self.repo / "inst").exists())

    def test_old_documents_installation_is_moved_without_duplicates(self):
        code, _ = self.install("--dest", str(self.legacy))
        self.assertEqual(code, 0)
        # The previous installer recorded ~/Documents/Linux-Hantype as the location;
        # it must not be reused: the default is now ~/.local/share/linux-hantype.
        code, out = self.install()
        self.assertEqual(code, 0, out)
        self.assertIn("Removing old copy", out)
        self.assertFalse(self.legacy.exists())
        self.assertTrue((self.dest / hc.ENGINE_FILE).is_file())
        self.assertIn(str(self.dest), hc.read_component(self.target)["exec"])
        self.assertTrue(hc.is_our_wrapper(self.bin / "ime"))

    def test_modified_files_are_protected(self):
        self.assertEqual(self.install()[0], 0)
        edited = self.dest / "data/json/words.json"
        edited.write_text('{"custom": ["user data"]}', encoding="utf-8")

        code, out = self.install()
        self.assertEqual(code, 1)
        self.assertIn("modified after installation", out)
        self.assertIn("custom", edited.read_text(encoding="utf-8"))
        self.assertTrue(self.target.exists())          # an update is never rolled back

        code, out = self.uninstall()
        self.assertEqual(code, 0, out)
        self.assertIn("Kept (modified", out)
        self.assertTrue(edited.is_file())
        self.assertEqual(set(hc.load_manifest(self.dest)["files"]), {"data/json/words.json"})
        self.assertTrue((self.state / hc.STATE_RECORD).exists())   # still findable

        code, out = self.uninstall("--remove-modified")
        self.assertEqual(code, 0, out)
        self.assertFalse(self.dest.exists())
        self.assertFalse(self.state.exists())

    def test_force_overwrites_modified_file(self):
        self.assertEqual(self.install()[0], 0)
        edited = self.dest / "data/json/words.json"
        edited.write_text("{}", encoding="utf-8")
        self.assertEqual(self.install("--force")[0], 0)
        self.assertEqual(hc.file_sha256(edited),
                         hc.file_sha256(self.repo / "data/json/words.json"))

    def test_missing_dictionaries_stop_before_any_change(self):
        (self.repo / "data/json/bigrams.json").unlink()
        code, out = self.install()
        self.assertEqual(code, 1)
        self.assertIn("data/json/bigrams.json", out)
        self.assertFalse(self.dest.exists())
        self.assertNotIn("Installation complete", out)

    def test_refuses_root(self):
        hc.running_as_root.return_value = True
        with mock.patch("sys.stdout", io.StringIO()) as out:
            self.assertEqual(self.install()[0], 1)
        self.assertIn("without sudo", out.getvalue())
        self.assertEqual(self.uninstall()[0], 1)
        self.assertFalse(self.dest.exists())

    def test_failed_verification_is_never_reported_as_success(self):
        self.fake_run.results["check"] = 1
        code, out = self.install()
        self.assertEqual(code, 1)
        self.assertIn("verification failed", out)
        self.assertIn("missing gi", out)
        self.assertNotIn("Installation complete", out)
        self.assertNotRegex(out, r"\+ Verifying installation")
        self.assertRegex(out, r"x Verifying installation")
        self.assertIn("partly installed", out)


class TestPackages(InstallTestCase):
    def setUp(self):
        super().setUp()
        self.deps.update({"python-ibus": False, "orjson": False})

    def test_declined_packages_change_nothing(self):
        code, out = self.install(answers=["n"])
        self.assertEqual(code, 1)
        self.assertIn("sudo dnf install python3-gobject ibus-libs", out)
        self.assertIn("Nothing was changed", out)
        self.assertEqual(self.fake_run.calls, [])
        self.assertFalse(self.dest.exists())

    def test_non_interactive_never_runs_package_manager(self):
        code, out = self.install(interactive=False)
        self.assertEqual(code, 1)
        self.assertEqual(self.fake_run.calls, [])
        self.assertEqual(self.prompts, [])

    def test_approved_runs_exact_command_and_rechecks(self):
        code, out = self.install(answers=["y"])
        self.assertEqual(code, 0, out)
        self.assertEqual(self.fake_run.calls[0],
                         ["sudo", "dnf", "install", "python3-gobject", "ibus-libs"])
        self.assertNotIn("python3-orjson", self.fake_run.calls[0])   # optional stays optional

    def test_package_manager_failure_stops(self):
        self.fake_run.results["packages"] = 1
        code, out = self.install(answers=["y"])
        self.assertEqual(code, 1)
        self.assertIn("package manager failed", out)
        self.assertFalse(self.dest.exists())

    def test_packages_still_missing_after_install(self):
        self.fake_run.on_packages = None
        code, out = self.install(answers=["y"])
        self.assertEqual(code, 1)
        self.assertIn("Still missing", out)


class TestPrivilegedComponent(InstallTestCase):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(hc, "dir_writable", return_value=False)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_sudo_reporting_success_without_copying_is_a_failure(self):
        code, out = self.install(answers=["y"])
        # The fake sudo "succeeds" but copies nothing: never claim success.
        self.assertEqual(code, 1)
        self.assertEqual(self.fake_run.sudo_calls(), [[
            "sudo", "install", "-m", "0644",
            str(self.dest / hc.STAGED_COMPONENT), str(self.target)]])
        self.assertIn("was not registered", out)
        self.assertNotIn("Installation complete", out)
        self.assertFalse(self.dest.exists())        # nothing privileged happened: rolled back

    def test_approved_and_copied_succeeds(self):
        recorder = self.fake_run

        def fake_sudo_install(argv, **kw):
            if [str(a) for a in argv[:2]] == ["sudo", "install"]:
                shutil.copy(argv[-2], argv[-1])
            return recorder(argv, **kw)
        self.fake_run = fake_sudo_install
        code, out = self.install(answers=["y"])
        self.assertEqual(code, 0, out)
        self.assertIn("Installation complete.", out)
        self.assertEqual(len(recorder.sudo_calls()), 1)

    def test_declined_rolls_back_fresh_install(self):
        code, out = self.install(answers=["n"])
        self.assertEqual(code, 1)
        self.assertIn("Undid the changes made in this run", out)
        self.assertFalse(self.dest.exists())
        self.assertFalse((self.state / hc.STATE_RECORD).exists())
        self.assertFalse((self.bin / "ime").exists())
        self.assertEqual(self.fake_run.sudo_calls(), [])

    def test_no_sudo_prints_command_and_does_not_claim_success(self):
        code, out = self.install("--no-sudo")
        self.assertEqual(code, 1)
        self.assertIn("Almost done", out)
        self.assertIn("sudo install -m 0644", out)
        self.assertNotIn("Installation complete", out)
        self.assertTrue((self.dest / hc.ENGINE_FILE).exists())

    def test_uninstall_component_sudo(self):
        shutil.copy(REPO / hc.TEMPLATE_FILE, self.target)
        with mock.patch("sys.stdout", io.StringIO()):
            def sudo_rm(argv):
                Path(argv[-1]).unlink()
                return SimpleNamespace(returncode=0)
            run = mock.Mock(side_effect=sudo_rm)
            status = uninstall.remove_component(self.target, allow_sudo=True, interactive=True,
                                                run=run, input_fn=lambda _: "yes")
            self.assertEqual(status, "removed")
            run.assert_called_once_with(["sudo", "rm", "-f", "--", str(self.target)])
            # A sudo that reports success but removes nothing is a failure.
            shutil.copy(REPO / hc.TEMPLATE_FILE, self.target)
            status = uninstall.remove_component(
                self.target, allow_sudo=True, interactive=True, input_fn=lambda _: "y",
                run=mock.Mock(return_value=SimpleNamespace(returncode=0)))
            self.assertEqual(status, "failed")
            run = mock.Mock()
            status = uninstall.remove_component(self.target, allow_sudo=True, interactive=True,
                                                run=run, input_fn=lambda _: "n")
            self.assertEqual(status, "declined")
            run.assert_not_called()


class TestImeCommandAndPath(InstallTestCase):
    def test_foreign_ime_is_never_overwritten(self):
        foreign = self.bin / "ime"
        foreign.write_text("#!/bin/sh\necho someone else's tool\n")
        code, out = self.install()
        self.assertEqual(code, 0, out)
        self.assertEqual(foreign.read_text(), "#!/bin/sh\necho someone else's tool\n")
        self.assertTrue(hc.is_our_wrapper(self.bin / "hantype-ime"))
        self.assertIn("Start:   hantype-ime on", out)
        self.uninstall()
        self.assertTrue(foreign.exists())
        self.assertFalse((self.bin / "hantype-ime").exists())

    def test_ime_elsewhere_in_path_is_not_shadowed(self):
        other = self.tmp / "otherbin"
        other.mkdir()
        (other / "ime").write_text("#!/bin/sh\n")
        (other / "ime").chmod(0o755)
        os.environ["PATH"] = f"{self.bin}:{other}:/usr/bin"
        code, out = self.install()
        self.assertEqual(code, 0, out)
        self.assertFalse((self.bin / "ime").exists())
        self.assertIn("hantype-ime on", out)

    def test_path_edit_needs_consent_and_is_reversible(self):
        os.environ["PATH"] = "/usr/bin:/bin"
        real_rc = self.home / "dotfiles" / "bashrc"
        real_rc.parent.mkdir()
        real_rc.write_text("# my bashrc\nalias ll='ls -l'\n")
        rc = self.home / ".bashrc"
        rc.symlink_to(real_rc)                       # dotfile managers use symlinks
        original = real_rc.read_text()

        code, out = self.install(answers=["n"])
        self.assertEqual(code, 0, out)
        self.assertEqual(real_rc.read_text(), original)
        self.assertIn("Start:   ~/.local/bin/ime on", out)

        code, out = self.install(answers=["y"])
        self.assertEqual(code, 0, out)
        self.assertTrue(rc.is_symlink())
        self.assertIn(hc.PATH_BLOCK_START, real_rc.read_text())
        self.assertTrue(real_rc.read_text().startswith(original))
        self.assertIn("Open a new terminal", out)

        code, out = self.uninstall()
        self.assertEqual(code, 0, out)
        self.assertTrue(rc.is_symlink())
        self.assertEqual(real_rc.read_text(), original)


class TestOutputPrivacy(InstallTestCase):
    def test_home_folder_is_shown_as_tilde(self):
        self.assertEqual(hc.display_path(self.home / "Documents" / "x"), "~/Documents/x")
        self.assertEqual(hc.display_path("/usr/share/ibus/component"), "/usr/share/ibus/component")
        self.assertEqual(hc.display_path(str(self.home) + "2/x"), str(self.home) + "2/x")
        os.environ["PATH"] = "/usr/bin:/bin"
        with mock.patch.object(hc, "dir_writable", return_value=False):
            code, out = self.install(answers=["n"])
        self.assertIn("sudo install -m 0644 ~/.local/share/linux-hantype/ibus/linux-hantype.xml",
                      out)
        self.assertNotIn(str(self.home), out)


class TtyOut(io.StringIO):
    encoding = "utf-8"

    def isatty(self):
        return True


class TestProgressOutput(InstallTestCase):
    """What a user sees in a terminal (redraws included)."""

    def run_tty(self, module, *extra, answers=(), **kwargs):
        out = TtyOut()
        ui = install.termui.Display(out, environ={"TERM": "xterm", "NO_COLOR": "1"})
        answers = list(answers)
        argv = ["--component-dir", str(self.component_dir), *extra]
        if module is install:
            argv += ["--python", "/usr/bin/python3"]
            code = install.main(argv, input_fn=lambda q: (out.write(q), answers.pop(0))[1]
                                if answers else "n", interactive=True, run=self.fake_run,
                                progress=ui)
        else:
            code = uninstall.main(argv, input_fn=lambda q: answers.pop(0) if answers else "n",
                                  interactive=True, switch_off=None, progress=ui)
        text = out.getvalue()
        return code, text, [line.split("\r\033[K")[-1] for line in text.split("\n")]

    def test_installer_stages_and_live_progress(self):
        # A large dictionary makes the copy take several progress updates.
        (self.repo / "data/json/bigrams.json").write_text(
            json.dumps({f"k{i}": i for i in range(300000)}))
        with mock.patch.object(install.termui.time, "monotonic",
                               side_effect=lambda c=iter(range(10**7)): next(c)):
            code, text, screen = self.run_tty(install)
        self.assertEqual(code, 0, text)
        titles = ["Checking environment", "Checking dependencies", "Installing packages",
                  "Installing application", "Registering IBus", "Installing CLI",
                  "Verifying installation"]
        finished = [line for line in screen if line.startswith("  ✓ ")]
        self.assertEqual([line[4:].split("[")[0].strip() for line in finished], titles)
        for line in finished:
            self.assertIn("[████████████████████] 100%", line) if "████████████████████" in line \
                else self.assertIn("100%", line)
        frames = [f for f in re.split(r"\r\033\[K|\n", text) if "Installing application" in f]
        percents = [int(re.search(r"(\d+)%", f).group(1)) for f in frames]
        self.assertTrue([p for p in percents if 0 < p < 100], percents)  # shown while copying
        self.assertEqual(percents, sorted(percents))
        self.assertIn("Installation complete.", text)

    def test_package_manager_output_and_prompt_stay_visible(self):
        self.deps.update({"python-ibus": False})
        out_holder = {}

        def package_manager(argv, **kwargs):
            if argv[0] == "sudo" and argv[1] == "dnf":
                out_holder["out"].write("dnf: resolving dependencies...\n")
                self.deps.update(ALL_DEPS)
            return SimpleNamespace(returncode=0, stdout="", stderr="")
        self.fake_run = package_manager
        out = TtyOut()
        out_holder["out"] = out
        ui = install.termui.Display(out, environ={"TERM": "xterm", "NO_COLOR": "1"})
        code = install.main(["--component-dir", str(self.component_dir), "--python",
                             "/usr/bin/python3"], input_fn=lambda q: (out.write(q + "y\n"), "y")[1],   # echoed like a terminal
                            interactive=True, run=package_manager, progress=ui)
        self.assertEqual(code, 0, out.getvalue())
        screen = [line.split("\r\033[K")[-1] for line in out.getvalue().split("\n")]
        self.assertIn("      Command:  sudo dnf install python3-gobject ibus-libs", screen)
        self.assertIn("      Install them now with this command? [y/N] y", screen)
        self.assertIn("dnf: resolving dependencies...", screen)          # on its own line

    def test_failure_is_shown_clearly(self):
        self.fake_run.results["check"] = 1
        code, text, screen = self.run_tty(install)
        self.assertEqual(code, 1)
        failed = [line for line in screen if line.startswith("  ✗ ")]
        self.assertEqual(len(failed), 1)
        self.assertIn("Verifying installation", failed[0])
        self.assertIn("verification failed", failed[0])
        self.assertIn("Installation failed:", text)
        self.assertNotIn("Installation complete", text)

    def test_uninstaller_stages(self):
        self.assertEqual(self.install()[0], 0)
        code, text, screen = self.run_tty(uninstall)
        self.assertEqual(code, 0, text)
        finished = [line[4:].split("[")[0].strip() for line in screen
                    if line.startswith(("  ✓ ", "  – "))]
        self.assertEqual(finished, ["Finding installation", "Switching Hantype off",
                                    "Removing IBus entry", "Removing CLI",
                                    "Removing application", "Cleaning up", "Verifying removal"])
        self.assertIn("nothing left", "\n".join(screen))
        self.assertIn("Linux-Hantype was removed.", text)

    def test_uninstaller_when_nothing_is_installed(self):
        code, text, screen = self.run_tty(uninstall)
        self.assertEqual(code, 0)
        self.assertIn("nothing found", "\n".join(screen))
        self.assertIn("Linux-Hantype is not installed. Nothing to remove.", text)


class TestUninstallRobustness(InstallTestCase):
    def test_uninstall_with_broken_xml_parser_in_a_real_process(self):
        """Regression for: ImportError ... undefined symbol XML_GetCurrentByteIndex64."""
        self.assertEqual(self.install()[0], 0)
        script = textwrap.dedent(f"""
            import sys
            for name in ("pyexpat", "_elementtree", "xml.parsers.expat"):
                sys.modules[name] = None          # behave like the broken system module
            import xml.etree.ElementTree as ET
            try:
                ET.fromstring("<a/>")
                raise SystemExit("parser unexpectedly works")
            except ImportError as exc:
                print("SIMULATED:", exc)
            sys.path.insert(0, {str(REPO / 'scripts')!r})
            from pathlib import Path
            import hantype_common as hc
            hc.running_as_root = lambda: False
            hc.REPO_ROOT = Path({str(self.repo)!r})
            import uninstall
            sys.exit(uninstall.main(["--component-dir", {str(self.component_dir)!r}],
                                    interactive=False, switch_off=None))
        """)
        # Popen: subprocess.run is deliberately blocked in these tests.
        child = subprocess.Popen([sys.executable, "-I", "-c", script], stdout=subprocess.PIPE,
                                 stderr=subprocess.PIPE, text=True, env=dict(self.env))
        stdout, stderr = child.communicate(timeout=60)
        result = SimpleNamespace(returncode=child.returncode, stdout=stdout, stderr=stderr)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("SIMULATED: No module named expat", result.stdout)
        self.assertIn("Python's XML parser (pyexpat) cannot be loaded", result.stdout)
        self.assertNotIn("Traceback", result.stderr)
        self.assertFalse(self.target.exists())
        self.assertFalse(self.dest.exists())
        self.assertTrue((self.component_dir / "pinyin.xml").exists())

    def test_foreign_component_is_kept_even_without_xml_parser(self):
        foreign = "<component><name>org.example.Other</name></component>"
        self.target.write_text(foreign)
        with mock.patch.object(hc, "_component_from_elementtree",
                               side_effect=ImportError("no expat")):
            code, out = self.install()
            self.assertEqual(code, 1)
            self.assertIn("belongs to another program", out)
            self.assertEqual(self.uninstall()[0], 0)
        self.assertEqual(self.target.read_text(), foreign)

    def test_corrupt_manifest_still_removes_component_and_launcher(self):
        self.assertEqual(self.install()[0], 0)
        (self.dest / hc.MANIFEST_NAME).write_text("{ broken")
        code, out = self.uninstall()
        self.assertEqual(code, 1)
        self.assertIn("left untouched", out)
        self.assertFalse(self.target.exists())
        self.assertFalse((self.bin / "ime").exists())
        self.assertTrue((self.dest / hc.ENGINE_FILE).exists())

    def test_partly_deleted_installation(self):
        self.assertEqual(self.install()[0], 0)
        shutil.rmtree(self.dest / "src")
        (self.bin / "ime").unlink()
        code, out = self.uninstall()
        self.assertEqual(code, 0, out)
        self.assertFalse(self.dest.exists())
        self.assertFalse(self.target.exists())

    def test_uninstall_finds_relocated_installation(self):
        custom = self.home / "Apps" / "hantype"
        self.assertEqual(self.install("--dest", str(custom))[0], 0)
        code, out = self.uninstall()
        self.assertEqual(code, 0, out)
        self.assertFalse(custom.exists())
        self.assertTrue((self.home / "Apps").is_dir())

    def test_not_installed_is_a_clear_non_fatal_message(self):
        code, out = self.uninstall()
        self.assertEqual(code, 0)
        self.assertIn("Linux-Hantype is not installed. Nothing to remove.", out)
        self.assertNotIn("Removing", out)


if __name__ == "__main__":
    unittest.main(verbosity=2)
