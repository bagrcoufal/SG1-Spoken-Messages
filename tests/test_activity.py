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

    def test_existing_history_is_extended_in_place(self):
        from retro_home import history_changes

        with TemporaryDirectory() as work:
            retro = Path(work)
            (retro / "js").mkdir()
            history = retro / "history.html"
            history.write_text("""<head></head><body>
<select id="view"><option value="history">Call history</option>
<option value="failed">Failed FAN gates</option></select>
<p id="status-line"></p><tbody id="rows"></tbody>
<script type="module" src="js/history.js?v=old"></script></body>""")
            logic = retro / "js/history.js"
            logic.write_text("""function render() {}
async function load() {
  return fetchJson('/stargate/get/dialing_history');
}
function dial() {}
""")
            patched = history_changes(retro, logic)
            self.assertNotIn(retro / "activity.html", patched)
            for path, (data, _) in patched.items():
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
            self.assertIn("Failed FAN gates", history.read_text())
            self.assertIn("sg1-image", history.read_text())
            self.assertIn("function dial()", logic.read_text())
            self.assertEqual(patched, history_changes(retro, logic))
