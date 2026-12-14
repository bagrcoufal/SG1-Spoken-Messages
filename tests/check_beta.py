#!/usr/bin/env python3
"""Verify SG1 Spoken Messages startup and relay presence after a full reboot."""

import argparse
import json
import subprocess
import time
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


CONTROLLER = "stargate.service"
BOOT_TARGET = "multi-user.target"
# The relay expires a dispatch after 18 seconds.
OBSERVATION_SECONDS = 24
POLL_SECONDS = 3
BOOT_START_GRACE_US = 30_000_000


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def command(*args):
    result = subprocess.run(args, capture_output=True, text=True, timeout=20)
    if result.returncode:
        detail = result.stderr.strip() or result.stdout.strip()
        raise RuntimeError(f"{' '.join(args)} exited {result.returncode}: {detail}")
    return result.stdout.strip()


def unit_properties(unit):
    result = command(
        "systemctl", "show", unit,
        "--property=ActiveState,ActiveEnterTimestampMonotonic,InvocationID,UnitFileState",
    )
    return dict(line.split("=", 1) for line in result.splitlines() if "=" in line)


def active_services(receiver, check_boot):
    target_started = 0
    if check_boot:
        target_started = int(unit_properties(BOOT_TARGET).get("ActiveEnterTimestampMonotonic", "0"))
        if not target_started:
            raise RuntimeError(f"{BOOT_TARGET} has not started yet")
    invocations = {}
    for service in (CONTROLLER, receiver):
        info = unit_properties(service)
        if info.get("UnitFileState") != "enabled":
            raise RuntimeError(f"{service} is not enabled for startup")
        if info.get("ActiveState") != "active":
            raise RuntimeError(f"{service} is not active")
        started = int(info.get("ActiveEnterTimestampMonotonic", "0"))
        invocation = info.get("InvocationID")
        if not started or not invocation:
            raise RuntimeError(f"{service} has no active invocation")
        if check_boot and started > target_started + BOOT_START_GRACE_US:
            raise RuntimeError(f"{service} did not start alongside boot; reboot and rerun before restarting it manually")
        invocations[service] = invocation
    return invocations


def recipients(opener, url, origin):
    request = Request(url, data=b"{}", headers={
        "Content-Type": "application/json",
        "Origin": origin,
        "X-SG1-VPN-Sender": "1",
    })
    with opener.open(request, timeout=8) as response:
        payload = json.load(response)
    rows = payload.get("recipients") if isinstance(payload, dict) else None
    if not isinstance(rows, list) or any(
        not isinstance(row, dict) or not isinstance(row.get("id"), str) for row in rows
    ):
        raise RuntimeError("The endpoint did not return a valid recipients list")
    return {row["id"]: row for row in rows}


def ready(rows, gate_ids, language):
    for gate_id in gate_ids:
        row = rows.get(gate_id)
        if row is None:
            raise RuntimeError(f"{gate_id} is missing from the relay's recipients list")
        if row.get("busy") is not False:
            raise RuntimeError(f"{gate_id} is not idle")
        languages = row.get("languages")
        if not isinstance(languages, list) or language not in languages:
            raise RuntimeError(f"{gate_id} does not advertise {language}")


def verify(args):
    command("systemd-analyze", "verify", CONTROLLER, args.receiver)
    invocations = active_services(args.receiver, check_boot=not args.live_only)
    print("PASS systemd verification and active services", flush=True)
    if args.live_only:
        print("SKIP boot-time startup check", flush=True)
    else:
        print("PASS services started around the boot target", flush=True)

    opener = build_opener(NoRedirect())
    gate_ids = [args.gate_id, *args.peer_id]
    deadline = time.monotonic() + 45
    while True:
        try:
            ready(recipients(opener, args.recipients_url, args.origin), gate_ids, args.language)
            break
        except (OSError, ValueError, RuntimeError) as error:
            if time.monotonic() >= deadline:
                raise RuntimeError(f"Recipients did not become ready: {error}") from error
            time.sleep(POLL_SECONDS)

    deadline = time.monotonic() + OBSERVATION_SECONDS
    while time.monotonic() < deadline:
        time.sleep(min(POLL_SECONDS, max(0, deadline - time.monotonic())))
        ready(recipients(opener, args.recipients_url, args.origin), gate_ids, args.language)
    if active_services(args.receiver, check_boot=not args.live_only) != invocations:
        raise RuntimeError("A service restarted during the availability check")
    print(f"PASS relay listed {', '.join(gate_ids)} as idle for {OBSERVATION_SECONDS} s")
    print("Manual check: send one message each way and confirm the caller name, alarm, and complete playback.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--receiver", required=True, help="Local receiver systemd unit")
    parser.add_argument("--recipients-url", required=True, help="Local composer recipients endpoint")
    parser.add_argument("--origin", help="Allowed composer origin, defaults to the endpoint's origin")
    parser.add_argument("--gate-id", required=True, help="This gate's ID on the community relay")
    parser.add_argument("--peer-id", action="append", default=[], help="Additional gate ID to check")
    parser.add_argument("--language", default="en", help="Language both gates must advertise")
    parser.add_argument("--live-only", action="store_true", help="Check relay presence without qualifying this boot")
    args = parser.parse_args()
    url = urlsplit(args.recipients_url)
    if url.scheme not in ("http", "https") or not url.hostname or url.username or url.password:
        parser.error("--recipients-url must be an HTTP(S) URL without embedded credentials")
    if args.receiver == CONTROLLER or not args.receiver.endswith(".service") or args.receiver.startswith("-"):
        parser.error("--receiver must name the separate receiver .service unit")
    args.origin = args.origin or f"{url.scheme}://{url.netloc}"
    try:
        verify(args)
    except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as error:
        parser.exit(1, f"FAIL {error}\n")


if __name__ == "__main__":
    main()
