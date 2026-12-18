import os
from pathlib import Path
import json
import shutil
import socket
import tempfile
from threading import Thread
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import bridge
from install import KEY, UI_TAG, apply, change_settings
from spoken_languages import INSTALLED_LANGUAGES, LANGUAGE_SETTINGS, visible_language_settings
from spoken_messages import LOOPBACK, PREFIX, SpokenMessages, read_exact


class SpokenMessagesTests(unittest.TestCase):
    def setUp(self):
        voices = patch("spoken_messages.espeak_languages", return_value={"cs", "en", "de", "fr", "pl", "sk"})
        voices.start()
        self.addCleanup(voices.stop)
        self.config = {KEY: False, "audio_enable": True, "dialing_incoming_allowed": True}
        self.gate = SimpleNamespace(
            cfg=self.config, wormhole_active=False, centre_button_incoming=False,
            centre_button_outgoing=False, address_buffer_incoming=[],
            address_buffer_outgoing=[], fan_gate_incoming_ip=None, log=Mock(),
            addr_manager=Mock(),
        )
        self.gate.addr_manager.get_book().get_local_loopback_address.return_value = [27, 7, 15, 1, 2, 3]
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.gate.base_path = temp.name
        self.addon = SpokenMessages(self.gate)
        self.job = "c" * 32

    def request(self, data, source=LOOPBACK):
        conn = Mock()
        self.assertTrue(self.addon.handle(conn, source, PREFIX + data))
        return conn.sendall.call_args.args[0].decode()

    def start_message(self):
        return "start:" + json.dumps({"id": self.job, "text": "Test řeči.", "lang": "cs",
                                      "sender": {"id": "test-gate", "name": "Test Gate"}})

    def test_disabled_forbidden_and_busy(self):
        self.assertEqual(self.request("ready"), "disabled")
        self.assertEqual(self.request(self.start_message()), "disabled")
        self.assertEqual(self.request(self.start_message(), "192.0.2.1"), "forbidden")
        self.assertFalse(self.gate.centre_button_incoming)
        self.config[KEY] = True
        self.gate.address_buffer_outgoing.append(1)
        with patch("spoken_messages.shutil.which", return_value="/test/tool"):
            self.assertEqual(self.request(self.start_message()), "busy")
        self.assertFalse(self.gate.centre_button_incoming)

    def test_capability_report_and_unavailable_language(self):
        with patch.object(self.addon, "languages", return_value={"cs", "de"}):
            self.assertEqual(self.request("languages"), "cs,de")
            message = self.start_message().replace('"cs"', '"pl"')
            self.assertEqual(self.request(message), "invalid")

    def test_language_switch_prevents_receive_and_updates_capabilities(self):
        self.config[KEY] = True
        key = LANGUAGE_SETTINGS["cs"]
        self.config[key] = False
        self.assertNotIn("cs", self.request("languages").split(","))
        self.assertEqual(self.request(self.start_message()), "invalid")
        self.assertFalse(self.gate.centre_button_incoming)
        self.assertEqual(self.addon.mailbox.dispatch("list", None)[1]["messages"], [])

        self.config[key] = True
        self.assertIn("cs", self.request("languages").split(","))
        self.addon.mailbox.dispatch("mute_until_morning", None)
        self.assertEqual(self.request(self.start_message()), "accepted")

    def test_piper_settings_only_list_installed_complete_models(self):
        with tempfile.TemporaryDirectory() as work:
            path = Path(work)
            (path / ".venv/bin").mkdir(parents=True)
            (path / ".venv/bin/piper").touch()
            for name in ("en_US-kristin-medium", "en_US-lessac-medium"):
                (path / (name + ".onnx")).touch()
                (path / (name + ".onnx.json")).touch()
            (path / "fr_FR-siwis-medium.onnx").touch()  # Incomplete model.
            (path / "de_DE-thorsten-medium.onnx").touch()
            (path / "de_DE-thorsten-medium.onnx.json").touch()
            self.config[INSTALLED_LANGUAGES] = "en"
            with patch("spoken_messages.VOICE_DIR", path):
                settings = json.loads(change_settings(b"{}", False, {"en"}))
                details = self.gate.spoken_available_languages()
                self.assertEqual(details, {"en": {"engine": "Piper", "model": "en_US-lessac-medium"}})
                self.assertEqual(self.addon.available_languages(), {"en"})
                visible = visible_language_settings(settings, details)
                self.assertEqual(visible[LANGUAGE_SETTINGS["en"]]["voice"], details["en"])
                self.assertNotIn(LANGUAGE_SETTINGS["fr"], visible)
                self.assertNotIn(LANGUAGE_SETTINGS["de"], visible)
                self.assertNotIn(INSTALLED_LANGUAGES, visible)
                self.assertNotIn(LANGUAGE_SETTINGS["cs"], visible)
                self.assertNotIn("voice", settings[LANGUAGE_SETTINGS["en"]])
                (path / ".venv/bin/piper").unlink()
                self.assertEqual(self.gate.spoken_available_languages()["en"], {"engine": "eSpeak NG"})

    def test_new_install_enables_only_selected_languages(self):
        installed = json.loads(change_settings(b"{}", remove=False, selected_languages={"fr"}))
        self.assertTrue(installed[LANGUAGE_SETTINGS["fr"]]["value"])
        self.assertFalse(installed[LANGUAGE_SETTINGS["en"]]["value"])
        self.assertFalse(installed[LANGUAGE_SETTINGS["nl"]]["value"])

    def test_installer_populates_the_matching_portal_directory(self):
        key = "audio_spoken_messages_url"
        for endpoint, portal in (
            ("https://space.muchova.net/stargate/messages/index.php", "https://space.muchova.net/stargate/messages/"),
            ("https://127.0.0.1:8443/index.php", "https://127.0.0.1:8443/"),
        ):
            for existing in ({}, {key: {"value": ""}}):
                settings = json.loads(change_settings(
                    json.dumps(existing).encode(), remove=False, community_endpoint=endpoint
                ))
                self.assertEqual(settings[key]["value"], portal)
        custom = {key: {"value": "https://custom.example/messages/"}}
        settings = json.loads(change_settings(
            json.dumps(custom).encode(), remove=False, community_endpoint=endpoint
        ))
        self.assertEqual(settings[key]["value"], custom[key]["value"])

    def test_installer_preserves_disabled_languages(self):
        key = LANGUAGE_SETTINGS["fr"]
        before = json.dumps({key: {"type": "bool", "value": False}}).encode()
        installed = json.loads(change_settings(before, remove=False))
        self.assertFalse(installed[key]["value"])
        self.assertTrue(installed[LANGUAGE_SETTINGS["en"]]["value"])
        visible = visible_language_settings(installed, {"fr"})
        self.assertFalse(visible[key]["value"])
        self.assertNotIn(LANGUAGE_SETTINGS["en"], visible)
        self.assertIn(LANGUAGE_SETTINGS["en"], installed)
        removed = json.loads(change_settings(json.dumps(installed).encode(), remove=True))
        self.assertNotIn(key, removed)

    def test_quiet_message_stays_in_the_inbox_without_dialing_or_audio(self):
        self.config[KEY] = True
        self.addon.mailbox.dispatch("mute_until_morning", None)
        self.assertEqual(self.request("quiet"), "muted")
        with patch.object(self.addon, "render_and_play") as audio:
            self.assertEqual(self.request(self.start_message()), "accepted")
            audio.assert_not_called()
        self.assertFalse(self.gate.centre_button_incoming)
        self.assertEqual(self.gate.address_buffer_incoming, [])
        _, inbox = self.addon.mailbox.dispatch("home_list", None)
        self.assertEqual(inbox["messages"][0]["body"], "Test řeči.")

    def test_playback_and_cancel(self):
        for disable_mid_play in (False, True):
            with self.subTest(disable_mid_play=disable_mid_play):
                self.setUp()
                self.config[KEY] = True
                self.addon.run_audio = Mock()
                def audio(command, source, destination, allowed, timeout):
                    self.assertTrue(allowed())
                    if command[0] == "aplay" and disable_mid_play:
                        self.assertEqual(len(self.addon.mailbox.dispatch("list", None)[1]["messages"]), 1)
                        self.config[KEY] = False
                    return allowed()
                self.addon.run_audio.side_effect = audio
                with patch("spoken_messages.shutil.which", return_value="/test/tool"):
                    self.assertEqual(self.request(self.start_message()), "running")
                    self.assertEqual(len(set(self.gate.address_buffer_incoming)), 7)
                    self.assertEqual(self.gate.connected_planet_name, "Test Gate")
                    self.gate.wormhole_active = "incoming"
                    deadline = time.monotonic() + 2
                    result = self.request("result:" + self.job)
                    while result == "running" and time.monotonic() < deadline:
                        time.sleep(0.01)
                        result = self.request("result:" + self.job)
                    self.assertEqual(result, "accepted")
                    self.assertEqual(len(self.addon.mailbox.dispatch("list", None)[1]["messages"]), 1)
                    self.assertFalse(self.gate.wormhole_active)
                    self.assertEqual(self.addon.run_audio.call_count, 2)
                    self.assertEqual(self.request(self.start_message()), result)
                    self.assertFalse(self.gate.wormhole_active)

    def test_bridge_framing(self):
        with socket.socket() as listener:
            listener.bind((LOOPBACK, 0))
            listener.listen()
            listener.settimeout(3)
            def server():
                connection, _ = listener.accept()
                with connection:
                    command = read_exact(connection, int(read_exact(connection, 8))).decode()
                    if command == PREFIX + "ready":
                        connection.sendall(b"i")
                        connection.sendall(b"dle")
                    read_exact(connection, int(read_exact(connection, 8)))
            thread = Thread(target=server)
            thread.start()
            self.assertEqual(bridge.gate(listener.getsockname()[1], "ready"), "idle")
            thread.join(3)
            self.assertFalse(thread.is_alive())


