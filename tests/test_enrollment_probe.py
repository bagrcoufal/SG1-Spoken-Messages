import tempfile
import unittest
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import Mock

import enrollment_probe as probe
from sender_launch import authorize_composer


class RegistrationStatusTest(unittest.TestCase):
    def test_composer_returns_registration_state_without_relay_request(self):
        running = {"receiver": "running", "registration": "paired"}
        local = Mock(return_value=running)
        self.assertEqual(authorize_composer({"action": "registration"}, local), (200, running))
        local.assert_called_once_with("registration", {})


@unittest.skipUnless(find_spec("cryptography"), "Ed25519 provider not installed")
class EnrollmentProbeTest(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.state = Path(work.name) / "registration.json"
        self.request_id = "12" * 32
        self.address = "172.30.0.98"
        self.public = probe.key_for_request(self.request_id, self.state)

    def verify(self, remote_idle, local_idle=lambda: True, source=probe.VERIFIER_IP, public=None):
        connection = Mock()
        connection.__enter__ = Mock(return_value=connection)
        connection.__exit__ = Mock(return_value=False)
        remote = Mock()
        remote.getsockname.return_value = (self.address, 3838)

        def send(frame):
            self.assertEqual(int(frame[:8]), len(frame[8:]))
            self.assertTrue(probe.respond(remote, source, frame[8:].decode(), remote_idle, self.state, self.address))

        connection.sendall.side_effect = send
        connection.recv.side_effect = lambda _: remote.sendall.call_args.args[0]
        return probe.verify_peer(self.address, self.request_id, public or self.public, local_idle,
                                 connect=lambda: connection)

    def test_proof_valid_only_for_enrolled_request_and_verifier(self):
        self.assertEqual(probe.key_for_request(self.request_id, self.state), self.public)
        self.assertEqual(self.state.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.verify(lambda: True), "verified")
        self.assertEqual(self.verify(lambda: True, source="172.30.0.55"), "unverified")
        self.assertEqual(self.verify(lambda: True, public="00" * 32), "unverified")

    def test_calls_take_precedence_at_both_ends(self):
        self.assertEqual(self.verify(lambda: False), "busy")
        self.assertEqual(self.verify(lambda: True, local_idle=Mock(side_effect=[True, False])), "busy")
        self.assertEqual(self.verify(Mock(side_effect=[True, False])), "busy")
        self.assertFalse(probe.respond(Mock(), probe.VERIFIER_IP, "!DISCONNECT", lambda: True))
