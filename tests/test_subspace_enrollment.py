import hashlib
import unittest
from unittest.mock import patch

from subspace_enrollment import enroll, registered_identity


class SubspaceEnrollmentTests(unittest.TestCase):
    def test_unreachable_verifier_retains_key_for_retry(self):
        state = {}
        with patch("subspace_enrollment.read_state", side_effect=lambda: dict(state)), \
                patch("subspace_enrollment.persist", side_effect=state.update):
            def unavailable(_fingerprint):
                raise TimeoutError

            self.assertEqual(enroll(self.fail, unavailable), "subspace_verifier_unavailable")
            token = state["auto_token"]

            def invitation(fingerprint):
                self.assertEqual(fingerprint, hashlib.sha256(token.encode()).hexdigest())
                return {"invite": "a" * 64, "name": "Fixture", "address": [1, 2, 3, 4, 5, 6]}

            def redeem(payload):
                self.assertEqual(payload["bridge_hash"], hashlib.sha256(token.encode()).hexdigest())
                return {"gate": "fan-0123456789abcdef"}

            self.assertEqual(enroll(redeem, invitation), "paired")
            self.assertEqual(state["token"], token)
            self.assertEqual(enroll(self.fail, self.fail), "paired")

    def test_source_has_to_match_one_registry_entry(self):
        row = {"ip": "172.30.0.200", "name": "Fixture", "sg_address": "[1,2,3,4,5,6]"}
        self.assertIsNone(registered_identity([row], "172.30.0.201"))
        self.assertIsNone(registered_identity([row, row], row["ip"]))
        self.assertEqual(registered_identity([row], row["ip"]),
                         {"name": "Fixture", "address": [1, 2, 3, 4, 5, 6]})
