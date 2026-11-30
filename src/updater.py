"""`ime update`: update the installed Linux-Hantype from GitHub.

Source: the `main` branch of https://github.com/feove/Linux-Hantype, nothing
else. The flow is a small transaction:

  1. read the installed commit from install-manifest.json
  2. ask the GitHub API for the latest commit on main
  3. download the source archive of exactly that commit (HTTPS, no Git needed)
  4. read only the needed files from it, rejecting unsafe paths and links
  5. validate them and run the new engine's self-check in a staging folder
  6. back up the files that change, install, run the self-check again
  7. restore the backup if anything fails (also after an interruption)

Only the installed copy is changed; a Git working copy is never touched.
Nothing downloaded is executed except the new engine's --check self-test.
Standard library only, no XML parser needed.
"""

from __future__ import annotations

import errno
import fcntl
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath


def _load_termui():
    """termui.py sits next to this file (installed copy or source checkout)."""
    try:
        import termui
        return termui
    except ImportError:
        import importlib.util
        path = Path(__file__).resolve().parent / "termui.py"
        spec = importlib.util.spec_from_file_location("termui", path)
        module = importlib.util.module_from_spec(spec)
        sys.modules["termui"] = module
        spec.loader.exec_module(module)
        return module


termui = _load_termui()

REPOSITORY = "feove/Linux-Hantype"
BRANCH = "main"
API_URL = f"https://api.github.com/repos/{REPOSITORY}/commits/{BRANCH}"
ARCHIVE_URL = "https://codeload.github.com/" + REPOSITORY + "/tar.gz/{commit}"
ALLOWED_HOSTS = frozenset({"api.github.com", "codeload.github.com", "github.com"})
USER_AGENT = "Linux-Hantype-updater"

INSTALL_DIR = Path(__file__).resolve().parents[1]
MANIFEST = "install-manifest.json"
JOURNAL = ".update-journal.json"
BACKUP = ".update-backup"
ENGINE_FILE = "src/ibus_engine/engine.py"
IME_FILE = "src/ime.py"
STAGED_COMPONENT = "ibus/linux-hantype.xml"
COMPONENT_NAME = "org.freedesktop.IBus.Hantype"
ENGINE_NAME = "hantype"
EXEC_PLACEHOLDER = "@HANTYPE_EXEC@"

MAX_ARCHIVE_BYTES = 300 * 1024 * 1024
MAX_FILE_BYTES = 200 * 1024 * 1024
SPACE_MARGIN = 20 * 1024 * 1024
CHECK_TIMEOUT = 600

# Used when the downloaded version has no packaging/files.json (older commits).
DEFAULT_FILES = {
    "code": ["src/data_manager.py", "src/pn_engine.py", "src/sources.py",
             "src/ibus_engine/engine.py", "src/ime.py"],
    "data": ["data/json/characters.json", "data/json/bigrams.json", "data/json/words.json"],
    "executable": ["src/ibus_engine/engine.py", "src/ime.py"],
    "component_template": "packaging/ibus/hantype.xml",
}
REQUIRED_FILES = {ENGINE_FILE, IME_FILE}
_SHA = re.compile(r"[0-9a-f]{40}")
_SAFE_REL = re.compile(r"(src|data)/[A-Za-z0-9_./-]+")


class UpdateError(Exception):
    """A failure shown to the user: short label for the progress line, then text."""

    def __init__(self, short: str, message: str):
        super().__init__(message)
        self.short, self.message = short, message


# --------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------

