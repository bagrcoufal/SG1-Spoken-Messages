import tempfile
import unittest
from pathlib import Path
from sender_launch import SentHistory, authorize_composer


class HistoryTest(unittest.TestCase):
    def test_local_history(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "sent.sqlite3"
            calls = []
            def relay(action, fields):
                calls.append(action)
                return {"status": "queued" if action == "send" else "accepted"}
            sender = SentHistory(relay, path)
            def call(action, **data):
                code, result = authorize_composer(dict(action=action, **data), sender, history_enabled=True)
                self.assertEqual(code, 200)
                return result
            for n in range(22):
                payload = dict(id=f"{n:032x}", recipient="test", language="cs", text="Dobrý den.")
                call("send", **payload)
            call("send", **payload)
            call("status", id=payload["id"])
            sender = SentHistory(relay, path)
            first = call("sent")
            self.assertEqual(len(first["messages"]), 20)
            self.assertEqual(first["messages"][0]["peer_id"], "test")
            self.assertEqual(first["messages"][0]["state"], "accepted")
            self.assertEqual(first["messages"][0]["body"], payload["text"])
            self.assertEqual(len(call("sent", before=first["next"])["messages"]), 2)
            call("delete_sent", id=payload["id"])
            call("status", id=payload["id"])
            self.assertNotIn(payload["id"], [row["id"] for row in call("sent")["messages"]])
            self.assertEqual(set(calls), {"send", "status"})

    def test_peers(self):
        from spoken_mailbox import SpokenMailbox
        with tempfile.TemporaryDirectory() as folder:
            box = SpokenMailbox(Path(folder) / "inbox.sqlite3", None, None, None)
            box.dispatch("history_enable", None)
            key = "a" * 32
            box.save("First", "en", "Same", key, peer_id="one")
            box.save("Retry", "en", "Same", key, peer_id="two")
            box.save("Second", "en", "Same", peer_id="two")
            rows = box.dispatch("home_list", None)[1]["messages"]
            self.assertEqual({r["body"]: r["peer_id"] for r in rows}, {"First":"one","Second":"two"})
            box.dispatch("delete", key)
            with box.connect() as db:
                self.assertEqual(db.execute("SELECT count(*) FROM message_peers").fetchone()[0], 1)


    def test_history_off_and_storage_failure_allow_sending(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            calls = []
            def relay(action, data):
                calls.append((action, data))
                return {"status": "queued"}
            body = {"action": "send", "id": "1" * 32, "recipient": "home",
                    "language": "en", "text": "Test message"}
            path = root / "sent.sqlite3"
            sender = SentHistory(relay, path)
            self.assertEqual(authorize_composer(body, sender)[0], 200)
            self.assertFalse(path.exists())
            self.assertEqual(authorize_composer({"action": "sent"}, sender)[0], 503)
            broken = SentHistory(relay, root / "missing" / "sent.sqlite3")
            self.assertEqual(authorize_composer(body, broken, history_enabled=True)[0], 200)
            self.assertEqual(len(calls), 2)
