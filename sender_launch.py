"""Exchange a trusted SG1 browser click for a single-use community login."""
import sqlite3
import ipaddress
import json
import re
import socket
import socketserver
from pathlib import Path
from threading import Thread
from urllib.parse import urljoin, urlsplit

from sent_history import SentHistory

SOCKET = Path("/run/sg1-spoken-messages/sender.sock")
TICKET = re.compile(r"[a-f0-9]{64}")


def browser_source(handler):
    peer = ipaddress.ip_address(handler.client_address[0])
    forwarded = handler.headers.get("X-Forwarded-For", "")
    if peer.is_loopback and forwarded:
        # Stock Apache appends the actual peer IP after any value supplied by the client.
        return ipaddress.ip_address(forwarded.rsplit(",", 1)[-1].strip())
    return peer


def response(handler, status, data):
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Cache-Control", "no-store")
    handler.end_headers()
    handler.wfile.write(json.dumps(data).encode())


def launch_browser(handler):
    origin = handler.headers.get("Origin", "")
    is_composer = handler.headers.get("X-SG1-Spoken-Composer") == "1"
    is_pairing = handler.path.endswith("/spoken_messages_pair")
    try:
        size = int(handler.headers.get("Content-Length", "0"))
    except ValueError:
        size = -1
    if (handler.headers.get("X-SG1-Spoken-Launch") != "1" or not origin
            or handler.headers.get("Sec-Fetch-Site", "").lower() == "cross-site"
            or handler.headers.get("Transfer-Encoding")
            or (not 0 < size <= 4096 if is_pairing or is_composer else size != 0)):
        response(handler, 403, {"error": "same_origin_required"})
        return
    try:
        source = browser_source(handler)
        cfg = handler.stargate.cfg
        if not cfg.get("audio_spoken_messages_enabled"):
            response(handler, 403, {"error": "spoken_messages_disabled"})
            return
        values = {"origin": origin, "source": str(source), "sender": cfg.get("audio_spoken_messages_url")}
        if is_pairing:
            body = json.loads(handler.rfile.read(size))
            book = handler.stargate.addr_manager.get_book()
            values.update({"invite": body["invite"], "name": book.get_local_gate_name(), "address": book.get_local_address()})
        if is_composer and not is_pairing:
            body = json.loads(handler.rfile.read(size))
            if not isinstance(body, dict):
                raise ValueError("Invalid composer request")
            values["composer"] = body
            mailbox = getattr(handler.stargate, "spoken_mailbox", None)
            try:
                values["history_enabled"] = mailbox is not None and mailbox.history_enabled()
            except (OSError, sqlite3.Error):
                values["history_enabled"] = False
        with socket.socket(socket.AF_UNIX) as client:
            client.settimeout(25)
            client.connect(str(SOCKET))
            client.sendall(json.dumps(values).encode() + b"\n")
            with client.makefile("rb") as stream:
                status, result = json.loads(stream.readline(262144))
        response(handler, status, result)
    except ValueError:
        response(handler, 403, {"error": "local_configuration_only"})
    except (OSError, KeyError, TypeError):
        response(handler, 503, {"error": "community_authorization_unavailable"})


def authorize(payload, origins, networks, sender, request, pairing=None):
    try:
        source = ipaddress.ip_address(payload["source"])
    except (KeyError, ValueError, TypeError):
        return 403, {"error": "local_configuration_only"}
    if (payload.get("origin") not in origins or payload.get("sender") not in ("", sender)
            or not any(source in network for network in networks)):
        return 403, {"error": "local_configuration_only"}
    if "invite" in payload:
        return pairing(payload) if pairing else (403, {"error": "pairing_unavailable"})
    if "composer" in payload:
        return authorize_composer(payload["composer"], request, payload.get("history_enabled") is True)
    try:
        result = request("launch", {})
        if result.get("error") == "pairing_required":
            return 409, result
        ticket = result["ticket"]
        if not isinstance(ticket, str) or not TICKET.fullmatch(ticket):
            raise ValueError("invalid ticket")
        return 200, {"url": sender, "ticket": ticket}
    except (OSError, KeyError, TypeError, ValueError):
        return 503, {"error": "community_authorization_unavailable"}


def authorize_composer(body, request, history_enabled=False):
    from urllib.error import HTTPError
    from spoken_translation import providers, translate_draft

    action = body.get("action")
    if action in ("sent", "delete_sent"):
        if not history_enabled or not isinstance(request, SentHistory):
            return 503, {"error": "history_unavailable"}
        try:
            return 200, request(action, body)
        except (KeyError, ValueError, TypeError):
            return 400, {"error": "invalid_request"}
        except OSError:
            return 503, {"error": "history_unavailable"}
    if action not in ("recipients", "translate", "send", "status"):
        return 400, {"error": "invalid_request"}
    args = {key: body[key] for key in ("id", "recipient", "language", "text") if key in body}
    try:
        if action == "translate":
            return translate_draft(body)
        relay = request.request if not history_enabled and isinstance(request, SentHistory) else request
        result = relay(action, args)
        if result.get("error") == "pairing_required":
            return 409, result
        if action == "recipients":
            result["translators"] = providers()
        return 200, result
    except HTTPError as error:
        if 400 <= error.code < 500:
            try:
                result = json.loads(error.read(4096))
                return error.code, {"error": result.get("error", "request_rejected")}
            except (ValueError, AttributeError, OSError):
                return error.code, {"error": "request_rejected"}
        return 503, {"error": "community_authorization_unavailable"}
    except (OSError, KeyError, TypeError, ValueError):
        return 503, {"error": "community_authorization_unavailable"}


def start_sender_socket(endpoint, origin, local_networks, request, path=SOCKET, pairing=None):
    origins = (origin,) if isinstance(origin, str) else tuple(origin)
    for value in origins:
        parts = urlsplit(value)
        if (parts.scheme not in ("http", "https") or not parts.hostname or parts.username is not None
                or parts.path or parts.query or parts.fragment):
            raise ValueError("SG1_LOCAL_ORIGIN must be the exact origin of the SG1 web UI")
    networks = [ipaddress.ip_network(network.strip()) for network in local_networks.split(",")]
    sender = urljoin(endpoint, "./")

    class Handler(socketserver.StreamRequestHandler):
        def handle(self):
            self.connection.settimeout(2)
            try:
                payload = json.loads(self.rfile.readline(16384))
                result = authorize(payload, origins, networks, sender, request, pairing)
            except (OSError, ValueError, TypeError):
                return
            self.wfile.write(json.dumps(result).encode() + b"\n")

    if path.exists():
        # Preserve a running instance's socket.
        with socket.socket(socket.AF_UNIX) as probe:
            probe.settimeout(1)
            try:
                probe.connect(str(path))
            except ConnectionRefusedError:
                path.unlink()
            else:
                raise RuntimeError("The sender authorization service is already running")
    class SenderServer(socketserver.ThreadingUnixStreamServer):
        daemon_threads = True

    server = SenderServer(str(path), Handler)
    path.chmod(0o660)
    Thread(target=server.serve_forever, daemon=True, name="sg1-sender-launch").start()
    return server
