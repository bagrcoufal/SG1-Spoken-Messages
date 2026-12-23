"""Binary image transport. Pass the same HTTPS opener used by text messages."""
from hashlib import sha256
import json
from urllib.request import Request

import socket
from spoken_messages import LOOPBACK, PREFIX

MAX_BYTES = 100 * 1024


def request(opener, url, token, action, payload=None, binary=None):
    if not token:
        return {"error": "pairing_required"}
    headers = {"X-Stargate-Key": token}
    if binary is not None:
        payload = payload or {}
        headers.update({"Content-Type": "image/webp", "X-Image-Recipient": payload["recipient"],
                        "X-Image-Id": payload["id"]})
        data = binary
    else:
        headers["Content-Type"] = "application/json"
        data = json.dumps(payload or {}).encode()
    req = Request(url + "?image=" + action, data=data, headers=headers)
    with opener.open(req, timeout=12) as response:
        if action == "download":
            if response.headers.get_content_type() != "image/webp":
                raise ValueError("Unexpected image content type")
            result = response.read(MAX_BYTES + 1)
            if not 1 <= len(result) <= MAX_BYTES:
                raise ValueError("Invalid image size")
            return result
        return json.loads(response.read(32768))


def expect(conn, expected):
    reply = bytearray()
    while len(reply) < len(expected):
        part = conn.recv(len(expected) - len(reply))
        if not part:
            break
        reply.extend(part)
        if not expected.startswith(reply):
            break
    return reply == expected


def receive_on_gate(port, job, data):
    meta = {key: job[key] for key in ("id", "size", "sha256", "sender")}
    frame = (PREFIX + "image:" + json.dumps(meta, ensure_ascii=False)).encode()
    with socket.create_connection((LOOPBACK, port), timeout=5) as conn:
        conn.settimeout(90)
        conn.sendall(str(len(frame)).encode("ascii").ljust(8) + frame)
        if not expect(conn, b"IMAGE_READY"):
            raise ValueError("Gate did not open an incoming wormhole")
        conn.settimeout(12)
        conn.sendall(data)
        if not expect(conn, b"IMAGE_ACCEPTED"):
            raise ValueError("Gate did not accept image")


def receive_one(request_image, deliver, alarm):
    job = request_image("claim", {}).get("job")
    if not job:
        return
    outcome = "failed"
    try:
        data = request_image("download", {"id": job["id"]})
        if len(data) != job["size"] or sha256(data).hexdigest() != job["sha256"]:
            raise ValueError("Image checksum mismatch")
        alarm()
        deliver(job, data)
        outcome = "accepted"
    except (OSError, ValueError, KeyError) as error:
        print("Image delivery failed (" + type(error).__name__ + ")", flush=True)
    finally:
        for attempt in range(2):
            try:
                request_image("finish", {"id": job["id"], "outcome": outcome})
                break
            except OSError:
                if attempt:
                    raise
        print("Hosted image " + outcome, flush=True)
