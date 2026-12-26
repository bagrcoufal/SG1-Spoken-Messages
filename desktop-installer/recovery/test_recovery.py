from pathlib import Path
import tempfile, unittest, os, contextlib
from unittest.mock import patch
import uninstall as u


class Test(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=".")
        self.addCleanup(tmp.cleanup)
        folder = Path(tmp.name)
        root = folder / "gate"
        root.mkdir()
        self.r = u.Recovery(root, folder / "state")
        self.r.state.mkdir(mode=0o700)
        if self.r.state.stat().st_mode & 0o077:
            with self.assertRaises(u.Conflict):
                with self.r.lock():
                    pass
            # SMB has synthetic 0777 modes. Only use this fixture with fake, non-sensitive data.
            self.r.lock = contextlib.nullcontext
        self.a = root / "retro.css"
        self.a.write_bytes(b"retro + custom addon")
        self.b = root / "spoken.py"
        self.c = root / "history"
        self.c.write_bytes(b"mail")
        self.plan = {
            self.a.name: (u.sha(self.a.read_bytes()), b"patched", 0o644),
            self.b.name: (None, b"new", self.a.stat().st_mode & 0o777),
        }

    def test_upgrade(self):
        self.r.install(self.plan)
        self.r.install({"retro.css": (u.sha(b"patched"), b"v2", 0o644)})
        self.assertEqual(len(self.r.uninstall()), 2)
        self.assertEqual(self.a.read_bytes(), b"v2")
        self.c.write_bytes(b"more mail")
        self.r.uninstall(True)
        self.assertEqual(self.a.read_bytes(), b"retro + custom addon")
        self.assertFalse(self.b.exists())
        self.assertEqual(self.c.read_bytes(), b"more mail")
        self.assertEqual(self.r.uninstall(True), [])

    def test_conflict(self):
        self.r.install(self.plan)
        self.b.write_bytes(b"external edits")
        with self.assertRaises(u.Conflict):
            self.r.uninstall(True)
        self.assertEqual(self.a.read_bytes(), b"patched")
        self.assertEqual(self.b.read_bytes(), b"external edits")

    def test_corrupt(self):
        self.r.install(self.plan)
        p = self.r.journal
        p.write_bytes(p.read_bytes().replace(b"retro.css", b"retro.xyz"))
        with self.assertRaises(u.Conflict):
            self.r.uninstall(True)
        self.assertTrue(self.b.exists())

    def test_traversal(self):
        with self.assertRaises(u.Conflict):
            self.r.install({"../bad": (None, b"abc", 0o644)})

    def test_failure(self):
        self.r.install(self.plan)
        orig = u.put

        def fault(path, data):
            if path.name == "spoken.py":
                raise OSError("injected")
            orig(path, data)

        with patch.object(u, "put", fault), self.assertRaises(OSError):
            self.r.uninstall(True)
        self.assertEqual(self.a.read_bytes(), b"patched")
        self.r.uninstall(True)
        self.assertFalse(self.b.exists())

    def test_interrupted_install(self):
        with (
            patch.object(self.r, "apply", side_effect=OSError("interruption")),
            self.assertRaises(OSError),
        ):
            self.r.install(self.plan)
        self.a.write_bytes(b"patched")
        self.r.uninstall(True)
        self.assertEqual(self.a.read_bytes(), b"retro + custom addon")

    def test_preserve_existing(self):
        self.b.write_bytes(b"new")
        self.plan["spoken.py"] = (u.sha(b"new"), b"new", 0o644)
        self.r.install(self.plan)
        self.r.uninstall(True)
        self.assertEqual(self.b.read_bytes(), b"new")


if __name__ == "__main__":
    unittest.main(verbosity=2)

