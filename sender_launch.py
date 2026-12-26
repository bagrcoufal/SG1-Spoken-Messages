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
    image_action = handler.headers.get("X-SG1-Image", "")
    is_pairing = handler.path.endswith("/spoken_messages_pair")
    try:
        size = int(handler.headers.get("Content-Length", "0"))
    except ValueError:
        size = -1
    if (handler.headers.get("X-SG1-Spoken-Launch") != "1" or not origin
            or handler.headers.get("Sec-Fetch-Site", "").lower() == "cross-site"
            or handler.headers.get("Transfer-Encoding")
            or (not 0 < size <= (1048576 if image_action == "prepare" else 102400 if image_action == "send" else 4096)
                if is_pairing or is_composer or image_action else size != 0)):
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
        binary = b""
        if image_action:
            from community_pairing import local_access
            import spoken_images
            origins, networks = local_access()
            if origin not in origins or not any(source in ipaddress.ip_network(network.strip()) for network in networks.split(",")):
                response(handler, 403, {"error":"local_configuration_only"})
                return
            if image_action == "prepare":
                if handler.headers.get_content_type() not in ("image/png","image/jpeg"):
                    raise ValueError("Invalid source type")
                data = handler.rfile.read(size)
                if len(data) != size:
                    raise ValueError("Incomplete source")
                spoken_images.binary_response(handler, spoken_images.prepare_webp(data))
                return
            if image_action == "send":
                if handler.headers.get_content_type() != "image/webp":
                    raise ValueError("Invalid image type")
                binary = handler.rfile.read(size)
                if len(binary) != size:
                    raise ValueError("Incomplete image")
                spoken_images.validate_image(binary)
                values["image"] = {"action":"send", "id":handler.headers.get("X-Image-Id",""),
                                   "recipient":handler.headers.get("X-Image-Recipient",""),"size":size}
            elif image_action in ("recipients","status"):
                if handler.headers.get_content_type() != "application/json":
                    raise ValueError("Invalid request")
                body = json.loads(handler.rfile.read(size))
                values["image"] = {"action":image_action,"id":body.get("id"),"size":0}
            else:
                raise ValueError("Unknown image action")
        if is_composer and not is_pairing and not image_action:
            body = json.loads(handler.rfile.read(size))
            if not isinstance(body, dict):
                raise ValueError("Invalid composer request")
            values["composer"] = body
        if (is_composer and not is_pairing) or image_action:
            mailbox = getattr(handler.stargate, "spoken_mailbox", None)
            try:
                values["history_enabled"] = mailbox is not None and mailbox.history_enabled()
            except (OSError, sqlite3.Error):
                values["history_enabled"] = False
        with socket.socket(socket.AF_UNIX) as client:
            client.settimeout(25)
            client.connect(str(SOCKET))
            client.sendall(json.dumps(values).encode() + b"\n" + binary)
            with client.makefile("rb") as stream:
                status, result = json.loads(stream.readline(262144))
        response(handler, status, result)
    except ValueError:
        response(handler, 403, {"error": "local_configuration_only"})
    except (OSError, KeyError, TypeError):
        response(handler, 503, {"error": "community_authorization_unavailable"})


def authorize(payload, origins, networks, sender, request, pairing=None, image_request=None, binary=b""):
    try:
        source = ipaddress.ip_address(payload["source"])
    except (KeyError, ValueError, TypeError):
        return 403, {"error": "local_configuration_only"}
    if (payload.get("origin") not in origins or payload.get("sender") not in ("", sender)
            or not any(source in network for network in networks)):
        return 403, {"error": "local_configuration_only"}
    if "invite" in payload:
        return pairing(payload) if pairing else (403, {"error": "pairing_unavailable"})
    if "image" in payload:
        from urllib.error import HTTPError
        import spoken_images
        if image_request is None:
            return 503, {"error":"image_relay_unavailable"}
        image = payload["image"]
        action = image.get("action")
        if action not in ("recipients","send","status"):
            return 400, {"error":"invalid_request"}
        identifier = image.get("id")
        if action != "recipients" and (not isinstance(identifier,str) or not spoken_images.ID.fullmatch(identifier)):
            return 400, {"error":"invalid_request"}
        try:
            if action == "send":
                recipient = image.get("recipient")
                if not isinstance(recipient,str) or not re.fullmatch(r"[a-z][a-z0-9-]{0,62}",recipient):
                    return 400, {"error":"invalid_request"}
                spoken_images.validate_image(binary)
            if isinstance(request, SentHistory):
                result = request.image_request(image_request, action, image,
                    binary if action == "send" else None,
                    history_enabled=payload.get("history_enabled") is True)
            else:
                result = image_request(action, image, binary if action == "send" else None)
            return (409 if result.get("error") else 200), result
        except HTTPError as error:
            try:
                result = json.loads(error.read(4096))
            except (ValueError,OSError):
                result = {"error":"image_relay_unavailable"}
            return error.code, result
        except (OSError,ValueError,TypeError,KeyError):
            return 503, {"error":"image_relay_unavailable"}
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
    if action == "registration":
        relay = request.request if isinstance(request, SentHistory) else request
        return 200, relay(action, {})
    if action in ("sent", "delete_sent", "sent_image_read"):
        if not history_enabled or not isinstance(request, SentHistory):
            return 503, {"error": "history_unavailable"}
        try:
            result = request(action, body)
            return (404 if result.get("error") == "missing" else 200), result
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


def start_sender_socket(endpoint, origin, local_networks, request, path=SOCKET, pairing=None, image_request=None):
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
                length = payload.get("image", {}).get("size", 0)
                if type(length) is not int or not 0 <= length <= 102400:
                    return
                binary = self.rfile.read(length)
                if len(binary) != length:
                    return
                result = authorize(payload, origins, networks, sender, request, pairing, image_request, binary)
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
