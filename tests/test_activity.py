from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from spoken_mailbox import call_history, record_stock_call


class ActivityTests(unittest.TestCase):
    def test_stock_calls_exclude_message_loopback(self):
        with TemporaryDirectory() as work:
            (Path(work) / "config").mkdir()
            gate = SimpleNamespace(base_path=work, dialing_log=SimpleNamespace(),
                log=Mock(), fan_gate_incoming_ip="127.0.0.1",
                address_buffer_outgoing=[1, 2, 3, 4, 5, 6, 7],
                connected_planet_name="Test gate")
            self.assertEqual(call_history(gate), [])
            record_stock_call(gate, "Inbound")
            self.assertEqual(call_history(gate), [])
            record_stock_call(gate, "Outbound")
            record_stock_call(gate, "Failed")
            gate.fan_gate_incoming_ip = "192.168.1.25"
            record_stock_call(gate, "Inbound")
            self.assertEqual([(row["activity"], row["status"]) for row in call_history(gate)],
                             [("Inbound", "Established"), ("Failed", "Failed"),
                              ("Outbound", "Established")])
            self.assertEqual(call_history(gate)[-1]["gate_address"], [1, 2, 3, 4, 5, 6, 7])

    def test_existing_call_history_remains_authoritative(self):
        with TemporaryDirectory() as work:
            history = [{"activity": "Outbound"}]
            gate = SimpleNamespace(base_path=work, dialing_log=SimpleNamespace(get_history=lambda: history))
            record_stock_call(gate, "Outbound")
            self.assertEqual(call_history(gate), history)
            self.assertEqual(list(Path(work).iterdir()), [])

    def test_official_history_files_are_not_rewritten(self):
        from retro_home import history_changes

        with TemporaryDirectory() as work:
            retro = Path(work)
            (retro / "js").mkdir()
            history = retro / "history.html"
            history.write_text("official history page")
            logic = retro / "js/history.js"
            logic.write_text("official history script")
            nav = retro / "js/navigation.js"
            nav.write_text("original navigation")
            patched = history_changes(retro, nav)
            self.assertNotIn(history, patched)
            self.assertNotIn(logic, patched)
            self.assertNotIn(retro / "activity.html", patched)
            self.assertIn(b'import("./activity.js?v=3")', patched[nav][0])
            nav.write_bytes(patched[nav][0])
            self.assertEqual(patched, history_changes(retro, nav))