def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def write_json(path: Path, data: dict) -> None:
    tmp = path.with_name("." + path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.chmod(tmp, 0o644)
    os.replace(tmp, path)


def copy_atomic(src: Path, dst: Path, mode: int) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name("." + dst.name + ".hantype-tmp")
    shutil.copyfile(src, tmp)
    os.chmod(tmp, mode)
    os.replace(tmp, dst)


def xml_escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def state_dir(environ) -> Path:
    base = environ.get("XDG_STATE_HOME", "")
    if not (base and os.path.isabs(base)):
        base = os.path.join(environ.get("HOME") or str(Path.home()), ".local", "state")
    return Path(base) / "linux-hantype"


def ensure_space(path: Path, needed: int) -> None:
    free = shutil.disk_usage(path).free
    if free < needed + SPACE_MARGIN:
        raise UpdateError("not enough disk space",
                          f"Not enough free disk space in {path}: about "
                          f"{(needed + SPACE_MARGIN) // 1048576} MB needed, "
                          f"{free // 1048576} MB free.")


def os_error(exc: OSError, what: str) -> UpdateError:
    if exc.errno == errno.ENOSPC:
        return UpdateError("disk full", f"The disk became full while {what}.")
    if exc.errno in (errno.EACCES, errno.EPERM, errno.EROFS):
        return UpdateError("permission denied", f"Permission denied while {what}: {exc}")
    return UpdateError("file error", f"File error while {what}: {exc}")


def display_path(path, environ=None) -> str:
    """Show the home folder as ~ (keeps usernames out of screenshots)."""
    environ = os.environ if environ is None else environ
    text, home = str(path), (environ.get("HOME") or "").rstrip("/")
    if home and (text == home or text.startswith(home + "/")):
        return "~" + text[len(home):]
    return text


def shell_path(path, environ=None) -> str:
    """A path for a command shown to the user: ~ for home, quoted if needed."""
    import shlex
    text = display_path(path, environ)
    if text.startswith("~/"):
        return "~/" + shlex.quote(text[2:])
    return shlex.quote(text)


def short(commit: str | None) -> str:
    return commit[:7] if commit else "unknown"


# --------------------------------------------------------------------------
# HTTPS (GitHub only)
# --------------------------------------------------------------------------

class _GitHubOnlyRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        parsed = urllib.parse.urlparse(newurl)
        if parsed.scheme != "https" or parsed.hostname not in ALLOWED_HOSTS:
            raise UpdateError("unexpected redirect",
                              f"GitHub redirected to an unexpected address ({newurl}).")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class Http:
    """Fetches the two GitHub addresses the updater needs, with clear errors."""

    def __init__(self, opener=None, timeout=30):
        self.opener = opener or urllib.request.build_opener(_GitHubOnlyRedirects())
        self.timeout = timeout

    def _open(self, url: str, accept: str):
        parsed = urllib.parse.urlparse(url)
        if parsed.scheme != "https" or parsed.hostname not in ALLOWED_HOSTS:
            raise UpdateError("refused address", f"Refusing to download from {url}.")
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT,
                                                       "Accept": accept})
        try:
            return self.opener.open(request, timeout=self.timeout)
        except urllib.error.HTTPError as exc:
            raise self._http_error(exc) from None
        except urllib.error.URLError as exc:
            reason = getattr(exc, "reason", exc)
            if "CERTIFICATE" in str(reason).upper() or "SSL" in type(reason).__name__.upper():
                raise UpdateError("secure connection failed",
                                  f"The secure connection to GitHub failed: {reason}") from None
            raise UpdateError("no connection",
                              "Cannot reach GitHub. Check your internet connection and "
                              f"try again. ({reason})") from None
        except (TimeoutError, OSError) as exc:
            raise UpdateError("no connection",
                              f"Cannot reach GitHub (the connection failed: {exc}).") from None

    @staticmethod
    def _http_error(exc) -> UpdateError:
        code = exc.code
        headers = exc.headers or {}
        if code == 404:
            return UpdateError("not found",
                               f"GitHub reports that {REPOSITORY} or its '{BRANCH}' branch "
                               "does not exist or is not public.")
        if code in (403, 429) and str(headers.get("X-RateLimit-Remaining", "")) == "0":
            reset = headers.get("X-RateLimit-Reset")
            when = ""
            if reset and str(reset).isdigit():
                when = " after " + datetime.fromtimestamp(int(reset)).strftime("%H:%M")
            return UpdateError("rate limited",
                               f"GitHub's request limit for your network was reached. "
                               f"Try again{when}.")
        if code in (401, 403):
            return UpdateError("access denied",
                               f"GitHub refused access to {REPOSITORY} (HTTP {code}). "
                               "The repository may be private.")
        return UpdateError(f"GitHub error {code}",
                           f"GitHub returned an error (HTTP {code}). Try again later.")

    def latest_commit(self) -> dict:
        with self._open(API_URL, "application/vnd.github+json") as response:
            raw = response.read(10 * 1024 * 1024 + 1)
        try:
            data = json.loads(raw)
            commit = data["sha"]
            info = data.get("commit") or {}
            date = ((info.get("committer") or {}).get("date") or "")[:10]
            lines = (info.get("message") or "").splitlines()
            message = lines[0][:72] if lines else ""
        except (ValueError, KeyError, TypeError, AttributeError):
            raise UpdateError("unexpected answer",
                              "GitHub sent an answer the updater does not understand.") from None
        if not isinstance(commit, str) or not _SHA.fullmatch(commit):
            raise UpdateError("unexpected answer", "GitHub sent an invalid commit id.")
        return {"commit": commit, "date": date, "message": message}

    def download(self, commit: str, target: Path, on_progress=None) -> int:
        url = ARCHIVE_URL.format(commit=commit)
        with self._open(url, "application/octet-stream") as response:
            length = response.headers.get("Content-Length")
            expected = int(length) if length and length.isdigit() else None
            if expected and expected > MAX_ARCHIVE_BYTES:
                raise UpdateError("download too large",
                                  f"The update archive is unexpectedly large ({expected} bytes).")
            if expected:
                ensure_space(target.parent, expected)
            received = 0
            try:
                with open(target, "wb") as handle:
                    while True:
                        try:
                            block = response.read(256 * 1024)
                        except (OSError, TimeoutError) as exc:
                            raise UpdateError("download interrupted",
                                              f"The download was interrupted ({exc}).") from None
                        if not block:
                            break
                        received += len(block)
                        if received > MAX_ARCHIVE_BYTES:
                            raise UpdateError("download too large",
                                              "The update archive is unexpectedly large.")
                        handle.write(block)
                        if on_progress:
                            on_progress(received, expected)
            except OSError as exc:
                raise os_error(exc, "saving the download") from None
        if expected is not None and received != expected:
            raise UpdateError("download interrupted",
                              f"The download was interrupted ({received} of {expected} bytes).")
        return received


