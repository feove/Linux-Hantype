"""Small terminal progress display used by install.sh, uninstall.sh and ime update.

Standard library only. It shows only real progress: callers report the
fraction of work actually done (files copied, checks finished, bytes
downloaded). When the length of the work is unknown, for example while a
self-check runs, a spinner shows that something is happening, without
inventing a percentage.

    ui = Display()
    ui.header("Linux-Hantype Installer")
    stage = ui.stage("Installing application")
    stage.progress(0.5, "data/json/words.json")
    stage.pause()                    # before prompts or a child process's output
    stage.done("~/.local/share/linux-hantype")

Without a terminal (pipes, logs) only the final line of each stage is printed.
Colour is off when NO_COLOR is set, TERM=dumb or not a terminal; ASCII is used
when the output encoding is not UTF-8.
"""

from __future__ import annotations

import os
import shutil
import sys
import threading
import time

# The bar and spinner are plain ASCII everywhere ([#####-----], | / - \).
# Only the status marks use Unicode when the terminal supports it.
GLYPHS = {
    True: {"full": "#", "empty": "-", "ok": "✓", "fail": "✗", "warn": "!", "skip": "–",
           "spin": "|/-\\", "dot": "·"},
    False: {"full": "#", "empty": "-", "ok": "+", "fail": "x", "warn": "!", "skip": "-",
            "spin": "|/-\\", "dot": "-"},
}
COLORS = {"ok": "32", "fail": "31", "warn": "33", "skip": "2", "bar": "36", "dim": "2",
          "bold": "1"}
TITLE_WIDTH = 26
BAR_WIDE, BAR_NARROW = 20, 14      # bar cells on wide (>= 96 columns) / narrow terminals


class Display:
    def __init__(self, stream=None, environ=None):
        self.stream = stream or sys.stdout
        environ = os.environ if environ is None else environ
        term = environ.get("TERM", "")
        self.tty = bool(getattr(self.stream, "isatty", lambda: False)()) and term != "dumb"
        encoding = (getattr(self.stream, "encoding", "") or "").lower().replace("-", "")
        self.unicode = "utf8" in encoding
        self.color = self.tty and not environ.get("NO_COLOR")
        self.glyph = GLYPHS[self.unicode]
        self.lock = threading.RLock()
        self.current = None

    # ------------------------------------------------------------- writing
    def write(self, text: str) -> None:
        with self.lock:
            self.stream.write(text)
            self.stream.flush()

    def paint(self, text: str, kind: str) -> str:
        return f"\033[{COLORS[kind]}m{text}\033[0m" if self.color else text

    def width(self) -> int:
        if not self.tty:
            return 1000                 # logs and pipes: nothing is redrawn, never truncate
        return max(40, shutil.get_terminal_size((80, 24)).columns)

    def header(self, text: str) -> None:
        self.write("\n" + self.paint(text, "bold") + "\n\n")

    def stage(self, title: str) -> "Stage":
        stage = Stage(self, title)
        self.current = stage
        stage.draw()
        return stage

    def pause(self) -> None:
        """Let other output (a prompt, a package manager) start on its own line."""
        if self.current:
            self.current.pause()

    def note(self, text: str) -> None:
        """Indented lines (questions, explanations) below the current stage."""
        if self.current:
            self.current.pause()
        for line in text.splitlines():
            self.write(f"      {line}\n" if line else "\n")

    def message(self, text: str, kind: str | None = None) -> None:
        if self.current:
            self.current.pause()
        self.write((self.paint(text, kind) if kind else text) + "\n")

    def ask(self, question: str, input_fn=input) -> bool:
        """A visible yes/no question; Enter or end of input means no."""
        if self.current:
            self.current.pause()
        try:
            answer = input_fn(f"      {question} [y/N] ")
        except EOFError:
            self.write("\n")
            return False
        return answer.strip().lower() in ("y", "yes")


