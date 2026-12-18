from collections import deque
from email.message import Message
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic, sleep
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from spoken_mailbox import SpokenMailbox, serve_mailbox


class MailboxTest(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "inbox" / "inbox.sqlite3"
        self.ready = True
        self.resume = Event()
        self.allow_finish = True
        self.audio = deque()
        self.log = SimpleNamespace(log=lambda _: None)
        self.inbox = self.open_inbox()

    def open_inbox(self):
        return SpokenMailbox(self.path, lambda: self.ready, self.play, self.log)

    def play(self, text, lang, ready):
        self.audio.append((text, lang))
        return self.resume.wait(2) and self.allow_finish and ready()

    def messages(self):
        return self.inbox.dispatch("list", None)[1]["messages"]

    def wait_for_result(self, identifier):
        deadline = monotonic() + 3
        while monotonic() < deadline:
            status = self.inbox.dispatch("status", identifier)[1]["status"]
            if status != "playing":
                return status
            sleep(0.01)
        self.fail("Playback worker did not report a result")

    def test_persistent_metadata_and_manual_delete(self):
        self.inbox.save("Žluťoučký kůň", "cs", "Highlander")
        self.inbox = self.open_inbox()
        message, = self.messages()
        self.assertEqual(message["sender"], "Highlander")
        self.assertEqual(message["language"], "cs")
        self.assertNotIn("body", message)
        self.assertEqual(self.inbox.dispatch("delete", message["id"])[0], 200)
        self.assertEqual(self.messages(), [])

    def test_home_list_and_quiet_preference(self):
        self.inbox.save("Hello from Home", "en", "Test gate")
        self.assertNotIn("body", self.messages()[0])
        self.assertEqual(self.inbox.dispatch("home_list", None)[1]["messages"][0]["body"], "Hello from Home")
        _, result = self.inbox.dispatch("mute_until_morning", None)
        self.assertIsInstance(result["muted_until"], int)
        self.inbox = self.open_inbox()
        self.assertTrue(self.inbox.muted())
        with self.inbox.connect() as db:
            db.execute("UPDATE inbox_settings SET value = 0")
        self.assertFalse(self.inbox.muted())
        self.inbox.dispatch("mute_until_morning", None)
        self.inbox.dispatch("unmute", None)
        self.assertFalse(self.inbox.muted())

    def test_retro_playback_keeps_message(self):
        self.inbox.save("From the ring", "en", "Highlander")
        message, = self.messages()
        self.resume.set()
        self.assertEqual(self.inbox.dispatch("listen", message["id"])[0], 202)
        self.assertEqual(self.wait_for_result(message["id"]), "listened")
        self.assertEqual(list(self.audio), [("From the ring", "en")])
        self.assertEqual(self.messages(), [{**message, "heard": 1}])

    def test_successful_playback_retains_and_marks_heard(self):
        self.inbox.dispatch("history_enable", None)
        self.inbox.save("One", "en", "Highlander")
        self.inbox.save("Dva", "cs", "Highlander")
        second, first = self.messages()
        self.assertEqual(self.inbox.dispatch("play", first["id"])[0], 202)
        self.assertEqual(self.inbox.dispatch("delete", first["id"])[0], 409)
        self.assertEqual(self.inbox.dispatch("play", second["id"])[0], 409)
        self.assertEqual(len(self.messages()), 2)
        self.resume.set()
        self.assertEqual(self.wait_for_result(first["id"]), "played")
        self.assertEqual(list(self.audio), [("One", "en")])
        self.assertEqual(self.messages(), [second, dict(first, heard=1)])

    def test_history_is_on_initially_and_can_be_disabled(self):
        self.assertTrue(self.inbox.history_enabled())
        self.inbox.dispatch("history_disable", None)
        self.inbox = self.open_inbox()
        self.assertFalse(self.inbox.history_enabled())
        self.inbox.save("One", "en", "Highlander")
        message, = self.messages()
        self.resume.set()
        self.assertEqual(self.inbox.dispatch("play", message["id"])[0], 202)
        self.assertEqual(self.wait_for_result(message["id"]), "played")
        self.assertEqual(self.messages(), [])

    def test_same_delivery_id_is_saved_once(self):
        identifier = "a" * 32
        self.assertTrue(self.inbox.save("Original", "en", "Highlander", identifier))
        self.assertFalse(self.inbox.save("Retry", "en", "Highlander", identifier))
        with self.inbox.connect() as db:
            row, = db.execute("SELECT body FROM messages")
        self.assertEqual(row["body"], "Original")

    def test_inbox_rejects_nonlocal_and_cross_origin_browser_requests(self):
        self.inbox.save("A private message", "en", "Highlander")
        origin = "http://stargate.local"
        data = b'{"action":"list"}'
        with patch("spoken_mailbox.local_access", return_value=((origin,), "192.168.10.0/24")):
            for request_origin, site, forwarded, expected in (
                (origin, "same-origin", "192.168.10.20", 200),
                (origin, "same-origin", "192.168.10.20, 198.51.100.10", 403),
                (origin, "cross-site", "192.168.10.20", 403),
                ("https://unrelated.invalid", "same-origin", "192.168.10.20", 403),
            ):
                with self.subTest(origin=request_origin, site=site, forwarded=forwarded):
                    headers = Message()
                    headers["Origin"] = request_origin
                    headers["Sec-Fetch-Site"] = site
                    headers["X-Forwarded-For"] = forwarded
                    headers["X-SG1-Spoken-Mailbox"] = "1"
                    headers["Content-Type"] = "application/json"
                    headers["Content-Length"] = str(len(data))
                    handler = Mock(
                        headers=headers, rfile=BytesIO(data), wfile=BytesIO(),
                        client_address=("127.0.0.1", 1234),
                        stargate=SimpleNamespace(spoken_mailbox=self.inbox),
                    )
                    serve_mailbox(handler)
                    handler.send_response.assert_called_once_with(expected)
                    if expected == 200:
                        message, = json.loads(handler.wfile.getvalue())["messages"]
                        self.assertEqual(message["sender"], "Highlander")
                        self.assertNotIn("body", message)

    def test_incoming_call_interrupts_manual_playback(self):
        self.inbox.save("One", "en", "Highlander")
        message, = self.messages()
        self.assertEqual(self.inbox.dispatch("play", message["id"])[0], 202)
        self.ready = False
        self.resume.set()
        self.assertEqual(self.wait_for_result(message["id"]), "retained")
        self.assertEqual(self.messages(), [message])
        self.assertEqual(self.inbox.dispatch("play", message["id"])[0], 409)


if __name__ == "__main__":
    unittest.main()
