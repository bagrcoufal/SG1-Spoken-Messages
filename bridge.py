"""Send a local spoken message or connect to a compatible HTTPS queue."""
import argparse
import json
import os
import socket
import subprocess
import time
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import uuid4

from dispatch_heartbeat import start_heartbeat
from sender_launch import start_sender_socket
from spoken_messages import LANGUAGES, LOOPBACK, PREFIX, valid_text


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


def queue(url, token, action, payload):
    req = Request(
        f"{url}?bridge={action}", data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", "X-Stargate-Key": token},
    )
    with HTTP.open(req, timeout=7) as response:
        return json.load(response)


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

    origin = os.environ.get("SG1_LOCAL_ORIGIN", "")
    local_networks = os.environ.get("SG1_LOCAL_NETWORKS", "")
    if origin and local_networks:
        start_sender_socket(url, origin, local_networks, request)
    else:
        print("Set SG1_LOCAL_ORIGIN and SG1_LOCAL_NETWORKS for automatic sign-in.", flush=True)
    start_heartbeat(presence, request)
    last_error = None
    while True:
        try:
            if gate(port, "ready") == "idle":
                job = queue(url, token, "claim", {})["job"]
                if job:
                    outcome = "failed"
                    try:
                        if presence() == "idle":
                            play_notice()
                            outcome = speak(port, job["id"], job["text"], job.get("lang", lang), job.get("sender"))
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
    token = os.environ.get("STARGATE_MESSENGER_TOKEN", "")
    parts = urlsplit(url)
    if (parts.scheme != "https" or not parts.hostname or parts.username is not None
            or parts.query or parts.fragment or not token):
        parser.error("Configure a direct HTTPS endpoint and a dedicated bridge token in the environment.")
    poll(args.port, url, token, args.lang)


if __name__ == "__main__":
    main()