class Stage:
    def __init__(self, display: Display, title: str):
        self.ui = display
        self.title = title
        self.fraction = 0.0
        self.detail = ""
        self.drawn = False          # a live (unfinished) line is on screen
        self.finished = False
        self.frame = 0
        self._last = 0.0
        self._spinning = False
        self._thread = None

    # ------------------------------------------------------------ drawing
    def _line(self, symbol: str, kind: str | None) -> str:
        g = self.ui.glyph
        width = self.ui.width()
        cells = BAR_WIDE if width >= 96 else BAR_NARROW
        filled = int(round(self.fraction * cells))
        bar = g["full"] * filled + g["empty"] * (cells - filled)
        percent = f"{int(self.fraction * 100):>3}%"
        title = self.title[:TITLE_WIDTH].ljust(TITLE_WIDTH)
        # "  S TITLE [BAR] 100%  detail": truncate the plain detail before colouring,
        # leaving the last column free so that lines never wrap.
        room = width - (4 + TITLE_WIDTH + 2 + cells + 2 + 4 + 2) - 1
        detail = self.detail if len(self.detail) <= room else self.detail[:max(0, room - 3)] + "..."
        symbol = self.ui.paint(symbol, kind) if kind else symbol
        bar = self.ui.paint(bar, "bar" if kind != "fail" else "fail")
        text = f"  {symbol} {title} [{bar}] {percent}"
        if detail:
            text += "  " + self.ui.paint(detail, "dim")
        return text

    def draw(self) -> None:
        if not self.ui.tty or self.finished:
            return
        g = self.ui.glyph
        symbol = g["spin"][self.frame % len(g["spin"])] if self._spinning else " "
        with self.ui.lock:
            self.ui.write(("\r\033[K" if self.drawn else "") + self._line(symbol, None))
            self.drawn = True

    # ----------------------------------------------------------- progress
    def progress(self, fraction: float, detail: str | None = None) -> None:
        """Report real progress (0.0 - 1.0)."""
        self.fraction = min(1.0, max(self.fraction, fraction))
        if detail is not None:
            self.detail = detail
        now = time.monotonic()
        if now - self._last >= 0.05 or self.fraction >= 1.0:
            self._last = now
            self.draw()

    def busy(self, detail: str | None = None) -> None:
        """Animate a spinner while work of unknown length runs (terminal only)."""
        if detail is not None:
            self.detail = detail
        if not self.ui.tty or self._spinning:
            self.draw()
            return
        self._spinning = True

        def spin():
            while self._spinning:
                with self.ui.lock:
                    if self._spinning:
                        self.frame += 1
                        self.draw()
                time.sleep(0.1)
        self._thread = threading.Thread(target=spin, daemon=True)
        self._thread.start()

    def idle(self) -> None:
        """Stop the spinner (progress stays where it is)."""
        if self._spinning:
            self._spinning = False
            if self._thread:
                self._thread.join()
            self._thread = None
            self.draw()

    def pause(self) -> None:
        """End the live line so that prompts or other output start on a new line."""
        self.idle()
        with self.ui.lock:
            if self.drawn:
                self.ui.write("\n")
                self.drawn = False

    # ------------------------------------------------------------ ending
    def done(self, detail: str = "", status: str = "ok") -> None:
        if status in ("ok", "skip"):
            self.fraction = 1.0
        self._finish(status, detail)

    def warn(self, detail: str = "") -> None:
        self.fraction = 1.0
        self._finish("warn", detail)

    def fail(self, detail: str = "") -> None:
        self._finish("fail", detail)

    def _finish(self, status: str, detail: str) -> None:
        if self.finished:
            return
        self._spinning = False
        if self._thread:
            self._thread.join()
            self._thread = None
        self.detail = detail or self.detail
        with self.ui.lock:
            line = self._line(self.ui.glyph[status], status)
            self.ui.write(("\r\033[K" if self.drawn else "") + line + "\n")
            self.drawn = False
            self.finished = True
        if self.ui.current is self:
            self.ui.current = None


def copy_with_progress(src, dst, on_bytes=None, chunk=1 << 20) -> None:
    """Copy file contents, reporting bytes as they are written (real progress)."""
    with open(src, "rb") as reader, open(dst, "wb") as writer:
        while True:
            block = reader.read(chunk)
            if not block:
                break
            writer.write(block)
            if on_bytes:
                on_bytes(len(block))