@unittest.skipUnless(os.environ.get("SG1_UPSTREAM"), "set SG1_UPSTREAM to a clean upstream checkout")
class OriginalSoftwareTests(unittest.TestCase):
    def test_install_reinstall_remove(self):
        upstream = Path(os.environ["SG1_UPSTREAM"])
        paths = ("classes/subspace_server.py", "config/defaults-milkyway/config.json.dist", "web/config.htm", "web/js/config.js", "classes/web_server.py",
                 "classes/keyboard_manager.py", "classes/StargateMilkyWay/stargate.py")
        with tempfile.TemporaryDirectory() as work:
            target = Path(work)
            for relative in paths:
                (target / relative).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(upstream / relative, target / relative)
            active = target / "config/milkyway-config.json"
            active.write_text(json.dumps({"audio_enable": {"type": "bool", "value": False}}))
            apply(target)
            self.assertFalse(json.loads(active.read_text())[KEY]["value"])
            self.assertIn(UI_TAG.encode(), (target / "web/config.htm").read_bytes())
            self.assertIn(b"launch_browser(self)", (target / "classes/web_server.py").read_bytes())
            self.assertTrue((target / "web/js/spoken-messages.js").exists())
            self.assertTrue((target / "web/spoken-mailbox.htm").exists())
            self.assertTrue((target / "classes/spoken_mailbox.py").exists())
            self.assertIn(b"self.dhd_mailbox.press()", (target / paths[5]).read_bytes())
            self.assertIn(b"self.keyboard.dhd_mailbox.update()", (target / paths[6]).read_bytes())
            inbox = target / ".spoken-messages-inbox"
            inbox.mkdir()
            (inbox / "inbox.sqlite3").write_bytes(b"existing inbox")
            server = (target / paths[0]).read_bytes()
            self.assertEqual(server.count(b"self.spoken_messages.handle"), 1)
            config = json.loads(active.read_text())
            config[KEY]["value"] = True
            active.write_text(json.dumps(config))
            apply(target)
            self.assertTrue(json.loads(active.read_text())[KEY]["value"])
            self.assertEqual(server, (target / paths[0]).read_bytes())
            apply(target, remove=True)
            apply(target, remove=True)
            self.assertEqual((target / paths[0]).read_bytes(), (upstream / paths[0]).read_bytes())
            self.assertFalse((target / "classes/spoken_messages.py").exists())
            self.assertEqual((target / paths[2]).read_bytes(), (upstream / paths[2]).read_bytes())
            self.assertFalse((target / "web/js/spoken-messages.js").exists())
            self.assertFalse((target / "classes/sender_launch.py").exists())
            self.assertFalse((target / "classes/spoken_mailbox.py").exists())
            self.assertFalse((target / "classes/dhd_mailbox.py").exists())
            for relative in paths[5:]:
                self.assertEqual((target / relative).read_bytes(), (upstream / relative).read_bytes())
            self.assertFalse((target / "web/spoken-mailbox.htm").exists())
            self.assertEqual((inbox / "inbox.sqlite3").read_bytes(), b"existing inbox")
            self.assertEqual((target / paths[4]).read_bytes(), (upstream / paths[4]).read_bytes())
            self.assertEqual(list(json.loads(active.read_text())), ["audio_enable"])


if __name__ == "__main__":
    unittest.main()
