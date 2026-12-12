"""Issue bound hosting invitations to peers on the SG1 Subspace interface."""
import json
import os
import socket
from urllib.error import HTTPError

from bridge import HTTP, request_json
from community_pairing import INVITE
from subspace_enrollment import COMMUNITY, REGISTRY, VERIFIER, registered_identity, subspace_socket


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


if __name__ == "__main__":
    main()