# --------------------------------------------------------------------------
# Archive reading (no extraction of anything we did not ask for)
# --------------------------------------------------------------------------

def safe_member_path(name: str) -> PurePosixPath:
    """Reject absolute paths and anything that could leave the archive root."""
    path = PurePosixPath(name)
    if (not name or name.startswith("/") or "\\" in name or "\0" in name
            or ".." in path.parts or path.is_absolute()):
        raise UpdateError("unsafe archive",
                          f"The downloaded archive contains an unsafe path ({name!r}).")
    return path


def validate_list(files: dict) -> dict:
    try:
        code, data, executable = list(files["code"]), list(files["data"]), list(files["executable"])
        template = files.get("component_template", DEFAULT_FILES["component_template"])
    except (KeyError, TypeError):
        raise UpdateError("invalid file list", "packaging/files.json is not valid.") from None
    for rel in code + data + executable:
        if (not isinstance(rel, str) or not _SAFE_REL.fullmatch(rel)
                or ".." in rel.split("/") or "//" in rel):
            raise UpdateError("invalid file list", f"Unsafe entry in packaging/files.json: {rel!r}")
    if not REQUIRED_FILES <= set(code):
        raise UpdateError("invalid file list", "The new version lacks the engine or ime files.")
    if template != DEFAULT_FILES["component_template"]:
        raise UpdateError("invalid file list", "Unexpected component template path.")
    return {"code": code, "data": data, "executable": set(executable),
            "component_template": template}


