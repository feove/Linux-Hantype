#!/usr/bin/env python3
"""Start-up tests for src/ibus_engine/engine.py with a stubbed ``gi`` module.

They check the two start-up modes without a real IBus daemon:
  * --ibus  : only claims the component bus name (no runtime registration);
  * manual  : registers the separate "hantype-test" engine as before.
They also check dictionary loading from an installed-style copy and the
orjson fallback in data_manager.py.

Run: python3 -m unittest discover -s tests -v
"""

import importlib.util
import json
import os
import shutil
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[1]


def gi_stub():
    class Engine:
        __gtype__ = "GTYPE"

        def __init__(self, **kwargs):
            pass

    ibus = types.SimpleNamespace(
        Engine=Engine, init=mock.Mock(), Bus=mock.Mock(), Factory=mock.Mock(),
        Component=mock.Mock(), EngineDesc=mock.Mock(),
    )
    glib = types.SimpleNamespace(MainLoop=mock.Mock())
    gi = types.ModuleType("gi")
    gi.require_version = lambda *args: None
    repository = types.ModuleType("gi.repository")
    repository.IBus, repository.GLib = ibus, glib
    gi.repository = repository
    return {"gi": gi, "gi.repository": repository}, ibus


class TestEngineStartup(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="hantype-engine-"))
        self.addCleanup(shutil.rmtree, self.tmp)
        # Installed-style layout: <root>/src/... and <root>/data/json/...
        for name in ("data_manager.py", "pn_engine.py", "sources.py", "ibus_engine/engine.py"):
            (self.tmp / "src" / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(REPO / "src" / name, self.tmp / "src" / name)
        self.data = self.tmp / "data" / "json"
        self.data.mkdir(parents=True)
        (self.data / "characters.json").write_text(json.dumps({"ni": ["你"], "hao": ["好"]}))
        (self.data / "bigrams.json").write_text(json.dumps({"nihao": {"你好": 3}}))
        (self.data / "words.json").write_text(json.dumps({"nihao": ["你好"]}))

        stubs, self.ibus = gi_stub()
        self.bus = self.ibus.Bus.return_value
        self.bus.is_connected.return_value = True
        self.bus.request_name.return_value = 1
        self.bus.register_component.return_value = True
        self.factory = self.ibus.Factory.new.return_value

        modules = mock.patch.dict(sys.modules, stubs)
        modules.start()
        self.addCleanup(modules.stop)
        for name in ("data_manager", "pn_engine", "sources"):
            sys.modules.pop(name, None)
        saved_path = list(sys.path)
        self.addCleanup(lambda: sys.path.__setitem__(slice(None), saved_path))

        spec = importlib.util.spec_from_file_location(
            "hantype_engine_under_test", self.tmp / "src" / "ibus_engine" / "engine.py")
        self.engine = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.engine)

    def test_ibus_managed_mode(self):
        cwd = os.getcwd()
        self.assertEqual(self.engine.main(["--ibus"]), 0)
        self.factory.add_engine.assert_called_once_with("hantype", "GTYPE")
        self.bus.request_name.assert_called_once_with("org.freedesktop.IBus.Hantype", 0)
        self.bus.register_component.assert_not_called()
        self.assertFalse(self.bus.exit.called)        # never stops the daemon
        self.assertEqual(os.getcwd(), cwd)            # no chdir any more
        data = self.engine.HantypeEngine.pinyin_engine.data
        self.assertEqual(data.characters_dc, {"ni": ["你"], "hao": ["好"]})
        self.assertEqual(data.bigrams_dc, {"nihao": {"你好": 3}})

    def test_manual_debug_mode_unchanged(self):
        self.assertEqual(self.engine.main([]), 0)
        self.factory.add_engine.assert_called_once_with("hantype-test", "GTYPE")
        self.bus.register_component.assert_called_once()
        self.bus.request_name.assert_not_called()

    def test_disconnect_quits_only_the_engine_loop(self):
        self.engine.main(["--ibus"])
        signal, callback = self.bus.connect.call_args[0]
        self.assertEqual(signal, "disconnected")
        callback(self.bus)
        self.engine.GLib.MainLoop.return_value.quit.assert_called_once()

    def test_missing_dictionary_fails_before_connecting(self):
        (self.data / "words.json").unlink()
        self.assertEqual(self.engine.main(["--ibus"]), 1)
        self.ibus.Bus.assert_not_called()

    def test_failed_bus_name_is_an_error(self):
        self.bus.request_name.return_value = 0
        self.assertEqual(self.engine.main(["--ibus"]), 1)

    def test_check_mode_needs_no_ibus_daemon(self):
        self.assertEqual(self.engine.main(["--check"]), 0)
        self.ibus.init.assert_not_called()
        self.ibus.Bus.assert_not_called()

    def test_check_mode_fails_on_unusable_dictionaries(self):
        (self.data / "characters.json").write_text("{}")
        self.assertEqual(self.engine.main(["--check"]), 1)

    def test_suggestions_work_with_loaded_data(self):
        self.engine.main(["--ibus"])
        pinyin = self.engine.HantypeEngine.pinyin_engine
        pinyin.check("nihao")
        self.assertEqual(pinyin.suggestions[0].hanzi, "你好")


