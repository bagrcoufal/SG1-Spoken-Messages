"""Exercise the registration queue on a disposable PHP server."""

import json
import os
import shutil
import socket
import subprocess
import tempfile
import time
import unittest
from hashlib import sha256
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

import enrollment_probe
import subspace_enrollment
from bridge import request_json
from subspace_verify import approve_requests


@unittest.skipUnless(shutil.which("php") and find_spec("cryptography"), "Requires PHP and Ed25519")
class RelayEnrollmentTest(unittest.TestCase):
    def test_submit_verify_redeem_and_resume(self):
        address = [31, 11, 8, 19, 37, 6]
        home_key = "a" * 64
        admin_key = "b" * 64
        registry = [{"ip": "172.30.0.98", "name": "Relay fixture", "sg_address": json.dumps(address)}]
        with tempfile.TemporaryDirectory() as work:
            data = Path(work)
            config = {
                "sender_hash": sha256(b"sender").hexdigest(),
                "bridge_hash": sha256(home_key.encode()).hexdigest(),
                "pairing_admin_hash": sha256(admin_key.encode()).hexdigest(),
            }
            (data / "config.json").write_text(json.dumps(config))
            addresses = data / "addresses.json"
            addresses.write_text(json.dumps({"local_stargate_address": {"value": address}}))
            with socket.socket() as sock:
                sock.bind(("127.0.0.1", 0))
                port = sock.getsockname()[1]
            root = Path(__file__).resolve().parents[1] / "web"
            with subprocess.Popen(["php", "-S", f"127.0.0.1:{port}", "-t", str(root)],
                                  env={**os.environ, "STARGATE_MESSAGE_DATA": work},
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as php:
                try:
                    for _ in range(50):
                        try:
                            with socket.create_connection(("127.0.0.1", port), timeout=.1):
                                break
                        except OSError:
                            time.sleep(.02)
                    else:
                        self.fail("Test relay did not start")

                    def relay(action, payload, headers):
                        return request_json(f"http://127.0.0.1:{port}/index.php?pairing={action}", payload, headers)

                    def worker(action, payload):
                        return relay(action, payload, {"X-Stargate-Key": home_key})

                    local = {}
                    create_key = enrollment_probe.key_for_request
                    with patch.object(subspace_enrollment, "read_state", side_effect=lambda: dict(local)), \
                         patch.object(subspace_enrollment, "persist", side_effect=local.update), \
                         patch.object(enrollment_probe, "key_for_request", side_effect=lambda identifier: create_key(identifier, data / "proof.json")):
                        self.assertEqual(subspace_enrollment.enroll_relay(relay, addresses), "relay_enrollment_pending")
                        with self.assertRaises(HTTPError) as denied:
                            relay("enrollment-list", {}, {})
                        self.assertEqual(denied.exception.code, 401)
                        denied.exception.close()
                        approve_requests(worker, lambda: registry, lambda *args: "busy", lambda: True)
                        self.assertEqual(subspace_enrollment.enroll_relay(relay, addresses), "relay_enrollment_pending")
                        approve_requests(worker, lambda: registry, lambda *args: "verified", lambda: True)
                        pending = worker("enrollment-list", {})["pending"]
                        self.assertEqual(pending, {})
                        self.assertEqual(subspace_enrollment.enroll_relay(relay, addresses), "paired")
                        self.assertRegex(local["gate"], r"^fan-[0-9a-f]{16}$")
                        gate = local.pop("gate")  # The hosting registration survived a lost response.
                        self.assertEqual(subspace_enrollment.enroll_relay(relay, addresses), "paired")
                        self.assertEqual(local["gate"], gate)
                    with self.assertRaises(HTTPError) as denied:
                        relay("enrollment-submit", {"address": address, "public_key": "f" * 64},
                              {"X-SG1-Enrollment-Key": "e" * 64})
                    self.assertEqual(denied.exception.code, 409)
                    denied.exception.close()
                    manual_address = [1, 2, 3, 4, 5, 6]
                    manual = relay("invite", {"address": manual_address}, {"X-Stargate-Pairing-Admin": admin_key})
                    registered = relay("redeem", {"invite": manual["invite"], "address": manual_address,
                                                   "name": "Manual fixture", "bridge_hash": "c" * 64}, {})
                    self.assertRegex(registered["gate"], r"^fan-[0-9a-f]{16}$")
                finally:
                    php.terminate()