def read_archive(archive: Path, staging: Path) -> tuple[dict, str]:
    """Copy the needed files from the archive into staging.

    Returns (file list, component template text). Every member path is
    checked; links, devices and paths escaping the archive root are refused.
    """
    try:
        tar = tarfile.open(archive, mode="r:gz")
    except (tarfile.TarError, OSError, EOFError) as exc:
        raise UpdateError("damaged download",
                          f"The downloaded archive cannot be opened ({exc}).") from None
    with tar:
        try:
            members = tar.getmembers()
        except (tarfile.TarError, OSError, EOFError) as exc:
            raise UpdateError("damaged download",
                              f"The downloaded archive is incomplete or damaged ({exc}).") from None
        if not members:
            raise UpdateError("damaged download", "The downloaded archive is empty.")
        roots = set()
        by_rel = {}
        for member in members:
            if member.name in ("pax_global_header",) and member.type in (
                    tarfile.XGLTYPE, tarfile.XHDTYPE):
                continue
            path = safe_member_path(member.name)
            roots.add(path.parts[0])
            if not (member.isfile() or member.isdir()):
                raise UpdateError("unsafe archive",
                                  f"The downloaded archive contains a link or special file "
                                  f"({member.name!r}).")
            if len(path.parts) > 1 and member.isfile():
                by_rel["/".join(path.parts[1:])] = member
        if len(roots) != 1:
            raise UpdateError("unexpected archive", "The downloaded archive has an unexpected layout.")

        def read_text(rel: str) -> str | None:
            member = by_rel.get(rel)
            if member is None:
                return None
            if member.size > MAX_FILE_BYTES:
                raise UpdateError("unexpected archive", f"{rel} is unexpectedly large.")
            return tar.extractfile(member).read().decode("utf-8")

        try:
            raw_list = read_text("packaging/files.json")
            files = validate_list(json.loads(raw_list) if raw_list else DEFAULT_FILES)
            template = read_text(files["component_template"])
        except (ValueError, UnicodeDecodeError):
            raise UpdateError("invalid files", "packaging/files.json is not valid.") from None
        except (tarfile.TarError, OSError, EOFError) as exc:
            raise UpdateError("damaged download", f"The archive is damaged ({exc}).") from None
        if template is None:
            raise UpdateError("incomplete download",
                              f"The download lacks {files['component_template']}.")

        missing = [rel for rel in files["code"] + files["data"] if rel not in by_rel]
        if missing:
            raise UpdateError("incomplete download",
                              "The downloaded version is missing: " + ", ".join(missing))
        total = sum(by_rel[rel].size for rel in files["code"] + files["data"])
        ensure_space(staging, total)
        for rel in files["code"] + files["data"]:
            member = by_rel[rel]
            if member.size > MAX_FILE_BYTES:
                raise UpdateError("unexpected archive", f"{rel} is unexpectedly large.")
            target = staging / rel
            if staging.resolve() not in target.resolve().parents:
                raise UpdateError("unsafe archive", f"Unsafe path {rel!r}.")
            target.parent.mkdir(parents=True, exist_ok=True)
            try:
                source = tar.extractfile(member)
                with open(target, "wb") as handle:
                    shutil.copyfileobj(source, handle, 1 << 20)
            except (tarfile.TarError, EOFError, OSError) as exc:
                if isinstance(exc, OSError) and exc.errno in (errno.ENOSPC, errno.EACCES):
                    raise os_error(exc, "unpacking the update") from None
                raise UpdateError("damaged download",
                                  f"The archive is incomplete or damaged ({exc}).") from None
            if target.stat().st_size != member.size:
                raise UpdateError("damaged download", f"{rel} is incomplete in the archive.")
    return files, template


def validate_files(staging: Path, files: dict, template: str, unchanged_data: set) -> None:
    for rel in files["code"]:
        if rel.endswith(".py"):
            try:
                source = (staging / rel).read_text(encoding="utf-8")
                compile(source, rel, "exec")       # syntax check only, nothing runs
            except (SyntaxError, ValueError, UnicodeDecodeError) as exc:
                raise UpdateError("invalid files", f"{rel} in the update is not valid: {exc}")
    for rel in files["data"]:
        if rel in unchanged_data or not rel.endswith(".json"):
            continue
        try:
            with open(staging / rel, "rb") as handle:
                data = json.load(handle)
        except (ValueError, UnicodeDecodeError) as exc:
            raise UpdateError("invalid dictionary", f"The new {rel} is not valid JSON: {exc}")
        if not isinstance(data, dict) or not data:
            raise UpdateError("invalid dictionary", f"The new {rel} is empty or malformed.")
        del data
    if template.count(EXEC_PLACEHOLDER) != 1:
        raise UpdateError("invalid files", "The new IBus component template is not valid.")
    if (f"<name>{COMPONENT_NAME}</name>" not in template
            or f"<name>{ENGINE_NAME}</name>" not in template):
        raise UpdateError("registration changed",
                          "This version changes the IBus engine name; run ./install.sh from a "
                          "fresh clone instead of ime update.")


# --------------------------------------------------------------------------
# The update transaction
# --------------------------------------------------------------------------

