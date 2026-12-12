import tempfile
import time
import unittest
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock, patch

from dhd_mailbox import DHDMailbox
from spoken_mailbox import SpokenMailbox


class DHDMailboxTests(unittest.TestCase):
    def test_fifo_signal_and_dialing_priority(self):
        with tempfile.TemporaryDirectory() as work:
            hardware = Mock()
            playback = Mock(return_value=True)
            allow_playback = Event()
            played = []

            def play(body, language, ready):
                played.append(body)
                if not allow_playback.wait(2):
                    return False
                return playback(body, language, ready)

            mailbox = SpokenMailbox(Path(work) / "inbox.sqlite3", lambda: True, play, Mock())
            gate = SimpleNamespace(
                dialer=SimpleNamespace(type="DHDv2", hardware=hardware), spoken_mailbox=mailbox,
                wormhole_active=False, centre_button_outgoing=False, centre_button_incoming=False,
                address_buffer_incoming=[], address_buffer_outgoing=[],
            )
            dhd = DHDMailbox(SimpleNamespace(stargate=gate, is_daemon=True, dhd_test_enable=False, log=Mock()))

            def wait_for_playback():
                deadline = time.monotonic() + 2
                while mailbox.current_id:
                    self.assertLess(time.monotonic(), deadline)
                    time.sleep(0.01)

            mailbox.save("First", "en", "Source")
            mailbox.save("Second", "en", "Source")
            with patch("dhd_mailbox.monotonic", return_value=1):
                dhd.update()
            hardware.set_center_on.assert_called_once()
            self.assertTrue(dhd.press())
            dhd.release(None)
            self.assertTrue(dhd.press())
            allow_playback.set()
            wait_for_playback()
            self.assertTrue(dhd.press())  # Repeat from the same press.
            self.assertEqual(played, ["First"])
            self.assertTrue(mailbox.has_messages())
            with patch("dhd_mailbox.monotonic", return_value=2):
                dhd.update()
            hardware.clear_pixel.assert_not_called()

            dhd.release(None)
            gate.address_buffer_outgoing = [1]
            self.assertFalse(dhd.press())
            gate.address_buffer_outgoing = []
            self.assertTrue(dhd.press())
            wait_for_playback()
            self.assertEqual(played, ["First", "Second"])
            with patch("dhd_mailbox.monotonic", return_value=3):
                dhd.update()
            hardware.clear_pixel.assert_called_once_with(0)

            mailbox.save("Keep on failure", "en", "Source")
            dhd.release(None)
            playback.return_value = False
            self.assertTrue(dhd.press())
            wait_for_playback()
            self.assertTrue(mailbox.has_messages())
