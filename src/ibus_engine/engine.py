#!/usr/bin/env python3
"""IBus adapter for Linux-Hantype.

Two start-up modes:

* Manual / debugging (unchanged development workflow), from any directory:
      /usr/bin/python /path/to/Linux-Hantype/src/ibus_engine/engine.py
      ibus engine hantype-test
  The process registers a temporary "hantype-test" engine itself and stops
  when you press Ctrl+C or when IBus disconnects.

* IBus-managed (installed): ibus-daemon starts this file with ``--ibus`` as
  declared in packaging/ibus/hantype.xml, which provides the "hantype"
  engine. The process only claims the component's bus name; it never
  registers components and never asks the IBus daemon to exit.

Dictionaries are read from <project root>/data/json/ (see sources.py).
"""

from __future__ import annotations

import argparse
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

# Manual/debugging mode: registered at runtime by this process.
ENGINE_NAME = "hantype-test"
DEV_COMPONENT_NAME = "org.freedesktop.IBus.HantypeTest"
# IBus-managed mode: must match packaging/ibus/hantype.xml.
IBUS_ENGINE_NAME = "hantype"
IBUS_COMPONENT_NAME = "org.freedesktop.IBus.Hantype"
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
            self._hide_auxiliary()
            self.hide_lookup_table()
            return

        engine = self.pinyin_engine
        if engine is None:
            return

        engine.check(self.buffer)
        self.candidates = list(engine.suggestions)

        # Underlined composition text (rendering is still IBus's/the app's).
        preedit = IBus.Text.new_from_string(self.buffer)
        try:
            preedit.append_attribute(IBus.AttrType.UNDERLINE, IBus.AttrUnderline.SINGLE,
                                     0, len(self.buffer))
        except (AttributeError, TypeError):
            pass  # cosmetic only: never let it break typing
        self.update_preedit_text(preedit, len(self.buffer), True)

        if not self.candidates:
            self._hide_auxiliary()
            self.hide_lookup_table()
            return

        # Native IBus auxiliary text: how the input was split into syllables,
        # shown in the candidate popup above the candidates ("lao'shi'ni'hao").
        try:
            self.update_auxiliary_text(IBus.Text.new_from_string(self._spelling(engine)), True)
        except (AttributeError, TypeError):
            pass  # cosmetic only: never let it break typing

        table = IBus.LookupTable.new(3, 0, True, False)
        for candidate in self.candidates:
            table.append_candidate(IBus.Text.new_from_string(candidate.hanzi))
        self.update_lookup_table(table, True)

    def _hide_auxiliary(self):
        try:
            self.hide_auxiliary_text()
        except (AttributeError, TypeError):
            pass

    def _spelling(self, engine) -> str:
        """Segmented Pinyin for display; the raw input if it is not fully parsed."""
        syllables = list(engine.segmentations)
        if getattr(engine, "unparsed", "") or "".join(syllables) != self.buffer:
            return self.buffer
        return "'".join(syllables)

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


def dictionary_paths() -> dict[str, str]:
    """sources.pathes is relative to the project root; make it absolute.

    This works both in the repository and in the installed copy, which keeps
    the same src/ + data/json/ layout, without changing the working directory.
    """
    return {key: str(PROJECT_ROOT / rel) for key, rel in sources.pathes.items()}


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description="Linux-Hantype IBus engine")
    parser.add_argument(
        "--ibus", action="store_true",
        help="started by ibus-daemon from the installed component XML "
             "(do not use manually)",
    )
    parser.add_argument(
        "--check", action="store_true",
        help="load the bindings and dictionaries, convert a test word and exit "
             "(no IBus daemon needed; used by the installer)",
    )
    return parser.parse_args(argv)


def main(argv=None) -> int:
    args = parse_args(argv)

    paths = dictionary_paths()
    missing = [p for p in paths.values() if not Path(p).is_file()]
    if missing:
        # Fail clearly instead of running an engine with empty dictionaries.
        print("Linux-Hantype: missing dictionary file(s): " + ", ".join(missing),
              file=sys.stderr, flush=True)
        return 1

    # Dictionaries are loaded once, not on every key press.
    data = Data()
    data.fill_dictionnaries(paths)
    HantypeEngine.pinyin_engine = PinyinEngine(data)

    if args.check:
        # Reaching this point means the gi/IBus imports at the top worked.
        HantypeEngine.pinyin_engine.check("nihao")
        if not data.characters_dc or not HantypeEngine.pinyin_engine.suggestions:
            print("Linux-Hantype: dictionaries loaded but produced no candidates",
                  file=sys.stderr, flush=True)
            return 1
        print("Linux-Hantype engine check: OK", flush=True)
        return 0

    IBus.init()

    bus = IBus.Bus()
    if not bus.is_connected():
        print("Linux-Hantype: cannot connect to IBus", file=sys.stderr, flush=True)
        return 1

    factory = IBus.Factory.new(bus.get_connection())

    if args.ibus:
        # Launched by ibus-daemon: the component is already known from the
        # XML file, so only claim its bus name. No runtime registration.
        factory.add_engine(IBUS_ENGINE_NAME, HantypeEngine.__gtype__)
        if not bus.request_name(IBUS_COMPONENT_NAME, 0):
            print("Linux-Hantype: cannot own " + IBUS_COMPONENT_NAME,
                  file=sys.stderr, flush=True)
            return 1
    else:
        # Manual debugging mode: same behaviour as before. Uses a different
        # engine and component name, so it never conflicts with the
        # installed "hantype" engine.
        factory.add_engine(ENGINE_NAME, HantypeEngine.__gtype__)
        component = IBus.Component.new(
            DEV_COMPONENT_NAME,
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
            print("Linux-Hantype: failed to register with IBus",
                  file=sys.stderr, flush=True)
            return 1
        print("Hantype IBus engine registered: " + ENGINE_NAME, flush=True)
        print("Type Pinyin; Space = #1; 1-3 = candidate; Enter = raw; Esc = cancel",
              flush=True)

    # Only this process stops when IBus disconnects; the daemon is untouched.
    loop = GLib.MainLoop()
    bus.connect("disconnected", lambda *_: loop.quit())
    try:
        loop.run()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
