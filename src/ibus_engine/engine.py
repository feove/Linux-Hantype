#!/usr/bin/env python3
"""Development-only IBus adapter for Linux-Hantype.

Run from any directory with:
    /usr/bin/python /path/to/Linux-Hantype/src/ibus_engine/engine.py

Requires a running IBus daemon and the project's existing dictionaries.
"""

from __future__ import annotations

import sys
from pathlib import Path

import gi

gi.require_version("IBus", "1.0")
from gi.repository import IBus, GLib

# Existing project modules are in src/, one directory above ibus_engine/.
SRC = Path(__file__).resolve().parents[1]
PROJECT_ROOT = SRC.parent
sys.path.insert(0, str(SRC))

from data_manager import Data
from pn_engine import PinyinEngine
import sources

ENGINE_NAME = "hantype-test"
MAX_INPUT_LENGTH = 64


class HantypeEngine(IBus.Engine):
    """Pinyin composition, suggestions and text commit in focused IBus clients."""

    # Set by main() before IBus creates engine instances.
    pinyin_engine: PinyinEngine | None = None

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.buffer = ""
        self.candidates = []

    def _refresh(self):
        """Recompute suggestions and redraw IBus's native UI."""
        if not self.buffer:
            self.candidates = []
            self.hide_preedit_text()
            self.hide_lookup_table()
            return

        engine = self.pinyin_engine
        if engine is None:
            return

        engine.check(self.buffer)
        self.candidates = list(engine.suggestions)

        self.update_preedit_text(
            IBus.Text.new_from_string(self.buffer), len(self.buffer), True
        )

        if not self.candidates:
            self.hide_lookup_table()
            return

        table = IBus.LookupTable.new(3, 0, True, False)
        for candidate in self.candidates:
            table.append_candidate(IBus.Text.new_from_string(candidate.hanzi))
        self.update_lookup_table(table, True)

    def _clear(self):
        self.buffer = ""
        self._refresh()

    def _choose(self, index: int) -> bool:
        if not (0 <= index < len(self.candidates)):
            return False

        candidate = self.candidates[index]
        engine = self.pinyin_engine
        if engine is None:
            return False

        # A 'consumed' value counts *syllables*, not characters.
        count = candidate.consumed
        consumed_text = "".join(engine.segmentations[:count])
        if not consumed_text or not self.buffer.startswith(consumed_text):
            return False

        self.commit_text(IBus.Text.new_from_string(candidate.hanzi))
        self.buffer = self.buffer[len(consumed_text):]
        self._refresh()
        return True

    def do_process_key_event(self, keyval, keycode, state):
        if state & IBus.ModifierType.RELEASE_MASK:
            return False
        if state & (
            IBus.ModifierType.CONTROL_MASK
            | IBus.ModifierType.MOD1_MASK
            | IBus.ModifierType.SUPER_MASK
        ):
            return False

        # Preserve the original F8 test from the previous milestone.
        if keyval == IBus.KEY_F8 and not self.buffer:
            self.commit_text(IBus.Text.new_from_string("你好"))
            return True

        if keyval == IBus.KEY_Escape and self.buffer:
            self._clear()
            return True

        if keyval == IBus.KEY_BackSpace and self.buffer:
            self.buffer = self.buffer[:-1]
            self._refresh()
            return True

        if self.buffer and IBus.KEY_1 <= keyval <= IBus.KEY_3:
            # Unknown numbered candidates should not leak a digit to the app.
            self._choose(keyval - IBus.KEY_1)
            return True

        if self.buffer and keyval == IBus.KEY_space:
            if not self._choose(0):
                self.commit_text(IBus.Text.new_from_string(self.buffer + " "))
                self._clear()
            return True

        if self.buffer and keyval in (IBus.KEY_Return, IBus.KEY_KP_Enter):
            # Enter commits the raw Latin text; Space accepts candidate #1.
            self.commit_text(IBus.Text.new_from_string(self.buffer))
            self._clear()
            return True

        # Only lowercase a-z in this first prototype. Don't intercept shortcuts.
        if IBus.KEY_a <= keyval <= IBus.KEY_z:
            if len(self.buffer) >= MAX_INPUT_LENGTH:
                return True
            self.buffer += chr(keyval)
            self._refresh()
            return True

        # Avoid losing pending input when punctuation or another key is pressed.
        if self.buffer:
            self.commit_text(IBus.Text.new_from_string(self.buffer))
            self._clear()
        return False

    def do_reset(self):
        self._clear()

    def do_focus_out(self):
        # Do not carry uncommitted text into the next application/text field.
        self._clear()

    def do_disable(self):
        self._clear()

    def do_candidate_clicked(self, index, button, state):
        self._choose(index)


def main():
    IBus.init()

    # Dictionaries are loaded once, not on every key press.
    # sources.pathes is relative to the repository root in the current project.
    import os
    os.chdir(PROJECT_ROOT)
    data = Data()
    data.fill_dictionnaries(sources.pathes)
    HantypeEngine.pinyin_engine = PinyinEngine(data)

    bus = IBus.Bus()
    if not bus.is_connected():
        raise RuntimeError("Cannot connect to IBus")

    factory = IBus.Factory.new(bus.get_connection())
    factory.add_engine(ENGINE_NAME, HantypeEngine.__gtype__)

    component = IBus.Component.new(
        "org.freedesktop.IBus.HantypeTest",
        "Linux-Hantype development component",
        "0.2.0", "MIT", "Linux-Hantype contributors", "", "", "",
    )
    component.add_engine(
        IBus.EngineDesc.new(
            ENGINE_NAME, "Linux-Hantype (Dev)",
            "Pinyin conversion with native IBus candidate table",
            "zh_CN", "MIT", "Linux-Hantype contributors", "", "us",
        )
    )
    if not bus.register_component(component):
        raise RuntimeError("Failed to register Hantype with IBus")

    print("Hantype IBus engine registered: " + ENGINE_NAME, flush=True)
    print("Type Pinyin; Space = #1; 1-3 = candidate; Enter = raw; Esc = cancel", flush=True)
    loop = GLib.MainLoop()
    bus.connect("disconnected", lambda *_: loop.quit())
    try:
        loop.run()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
