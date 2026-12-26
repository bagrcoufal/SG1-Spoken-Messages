"""Automatic enrollment over the authenticated SG1 WireGuard network."""
import hashlib
import json
import re
import secrets
import socket
from pathlib import Path
from urllib.error import HTTPError

from community_pairing import persist, read_state

COMMUNITY = "https://space.muchova.net/stargate/messages/index.php"
VERIFIER = ("172.30.0.101", 3840)
VERIFIER_ERRORS = {
    "subspace_gate_unverified", "subspace_registry_unavailable",
    "subspace_gate_already_registered", "community_enrollment_unavailable",
}
REGISTRY = "https://api.thestargateproject.com/get_fan_gates.php?galaxy=milkyway"


def enroll_relay(request, address_path=Path("/home/pi/sg1_v4/config/milkyway-addresses.json")):
    from enrollment_probe import key_for_request

    state = read_state()
    if state.get("gate"):
        return "paired"
    address = json.loads(address_path.read_text())["local_stargate_address"]["value"]
    if (not isinstance(address, list) or len(address) != 6 or
            any(type(glyph) is not int or not 1 <= glyph <= 39 for glyph in address) or len(set(address)) != 6):
        return "subspace_gate_unverified"
    token = state.get("auto_token")
    if not token:
        token = secrets.token_hex(32)
        persist({**state, "auto_token": token})
    fingerprint = hashlib.sha256(token.encode()).hexdigest()
    public = key_for_request(fingerprint)
    try:
        grant = request("enrollment-submit", {"address": address, "public_key": public},
                        {"X-SG1-Enrollment-Key": token})
    except HTTPError as error:
        if error.code == 404:
            return "relay_enrollment_unsupported"
        if error.code == 409:
            detail = json.loads(error.read(2048)).get("error")
            if detail == "subspace_gate_already_registered":
                return detail
        return "community_enrollment_unavailable"
    if grant.get("status") == "pending":
        return "relay_enrollment_pending"
    if "invite" in grant:
        if grant.get("address") != address:
            return "subspace_gate_unverified"
        grant = request("redeem", {**grant, "bridge_hash": fingerprint}, {})
    gate = grant.get("gate")
    if not isinstance(gate, str) or not re.fullmatch(r"fan-[a-f0-9]{16}", gate):
        return "community_enrollment_unavailable"
    persist({"gate": gate, "token": token})
    return "paired"


def subspace_socket():
    service = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        service.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, b"subspace\0")
        service.settimeout(12)
        return service
    except BaseException:
        service.close()
        raise


def request_invite(bridge_hash):
    with subspace_socket() as conn:
        conn.connect(VERIFIER)
        conn.sendall(bridge_hash.encode("ascii") + b"\n")
        with conn.makefile("rb") as stream:
            return json.loads(stream.readline(2048))


def enroll(exchange, invitation=request_invite):
    state = read_state()
    if state.get("gate"):
        return "paired"
    token = state.get("auto_token")
    if not token:
        token = secrets.token_hex(32)
        persist({**state, "auto_token": token})
    fingerprint = hashlib.sha256(token.encode()).hexdigest()
    try:
        grant = invitation(fingerprint)
    except (OSError, ValueError):
        return "subspace_verifier_unavailable"
    if not isinstance(grant, dict):
        return "subspace_verifier_unavailable"
    if isinstance(grant.get("error"), str) and grant["error"] in VERIFIER_ERRORS:
        return grant["error"]
    try:
        reply = exchange({**grant, "bridge_hash": fingerprint})
        gate = reply["gate"]
        if not isinstance(gate, str) or not re.fullmatch(r"fan-[a-f0-9]{16}", gate):
            raise ValueError("Invalid gate identity")
    except (OSError, ValueError, KeyError, TypeError):
        return "community_enrollment_unavailable"
    persist({"gate": gate, "token": token})
    return "paired"


def registered_identity(rows, source):
    matches = [row for row in rows if row.get("ip") == source]
    if len(matches) != 1:
        return None
    row = matches[0]
    name = row["name"]
    address = json.loads(row["sg_address"])
    if (not isinstance(name, str) or not name.strip() or not isinstance(address, list)
            or len(address) != 6 or any(type(glyph) is not int or not 1 <= glyph <= 39 for glyph in address)
            or len(set(address)) != 6):
        return None
    return {"name": name, "address": address}