class TestOrjsonFallback(unittest.TestCase):
    def test_bigrams_load_without_orjson(self):
        tmp = Path(tempfile.mkdtemp(prefix="hantype-dm-"))
        self.addCleanup(shutil.rmtree, tmp)
        path = tmp / "bigrams.json"
        path.write_text(json.dumps({"nihao": {"你好": 7}}), encoding="utf-8")
        with mock.patch.dict(sys.modules, {"orjson": None}):   # import -> ImportError
            spec = importlib.util.spec_from_file_location(
                "data_manager_no_orjson", REPO / "src" / "data_manager.py")
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            self.assertIsNone(module.orjson)
            data = module.Data()
            data.fill_bigrams_dc(str(path))
        self.assertEqual(data.bigrams_dc, {"nihao": {"你好": 7}})


if __name__ == "__main__":
    unittest.main(verbosity=2)


# --------------------------------------------------------------------------
# Key handling and the native candidate popup, with the real dictionaries.
# --------------------------------------------------------------------------

class _Text:
    def __init__(self, text):
        self.text, self.attributes = text, []

    @classmethod
    def new_from_string(cls, text):
        return cls(text)

    def append_attribute(self, kind, value, start, end):
        self.attributes.append((kind, value, start, end))


class _Table:
    def __init__(self, page_size, cursor, visible, round_):
        self.page_size, self.candidates = page_size, []

    @classmethod
    def new(cls, *args):
        return cls(*args)

    def append_candidate(self, text):
        self.candidates.append(text.text)


class _RecordingEngine:
    """Records what the engine sends to IBus's native UI."""
    __gtype__ = "GTYPE"

    def __init__(self, **kwargs):
        self.committed, self.preedit, self.aux, self.table = [], None, None, None

    def commit_text(self, text):
        self.committed.append(text.text)

    def update_preedit_text(self, text, cursor, visible):
        self.preedit = text

    def hide_preedit_text(self):
        self.preedit = None

    def update_auxiliary_text(self, text, visible):
        self.aux = text.text

    def hide_auxiliary_text(self):
        self.aux = None

    def update_lookup_table(self, table, visible):
        self.table = table

    def hide_lookup_table(self):
        self.table = None


def popup_gi_stub():
    keys = {f"KEY_{c}": ord(c) for c in "abcdefghijklmnopqrstuvwxyz"}
    keys.update(KEY_1=0x31, KEY_2=0x32, KEY_3=0x33, KEY_space=0x20, KEY_Return=0xff0d,
                KEY_KP_Enter=0xff8d, KEY_BackSpace=0xff08, KEY_Escape=0xff1b, KEY_F8=0xffc5)
    ibus = types.SimpleNamespace(
        Engine=_RecordingEngine, Text=_Text, LookupTable=_Table,
        AttrType=types.SimpleNamespace(UNDERLINE=1),
        AttrUnderline=types.SimpleNamespace(SINGLE=1),
        ModifierType=types.SimpleNamespace(RELEASE_MASK=1 << 30, CONTROL_MASK=1 << 2,
                                           MOD1_MASK=1 << 3, SUPER_MASK=1 << 26),
        **keys)
    gi = types.ModuleType("gi")
    gi.require_version = lambda *args: None
    repository = types.ModuleType("gi.repository")
    repository.IBus, repository.GLib = ibus, types.SimpleNamespace()
    gi.repository = repository
    return {"gi": gi, "gi.repository": repository}, ibus


