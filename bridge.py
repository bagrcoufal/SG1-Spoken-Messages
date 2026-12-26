"""Send a local spoken message or connect to a compatible HTTPS queue."""
import argparse
import json
import os
import socket
import subprocess
import time
from threading import Lock
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import uuid4

from community_pairing import local_access, read_state, redeem
from dispatch_heartbeat import start_heartbeat
import image_relay_client
from sender_launch import start_sender_socket
from sent_history import SentHistory
from spoken_languages import LANGUAGES, bridge_languages
from spoken_messages import LOOPBACK, PREFIX, valid_text
from subspace_enrollment import COMMUNITY, enroll, enroll_relay


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


HTTP = build_opener(NoRedirect())


def gate(port, command):
    with socket.create_connection((LOOPBACK, port), timeout=5) as conn:
        frames = []
        for message in (PREFIX + command, "!DISCONNECT"):
            data = message.encode("utf-8")
            frames.append(str(len(data)).encode("ascii").ljust(8) + data)
        conn.sendall(b"".join(frames))
        with conn.makefile("rb") as stream:
            return stream.read(64).decode("ascii")


def speak(port, job, text, lang, sender=None):
    if not valid_text(text) or not isinstance(lang, str) or lang not in LANGUAGES:
        return "failed"
    payload = json.dumps({"id": job, "text": text, "lang": lang, "sender": sender}, ensure_ascii=False)
    state = gate(port, "start:" + payload)
    deadline = time.monotonic() + 150
    while state == "running" and time.monotonic() < deadline:
        time.sleep(0.5)
        state = gate(port, "result:" + job)
    return state if state in ("accepted", "failed") else "failed"


def request_json(url, payload, headers=None, timeout=7):
    req = Request(
        url, data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", **(headers or {})},
    )
    with HTTP.open(req, timeout=timeout) as reply:
        return json.load(reply)


def queue(url, token, action, payload):
    return request_json(f"{url}?bridge={action}", payload, {"X-Stargate-Key": token})


def play_notice():
    alarm = os.environ.get("SG1_MESSAGE_ALARM")
    if not alarm:
        return
    try:
        subprocess.run(["aplay", "-q", "-D", "default", "-d", "2", alarm],
                       capture_output=True, check=True, timeout=4)
    except (OSError, subprocess.SubprocessError):
        print("Web message cue unavailable", flush=True)


