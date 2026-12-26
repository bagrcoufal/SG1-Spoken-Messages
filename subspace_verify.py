"""Issue bound hosting invitations to peers on the SG1 Subspace interface."""
import json
import os
import socket
import sys
import time
from urllib.error import HTTPError
from urllib.parse import urlsplit

from bridge import HTTP, gate, request_json
from community_pairing import INVITE
from enrollment_probe import verify_peer
from subspace_enrollment import COMMUNITY, REGISTRY, VERIFIER, registered_identity, subspace_socket

CALL_FIELDS = ("black_hole_connected", "address_buffer_incoming", "address_buffer_outgoing",
               "locked_chevrons_incoming", "locked_chevrons_outgoing", "centre_button_incoming",
               "centre_button_outgoing", "lamp_mode", "audio_playing")


def handle(source, fingerprint, token):
    if not INVITE.fullmatch(fingerprint):
        return {"error": "subspace_gate_unverified"}
    try:
        with HTTP.open(REGISTRY, timeout=4) as response:
            identity = registered_identity(json.loads(response.read(1024 * 1024)), source)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {"error": "subspace_registry_unavailable"}
    if identity is None:
        return {"error": "subspace_gate_unverified"}
    try:
        grant = request_json(COMMUNITY + "?pairing=subspace-invite",
                             {**identity, "bridge_hash": fingerprint},
                             {"X-Stargate-Key": token}, timeout=4)
    except HTTPError as error:
        if error.code == 409:
            return {"error": "subspace_gate_already_registered"}
        return {"error": "community_enrollment_unavailable"}
    except (OSError, ValueError):
        return {"error": "community_enrollment_unavailable"}
    return {**identity, "invite": grant["invite"]}


def main():
    token = os.environ["STARGATE_MESSENGER_TOKEN"]
    interface = socket.if_nametoindex("subspace")
    with subspace_socket() as service:
        service.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        service.bind(VERIFIER)
        service.listen(8)
        service.settimeout(10)
        while socket.if_nametoindex("subspace") == interface:
            try:
                conn, peer = service.accept()
            except TimeoutError:
                continue
            with conn:
                conn.settimeout(1)
                try:
                    with conn.makefile("rb") as stream:
                        fingerprint = stream.readline(66).strip().decode("ascii")
                    conn.sendall(json.dumps(handle(peer[0], fingerprint, token)).encode() + b"\n")
                except (OSError, ValueError, KeyError, TypeError):
                    continue
    raise RuntimeError("The Subspace interface was replaced")


def approve_requests(request, registry, check_peer, idle):
    if not idle():
        return
    pending = request("enrollment-list", {}).get("pending", {})
    if not pending or not idle():
        return
    rows = registry()
    for request_id, entry in pending.items():
        if not idle():
            break
        address = entry["address"]
        matches = []
        for row in rows:
            try:
                if json.loads(row["sg_address"]) == address:
                    matches.append(row["ip"])
            except (TypeError, KeyError, ValueError):
                continue
        if len(matches) != 1:
            continue
        peer = matches[0]
        identity = registered_identity(rows, peer)
        if identity and check_peer(peer, request_id, entry["public_key"], idle) == "verified" and idle():
            request("enrollment-approve", {**identity, "request_id": request_id, "public_key": entry["public_key"]})


def relay_worker():
    token = os.environ["STARGATE_MESSENGER_TOKEN"]
    port = int(os.getenv("SG1_SUBSPACE_PORT", "3838"))
    status_url = os.getenv("SG1_ENROLLMENT_LOCAL_STATUS_URL", "")
    if status_url:
        parts = urlsplit(status_url)
        if (parts.scheme != "http" or not parts.hostname or parts.username is not None
                or parts.path != "/stargate/get/dialing_status" or parts.query or parts.fragment):
            raise ValueError("Invalid local SG1 status URL")

    def request(action, payload):
        return request_json(f"{COMMUNITY}?pairing={action}", payload, {"X-Stargate-Key": token})

    def registry():
        with HTTP.open(REGISTRY, timeout=4) as response:
            return json.loads(response.read(1024 * 1024))

    def idle():
        if status_url:
            with HTTP.open(status_url, timeout=1) as response:
                state = json.loads(response.read(65536))
            return state.get("wormhole_active") is False and not any(state.get(field) for field in CALL_FIELDS)
        return gate(port, "ready") == "idle"

    last_error = None
    while True:
        try:
            approve_requests(request, registry, verify_peer, idle)
            last_error = None
        except (OSError, ValueError, TypeError, KeyError, ImportError) as error:
            if type(error) != last_error:
                print(f"Enrollment verifier: {type(error).__name__}", flush=True)
            last_error = type(error)
        time.sleep(8)


if __name__ == "__main__":
    (relay_worker if sys.argv[1:] == ["--relay"] else main)()
