#!/usr/bin/env python3
"""Tests for src/ime.py (ime on / off / status) against a simulated IBus.

No real IBus, process or desktop is involved: the `ibus` tool, process
spawning, the clock and the process table are all fakes.

Run: python3 -m unittest discover -s tests -v
"""

import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

REPO = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("hantype_ime", REPO / "src" / "ime.py")
ime = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ime)

HYPRLAND = {"HYPRLAND_INSTANCE_SIGNATURE": "abc", "WAYLAND_DISPLAY": "wayland-1",
            "XDG_CURRENT_DESKTOP": "Hyprland"}


class FakeIbus:
    """Behaves like the `ibus` command for the calls ime makes."""

    executable = "/usr/bin/ibus"

    def __init__(self, connected=True, engines=("xkb:us::eng", "hantype"),
                 current="xkb:us::eng"):
        self.is_connected = connected
        self.engine_list = set(engines)
        self.current_engine = current
        self.calls = []
        self.refuse_switch = False
        self.on_restart = lambda: None
        self.available = True

    def run(self, *args, timeout=10):
        self.calls.append(args)
        if args[0] == "engine" and len(args) == 2:
            if args[1] in self.engine_list and not self.refuse_switch:
                self.current_engine = args[1]
                return SimpleNamespace(returncode=0, stdout="", stderr="")
            return SimpleNamespace(returncode=1, stdout="", stderr="Failed to set engine")
        if args[0] == "restart":
            self.on_restart()
            return SimpleNamespace(returncode=0, stdout="",
                                   stderr="GLib-CRITICAL: harmless startup noise")
        if args[0] == "exit":
            self.is_connected = False
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    def connected(self):
        return self.is_connected

    def engines(self):
        return set(self.engine_list) if self.is_connected else set()

    def current(self):
        return self.current_engine if self.is_connected else None


class Clock:
    def __init__(self):
        self.now = 0.0
        self.sleeps = 0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds
        self.sleeps += 1


class ImeTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="hantype-ime-"))
        self.addCleanup(shutil.rmtree, self.tmp)
        component = self.tmp / "linux-hantype.xml"
        component.write_text("<component/>")
        for patcher in (
            mock.patch.object(ime, "component_path", return_value=component),
            mock.patch.object(ime, "process_running", return_value=False),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.component = component
        self.ibus = FakeIbus()
        self.clock = Clock()
        self.spawned = []
        self.messages = []

    def make(self, env=None, spawn=None, daemon_running=False):
        environ = dict(HYPRLAND if env is None else env, HOME=str(self.tmp / "home"))
        return ime.Ime(ibus=self.ibus, environ=environ,
                       spawn=spawn or self.spawned.append,
                       daemon_running=lambda: daemon_running,
                       out=self.messages.append, sleep=self.clock.sleep, clock=self.clock)

    def output(self):
        return "\n".join(self.messages)


class TestOn(ImeTestCase):
    def test_switches_when_ibus_running(self):
        tool = self.make()
        self.assertEqual(tool.on(), 0)
        self.assertEqual(self.ibus.current_engine, "hantype")
        self.assertIn("Hantype is on", self.output())
        self.assertEqual(tool.load_state(),
                         {"previous_engine": "xkb:us::eng", "started_ibus": False})
        self.assertNotIn(("restart",), self.ibus.calls)
        self.assertEqual(self.spawned, [])

    def test_already_on(self):
        self.ibus.current_engine = "hantype"
        self.assertEqual(self.make().on(), 0)
        self.assertIn("already on", self.output())

    def test_starts_ibus_on_hyprland_and_ignores_startup_noise(self):
        self.ibus.is_connected = False
        polls = {"n": 0}
        original = self.ibus.connected

        def connected_after_a_while():
            polls["n"] += 1
            if polls["n"] > 6:          # "Can't connect to IBus" for the first polls
                self.ibus.is_connected = True
            return original()
        self.ibus.connected = connected_after_a_while
        tool = self.make()
        self.assertEqual(tool.on(), 0)
        self.assertEqual(self.spawned, [["/usr/bin/ibus", "start", "--type", "wayland"]])
        self.assertEqual(self.ibus.current_engine, "hantype")
        self.assertTrue(tool.load_state()["started_ibus"])
        self.assertNotIn(("restart",), self.ibus.calls)

    def test_start_that_never_connects_is_a_real_failure_with_log(self):
        self.ibus.is_connected = False
        tool = self.make()

        def spawn(command):
            tool.log_path.parent.mkdir(parents=True, exist_ok=True)
            tool.log_path.write_text("Gdk-CRITICAL: noise\nibus-daemon: cannot open display\n")
        tool.spawn = spawn
        with self.assertRaises(ime.ImeError) as ctx:
            tool.on()
        self.assertIn("did not start within 15 seconds", str(ctx.exception))
        self.assertIn("cannot open display", str(ctx.exception))
        self.assertGreaterEqual(self.clock.now, ime.CONNECT_TIMEOUT)

    def test_x11_start_never_replaces_a_daemon(self):
        self.ibus.is_connected = False
        tool = self.make(env={"DISPLAY": ":0", "XDG_CURRENT_DESKTOP": "XFCE"})
        tool.spawn = lambda cmd: (self.spawned.append(cmd),
                                  setattr(self.ibus, "is_connected", True))
        self.assertEqual(tool.on(), 0)
        self.assertTrue(self.spawned[0][0].endswith("ibus-daemon"))
        self.assertIn("--daemonize", self.spawned[0])
        self.assertNotIn("--replace", self.spawned[0])
        self.assertNotIn("-r", self.spawned[0])

    def test_unreachable_running_daemon_is_not_duplicated(self):
        self.ibus.is_connected = False
        with self.assertRaises(ime.ImeError) as ctx:
            self.make(daemon_running=True).on()
        self.assertIn("cannot be reached", str(ctx.exception))
        self.assertEqual(self.spawned, [])

    def test_gnome_and_kde_are_not_started_by_hand(self):
        for env, word in (({"XDG_CURRENT_DESKTOP": "GNOME", "WAYLAND_DISPLAY": "w"}, "GNOME"),
                          ({"XDG_CURRENT_DESKTOP": "KDE", "WAYLAND_DISPLAY": "w"}, "Plasma")):
            self.ibus.is_connected = False
            with self.subTest(word=word), self.assertRaises(ime.ImeError) as ctx:
                self.make(env=env).on()
            self.assertIn(word, str(ctx.exception))
        self.assertEqual(self.spawned, [])

    def test_reloads_ibus_exactly_once_when_engine_not_yet_known(self):
        self.ibus.engine_list.discard("hantype")
        self.ibus.on_restart = lambda: self.ibus.engine_list.add("hantype")
        self.assertEqual(self.make().on(), 0)
        self.assertEqual(self.ibus.calls.count(("restart",)), 1)
        self.assertEqual(self.ibus.current_engine, "hantype")
        self.assertIn("Reloading IBus once", self.output())

    def test_engine_still_missing_after_reload_is_reported_not_retried(self):
        self.ibus.engine_list.discard("hantype")
        with self.assertRaises(ime.ImeError) as ctx:
            self.make().on()
        self.assertEqual(self.ibus.calls.count(("restart",)), 1)
        self.assertIn("does not list Linux-Hantype", str(ctx.exception))

    def test_fresh_daemon_without_engine_is_not_restarted(self):
        self.ibus.is_connected = False
        self.ibus.engine_list.discard("hantype")
        tool = self.make()
        tool.spawn = lambda cmd: setattr(self.ibus, "is_connected", True)
        with self.assertRaises(ime.ImeError):
            tool.on()
        self.assertNotIn(("restart",), self.ibus.calls)

    def test_refused_switch_is_an_error(self):
        self.ibus.refuse_switch = True
        with self.assertRaises(ime.ImeError) as ctx:
            self.make().on()
        self.assertIn("Failed to set engine", str(ctx.exception))
        self.assertFalse(self.make().state_path.exists())

    def test_missing_registration_or_session(self):
        self.component.unlink()
        with self.assertRaises(ime.ImeError) as ctx:
            self.make().on()
        self.assertIn("install.sh", str(ctx.exception))
        self.component.write_text("<component/>")
        with self.assertRaises(ime.ImeError) as ctx:
            self.make(env={}).on()
        self.assertIn("No graphical session", str(ctx.exception))

    def test_fcitx5_is_only_mentioned(self):
        ime.process_running.return_value = True
        self.assertEqual(self.make().on(), 0)
        self.assertIn("Fcitx5", self.output())


class TestOffAndStatus(ImeTestCase):
    def test_off_restores_previous_engine(self):
        self.ibus.engine_list.add("xkb:de::ger")
        self.ibus.current_engine = "xkb:de::ger"
        tool = self.make()
        tool.on()
        self.assertEqual(tool.off(), 0)
        self.assertEqual(self.ibus.current_engine, "xkb:de::ger")
        self.assertTrue(self.ibus.is_connected)       # IBus was not ours: left running
        self.assertFalse(tool.state_path.exists())

    def test_off_stops_ibus_only_if_ime_started_it(self):
        self.ibus.is_connected = False
        tool = self.make()
        tool.spawn = lambda cmd: setattr(self.ibus, "is_connected", True)
        tool.on()
        self.assertEqual(tool.off(), 0)
        self.assertIn(("exit",), self.ibus.calls)
        self.assertIn("IBus was stopped", self.output())

    def test_off_when_not_active_or_not_running(self):
        self.assertEqual(self.make().off(), 0)
        self.assertIn("not active", self.output())
        self.ibus.is_connected = False
        self.assertEqual(self.make().off(), 0)
        self.assertNotIn(("exit",), self.ibus.calls)

    def test_off_without_saved_state_uses_a_keyboard_layout(self):
        self.ibus.current_engine = "hantype"
        self.assertEqual(self.make().off(), 0)
        self.assertEqual(self.ibus.current_engine, "xkb:us::eng")

    def test_status_exit_codes(self):
        self.assertEqual(self.make().status(), 1)
        self.assertIn("Linux-Hantype: off", self.output())
        self.ibus.current_engine = "hantype"
        self.assertEqual(self.make().status(), 0)
        self.assertIn("Linux-Hantype: ON", self.output())
        self.ibus.is_connected = False
        self.assertEqual(self.make().status(), 1)
        self.assertIn("not running", self.output())


class TestIbusWrapperAndCli(unittest.TestCase):
    def test_forces_english_messages_and_handles_timeouts(self):
        seen = {}

        def runner(argv, **kw):
            seen.update(kw)
            raise subprocess.TimeoutExpired(argv, 1)
        result = ime.Ibus("/usr/bin/ibus", runner=runner).run("engine")
        self.assertEqual(seen["env"]["LC_ALL"], "C")
        self.assertEqual(result.returncode, 124)

    def test_no_global_engine_means_none(self):
        def runner(argv, **kw):
            return subprocess.CompletedProcess(argv, 1, "", "No global engine.\n")
        self.assertIsNone(ime.Ibus("/usr/bin/ibus", runner=runner).current())

    def test_usage(self):
        with mock.patch("sys.stdout") as out:
            self.assertEqual(ime.main(["help"]), 0)
            self.assertEqual(ime.main(["on", "extra"]), 2)
        with mock.patch("sys.stderr"):
            self.assertEqual(ime.main(["bogus"]), 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
