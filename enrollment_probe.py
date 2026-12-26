"""Opt-in registration proof carried by an SG1 Subspace frame."""

import ipaddress
import json
import re
import secrets
from pathlib import Path
from time import monotonic
from community_pairing import persist, read_state

PREFIX = "SG1_ENROLLMENT_PROOF_V1:"
STATE = Path("/var/lib/sg1-spoken-messages/enrollment-probe.json")
HEX_KEY = re.compile(r"[0-9a-f]{64}")
SUBSPACE = ipaddress.ip_network("172.30.0.0/16")
VERIFIER_IP = "172.30.0.101"


def key_for_request(request_id, path=STATE):
    """Prepare the key before sending a request to the HTTPS relay."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    if not HEX_KEY.fullmatch(request_id):
        raise ValueError("Invalid registration request ID")
    state = read_state(path)
    if state.get("request_id") == request_id:
        key = Ed25519PrivateKey.from_private_bytes(bytes.fromhex(state["key"]))
    else:
        key = Ed25519PrivateKey.generate()
        raw = key.private_bytes(serialization.Encoding.Raw, serialization.PrivateFormat.Raw,
                                serialization.NoEncryption())
        persist({"request_id": request_id, "key": raw.hex()}, path)
    return key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw).hex()


def proof_input(request_id, nonce):
    return PREFIX.encode("ascii") + bytes.fromhex(request_id + nonce)


def respond(connection, source, message, idle, path=STATE, local_subspace=None):
    """Handle only the proof prefix, staying out of the dialing state machine."""
    if not message.startswith(PREFIX):
        return False
    reply = b"unavailable\n"
    if source == VERIFIER_IP and local_subspace:
        request_id, separator, nonce = message[len(PREFIX):].partition(":")
        if separator and HEX_KEY.fullmatch(request_id) and HEX_KEY.fullmatch(nonce):
            try:
                local = ipaddress.ip_address(local_subspace)
                if local in SUBSPACE and connection.getsockname()[0] == str(local):
                    state = read_state(path)
                    if state.get("request_id") == request_id:
                        if idle():
                            from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

                            key = Ed25519PrivateKey.from_private_bytes(bytes.fromhex(state["key"]))
                            signature = key.sign(proof_input(request_id, nonce))
                            reply = signature.hex().encode("ascii") + b"\n" if idle() else b"busy\n"
                        else:
                            reply = b"busy\n"
            except (ImportError, OSError, TypeError, ValueError, KeyError):
                pass
    try:
        connection.settimeout(1)
        connection.sendall(reply)
    except OSError:
        pass
    return True


def verify_peer(address, request_id, public_key, idle, *, connect=None):
    """Called by the verifier after resolving the gate's IP in the FAN catalog."""
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    if connect is None:
        from subspace_enrollment import subspace_socket

        connect = subspace_socket
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return "unverified"
    if ip not in SUBSPACE or not all(isinstance(value, str) and HEX_KEY.fullmatch(value)
                                    for value in (request_id, public_key)):
        return "unverified"
    if not idle():
        return "busy"
    nonce = secrets.token_hex(32)
    payload = (PREFIX + request_id + ":" + nonce).encode("ascii")
    try:
        with connect() as connection:
            deadline = monotonic() + 2
            connection.settimeout(2)
            connection.connect((str(ip), 3838))
            connection.sendall(str(len(payload)).encode("ascii").ljust(8) + payload)
            data = bytearray()
            while len(data) < 130 and not data.endswith(b"\n"):
                if not idle():
                    return "busy"
                remaining = deadline - monotonic()
                if remaining <= 0:
                    return "unavailable"
                connection.settimeout(remaining)
                chunk = connection.recv(130 - len(data))
                if not chunk:
                    break
                data.extend(chunk)
            reply = data.rstrip(b"\n").decode("ascii")
        if not idle() or reply == "busy":
            return "busy"
        if not re.fullmatch(r"[0-9a-f]{128}", reply):
            return "unverified"
        key = Ed25519PublicKey.from_public_bytes(bytes.fromhex(public_key))
        key.verify(bytes.fromhex(reply), proof_input(request_id, nonce))
    except OSError:
        return "unavailable"
    except (InvalidSignature, ValueError):
        return "unverified"
    return "verified"