@unittest.skipUnless((REPO / "data/json/bigrams.json").exists(), "needs data/json/")
class TestCandidatePopupWithRealDictionaries(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        stubs, cls.ibus = popup_gi_stub()
        cls.modules = mock.patch.dict(sys.modules, stubs)
        cls.modules.start()
        for name in ("data_manager", "pn_engine", "sources"):
            sys.modules.pop(name, None)
        cls.saved_path = list(sys.path)
        spec = importlib.util.spec_from_file_location(
            "hantype_engine_popup", REPO / "src" / "ibus_engine" / "engine.py")
        cls.engine = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.engine)
        data = cls.engine.Data()
        data.fill_dictionnaries(cls.engine.dictionary_paths())
        cls.engine.HantypeEngine.pinyin_engine = cls.engine.PinyinEngine(data)

    @classmethod
    def tearDownClass(cls):
        cls.modules.stop()
        sys.path[:] = cls.saved_path

    def type(self, ime, text):
        for char in text:
            self.assertTrue(ime.do_process_key_event(ord(char), 0, 0))

    def test_nihao_shows_popup_and_space_selects_first(self):
        ime = self.engine.HantypeEngine()
        self.type(ime, "nihao")
        self.assertEqual(ime.table.candidates[0], "你好")
        self.assertEqual(ime.table.page_size, 3)                  # matches keys 1-3
        self.assertEqual(ime.aux, "ni'hao")
        self.assertEqual(ime.preedit.text, "nihao")
        self.assertEqual(ime.preedit.attributes, [(1, 1, 0, 5)])  # underlined
        self.assertTrue(ime.do_process_key_event(self.ibus.KEY_space, 0, 0))
        self.assertEqual(ime.committed, ["你好"])
        self.assertIsNone(ime.table)
        self.assertIsNone(ime.aux)
        self.assertIsNone(ime.preedit)

    def test_laoshinihao_number_key_and_partial_conversion(self):
        ime = self.engine.HantypeEngine()
        self.type(ime, "laoshinihao")
        self.assertEqual(ime.aux, "lao'shi'ni'hao")
        self.assertEqual(ime.table.candidates[0], "老师你好")
        self.assertTrue(ime.do_process_key_event(self.ibus.KEY_1, 0, 0))
        self.assertEqual(ime.committed, ["老师你好"])

        ime = self.engine.HantypeEngine()
        self.type(ime, "laoshinihao")
        partial = ime.table.candidates.index("老师倪")              # 3 of 4 syllables
        self.assertTrue(ime.do_process_key_event(self.ibus.KEY_1 + partial, 0, 0))
        self.assertEqual(ime.committed, ["老师倪"])
        self.assertEqual(ime.buffer, "hao")                       # the rest stays editable
        self.assertEqual(ime.aux, "hao")

    def test_backspace_escape_enter_unchanged(self):
        ime = self.engine.HantypeEngine()
        self.type(ime, "nihaox")
        self.assertEqual(ime.aux, "nihaox")                       # not fully parsed: raw
        ime.do_process_key_event(self.ibus.KEY_BackSpace, 0, 0)
        self.assertEqual(ime.aux, "ni'hao")
        ime.do_process_key_event(self.ibus.KEY_Escape, 0, 0)
        self.assertEqual((ime.buffer, ime.committed, ime.aux), ("", [], None))
        self.type(ime, "nihao")
        ime.do_process_key_event(self.ibus.KEY_Return, 0, 0)
        self.assertEqual(ime.committed, ["nihao"])


@unittest.skipUnless((REPO / "data/json/bigrams.json").exists(), "needs data/json/")
class TestPopupExtrasNeverBreakTyping(TestCandidatePopupWithRealDictionaries):
    """If this IBus lacks the cosmetic calls, typing must work exactly as before."""

    def test_without_attribute_and_auxiliary_support(self):
        ime = self.engine.HantypeEngine()
        with mock.patch.object(_Text, "append_attribute", side_effect=AttributeError), \
                mock.patch.object(_RecordingEngine, "update_auxiliary_text",
                                  side_effect=AttributeError), \
                mock.patch.object(_RecordingEngine, "hide_auxiliary_text",
                                  side_effect=AttributeError):
            self.type(ime, "nihao")
            self.assertEqual(ime.table.candidates[0], "你好")
            ime.do_process_key_event(self.ibus.KEY_space, 0, 0)
        self.assertEqual(ime.committed, ["你好"])