class ConfigurationRecoveryTest(unittest.TestCase):
    def test_rebind_requires_matching_files_and_confirmed_preview(self):
        import sys
        from types import SimpleNamespace
        with patch.dict(sys.modules, {"desktop_pin": SimpleNamespace(VERSION="test", PIN="test")}):
            import helper as h
        previous = [4, 12, "gate"]
        identity = [4, 33, "gate"]
        saved = h.record(b'{"demo":{"value":true}}', (1000, 1000), 0o644)
        modified = h.record(b'{"demo":{"value":false}}', (1000, 1000), 0o644)
        frame = dict(files={h.CONFIG: saved}, deps={}, directory=True, version="test", services={})
        journal = dict(identity=previous, current=frame, pending=frame, previous=None)
        args = SimpleNamespace(action="recover", address="192.168.1.87", adopt=[], commit="")
        events = []
        with contextlib.ExitStack() as stack:
            def replace(name, **kwargs):
                return stack.enter_context(patch.object(h, name, **kwargs))
            replace("FILES", new=[Path(h.CONFIG)])
            replace("TREES", new={})
            replace("locked", side_effect=lambda: contextlib.nullcontext(identity))
            replace("local")
            replace("read", return_value=journal)
            replace("Services").return_value.run.return_value = "inactive"
            contents = replace("file", return_value=saved)
            backup = replace("backup_recovery_record")
            persist = replace("persist")
            for name in ("stabilize", "stop", "apply_files", "start"):
                replace(name)
            replace("postflight", side_effect=lambda svc, target, *args: target)

            h.run(args, events.append)
            self.assertIn("SG1 folder identifier", events[0]["label"])
            self.assertEqual(events[-1]["status"], "preview")
            args.commit = events[-1]["plan"]
            backup.assert_not_called()
            persist.assert_not_called()

            contents.return_value = modified
            with self.assertRaisesRegex(u.Conflict, "changed setting values"):
                h.run(args, events.append)
            backup.assert_not_called()
            persist.assert_not_called()

            contents.return_value = saved
            h.run(args, events.append)
            backup.assert_called_once()
            self.assertEqual(persist.call_args.args[0]["identity"], identity)
            self.assertIsNone(persist.call_args.args[0]["pending"])
            self.assertEqual(events[-1]["status"], "verified")

    def test_interrupted_recovery_explains_config_conflict(self):
        import sys
        from types import SimpleNamespace
        with patch.dict(sys.modules, {"desktop_pin": SimpleNamespace(VERSION="test", PIN="test")}):
            import helper as h
        path = Path(h.CONFIG)
        saved = h.record(b'{"demo":{"value":"saved-secret"},"removed":{"value":true}}', (1000, 1000), 0o644)
        current = h.record(b'{"demo":{"value":"current-secret"},"added":{"value":false}}', (0, 1000), 0o600)
        frame = {"files": {h.CONFIG: saved}, "deps": {}}
        with patch.object(h, "FILES", [path]), patch.object(h, "file", return_value=current):
            with self.assertRaises(u.Conflict) as error:
                h.compatible(*h.recovery_config_frames(frame, frame))
        message = str(error.exception)
        for expected in ('owner UID 0 (expected 1000)', 'permissions 0o600 (expected 0o644)',
                         'added settings: "added"', 'missing settings: "removed"', 'changed setting values: "demo"'):
            self.assertIn(expected, message)
        self.assertNotIn("secret", message)

    def test_interrupted_recovery_accepts_formatting_only(self):
        import sys
        from types import SimpleNamespace
        with patch.dict(sys.modules, {"desktop_pin": SimpleNamespace(VERSION="test", PIN="test")}):
            import helper as h
        saved = h.record(b'{"demo":{"value":true,"type":"bool"}}', (1000, 1000), 0o644)
        frame = {"files": {h.CONFIG: saved}, "deps": {}}
        for content, accepted in (
            (b'{"demo": {"type": "bool", "value": true}}\n', True),
            (b'{"demo": {"type": "bool", "value": 1}}', False),
            (b'{"demo": {"type": "bool", "value": false, "value": true}}', False),
        ):
            with self.subTest(content=content):
                actual = h.record(content, (1000, 1000), 0o644)
                with patch.object(h, "file", return_value=actual):
                    result, _ = h.recovery_config_frames(frame, frame)
                self.assertEqual(result["files"][h.CONFIG], actual if accepted else saved)
                self.assertEqual(frame["files"][h.CONFIG], saved)

    def test_interrupted_recovery_preserves_automatic_timestamps(self):
        import json
        import sys
        from types import SimpleNamespace
        with patch.dict(sys.modules, {"desktop_pin": SimpleNamespace(VERSION="test", PIN="test")}):
            import helper as h

        keys = ("fan_gate_last_update", "software_update_last_check")
        old_times = {k: {"type": "str-datetime", "protected": True, "value": "2026-12-25 01:00:00"} for k in keys}
        live_times = {k: {**v, "value": "2026-12-26 10:46:05.321"} for k, v in old_times.items()}
        base = {**old_times, "audio_enable": {"type": "bool", "value": True}}
        pending = {**base, "audio_spoken_messages_enabled": {"type": "bool", "value": True}}
        current = {**base, **live_times}

        def frame(values):
            saved = h.record(json.dumps(values).encode(), (1000, 1000), 0o644)
            return {"files": {h.CONFIG: saved}, "deps": {}}

        for live in (current, {**pending, **live_times}):
            with self.subTest(pending="audio_spoken_messages_enabled" in live):
                actual = frame(live)["files"][h.CONFIG]
                with patch.object(h, "FILES", [Path(h.CONFIG)]), patch.object(h, "file", return_value=actual):
                    old, target = h.recovery_config_frames(frame(pending), frame(base))
                    h.compatible(old, target)
                self.assertEqual(h.config_values(target["files"][h.CONFIG]), current)
        for live in (
            {**current, "audio_enable": {"type": "bool", "value": False}},
            {**current, keys[0]: {**live_times[keys[0]], "value": "invalid timestamp"}},
            {**current, keys[0]: {**live_times[keys[0]], "protected": False}},
        ):
            actual = frame(live)["files"][h.CONFIG]
            with patch.object(h, "FILES", [Path(h.CONFIG)]), patch.object(h, "file", return_value=actual):
                with self.assertRaises(u.Conflict):
                    h.compatible(*h.recovery_config_frames(frame(pending), frame(base)))

    def test_postflight_records_timestamps_written_during_startup(self):
        import json
        import sys
        from types import SimpleNamespace
        with patch.dict(sys.modules, {"desktop_pin": SimpleNamespace(VERSION="test", PIN="test")}):
            import helper as h

        def config(second, *, audio=True, mode=0o644):
            data = {key: {"type": "str-datetime", "value": f"2026-12-26 12:48:{second:02d}"}
                    for key in h.RECOVERY_TIMESTAMPS}
            data["audio_enable"] = {"type": "bool", "value": audio}
            return h.record(json.dumps(data).encode(), (1000, 1000), mode)

        services = {h.DAEMON: ["enabled", "active"], h.SERVICE: ["missing", "inactive"]}
        frame = dict(files={h.CONFIG: config(0)}, directory=True, deps={}, services=services)
        with tempfile.TemporaryDirectory() as work, contextlib.ExitStack() as stack:
            def replace(name, **kwargs):
                return stack.enter_context(patch.object(h, name, **kwargs))
            replace("BRIDGE", new=Path(work).resolve())
            replace("FILES", new=[Path(h.CONFIG)])
            replace("states", return_value=services)
            replace("check_audio")
            replace("idle")
            snapshots = replace("file", side_effect=[config(1), config(2)])
            markers = []
            result = h.postflight(None, frame, "192.168.1.87", markers.append)
            self.assertEqual(markers, [8])
            self.assertEqual(h.config_values(result["files"][h.CONFIG]), h.config_values(config(2)))
            self.assertEqual(frame["files"][h.CONFIG]["sha"], config(0)["sha"])

            for unexpected in (config(1, audio=False), config(1, mode=0o600)):
                snapshots.side_effect = [config(0), unexpected]
                with self.assertRaises(u.Conflict):
                    h.postflight(None, frame, "192.168.1.87", lambda _: None)

    def test_uninstall_preserves_regular_settings(self):
        import json
        import sys
        from types import SimpleNamespace
        with patch.dict(sys.modules, {"desktop_pin": SimpleNamespace(VERSION="test", PIN="test")}):
            import helper as h
            from package import record
        def frame(values):
            return {"files": {h.CONFIG: record(json.dumps(values).encode(), (1000, 1000), 0o644)}}
        base = frame({"audio_enable": {"type": "bool", "value": False}})
        installed = frame({"audio_enable": {"type": "bool", "value": False},
                           "audio_spoken_messages_enabled": {"type": "bool", "value": False}})
        edited = frame({"audio_enable": {"type": "bool", "value": True},
                        "audio_spoken_messages_enabled": {"type": "bool", "value": True}})
        with patch.object(h, "file", return_value=edited["files"][h.CONFIG]):
            captured = h.capture_settings(installed)
        result = h.preserve_settings(captured, base, base, installed)
        self.assertEqual(h.config_values(result["files"][h.CONFIG]),
                         {"audio_enable": {"type": "bool", "value": True}})
        altered = frame({"audio_enable": {"type": "string", "value": "true"},
                         "audio_spoken_messages_enabled": {"type": "bool", "value": True}})
        with patch.object(h, "file", return_value=altered["files"][h.CONFIG]):
            with self.assertRaises(u.Conflict):
                h.capture_settings(installed)

    def test_removal_keeps_conversation_paths_unless_requested(self):
        import sys
        from types import SimpleNamespace
        with patch.dict(sys.modules, {"desktop_pin": SimpleNamespace(VERSION="test", PIN="test")}):
            import helper as h
        keep = set(map(str, h.removal_paths(False)))
        delete = set(map(str, h.removal_paths(True)))
        self.assertEqual(keep, set())
        self.assertIn(str(h.GATE / ".spoken-messages-inbox/inbox.sqlite3"), delete)
        self.assertIn("/var/lib/sg1-spoken-messages/sent.sqlite3", delete)
        self.assertNotIn("/var/lib/sg1-spoken-messages/pairing.json", delete)
        self.assertEqual(set(map(str, h.removal_paths(False, True))),
                         {"/var/lib/sg1-spoken-messages/pairing.json", "/var/lib/sg1-spoken-messages/enrollment-probe.json"})

    def test_voice_cleanup_only_selects_unchanged_owned_files(self):
        import sys
        from types import SimpleNamespace
        with patch.dict(sys.modules, {"desktop_pin": SimpleNamespace(VERSION="test", PIN="test")}):
            import helper as h
        with tempfile.TemporaryDirectory() as work:
            gate = Path(work).resolve()
            voices = gate / ".spoken-messages-voices"
            voices.mkdir()
            existing = voices / "custom.before"
            unchanged = voices / "installed.onnx"
            edited = voices / "edited.onnx"
            existing.write_bytes(b"custom")
            unchanged.write_bytes(b"installed")
            edited.write_bytes(b"user changed it")
            journal = {"voice_assets": {str(unchanged): u.sha(b"installed"), str(edited): u.sha(b"original")}}
            with patch.object(h, "GATE", gate):
                plan = h.cleanup_plan(journal, {"deps": {}}, False, False)
            self.assertEqual(set(plan["voices"]), {str(unchanged)})
            self.assertEqual(set(plan["preserved_voices"]), {str(existing), str(edited)})
            self.assertNotIn(str(existing), plan["voices"])

    def test_uninstall_keeps_standalone_retro_and_custom_config(self):
        import sys
        from types import SimpleNamespace
        with patch.dict(sys.modules, {"desktop_pin": SimpleNamespace(VERSION="test", PIN="test")}):
            import package as p
        original = {str(path): None for path in p.RETRO_FILES}
        installed = {}
        snapshot = {name: b"original " + name.encode() for name in p.RETRO_NAMES
                    if name not in ("js/home-messages.js", "css/home-messages.css")}
        for path in p.RETRO_FILES:
            name = str(path.relative_to(p.RETRO_ROOT))
            data = b"user customized" if name == "js/config.js" else b"installed"
            installed[str(path)] = p.record(data, (1000, 1000), 0o644)
        with patch.object(p, "retro_snapshot", return_value=snapshot):
            result = p.retain_retro_on_uninstall({"files": original},
                                               {"files": installed, "retro_installed": True})
        files = result["files"]
        self.assertEqual(p.decode(files[str(p.RETRO_ROOT / "dial.html")]), snapshot["dial.html"])
        self.assertEqual(p.decode(files[str(p.RETRO_ROOT / "js/config.js")]), b"user customized")
        self.assertIsNone(files[str(p.RETRO_ROOT / "js/home-messages.js")])
        self.assertIsNone(files[str(p.RETRO_ROOT / "css/home-messages.css")])
