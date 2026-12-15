from contextlib import closing
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock

from spoken_mailbox import SpokenMailbox


class HeardStateTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "inbox.sqlite3"
        self.play = Mock(return_value=True)
        self.box = SpokenMailbox(self.path, lambda: True, self.play, Mock())

    def play_action(self, action, identifier=None, all_messages=False):
        status, _ = self.box.dispatch(action, identifier, all_messages=all_messages)
        self.assertEqual(status, 202)
        deadline = time.monotonic() + 3
        while self.box.current_id:
            self.assertLess(time.monotonic(), deadline)
            time.sleep(0.005)

    def test_retro_playback_updates_indicator_and_survives_restart(self):
        self.box.save("Hello", "en", "Highlander")
        message = self.box.dispatch("list", None)[1]["messages"][0]
        self.assertTrue(self.box.has_messages())
        self.play_action("listen", message["id"])
        restarted = SpokenMailbox(self.path, lambda: True, self.play, Mock())
        self.assertFalse(restarted.has_messages())
        self.assertTrue(restarted.has_messages(all_messages=True))
        self.assertEqual(restarted.dispatch("list", None)[1]["messages"][0]["heard"], 1)

    def test_all_mode_cycles_and_failure_does_not_advance(self):
        self.box.save("First", "en", "A")
        self.box.save("Second", "en", "B")
        self.play_action("play_next", all_messages=True)
        self.play.return_value = False
        self.play_action("play_next", all_messages=True)
        self.play.return_value = True
        self.play_action("play_next", all_messages=True)
        self.play_action("play_next", all_messages=True)
        self.assertEqual([call.args[0] for call in self.play.call_args_list],
                         ["First", "Second", "Second", "First"])
        self.assertFalse(self.box.has_messages())
        self.assertTrue(self.box.has_messages(all_messages=True))

    def test_legacy_database_preserves_messages_as_unheard(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("CREATE TABLE messages (id TEXT PRIMARY KEY, received_at TEXT NOT NULL, sender TEXT NOT NULL, language TEXT NOT NULL, body TEXT NOT NULL)")
            db.execute("INSERT INTO messages VALUES ('old', '2026', 'A', 'en', 'Hello')")
        self.assertTrue(self.box.has_messages())
        self.assertEqual(self.box.dispatch("home_list", None)[1]["messages"][0]["body"], "Hello")
        self.play_action("play_next")
        self.assertFalse(self.box.has_messages())
        self.assertTrue(self.box.has_messages(all_messages=True))

    def test_failed_playback_stays_unheard(self):
        self.box.save("Hello", "en", "A")
        self.play.return_value = False
        self.play_action("play_next")
        self.assertTrue(self.box.has_messages())
        self.assertEqual(self.box.dispatch("list", None)[1]["messages"][0]["heard"], 0)

    def test_dhd_config_supports_single_argument_get(self):
        from dhd_mailbox import DHDMailbox
        from types import SimpleNamespace
        class GateConfig:
            def get(self, key):
                return key == "audio_spoken_messages_dhd_all"
        gate = SimpleNamespace(cfg=GateConfig())
        dhd = DHDMailbox(SimpleNamespace(stargate=gate))
        self.assertTrue(dhd.all_messages())
