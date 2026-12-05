from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from community_pairing import read_state, redeem


class PairingTests(unittest.TestCase):
    def test_key_is_private_and_reused_if_the_portal_response_is_lost(self):
        endpoint = "https://example.com/messages/index.php"
        invitation = endpoint + "#invite=" + "a" * 64
        address = [7, 8, 9, 10, 11, 12]
        data = []

        def exchange(payload):
            data.append(payload)
            if len(data) == 1:
                raise TimeoutError
            return {"gate": "fan-" + "0" * 16}

        with TemporaryDirectory() as work:
            path = Path(work) / "pairing.json"
            with self.assertRaises(TimeoutError):
                redeem(endpoint, invitation, "FAN gate", address, exchange, path)
            key = read_state(path)["token"]
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            gate = redeem(endpoint, invitation, "FAN gate", address, exchange, path)
            self.assertEqual(read_state(path), {"gate": gate, "token": key})
            self.assertEqual(data[0], data[1])
            self.assertEqual(data[0]["bridge_hash"], sha256(key.encode()).hexdigest())
            self.assertNotIn(key, data[0].values())
            self.assertEqual(redeem(endpoint, invitation, "FAN gate", address, exchange, path), gate)
            self.assertEqual(len(data), 2)
