"""Private state and invitation exchange for an SG1 community bridge."""
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import socket
import subprocess
from tempfile import NamedTemporaryFile
from urllib.parse import parse_qs, urlsplit, urlunsplit

STATE = Path("/var/lib/sg1-spoken-messages/pairing.json")
INVITE = re.compile(r"[a-f0-9]{64}")


def local_access():
    configured_origin = os.getenv("SG1_LOCAL_ORIGIN")
    configured_networks = os.getenv("SG1_LOCAL_NETWORKS")
    if configured_origin and configured_networks:
        return (configured_origin,), configured_networks
    interfaces = json.loads(subprocess.check_output(
        ["ip", "-j", "-details", "-4", "addr", "show", "scope", "global"], text=True, timeout=2
    ))
    private = tuple(map(ipaddress.ip_network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")))
    origins, networks = set(), set()
    for interface in interfaces:
        if interface.get("link_type") != "ether":
            continue
        for info in interface.get("addr_info", []):
            value = ipaddress.ip_interface(f"{info['local']}/{info['prefixlen']}")
            if any(value.network.subnet_of(block) for block in private):
                origins.add(f"http://{value.ip}")
                networks.add(str(value.network))
    hostname = socket.gethostname().split(".")[0]
    if origins and re.fullmatch(r"[a-zA-Z0-9-]+", hostname):
        origins.add(f"http://{hostname}.local")
    if not origins or not networks:
        raise ValueError("Configure SG1_LOCAL_ORIGIN and SG1_LOCAL_NETWORKS for this installation")
    return (configured_origin,) if configured_origin else sorted(origins), configured_networks or ",".join(sorted(networks))


def read_state(path=STATE):
    if not path.exists():
        return {}
    return json.loads(path.read_text())


def persist(data, path=STATE):
    with NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        temp = Path(handle.name)
        try:
            handle.write(json.dumps(data).encode())
            handle.flush()
            os.fsync(handle.fileno())
            os.fchmod(handle.fileno(), 0o600)
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)


def redeem(endpoint, link, name, address, exchange, path=STATE):
    if not isinstance(link, str):
        raise ValueError("Invalid invitation")
    parsed = urlsplit(link.strip())
    direct = urlunsplit((parsed.scheme, parsed.netloc, parsed.path, parsed.query, ""))
    fields = parse_qs(parsed.fragment)
    code = fields.get("invite", [""])[0]
    if direct != endpoint or not INVITE.fullmatch(code):
        raise ValueError("Invitation is for another community or has an invalid format")
    state = read_state(path)
    if state.get("gate"):
        return state["gate"]
    fingerprint = hashlib.sha256(code.encode()).hexdigest()
    if state.get("pending_invite") != fingerprint:
        state = {**state, "pending_invite": fingerprint, "token": secrets.token_hex(32)}
        persist(state, path)
    proof = hashlib.sha256(state["token"].encode()).hexdigest()
    reply = exchange({"invite": code, "name": name, "address": address, "bridge_hash": proof})
    gate = reply.get("gate")
    if not isinstance(gate, str) or not re.fullmatch(r"fan-[a-f0-9]{16}", gate):
        raise ValueError("Community returned an invalid gate identity")
    persist({"gate": gate, "token": state["token"]}, path)
    return gate