def poll(port, url, token, lang):
    def presence():
        try:
            state = gate(port, "ready")
        except OSError:
            return "offline"
        return state if state in ("idle", "busy", "disabled") else "offline"

    def request(action, payload):
        return queue(url, token, action, payload)

    def languages():
        return bridge_languages(lambda: gate(port, "languages"))

    start_heartbeat(presence, request, languages)

    def image_request(action, payload, binary=None):
        return image_relay_client.request(HTTP, url, token, action, payload, binary)

    def image_presence():
        state = presence()
        return state if gate(port, "image_capable") == "yes" else "disabled"

    def image_alarm():
        if gate(port, "quiet") == "audible":
            play_notice()

    start_heartbeat(image_presence, lambda _action, payload: image_request("presence",payload))
    last_error = None
    while True:
        try:
            if gate(port, "ready") == "idle":
                job = queue(url, token, "claim", {})["job"]
                if not job:
                    if gate(port, "image_capable") == "yes":
                        image_relay_client.receive_one(image_request,
                            lambda task, data: image_relay_client.receive_on_gate(port, task, data), image_alarm)
                else:
                    outcome = "failed"
                    try:
                        if presence() == "idle":
                            language = job.get("lang", lang)
                            supported = languages()
                            if supported is None or language in supported:
                                if gate(port, "quiet") == "audible":
                                    play_notice()
                                outcome = speak(port, job["id"], job["text"], language, job.get("sender"))
                    except OSError:
                        pass
                    # Retry only acknowledgment, never the physical message.
                    for attempt in range(2):
                        try:
                            queue(url, token, "finish", {"id": job["id"], "outcome": outcome})
                            break
                        except OSError:
                            if attempt:
                                raise
                    print(f"Web message {outcome}", flush=True)
            last_error = None
        except (OSError, KeyError, TypeError, ValueError) as error:
            category = type(error).__name__
            if category != last_error:
                print(f"Bridge check failed ({category})", flush=True)
            last_error = category
        time.sleep(4)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=int(os.environ.get("SG1_SUBSPACE_PORT", "3838")))
    parser.add_argument("--lang", choices=sorted(LANGUAGES), default=os.environ.get("SG1_SPEECH_LANG", "en"))
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--local", action="store_true", help="read one message from stdin")
    mode.add_argument("--poll", action="store_true", help="poll an authorized HTTPS queue")
    args = parser.parse_args()
    if args.local:
        text = input().strip()
        state = gate(args.port, "ready")
        if state != "idle":
            parser.exit(1, f"Gate cannot speak now: {state}\n")
        outcome = speak(args.port, uuid4().hex, text, args.lang)
        parser.exit(0 if outcome == "accepted" else 1, outcome + "\n")
    url = os.environ.get("STARGATE_MESSENGER_URL", "")
    parts = urlsplit(url)
    if (parts.scheme != "https" or not parts.hostname or parts.username is not None
            or parts.query or parts.fragment):
        parser.error("Configure a direct HTTPS community endpoint.")
    legacy_token = os.environ.get("STARGATE_MESSENGER_TOKEN", "")

    def paired_token():
        if legacy_token:
            return legacy_token
        state = read_state()
        return state.get("token") if state.get("gate") else None

    pairing_lock = Lock()
    enrollment_status = "subspace_enrollment_pending" if url == COMMUNITY else "pairing_required"

    def request(action, payload):
        token = paired_token()
        if action == "registration":
            return {"receiver": "running", "registration": "paired" if token else enrollment_status}
        return queue(url, token, action, payload) if token else {"error": "pairing_required", "enrollment": enrollment_status}

    def image_request(action, payload, binary=None):
        return image_relay_client.request(HTTP, url, paired_token(), action, payload, binary)

    def pairing(payload):
        if not pairing_lock.acquire(blocking=False):
            return 409, {"error": "subspace_enrollment_pending"}
        try:
            return manual_pairing(payload)
        finally:
            pairing_lock.release()

    def manual_pairing(payload):
        if paired_token():
            return 200, {"paired": True}
        try:
            redeem(url, payload["invite"], payload["name"], payload["address"],
                   lambda data: request_json(f"{url}?pairing=redeem", data))
        except HTTPError as error:
            if 400 <= error.code < 500:
                return error.code, {"error": "invitation_rejected"}
            return 503, {"error": "community_authorization_unavailable"}
        except (ValueError, KeyError, TypeError):
            return 400, {"error": "invalid_invitation"}
        except OSError:
            return 503, {"error": "community_authorization_unavailable"}
        return 200, {"paired": True}

    try:
        origins, networks = local_access()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        if not legacy_token:
            parser.error(str(error))
        print("Configure the local origin and network for browser sign-in.", flush=True)
    else:
        start_sender_socket(url, origins, networks, SentHistory(request), pairing=pairing, image_request=image_request)

    token = paired_token()
    next_attempt = 0
    while not token:
        if url == COMMUNITY and time.monotonic() >= next_attempt:
            try:
                enabled = gate(args.port, "ready") in ("idle", "busy")
            except OSError:
                enabled = False
            if enabled:
                previous = enrollment_status
                enrollment_status = "subspace_enrollment_pending"
                with pairing_lock:
                    try:
                        enrollment_status = enroll_relay(
                            lambda action, data, headers: request_json(f"{url}?pairing={action}", data, headers))
                        if enrollment_status == "relay_enrollment_unsupported":
                            enrollment_status = enroll(lambda data: request_json(f"{url}?pairing=redeem", data))
                    except (OSError, ValueError, TypeError, KeyError, ImportError):
                        enrollment_status = "community_enrollment_unavailable"
                if enrollment_status != previous:
                    print(f"Automatic enrollment: {enrollment_status}", flush=True)
                next_attempt = time.monotonic() + (10 if enrollment_status == "relay_enrollment_pending" else 60)
        token = paired_token()
        if not token:
            time.sleep(2)
    poll(args.port, url, token, args.lang)


if __name__ == "__main__":
    main()
