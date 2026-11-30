#!/usr/bin/env python3
"""Tests for `ime update` (src/updater.py).

No network access: GitHub is replaced by fakes (FakeGitHub for the updater,
a fake urllib opener for the HTTP layer). Archives are real .tar.gz files
built in temporary directories. Nothing outside temporary directories is
touched; no IBus daemon, sudo or package manager is used.

Run: python3 -m unittest discover -s tests -v
"""

import contextlib
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import unittest
import urllib.error
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

REPO = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("hantype_updater", REPO / "src" / "updater.py")
updater = importlib.util.module_from_spec(spec)
spec.loader.exec_module(updater)
sys.path.insert(0, str(REPO / "scripts"))
import hantype_common as hc  # noqa: E402
import install  # noqa: E402
import uninstall  # noqa: E402

OLD = "a" * 40
NEW = "b" * 40
FILES = json.loads((REPO / "packaging/files.json").read_text(encoding="utf-8"))
DICTS = {
    "data/json/characters.json": {"ni": ["你"], "hao": ["好"]},
    "data/json/words.json": {"nihao": ["你好"]},
    "data/json/bigrams.json": {"nihao": {"你好": 3}},
}


def snapshot(root: Path) -> dict:
    return {str(p.relative_to(root)): (updater.sha256_file(p) if p.is_file() else "dir")
            for p in sorted(root.rglob("*")) if not p.is_symlink()}


def dumps(data) -> bytes:
    return json.dumps(data, ensure_ascii=False).encode("utf-8")


def source_tree(**overrides) -> dict:
    """A repository tree like GitHub's archive of main (rel path -> bytes)."""
    tree = {rel: (REPO / rel).read_bytes() for rel in FILES["code"]}
    tree["packaging/files.json"] = (REPO / "packaging/files.json").read_bytes()
    tree[FILES["component_template"]] = (REPO / FILES["component_template"]).read_bytes()
    tree.update({rel: dumps(data) for rel, data in DICTS.items()})
    tree["README.md"] = b"readme\n"
    tree["install.sh"] = b"#!/bin/sh\necho never executed by the updater\n"
    tree["data/sources/luna_pinyin.txt"] = b"source data\n"
    tree.update(overrides)
    return {k: v for k, v in tree.items() if v is not None}


def make_archive(path: Path, tree: dict, top=f"Linux-Hantype-{NEW}", extra=()):
    with tarfile.open(path, "w:gz", format=tarfile.PAX_FORMAT,
                      pax_headers={"comment": NEW}) as tar:
        dirs = set()
        for rel in tree:
            parts = rel.split("/")[:-1]
            for i in range(1, len(parts) + 1):
                dirs.add("/".join(parts[:i]))
        for name in [top] + sorted(f"{top}/{d}" for d in dirs):
            info = tarfile.TarInfo(name)
            info.type = tarfile.DIRTYPE
            info.mode = 0o755
            tar.addfile(info)
        for rel, content in sorted(tree.items()):
            info = tarfile.TarInfo(f"{top}/{rel}")
            info.size = len(content)
            info.mode = 0o644
            tar.addfile(info, io.BytesIO(content))
        for info, content in extra:
            tar.addfile(info, io.BytesIO(content) if content is not None else None)
    return path


class FakeGitHub:
    """Stands in for updater.Http."""

    def __init__(self, archive: Path | None = None, commit=NEW):
        self.archive = archive
        self.commit = commit
        self.error = None
        self.download_error = None
        self.downloads = 0

    def latest_commit(self):
        if self.error:
            raise self.error
        return {"commit": self.commit, "date": "2026-11-30", "message": "Improve ranking"}

    def download(self, commit, target, on_progress=None):
        assert commit == self.commit, "must download exactly the checked commit"
        self.downloads += 1
        if self.download_error:
            raise self.download_error
        shutil.copy(self.archive, target)
        return target.stat().st_size


class FakeRun:
    """Engine self-checks and sudo; never runs anything."""

    def __init__(self):
        self.calls = []
        self.fail = lambda argv: False
        self.sudo_copies = True

    def __call__(self, argv, **kwargs):
        argv = [str(a) for a in argv]
        self.calls.append(argv)
        if argv[0] == "sudo":
            if self.sudo_copies:
                shutil.copy(argv[-2], argv[-1])
            return SimpleNamespace(returncode=0, stdout="", stderr="")
        if self.fail(argv):
            return SimpleNamespace(returncode=1, stdout="", stderr="engine check failed: boom")
        return SimpleNamespace(returncode=0, stdout="OK", stderr="")

    def checks(self):
        return [c for c in self.calls if "--check" in c]


class FakeIbus:
    available = True

    def __init__(self, current="hantype"):
        self.current_engine = current
        self.calls = []

    def connected(self):
        return True

    def current(self):
        return self.current_engine

    def run(self, *args, timeout=10):
        self.calls.append(args)
        if args[0] == "engine":
            self.current_engine = args[1]
        return SimpleNamespace(returncode=0, stdout="", stderr="")


class UpdaterTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="hantype-update-"))
        self.addCleanup(shutil.rmtree, self.tmp)
        self.home = self.tmp / "home"
        self.dest = self.home / "Documents" / "Linux-Hantype"
        self.system = self.tmp / "sys" / "linux-hantype.xml"
        self.env = {"HOME": str(self.home)}
        self.make_installed()
        self.archive = make_archive(self.tmp / "main.tar.gz", source_tree())
        self.github = FakeGitHub(self.archive)
        self.run_fake = FakeRun()

    def make_installed(self, source=True):
        exec_cmd = hc.build_exec("/usr/bin/python3", self.dest / hc.ENGINE_FILE)
        files = {}
        for rel in FILES["code"]:
            (self.dest / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(REPO / rel, self.dest / rel)
            files[rel] = updater.sha256_file(self.dest / rel)
        for rel, data in DICTS.items():
            (self.dest / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.dest / rel).write_bytes(dumps(data))
            files[rel] = updater.sha256_file(self.dest / rel)
        component = hc.render_component((REPO / hc.TEMPLATE_FILE).read_text(encoding="utf-8"),
                                        exec_cmd)
        (self.dest / "ibus").mkdir(parents=True, exist_ok=True)
        (self.dest / hc.STAGED_COMPONENT).write_text(component, encoding="utf-8")
        files[hc.STAGED_COMPONENT] = updater.sha256_file(self.dest / hc.STAGED_COMPONENT)
        self.system.parent.mkdir(parents=True, exist_ok=True)
        self.system.write_text(component, encoding="utf-8")
        manifest = {"version": 2, "app": "linux-hantype", "python": "/usr/bin/python3",
                    "exec": exec_cmd, "files": files, "component": str(self.system),
                    "component_sha256": updater.sha256_file(self.system),
                    "ime": {"path": str(self.home / ".local/bin/ime"), "sha256": "x"}}
        if source:
            manifest["source"] = {"repository": "feove/Linux-Hantype", "branch": "main",
                                  "commit": OLD, "method": "install.sh"}
        updater.write_json(self.dest / "install-manifest.json", manifest)

    def manifest(self):
        return json.loads((self.dest / "install-manifest.json").read_text(encoding="utf-8"))

    def update(self, check_only=False, answers=("y",), interactive=True, **kwargs):
        answers = list(answers)
        out = io.StringIO()
        tool = updater.Updater(
            install_dir=self.dest, http=self.github, run=self.run_fake,
            input_fn=lambda q: answers.pop(0) if answers else "n", interactive=interactive,
            environ=self.env, progress=updater.termui.Display(out),
            ibus=kwargs.pop("ibus", None), engine_pids=kwargs.pop("engine_pids", lambda: []),
            kill=kwargs.pop("kill", lambda pid, sig: None), sleep=lambda s: None, **kwargs)
        code = tool.main(check_only=check_only)
        self.out = out.getvalue()
        return code


class TestVersionChecks(UpdaterTestCase):
    def test_already_up_to_date(self):
        self.github.commit = OLD
        before = snapshot(self.dest)
        self.assertEqual(self.update(), 0)
        self.assertIn("Linux-Hantype is up to date.", self.out)
        self.assertRegex(self.out, r"\+ Checking installed version .* aaaaaaa")
        self.assertEqual(self.github.downloads, 0)
        self.assertEqual(snapshot(self.dest), before)

    def test_check_only_never_downloads(self):
        before = snapshot(self.dest)
        self.assertEqual(self.update(check_only=True), 0)
        self.assertIn("aaaaaaa -> bbbbbbb: Improve ranking", self.out)
        self.assertIn("Run 'ime update' to install it", self.out)
        self.assertEqual(self.github.downloads, 0)
        self.assertEqual(snapshot(self.dest), before)

    def test_missing_version_metadata_is_handled(self):
        self.make_installed(source=False)
        self.assertEqual(self.update(), 0, self.out)
        self.assertIn("unknown (no version recorded)", self.out)
        self.assertEqual(self.manifest()["source"]["commit"], NEW)

    def test_declined_or_non_interactive_changes_nothing(self):
        before = snapshot(self.dest)
        self.assertEqual(self.update(answers=["n"]), 0)
        self.assertIn("Nothing was changed", self.out)
        self.assertEqual(self.update(interactive=False), 1)
        self.assertIn("in a terminal", self.out)
        self.assertEqual(self.github.downloads, 0)
        self.assertEqual(snapshot(self.dest), before)

    def test_not_installed_and_git_working_copy_are_refused(self):
        (self.dest / ".git").mkdir()
        before = snapshot(self.dest)
        self.assertEqual(self.update(), 1)
        self.assertIn("Git working copy", self.out)
        self.assertEqual(snapshot(self.dest), before)
        shutil.rmtree(self.dest)
        self.assertEqual(self.update(), 1)
        self.assertIn("./install.sh", self.out)


class TestSuccessfulUpdate(UpdaterTestCase):
    def test_update_replaces_only_changed_files_and_records_commit(self):
        new_engine = (REPO / hc.ENGINE_FILE).read_bytes() + b"\n# newer version\n"
        new_words = {"nihao": ["你好", "拟好"]}
        make_archive(self.archive, source_tree(**{
            hc.ENGINE_FILE: new_engine, "data/json/words.json": dumps(new_words)}))
        bigrams = self.dest / "data/json/bigrams.json"
        bigrams_inode = bigrams.stat().st_ino
        launcher = self.home / ".local/bin/ime"

        self.assertEqual(self.update(), 0, self.out)
        self.assertIn("Linux-Hantype updated successfully.", self.out)
        self.assertIn("Installed version:  bbbbbbb", self.out)
        for step in ("Checking installed version", "Checking GitHub", "Update available",
                     "Downloading files", "Verifying files", "Installing update",
                     "Verifying installation"):
            self.assertRegex(self.out, rf"\+ {step} .* 100%")
        self.assertEqual((self.dest / hc.ENGINE_FILE).read_bytes(), new_engine)
        self.assertEqual(json.loads((self.dest / "data/json/words.json").read_text()), new_words)
        self.assertEqual(bigrams.stat().st_ino, bigrams_inode)      # unchanged: not rewritten
        self.assertEqual((self.dest / hc.ENGINE_FILE).stat().st_mode & 0o777, 0o755)
        manifest = self.manifest()
        self.assertEqual(manifest["source"]["commit"], NEW)
        self.assertEqual(manifest["source"]["method"], "ime update")
        self.assertEqual(manifest["files"][hc.ENGINE_FILE],
                         updater.sha256_file(self.dest / hc.ENGINE_FILE))
        self.assertFalse((self.dest / ".update-backup").exists())
        self.assertFalse((self.dest / ".update-journal.json").exists())
        self.assertFalse(launcher.exists())       # the launcher is never written by updates
        # Self-checks ran in staging first, then in the installed copy.
        checks = self.run_fake.checks()
        self.assertEqual(len(checks), 2)
        self.assertIn("/update-", checks[0][2])
        self.assertEqual(checks[1][2], str(self.dest / hc.ENGINE_FILE))
        # Nothing outside the install folder and the state folder was created.
        self.assertLessEqual({p.name for p in self.home.iterdir()}, {"Documents", ".local"})
        self.assertEqual(list((self.home / ".local/state/linux-hantype").glob("update-*")), [])

    def test_repeated_update_requests(self):
        make_archive(self.archive, source_tree(**{
            hc.IME_FILE: (REPO / hc.IME_FILE).read_bytes() + b"\n# new\n"}))
        self.assertEqual(self.update(), 0, self.out)
        self.assertEqual(self.update(), 0)
        self.assertIn("Linux-Hantype is up to date.", self.out)
        self.assertEqual(self.github.downloads, 1)

    def test_commit_without_application_changes(self):
        before = {k: v for k, v in snapshot(self.dest).items() if "manifest" not in k}
        self.assertEqual(self.update(), 0, self.out)
        self.assertIn("did not change", self.out)
        self.assertEqual({k: v for k, v in snapshot(self.dest).items()
                          if "manifest" not in k}, before)
        self.assertEqual(self.manifest()["source"]["commit"], NEW)

    def test_new_file_is_installed_and_tracked_for_uninstall(self):
        files = dict(FILES, code=FILES["code"] + ["src/helpers.py"])
        make_archive(self.archive, source_tree(**{
            "src/helpers.py": b"VALUE = 1\n", "packaging/files.json": dumps(files)}))
        self.assertEqual(self.update(), 0, self.out)
        self.assertTrue((self.dest / "src/helpers.py").is_file())
        self.assertIn("src/helpers.py", self.manifest()["files"])

    def test_older_version_without_files_list_is_supported(self):
        make_archive(self.archive, source_tree(**{
            "packaging/files.json": None,
            hc.ENGINE_FILE: (REPO / hc.ENGINE_FILE).read_bytes() + b"# old layout\n"}))
        self.assertEqual(self.update(), 0, self.out)
        self.assertIn("src/updater.py", self.manifest()["files"])   # still tracked

    def test_active_engine_is_restarted_without_touching_ibus_daemon(self):
        make_archive(self.archive, source_tree(**{
            hc.ENGINE_FILE: (REPO / hc.ENGINE_FILE).read_bytes() + b"# v2\n"}))
        pids = [4242]
        killed = []

        def kill(pid, sig):
            killed.append((pid, sig))
            pids.clear()
        ibus = FakeIbus(current="hantype")
        self.assertEqual(self.update(ibus=ibus, engine_pids=lambda: list(pids), kill=kill), 0)
        self.assertEqual(killed, [(4242, updater.signal.SIGTERM)])
        self.assertIn(("engine", "hantype"), ibus.calls)
        self.assertFalse([c for c in ibus.calls if c[0] in ("exit", "restart")])
        self.assertIn("restarted with the new version and is on", self.out)

    def test_inactive_engine_is_not_switched_on(self):
        make_archive(self.archive, source_tree(**{
            hc.ENGINE_FILE: (REPO / hc.ENGINE_FILE).read_bytes() + b"# v2\n"}))
        ibus = FakeIbus(current="xkb:us::eng")
        self.assertEqual(self.update(ibus=ibus, engine_pids=lambda: []), 0)
        self.assertEqual(ibus.calls, [])

    def test_registration_change_asks_before_sudo(self):
        template = (REPO / hc.TEMPLATE_FILE).read_text(encoding="utf-8").replace(
            "<rank>0</rank>", "<rank>1</rank>")
        make_archive(self.archive, source_tree(**{hc.TEMPLATE_FILE: template.encode()}))
        before = snapshot(self.dest)
        self.assertEqual(self.update(answers=["y", "n"]), 0)
        self.assertIn("needs administrator rights", self.out)
        self.assertEqual(snapshot(self.dest), before)
        self.assertFalse([c for c in self.run_fake.calls if c[0] == "sudo"])

        self.assertEqual(self.update(answers=["y", "y"]), 0, self.out)
        sudo = [c for c in self.run_fake.calls if c[0] == "sudo"]
        self.assertEqual(sudo, [["sudo", "install", "-m", "0644",
                                 str(self.dest / hc.STAGED_COMPONENT), str(self.system)]])
        self.assertIn("<rank>1</rank>", self.system.read_text())

    def test_registration_name_change_is_refused(self):
        template = (REPO / hc.TEMPLATE_FILE).read_text(encoding="utf-8").replace(
            "<name>hantype</name>", "<name>other</name>")
        make_archive(self.archive, source_tree(**{hc.TEMPLATE_FILE: template.encode()}))
        before = snapshot(self.dest)
        self.assertEqual(self.update(), 1)
        self.assertIn("changes the IBus engine name", self.out)
        self.assertEqual(snapshot(self.dest), before)


class TestNetworkFailures(UpdaterTestCase):
    def assert_unchanged_after(self, error, expected_text):
        before = snapshot(self.dest)
        self.github.error = error
        self.assertEqual(self.update(), 1)
        self.assertIn(expected_text, self.out)
        self.assertIn("Nothing was changed", self.out)
        self.assertEqual(snapshot(self.dest), before)

    def test_errors_from_the_http_layer_reach_the_user(self):
        for error, text in (
                (updater.UpdateError("no connection", "Cannot reach GitHub."), "Cannot reach"),
                (updater.UpdateError("not found", "does not exist or is not public"),
                 "not public")):
            with self.subTest(text=text):
                self.assert_unchanged_after(error, text)

    def test_interrupted_download(self):
        before = snapshot(self.dest)
        self.github.download_error = updater.UpdateError(
            "download interrupted", "The download was interrupted (10 of 20 bytes).")
        self.assertEqual(self.update(), 1)
        self.assertRegex(self.out, r"x Downloading files")
        self.assertEqual(snapshot(self.dest), before)
        self.assertEqual(list((self.home / ".local/state/linux-hantype").glob("update-*")), [])


class TestHttpLayer(unittest.TestCase):
    """updater.Http with a fake urllib opener (no sockets)."""

    def http(self, outcome):
        class Opener:
            def __init__(self):
                self.urls = []

            def open(inner, request, timeout):
                inner.urls.append(request.full_url)
                if isinstance(outcome, Exception):
                    raise outcome
                return outcome
        self.opener = Opener()
        return updater.Http(opener=self.opener)

    @staticmethod
    def response(body: bytes, length=None):
        class Response(io.BytesIO):
            headers = {"Content-Length": str(len(body) if length is None else length)}

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False
        return Response(body)

    def error(self, outcome):
        with self.assertRaises(updater.UpdateError) as ctx:
            self.http(outcome).latest_commit()
        return ctx.exception.message

    def test_latest_commit_uses_only_the_official_branch(self):
        body = json.dumps({"sha": NEW, "commit": {"message": "Fix\n\nmore",
                                                   "committer": {"date": "2026-11-30T10:00:00Z"}}})
        info = self.http(self.response(body.encode())).latest_commit()
        self.assertEqual(info, {"commit": NEW, "date": "2026-11-30", "message": "Fix"})
        self.assertEqual(self.opener.urls,
                         ["https://api.github.com/repos/feove/Linux-Hantype/commits/main"])

    def test_http_errors(self):
        def http_error(code, headers=None):
            return urllib.error.HTTPError("https://api.github.com/x", code, "err",
                                          headers or {}, None)
        self.assertIn("does not exist or is not public", self.error(http_error(404)))
        self.assertIn("request limit", self.error(http_error(403, {
            "X-RateLimit-Remaining": "0", "X-RateLimit-Reset": str(int(time.time()) + 600)})))
        self.assertIn("may be private", self.error(http_error(401)))
        self.assertIn("HTTP 502", self.error(http_error(502)))

    def test_no_internet_and_tls_failures(self):
        self.assertIn("Check your internet connection",
                      self.error(urllib.error.URLError(OSError("Name or service not known"))))
        self.assertIn("Cannot reach GitHub", self.error(TimeoutError("timed out")))
        import ssl
        self.assertIn("secure connection",
                      self.error(urllib.error.URLError(ssl.SSLCertVerificationError("bad cert"))))

    def test_malformed_answers(self):
        self.assertIn("does not understand", self.error(self.response(b"<html>")))
        self.assertIn("invalid commit", self.error(self.response(b'{"sha": "../../x"}')))

    def test_download_detects_truncation_and_is_pinned(self):
        target = Path(tempfile.mkdtemp()) / "a.tar.gz"
        self.addCleanup(shutil.rmtree, target.parent)
        http = self.http(self.response(b"partial", length=100))
        with self.assertRaises(updater.UpdateError) as ctx:
            http.download(NEW, target)
        self.assertIn("interrupted", ctx.exception.message)
        self.assertEqual(self.opener.urls,
                         [f"https://codeload.github.com/feove/Linux-Hantype/tar.gz/{NEW}"])

    def test_only_github_https_addresses(self):
        http = updater.Http(opener=mock.Mock())
        for url in ("http://api.github.com/x", "https://evil.example/x",
                    "https://github.com.evil.example/x"):
            with self.subTest(url=url), self.assertRaises(updater.UpdateError):
                http._open(url, "*/*")
        handler = updater._GitHubOnlyRedirects()
        with self.assertRaises(updater.UpdateError):
            handler.redirect_request(None, None, 302, "Found", {}, "https://evil.example/a.tgz")


class TestArchiveValidation(UpdaterTestCase):
    def assert_rejected(self, text):
        before = snapshot(self.dest)
        self.assertEqual(self.update(), 1)
        self.assertIn(text, self.out)
        self.assertIn("Nothing was changed", self.out)
        self.assertEqual(snapshot(self.dest), before)
        self.assertEqual(self.run_fake.checks(), [])

    def test_not_an_archive_and_truncated_archive(self):
        self.archive.write_bytes(b"<html>rate limited</html>")
        self.assert_rejected("cannot be opened")
        make_archive(self.archive, source_tree())
        data = self.archive.read_bytes()
        self.archive.write_bytes(data[: len(data) // 2])
        self.assert_rejected("incomplete or damaged")

    def test_incomplete_archive(self):
        make_archive(self.archive, source_tree(**{"data/json/words.json": None}))
        self.assert_rejected("missing: data/json/words.json")

    def test_invalid_dictionary_and_code(self):
        make_archive(self.archive, source_tree(**{"data/json/words.json": b"{broken"}))
        self.assert_rejected("not valid JSON")
        make_archive(self.archive, source_tree(**{"data/json/words.json": b"[]"}))
        self.assert_rejected("empty or malformed")
        make_archive(self.archive, source_tree(**{"src/pn_engine.py": b"def broken(:\n"}))
        self.assert_rejected("src/pn_engine.py in the update is not valid")

    def test_malicious_paths_and_links(self):
        outside = self.tmp / "evil.txt"
        cases = []
        for name in ("../evil.txt", f"Linux-Hantype-{NEW}/../../evil.txt", "/tmp/evil.txt"):
            info = tarfile.TarInfo(name)
            info.size = 4
            cases.append(([(info, b"evil")], "unsafe path"))
        link = tarfile.TarInfo(f"Linux-Hantype-{NEW}/src/link.py")
        link.type, link.linkname = tarfile.SYMTYPE, "/etc/passwd"
        cases.append(([(link, None)], "link or special file"))
        hard = tarfile.TarInfo(f"Linux-Hantype-{NEW}/data/hard")
        hard.type, hard.linkname = tarfile.LNKTYPE, "../../evil.txt"
        cases.append(([(hard, None)], "link or special file"))
        other_root = tarfile.TarInfo("another-root/x.py")
        other_root.size = 1
        cases.append(([(other_root, b"x")], "unexpected layout"))
        for extra, text in cases:
            with self.subTest(member=extra[0][0].name):
                self.make_installed()          # every case starts from the same state
                make_archive(self.archive, source_tree(), extra=extra)
                self.assert_rejected(text)
                self.assertFalse(outside.exists())

    def test_unsafe_file_list_is_rejected(self):
        bad = dict(FILES, code=FILES["code"] + ["../outside.py"])
        make_archive(self.archive, source_tree(**{"packaging/files.json": dumps(bad)}))
        self.assert_rejected("Unsafe entry")
        bad = dict(FILES, data=FILES["data"] + ["/etc/passwd"])
        make_archive(self.archive, source_tree(**{"packaging/files.json": dumps(bad)}))
        self.assert_rejected("Unsafe entry")

    def test_downloaded_scripts_are_never_executed(self):
        make_archive(self.archive, source_tree(**{
            hc.ENGINE_FILE: (REPO / hc.ENGINE_FILE).read_bytes() + b"# v2\n"}))
        self.assertEqual(self.update(), 0, self.out)
        ran = {Path(c[2]).name for c in self.run_fake.calls if c[0] != "sudo"}
        self.assertEqual(ran, {"engine.py", "ime.py"})
        self.assertFalse((self.dest / "install.sh").exists())
        self.assertFalse((self.dest / "README.md").exists())
        self.assertFalse((self.dest / "data/sources").exists())


class TestFailuresAndRollback(UpdaterTestCase):
    def setUp(self):
        super().setUp()
        self.new_engine = (REPO / hc.ENGINE_FILE).read_bytes() + b"# v2\n"
        make_archive(self.archive, source_tree(**{
            hc.ENGINE_FILE: self.new_engine,
            "data/json/words.json": dumps({"nihao": ["你好", "新"]})}))
        self.before = snapshot(self.dest)

    def assert_restored(self):
        self.assertEqual(snapshot(self.dest), self.before)
        self.assertEqual(self.manifest()["source"]["commit"], OLD)

    def test_failed_self_check_of_new_version(self):
        self.run_fake.fail = lambda argv: "/update-" in argv[2]
        self.assertEqual(self.update(), 1)
        self.assertIn("did not pass its self-check", self.out)
        self.assertIn("Nothing was changed", self.out)
        self.assert_restored()

    def test_failed_verification_after_install_rolls_back(self):
        self.run_fake.fail = lambda argv: (argv[2] == str(self.dest / hc.ENGINE_FILE)
                                           and (self.dest / hc.ENGINE_FILE).read_bytes()
                                           == self.new_engine)
        self.assertEqual(self.update(), 1)
        self.assertRegex(self.out, r"x Verifying installation")
        self.assertIn("previous version was restored and still works", self.out)
        self.assert_restored()

    def test_interruption_during_install_rolls_back(self):
        real_copy = updater.copy_atomic
        calls = {"n": 0}

        def flaky_copy(src, dst, mode):
            calls["n"] += 1
            if calls["n"] == 2:
                raise KeyboardInterrupt
            return real_copy(src, dst, mode)
        with mock.patch.object(updater, "copy_atomic", side_effect=flaky_copy):
            self.assertEqual(self.update(), 1)
        self.assertIn("Interrupted", self.out)
        self.assert_restored()

    def test_disk_full_during_install_rolls_back(self):
        real_copy = updater.copy_atomic
        calls = {"n": 0}

        def full_disk(src, dst, mode):
            calls["n"] += 1
            if calls["n"] == 2:
                raise OSError(28, "No space left on device")
            return real_copy(src, dst, mode)
        with mock.patch.object(updater, "copy_atomic", side_effect=full_disk):
            self.assertEqual(self.update(), 1)
        self.assertIn("disk became full", self.out)
        self.assert_restored()

    def test_killed_update_is_recovered_on_next_run(self):
        # Simulate a process killed after the backup and one replacement.
        backup = self.dest / ".update-backup"
        (backup / "src/ibus_engine").mkdir(parents=True)
        shutil.copy2(self.dest / hc.ENGINE_FILE, backup / hc.ENGINE_FILE)
        shutil.copy2(self.dest / "install-manifest.json", backup / "install-manifest.json")
        updater.write_json(self.dest / ".update-journal.json",
                           {"replaced": [hc.ENGINE_FILE], "added": ["src/helpers.py"]})
        (self.dest / hc.ENGINE_FILE).write_bytes(b"half written")
        (self.dest / "src/helpers.py").write_text("x")
        self.github.commit = OLD
        self.assertEqual(self.update(), 0)
        self.assertIn("previous update was interrupted", self.out)
        self.assert_restored()

    def test_not_enough_disk_space(self):
        with mock.patch.object(updater.shutil, "disk_usage",
                               return_value=SimpleNamespace(free=1024)):
            self.assertEqual(self.update(), 1)
        self.assertIn("Not enough free disk space", self.out)
        self.assert_restored()

    def test_install_folder_not_writable(self):
        real_access = os.access
        with mock.patch.object(updater.os, "access",
                               side_effect=lambda p, m: False if Path(p) == self.dest
                               else real_access(p, m)):
            self.assertEqual(self.update(), 1)
        self.assertIn("not writable", self.out)
        self.assert_restored()

    def test_sudo_failure_rolls_back_files(self):
        template = (REPO / hc.TEMPLATE_FILE).read_text(encoding="utf-8").replace(
            "<rank>0</rank>", "<rank>2</rank>")
        make_archive(self.archive, source_tree(**{hc.TEMPLATE_FILE: template.encode(),
                                                  hc.ENGINE_FILE: self.new_engine}))
        self.run_fake.sudo_copies = False
        self.assertEqual(self.update(answers=["y", "y"]), 1)
        self.assertIn("could not be updated", self.out)
        self.assert_restored()

    def test_user_edited_files_are_preserved(self):
        edited = self.dest / "data/json/words.json"
        edited.write_text('{"mine": ["我的"]}', encoding="utf-8")
        before = snapshot(self.dest)
        self.assertEqual(self.update(), 1)
        self.assertIn("You edited these installed files", self.out)
        self.assertEqual(snapshot(self.dest), before)

    def test_concurrent_update_is_refused(self):
        import fcntl
        state = self.home / ".local/state/linux-hantype"
        state.mkdir(parents=True)
        with open(state / "update.lock", "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.assertEqual(self.update(), 1)
        self.assertIn("Another update is already running", self.out)
        self.assert_restored()


class TestRealSelfCheck(UpdaterTestCase):
    """Runs the real engine --check (stub gi bindings, fixture dictionaries)."""

    def setUp(self):
        super().setUp()
        stubs = self.tmp / "stubs" / "gi"
        stubs.mkdir(parents=True)
        (stubs / "__init__.py").write_text("def require_version(*a):\n    pass\n")
        (stubs / "repository.py").write_text(
            "class _E:\n    def __init__(self, **k):\n        pass\n"
            "class IBus:\n    Engine = _E\nclass GLib:\n    pass\n")
        python = self.tmp / "python-with-stub-gi"
        python.write_text(f"#!/bin/sh\nPYTHONPATH={stubs.parent} exec {sys.executable} \"$@\"\n")
        python.chmod(0o755)
        manifest = self.manifest()
        manifest["python"] = str(python)
        updater.write_json(self.dest / "install-manifest.json", manifest)
        self.run_fake = subprocess.run

    def test_real_update_passes_engine_check(self):
        make_archive(self.archive, source_tree(**{
            hc.ENGINE_FILE: (REPO / hc.ENGINE_FILE).read_bytes() + b"# v2\n"}))
        self.assertEqual(self.update(), 0, self.out)
        self.assertIn("self-check passed", self.out)

    def test_real_broken_new_version_is_not_installed(self):
        before = snapshot(self.dest)
        broken = (REPO / "src/pn_engine.py").read_bytes() + b"\nraise RuntimeError('bad')\n"
        make_archive(self.archive, source_tree(**{"src/pn_engine.py": broken}))
        self.assertEqual(self.update(), 1)
        self.assertIn("RuntimeError: bad", self.out)
        self.assertEqual(snapshot(self.dest), before)


class TestInstallerCompatibility(unittest.TestCase):
    """install.sh -> ime update -> uninstall.sh, all in a fake home."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="hantype-compat-"))
        self.addCleanup(shutil.rmtree, self.tmp)
        self.repo = self.tmp / "clone"
        for rel in FILES["code"] + [hc.TEMPLATE_FILE, hc.FILES_LIST]:
            (self.repo / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(REPO / rel, self.repo / rel)
        for rel, data in DICTS.items():
            (self.repo / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.repo / rel).write_bytes(dumps(data))
        git = self.repo / ".git"
        (git / "refs/heads").mkdir(parents=True)
        (git / "HEAD").write_text("ref: refs/heads/main\n")
        (git / "refs/heads/main").write_text(OLD + "\n")
        self.home = self.tmp / "home"
        (self.home / ".local/bin").mkdir(parents=True)
        self.component_dir = self.tmp / "component"
        self.component_dir.mkdir()
        env = {"HOME": str(self.home), "SHELL": "/bin/bash",
               "PATH": f"{self.home}/.local/bin:/usr/bin:/bin"}
        for patcher in (
            mock.patch.object(hc, "REPO_ROOT", self.repo),
            mock.patch.object(hc, "running_as_root", return_value=False),
            mock.patch.object(hc, "read_os_release", return_value={"ID": "arch"}),
            mock.patch.object(install, "check_dependencies", return_value={
                "python": True, "ibus": True, "python-ibus": True, "orjson": True}),
            mock.patch.object(install, "process_running", return_value=False),
            mock.patch.dict(os.environ, env, clear=True),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_install_update_uninstall(self):
        fake = FakeRun()
        out = io.StringIO()
        code = install.main(["--component-dir", str(self.component_dir), "--python",
                             "/usr/bin/python3"], input_fn=lambda q: "n", interactive=True,
                            run=fake, progress=install.Progress(out))
        self.assertEqual(code, 0, out.getvalue())
        dest = self.home / ".local" / "share" / "linux-hantype"
        manifest = json.loads((dest / hc.MANIFEST_NAME).read_text())
        self.assertEqual(manifest["source"],
                         {"repository": "feove/Linux-Hantype", "branch": "main",
                          "commit": OLD, "method": "install.sh"})
        self.assertTrue((dest / "src/updater.py").is_file())
        clone_before = snapshot(self.repo)

        files = dict(FILES, code=FILES["code"] + ["src/helpers.py"])
        archive = make_archive(self.tmp / "a.tar.gz", source_tree(**{
            "src/helpers.py": b"X = 1\n", "packaging/files.json": dumps(files),
            hc.ENGINE_FILE: (REPO / hc.ENGINE_FILE).read_bytes() + b"# v2\n"}))
        tool = updater.Updater(install_dir=dest, http=FakeGitHub(archive), run=FakeRun(),
                               input_fn=lambda q: "y", interactive=True, environ=os.environ,
                               progress=updater.termui.Display(io.StringIO()),
                               engine_pids=lambda: [], sleep=lambda s: None)
        self.assertEqual(tool.main(), 0)
        self.assertTrue(hc.is_our_wrapper(self.home / ".local/bin/ime"))
        self.assertEqual(snapshot(self.repo), clone_before)        # the clone is untouched

        # Leftovers of an interrupted update are cleaned up by the uninstaller too.
        (dest / ".update-backup").mkdir()
        (dest / ".update-backup" / "x").write_text("x")
        with contextlib.redirect_stdout(io.StringIO()):
            code = uninstall.main(["--component-dir", str(self.component_dir)],
                                  interactive=False, switch_off=None)
        self.assertEqual(code, 0)
        self.assertFalse(dest.exists())
        self.assertFalse((self.home / ".local/bin/ime").exists())
        self.assertFalse((self.component_dir / hc.COMPONENT_FILENAME).exists())

    def test_git_head_reading(self):
        self.assertEqual(hc.git_head(self.repo), (OLD, "main"))
        (self.repo / ".git/refs/heads/main").unlink()
        (self.repo / ".git/packed-refs").write_text(f"# pack-refs\n{NEW} refs/heads/main\n")
        self.assertEqual(hc.git_head(self.repo), (NEW, "main"))
        (self.repo / ".git/HEAD").write_text(OLD + "\n")
        self.assertEqual(hc.git_head(self.repo), (OLD, None))
        self.assertEqual(hc.git_head(self.tmp), (None, None))


class TestCustomDestinationAndProgress(UpdaterTestCase):
    def test_update_in_a_custom_install_folder(self):
        custom = self.tmp / "opt" / "my hantype"           # --dest, with a space
        shutil.rmtree(self.dest)
        self.dest = custom
        self.make_installed()                               # as install.sh --dest would
        make_archive(self.archive, source_tree(**{
            hc.ENGINE_FILE: (REPO / hc.ENGINE_FILE).read_bytes() + b"# v2\n"}))
        self.assertEqual(self.update(), 0, self.out)
        self.assertIn(b"# v2", (custom / hc.ENGINE_FILE).read_bytes())
        self.assertEqual(self.run_fake.checks()[-1][2], str(custom / hc.ENGINE_FILE))
        self.assertFalse((self.home / ".local/share/linux-hantype").exists())

    def test_download_progress_is_real(self):
        class Tty(io.StringIO):
            encoding = "utf-8"

            def isatty(self):
                return True
        steps = []

        class SlowGitHub(FakeGitHub):
            def download(inner, commit, target, on_progress=None):
                size = self.archive.stat().st_size
                for part in (0.25, 0.5, 1.0):
                    on_progress(int(size * part), size)
                    steps.append(part)
                shutil.copy(self.archive, target)
                return size
        self.github = SlowGitHub(self.archive)
        out = Tty()
        tool = updater.Updater(install_dir=self.dest, http=self.github, run=self.run_fake,
                               input_fn=lambda q: "y", interactive=True, environ=self.env,
                               progress=updater.termui.Display(out, environ={"TERM": "xterm",
                                                                             "NO_COLOR": "1"}),
                               engine_pids=lambda: [], sleep=lambda s: None)
        with mock.patch.object(updater.termui.time, "monotonic",
                               side_effect=lambda c=iter(range(0, 10**6, 1)): next(c)):
            self.assertEqual(tool.main(), 0)
        frames = [f for f in re.split(r"\r\033\[K|\n", out.getvalue())
                  if "Downloading files" in f]
        seen = [int(re.search(r"(\d+)%", f).group(1)) for f in frames]
        self.assertEqual(seen, sorted(seen))                  # never goes backwards
        self.assertTrue([p for p in seen if 0 < p < 100])     # shown while downloading
        self.assertEqual(seen[-1], 100)
        self.assertTrue(any("MB of" in f for f in frames))


class TestImeCli(unittest.TestCase):
    def test_update_options(self):
        spec = importlib.util.spec_from_file_location("hantype_ime_cli", REPO / "src/ime.py")
        ime = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(ime)
        with mock.patch.dict(sys.modules), mock.patch("sys.stderr", io.StringIO()):
            self.assertEqual(ime.main(["update", "--bogus"]), 2)
            self.assertEqual(ime.main(["upgrade", "--bogus"]), 2)
        with mock.patch("sys.stdout", io.StringIO()) as out:
            self.assertEqual(ime.main(["help"]), 0)
        self.assertIn("ime update --check", out.getvalue())
        self.assertIn("ime upgrade", out.getvalue())

    def test_upgrade_is_the_same_operation_as_update(self):
        spec = importlib.util.spec_from_file_location("hantype_ime_alias", REPO / "src/ime.py")
        ime = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(ime)
        calls = []
        fake = SimpleNamespace(run=lambda argv, ibus=None: calls.append(list(argv)) or 0)
        with mock.patch.dict(sys.modules, {"updater": fake}):
            self.assertEqual(ime.main(["update"]), 0)
            self.assertEqual(ime.main(["upgrade"]), 0)
            self.assertEqual(ime.main(["upgrade", "--check"]), 0)
        self.assertEqual(calls, [[], [], ["--check"]])


if __name__ == "__main__":
    unittest.main(verbosity=2)