class Updater:
    def __init__(self, install_dir=INSTALL_DIR, http=None, run=subprocess.run, input_fn=input,
                 interactive=None, environ=None, progress=None, ibus=None,
                 engine_pids=None, kill=os.kill, sleep=time.sleep):
        self.dest = Path(install_dir)
        self.http = http or Http()
        self.run = run
        self.input_fn = input_fn
        self.interactive = sys.stdin.isatty() if interactive is None else interactive
        self.environ = os.environ if environ is None else environ
        self.ui = progress or termui.Display()
        self.ibus = ibus
        self.engine_pids = engine_pids or self._engine_pids
        self.kill = kill
        self.sleep = sleep
        self.state = state_dir(self.environ)
        self.backup = self.dest / BACKUP
        self.journal = self.dest / JOURNAL

    # --------------------------------------------------------------- helpers
    def ask(self, question: str) -> bool:
        if not self.interactive:
            return False
        return self.ui.ask(question, self.input_fn)

    def step(self, title: str, func, *args):
        stage = self.ui.stage(title)
        status, detail, value = func(stage, *args)
        if status == "warn":
            stage.warn(detail)
        else:
            stage.done(detail)
        return value

    def self_check(self, root: Path, python: str) -> str | None:
        """Run the engine's --check in root; None if it passed, else the error."""
        try:
            result = self.run([python, "-B", str(root / ENGINE_FILE), "--check"],
                              capture_output=True, text=True, timeout=CHECK_TIMEOUT)
        except (OSError, subprocess.SubprocessError) as exc:
            return str(exc)
        if result.returncode != 0:
            return ((result.stderr or "") + (result.stdout or "")).strip() or "self-check failed"
        try:
            result = self.run([python, "-B", str(root / IME_FILE), "help"],
                              capture_output=True, text=True, timeout=60)
        except (OSError, subprocess.SubprocessError) as exc:
            return str(exc)
        if result.returncode != 0:
            return "the ime command does not start: " + (result.stderr or "").strip()
        return None

    def indent(self, text: str) -> str:
        """Indent an error message; show the home folder as ~."""
        home = (self.environ.get("HOME") or "").rstrip("/")
        lines = text.splitlines()
        if home:
            lines = [line.replace(home + "/", "~/") for line in lines]
        return "\n".join("  " + line for line in lines)

    def load_manifest(self) -> dict:
        path = self.dest / MANIFEST
        if (self.dest / ".git").exists():
            raise UpdateError("source folder",
                              f"{self.dest} is a Git working copy. ime update only updates the "
                              "installed copy; use 'git pull' for a development checkout.")
        try:
            manifest = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            raise UpdateError("not installed",
                              f"No installation found in {self.dest} (no {MANIFEST}). "
                              "Install Linux-Hantype with ./install.sh first.") from None
        except (OSError, ValueError) as exc:
            raise UpdateError("unreadable manifest", f"Cannot read {path}: {exc}") from None
        if not isinstance(manifest.get("files"), dict) or not manifest.get("exec"):
            raise UpdateError("unreadable manifest", f"{path} is incomplete.")
        if not os.access(self.dest, os.W_OK | os.X_OK):
            raise UpdateError("permission denied", f"{self.dest} is not writable by you.")
        return manifest

    # ------------------------------------------------------ recovery / lock
    def recover_interrupted(self) -> bool:
        """Finish rolling back an update that was interrupted mid-way."""
        if not self.journal.exists():
            if self.backup.is_dir():
                # Interrupted before anything was replaced: the copies are stale.
                self.discard_backup()
            return False
        try:
            journal = json.loads(self.journal.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            journal = {"replaced": [], "added": []}
        self.restore(journal)
        return True

    def restore(self, journal: dict) -> None:
        for rel in journal.get("replaced", []):
            saved = self.backup / rel
            if saved.is_file():
                copy_atomic(saved, self.dest / rel, saved.stat().st_mode & 0o777)
        for rel in journal.get("added", []):
            try:
                (self.dest / rel).unlink()
            except FileNotFoundError:
                pass
        saved_manifest = self.backup / MANIFEST
        if saved_manifest.is_file():
            copy_atomic(saved_manifest, self.dest / MANIFEST, 0o644)
        self.discard_backup()

    def discard_backup(self) -> None:
        if self.backup.is_dir() and self.backup.parent == self.dest:
            shutil.rmtree(self.backup)          # our own folder, fixed name
        try:
            self.journal.unlink()
        except FileNotFoundError:
            pass

    # ----------------------------------------------------------------- steps
    def check_installed(self, st):
        self.manifest = self.load_manifest()
        source = self.manifest.get("source") or {}
        self.installed = source.get("commit") if _SHA.fullmatch(str(source.get("commit"))) else None
        if self.installed:
            return "ok", short(self.installed), None
        return "warn", "unknown (no version recorded)", None

    def check_remote(self, st):
        st.busy("api.github.com")
        self.remote = self.http.latest_commit()
        return "ok", f"{short(self.remote['commit'])} ({self.remote['date']})", None

    def download(self, st, tmp: Path):
        archive = tmp / "update.tar.gz"
        size_mb = lambda n: f"{n / 1048576:.1f} MB"  # noqa: E731

        def progress(received, expected):
            if expected:
                st.progress(received / expected, f"{size_mb(received)} of {size_mb(expected)}")
            else:                                  # size unknown: no invented percentage
                st.busy(size_mb(received))
        try:
            received = self.http.download(self.remote["commit"], archive, progress)
        except OSError as exc:
            raise os_error(exc, "downloading") from None
        return "ok", size_mb(received), archive

    def verify_files(self, st, archive: Path, tmp: Path):
        staging = tmp / "app"
        staging.mkdir()
        st.progress(0.0, "reading archive")
        try:
            files, template = read_archive(archive, staging)
        except OSError as exc:
            raise os_error(exc, "unpacking the update") from None
        try:
            archive.unlink()                      # free the space early
        except OSError:
            pass
        new_list = files["code"] + files["data"]
        st.progress(0.3, "validating files")
        unchanged_data = {rel for rel in files["data"]
                          if (self.dest / rel).is_file()
                          and sha256_file(self.dest / rel) == sha256_file(staging / rel)}
        validate_files(staging, files, template, unchanged_data)

        # Staging must hold a complete application for the self-check:
        # unchanged dictionaries are linked to the installed ones.
        for rel in unchanged_data:
            (staging / rel).unlink()
            os.symlink(self.dest / rel, staging / rel)
        component = template.replace(EXEC_PLACEHOLDER, xml_escape(self.manifest["exec"]))
        (staging / STAGED_COMPONENT).parent.mkdir(parents=True, exist_ok=True)
        (staging / STAGED_COMPONENT).write_text(component, encoding="utf-8")

        python = self.manifest.get("python") or "/usr/bin/python3"
        st.progress(0.5)
        st.busy("self-check of the new version")
        error = self.self_check(staging, python)
        st.idle()
        if error:
            raise UpdateError("new version failed its self-check",
                              "The new version did not pass its self-check, so it was not "
                              "installed:\n" + self.indent(error))

        # What actually changes, and whether the user edited any of it.
        st.progress(0.9, "comparing with the installed copy")
        old_files = self.manifest["files"]
        changed, added, modified = [], [], []
        for rel in new_list + [STAGED_COMPONENT]:
            target = self.dest / rel
            if rel in unchanged_data:
                continue
            new_hash = sha256_file(staging / rel)
            if not target.exists():
                added.append(rel)
            elif sha256_file(target) != new_hash:
                if rel in old_files and sha256_file(target) != old_files[rel]:
                    modified.append(rel)
                changed.append(rel)
        if modified:
            raise UpdateError("files edited locally",
                              "You edited these installed files, so they were not replaced:\n  "
                              + "\n  ".join(display_path(self.dest / r, self.environ) for r in modified)
                              + "\nMove them elsewhere (or undo your edits), then run "
                                "ime update again.")
        self.plan = {"staging": staging, "files": files, "changed": changed, "added": added,
                     "hashes": {rel: sha256_file(staging / rel) if rel not in unchanged_data
                                else sha256_file(self.dest / rel)
                                for rel in new_list + [STAGED_COMPONENT]}}
        system = self.manifest.get("component")
        self.plan["component_update"] = bool(
            system and Path(system).exists()
            and sha256_file(Path(system)) != self.plan["hashes"][STAGED_COMPONENT])
        count = len(changed) + len(added)
        return "ok", f"{count} file{'s' if count != 1 else ''} to update", None

    def install(self, st):
        plan = self.plan
        touched = plan["changed"] + plan["added"]
        needed = sum((self.dest / rel).stat().st_size for rel in plan["changed"])
        needed += sum((plan["staging"] / rel).stat().st_size for rel in touched)
        ensure_space(self.dest, needed)
        journal = {"replaced": plan["changed"], "added": plan["added"],
                   "commit": self.remote["commit"]}
        try:
            self.backup.mkdir()
            shutil.copy2(self.dest / MANIFEST, self.backup / MANIFEST)
            for rel in plan["changed"]:
                (self.backup / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(self.dest / rel, self.backup / rel)
            write_json(self.journal, journal)
            executable = plan["files"]["executable"]
            for index, rel in enumerate(touched):
                st.progress(index / max(1, len(touched)), rel)
                mode = 0o755 if rel in executable else 0o644
                copy_atomic(plan["staging"] / rel, self.dest / rel, mode)
            manifest = dict(self.manifest)
            files = dict(manifest["files"])
            files.update(plan["hashes"])
            manifest["files"] = files
            manifest["source"] = {
                "repository": REPOSITORY, "branch": BRANCH, "commit": self.remote["commit"],
                "method": "ime update",
                "updated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            }
            write_json(self.dest / MANIFEST, manifest)
        except OSError as exc:
            raise os_error(exc, "installing the update") from None
        self.new_manifest = manifest
        return "ok", f"{len(touched)} file{'s' if len(touched) != 1 else ''} replaced", None

    def verify_engine(self, st):
        python = self.manifest.get("python") or "/usr/bin/python3"
        st.busy("engine self-check")
        error = self.self_check(self.dest, python)
        st.idle()
        if error:
            raise UpdateError("self-check failed",
                              "The updated engine did not pass its self-check:\n"
                              + self.indent(error))
        return "ok", "self-check passed", None

    def update_component(self, st):
        system = Path(self.manifest["component"])
        staged = self.dest / STAGED_COMPONENT
        command = ["sudo", "install", "-m", "0644", str(staged), str(system)]
        self.ui.pause()                   # sudo may ask for a password
        result = self.run(command)
        if (result.returncode != 0 or not system.exists()
                or sha256_file(system) != sha256_file(staged)):
            raise UpdateError("registration not updated",
                              "The IBus registration file could not be updated.")
        self.new_manifest["component_sha256"] = sha256_file(system)
        write_json(self.dest / MANIFEST, self.new_manifest)
        return "ok", "updated", None

    # ------------------------------------------------------- engine restart
    def _engine_pids(self) -> list[int]:
        """Our own engine processes (this installation, started by IBus)."""
        wanted = str(self.dest / ENGINE_FILE).encode()
        pids = []
        uid = os.getuid()
        for entry in os.listdir("/proc"):
            if not entry.isdigit():
                continue
            try:
                if os.stat(f"/proc/{entry}").st_uid != uid:
                    continue
                with open(f"/proc/{entry}/cmdline", "rb") as handle:
                    args = handle.read().split(b"\0")
            except OSError:
                continue
            if wanted in args and b"--ibus" in args:
                pids.append(int(entry))
        return pids

    def restart_engine(self) -> str:
        """Stop only our engine process; IBus starts the new one on demand.

        The IBus daemon itself is never stopped or restarted.
        """
        active = False
        if self.ibus is not None and self.ibus.available:
            try:
                active = self.ibus.connected() and self.ibus.current() == ENGINE_NAME
            except Exception:
                active = False
        pids = self.engine_pids()
        for pid in pids:
            try:
                self.kill(pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            except PermissionError:
                return "Log out and back in to start the new version."
        for _ in range(30):
            if not [pid for pid in pids if pid in self.engine_pids()]:
                break
            self.sleep(0.1)
        if active:
            self.ibus.run("engine", ENGINE_NAME)
            for _ in range(50):
                if self.ibus.current() == ENGINE_NAME:
                    return "Hantype was restarted with the new version and is on."
                self.sleep(0.1)
            return "Run 'ime on' to switch Hantype back on."
        if pids:
            return "The new version starts the next time you run 'ime on'."
        return ""

    # ------------------------------------------------------------------ main
    def main(self, check_only=False) -> int:
        self.ui.header("Linux-Hantype Updater")
        self.state.mkdir(parents=True, exist_ok=True)
        lock = open(self.state / "update.lock", "w")
        try:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                self.ui.message("Another update is already running.", "fail")
                return 1
            return self._main(check_only)
        finally:
            lock.close()

    def _main(self, check_only: bool) -> int:
        tmp = None
        installing = False
        try:
            if self.recover_interrupted():
                self.ui.message("A previous update was interrupted; the earlier version was "
                                "restored.\n", "warn")
            self.step("Checking installed version", self.check_installed)
            self.step("Checking GitHub", self.check_remote)
            if self.installed == self.remote["commit"]:
                self.ui.message("\nLinux-Hantype is up to date.", "ok")
                return 0
            summary = f"{short(self.installed)} -> {short(self.remote['commit'])}"
            if self.remote["message"]:
                summary += f": {self.remote['message']}"
            self.ui.stage("Update available").done(summary)
            if check_only:
                self.ui.message("\nRun 'ime update' to install it.")
                return 0
            if not self.interactive:
                self.ui.message("\nRun 'ime update' in a terminal to install it.")
                return 1
            if not self.ask("Install this update?"):
                self.ui.message("\nUpdate cancelled. Nothing was changed.")
                return 0

            self.state.mkdir(parents=True, exist_ok=True)
            tmp = Path(tempfile.mkdtemp(prefix="update-", dir=self.state))
            archive = self.step("Downloading files", self.download, tmp)
            self.step("Verifying files", self.verify_files, archive, tmp)

            if not (self.plan["changed"] or self.plan["added"]):
                self.manifest["source"] = {"repository": REPOSITORY, "branch": BRANCH,
                                           "commit": self.remote["commit"],
                                           "method": "ime update"}
                write_json(self.dest / MANIFEST, self.manifest)
                self.ui.message("\nThe application files did not change. "
                                "Linux-Hantype is up to date.", "ok")
                return 0
            if self.plan["component_update"]:
                self.ui.note("This update also changes the IBus registration file, which "
                            "needs administrator rights:\n"
                            f"    sudo install -m 0644 "
                            f"{shell_path(self.dest / STAGED_COMPONENT, self.environ)} "
                            f"{shell_path(self.manifest['component'], self.environ)}")
                if not self.ask("Allow this?"):
                    self.ui.message("\nUpdate cancelled. Nothing was changed.")
                    return 0

            installing = True
            self.step("Installing update", self.install)
            self.step("Verifying installation", self.verify_engine)
            if self.plan["component_update"]:
                self.step("Updating IBus entry", self.update_component)
            self.discard_backup()
            installing = False

            message = self.restart_engine()
            self.ui.message("\nLinux-Hantype updated successfully.", "ok")
            self.ui.write(f"\n  Installed version:  {short(self.remote['commit'])}\n")
            if message:
                self.ui.write(f"  {message}\n")
            return 0
        except UpdateError as exc:
            if self.ui.current:
                self.ui.current.fail(exc.short)
            return self.fail(exc.message, installing)
        except KeyboardInterrupt:
            if self.ui.current:
                self.ui.current.fail("interrupted")
            return self.fail("Interrupted.", installing)
        except OSError as exc:
            if self.ui.current:
                self.ui.current.fail("file error")
            return self.fail(os_error(exc, "updating").message, installing)
        finally:
            if tmp and tmp.parent == self.state:
                shutil.rmtree(tmp, ignore_errors=True)   # our own temporary folder

    def fail(self, message: str, installing: bool) -> int:
        self.ui.message(f"\nUpdate failed: {message}", "fail")
        if installing:
            try:
                journal = json.loads(self.journal.read_text(encoding="utf-8")) \
                    if self.journal.exists() else {}
                self.restore(journal or {"replaced": self.plan["changed"],
                                         "added": self.plan["added"]})
                python = self.manifest.get("python") or "/usr/bin/python3"
                if self.self_check(self.dest, python) is None:
                    self.ui.write("The previous version was restored and still works.\n")
                else:
                    self.ui.write("The previous version was restored, but its self-check "
                                 "failed too. Run ./install.sh from a clone to repair it.\n")
            except (OSError, ValueError) as exc:
                self.ui.write(f"Restoring the previous version failed ({exc}). Run "
                             "'ime update' again; it finishes the restore first.\n")
        else:
            self.ui.write("Nothing was changed.\n")
        return 1


def run(argv, ibus=None) -> int:
    """Entry point used by `ime update [--check]`."""
    check_only = False
    for arg in argv:
        if arg == "--check":
            check_only = True
        else:
            print(f"ime update: unknown option '{arg}'\n"
                  "usage: ime update [--check]   (ime upgrade is the same command)",
                  file=sys.stderr)
            return 2
    return Updater(ibus=ibus).main(check_only=check_only)
