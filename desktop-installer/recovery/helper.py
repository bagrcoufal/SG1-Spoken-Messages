#!/usr/bin/env python3
"""Call as root from a private, verified package. No network except the local SG1 status API."""

import argparse
import fcntl
import hashlib
import http.client
import ipaddress
import json
import os
import re
import socket
import stat
import shutil
import subprocess
import sys
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from package import ACTIVITY_FILES, HISTORY_FILES, BRIDGE, CORE_FILES, IMAGE_FILES, LEGACY_CORE_FILES, PROBE_FILES, DAEMON, FILES, GATE, PINS, RETRO_FILES, RETRO_PANEL_FILES, RETRO_ROOT, SERVICE, TREES, build, record, retain_retro_on_uninstall
from services import Services
from uninstall import Conflict, capture, decode, put, same, save, sha

STATE = Path("/var/lib/sg1-installer-recovery")
JOURNAL = STATE / "session.json"
UNITS = (DAEMON, SERVICE)
STEPS = [
    "Validated request",
    "Checked current state",
    "Prepared plan",
    "Saved recovery point",
    "Stopped services",
    "Applied files and dependencies",
    "Restored service settings",
    "Checked files and services",
    "Verified gate readiness",
]


def syncdir(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def persist(obj):
    save(JOURNAL, obj)
    syncdir(STATE)


def require(ok, message):
    if not ok:
        raise Conflict(message)


def safe(p):
    require(p.resolve() == p and not p.is_symlink(), "Unsafe path " + str(p))
    return p


def file(p):
    safe(p)
    if p.exists():
        require(
            p.stat().st_size <= 8 * 1024 * 1024 and not os.listxattr(p),
            "Unsupported metadata or size " + str(p),
        )
    return capture(p)


def tree(path):
    """Only move explicitly staged private runtimes, preserving every byte."""
    safe(path)
    if not path.exists():
        return None
    require(path.is_dir(), "Invalid dependency path")
    h = hashlib.sha256()
    for p in [path] + sorted(path.rglob("*")):
        s = p.lstat()
        require(
            stat.S_ISDIR(s.st_mode) or (stat.S_ISREG(s.st_mode) and s.st_nlink == 1),
            "Unsupported dependency link or special file",
        )
        h.update(json.dumps([str(p.relative_to(path)), s.st_uid, s.st_gid, s.st_mode]).encode())
        if stat.S_ISREG(s.st_mode):
            with p.open("rb") as f:
                while data := f.read(1048576):
                    h.update(data)
    return h.hexdigest()


def idle(addr, wait=0):
    end = time.monotonic() + wait
    while True:
        try:
            c = http.client.HTTPConnection(addr, 80, timeout=2)
            try:
                c.request("GET", "/stargate/get/dialing_status")
                r = c.getresponse()
                if r.status != 200:
                    # The stock web server can return HTTP 503 while SG1
                    # initializes even though systemd already reports active.
                    raise OSError("Status unavailable")
                data = json.loads(r.read(65536))
                require(
                    isinstance(data, dict)
                    and data.get("wormhole_active") is False
                    and not any(
                        data.get(k)
                        for k in (
                            "black_hole_connected",
                            "address_buffer_outgoing",
                            "address_buffer_incoming",
                            "locked_chevrons_incoming",
                            "locked_chevrons_outgoing",
                            "lamp_mode",
                            "audio_playing",
                            "message_playing",
                            "dialing",
                            "incoming_call",
                        )
                    ),
                    "Gate busy or invalid status",
                )
                return
            finally:
                c.close()
        except (OSError, http.client.HTTPException, json.JSONDecodeError):
            if time.monotonic() >= end:
                raise Conflict("Status unavailable")
            time.sleep(0.25)


def local(addr):
    ip = ipaddress.IPv4Address(addr)
    require(
        ip.is_loopback
        or any(
            ip in ipaddress.ip_network(x)
            for x in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")
        ),
        "Local address required",
    )
    with socket.socket() as sock:
        sock.bind((str(ip), 0))


@contextmanager
def locked():
    require(os.geteuid() == 0, "Root required")
    directory = Path(__file__).resolve().parent
    for path in (directory, *directory.parents):
        st = path.stat()
        require(
            st.st_uid == 0 and not st.st_mode & 0o022, "Use a private root-owned installer path"
        )
    safe(STATE).mkdir(mode=0o700, exist_ok=True)
    st = STATE.stat()
    require(st.st_uid == 0 and stat.S_IMODE(st.st_mode) == 0o700, "Private state required")
    fd = os.open(STATE, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    gate = os.open(safe(GATE), os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        for item in [fd, gate]:
            fcntl.flock(item, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield [os.fstat(gate).st_dev, os.fstat(gate).st_ino, socket.gethostname()]
    finally:
        os.close(gate)
        os.close(fd)


def identity_changes(saved, current):
    require(isinstance(saved, list) and len(saved) == 3, "Invalid recovery identity")
    return [label for left, right, label in zip(saved, current, (
        "file system", "SG1 folder identifier", "Raspberry Pi hostname",
    )) if left != right]


def read(identity, *, allow_interrupted_rebind=False):
    safe(JOURNAL)
    if not JOURNAL.exists():
        return None
    st = JOURNAL.lstat()
    require(
        stat.S_ISREG(st.st_mode)
        and st.st_nlink == 1
        and st.st_uid == 0
        and not st.st_mode & 0o077,
        "Private journal required",
    )
    checksum, raw = json.loads(JOURNAL.read_bytes())
    require(sha(raw.encode()) == checksum, "Corrupt journal")
    j = json.loads(raw)
    changed = identity_changes(j["identity"], identity)
    if changed:
        require(allow_interrupted_rebind and j.get("pending") and not j.get("cleanup"),
                "Recovery record does not match this installation. Changed: " + ", ".join(changed) +
                ". Share this report before replacing the backup.")
    require(j.get("schema", 1) in (1, 2), "Unknown recovery journal version. Use the original installer.")
    frames = [j[k] for k in ("base", "current", "previous", "pending") if j.get(k) is not None]
    new_paths = set(map(str, PROBE_FILES))
    if frames and all(not (set(frame["files"]) & new_paths) for frame in frames):
        require(all(file(p) is None for p in PROBE_FILES), "Existing enrollment integration requires review")
        for frame in frames:
            frame["files"].update(dict.fromkeys(new_paths))
    # The released desktop 0.9 manifest can be extended with untouched Retro
    # files. The older lab helper used a different core manifest and stays intact.
    old_core = set(map(str, LEGACY_CORE_FILES))
    old_full = old_core | set(map(str, set(RETRO_FILES) - set(ACTIVITY_FILES + HISTORY_FILES)))
    if j.get("pending") and all(set(frame["files"]) == old_full for frame in frames):
        # 1.0 never managed these image and Retro files. Read adjacent Retro
        # files as-is in both states so the interrupted transaction cannot change them.
        require(all(file(p) is None for p in IMAGE_FILES),
                "Existing unmanaged image integration; review it before recovering")
        additions = {str(p): None for p in IMAGE_FILES}
        additions.update({str(p): file(p) for p in ACTIVITY_FILES + HISTORY_FILES})
        for frame in frames:
            frame["files"].update(additions)
    elif all(set(frame["files"]) in (old_core, old_full) for frame in frames):
        require(not j.get("pending") and not j.get("cleanup"),
                "Finish the previous recovery operation before upgrading")
        require(all(file(p) is None for p in IMAGE_FILES),
                "Existing unmanaged image integration; review it before upgrading")
        for frame in frames:
            frame["files"].update({str(p): None for p in IMAGE_FILES})
    if all(set(frame["files"]) == set(map(str, CORE_FILES)) for frame in frames):
        additions = {str(p): file(p) for p in RETRO_FILES if p not in ACTIVITY_FILES + HISTORY_FILES}
        for frame in frames:
            frame["files"].update(additions)
    prior_manifest = set(map(str, set(FILES) - set(ACTIVITY_FILES + HISTORY_FILES)))
    if all(set(frame["files"]) == prior_manifest for frame in frames):
        require(not j.get("pending") and not j.get("cleanup"),
                "Finish the previous recovery operation before upgrading")
        require(all(file(p) is None for p in ACTIVITY_FILES),
                "Existing unmanaged activity page; review it before upgrading")
        for frame in frames:
            frame["files"].update({str(p): None for p in ACTIVITY_FILES})
    prior_manifest = set(map(str, set(FILES) - set(HISTORY_FILES)))
    if all(set(frame["files"]) == prior_manifest for frame in frames):
        require(not j.get("pending") and not j.get("cleanup"),
                "Finish the previous recovery operation before upgrading")
        additions = {str(p): file(p) for p in HISTORY_FILES}
        for frame in frames:
            frame["files"].update(additions)
    for k in ("base", "current", "previous", "pending"):
        item = j.get(k)
        if item is None:
            continue
        require(
            set(item["files"]) == set(map(str, FILES)) and set(item["services"]) == set(UNITS),
            "Incompatible recovery journal: use the original 0.2-lab.2 recovery helper for this older format.",
        )
        for record in item["files"].values():
            if record:
                decode(record)
        require(set(item["deps"]) <= set(map(str, TREES)), "Invalid dependency manifest")
    if not j.get("pending") and not j.get("cleanup"):
        # Retro assets which were never altered by this installer may be
        # changed by other add-ons or the user. Preserve their live bytes.
        for path in RETRO_FILES:
            key = str(path)
            if all(same(frame["files"][key], frames[0]["files"][key]) for frame in frames):
                current = file(path)
                for frame in frames:
                    frame["files"][key] = current
            elif path not in RETRO_PANEL_FILES and j["current"].get("retro_installed"):
                # The standalone Retro files remain editable even when we
                # supplied the initial snapshot. Only the panel is managed.
                current = file(path)
                for frame in frames:
                    if frame.get("retro_installed"):
                        frame["files"][key] = current
    j["schema"] = 2
    return j


def backup_recovery_record():
    snapshot = capture(JOURNAL)
    require(snapshot is not None, "Missing recovery record")
    backup = safe(STATE / ("session-before-rebind-" + snapshot["sha"] + ".json"))
    existing = capture(backup)
    if existing is None:
        put(backup, snapshot)
        syncdir(STATE)
    else:
        require(same(existing, snapshot), "Recovery record backup differs")


def files():
    return {str(p): file(p) for p in FILES}


def compatible(old, new, labels=("before the operation", "after the operation")):
    for p in FILES:
        v = file(p)
        candidates = [s["files"][str(p)] for s in (old, new)]
        if not any(same(v, saved) for saved in candidates):
            details = "; ".join(f"{name}: {file_difference(p, saved, v)}" for name, saved in
                                zip(labels, candidates))
            raise Conflict(f"Recovery stopped at {p}. Compared with {details}. "
                           "Share this report before restoring or replacing the file.")
    for p, q in TREES.items():
        key = str(p)
        expected = old["deps"].get(key) or new["deps"].get(key)
        if expected:
            require(
                (tree(p), tree(q)) in [(expected, None), (None, expected)],
                "Dependency conflict: " + key,
            )


CONFIG = str(GATE / "config/milkyway-config.json")
FILE_METADATA = ("uid", "gid", "mode")
RECOVERY_TIMESTAMPS = ("fan_gate_last_update", "software_update_last_check")


def unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key")
        result[key] = value
    return result


def config_values(snapshot):
    try:
        values = json.loads(decode(snapshot), object_pairs_hook=unique_keys)
        require(isinstance(values, dict) and all(
            isinstance(item, dict) and "value" in item for item in values.values()
        ), "Invalid SG1 configuration")
        return values
    except (TypeError, ValueError, KeyError) as error:
        raise Conflict("Invalid SG1 configuration") from error


def config_schema(values):
    return {key: {k: v for k, v in item.items() if k != "value"}
            for key, item in values.items()}


def json_content(value):
    return json.dumps(value, sort_keys=True)


def file_difference(path, expected, actual):
    if expected is None:
        return "unexpected file" if actual else "file absent as expected"
    if actual is None:
        return "file missing"
    differences = []
    for field, label in zip(FILE_METADATA, ("owner UID", "group GID", "permissions")):
        saved, current = expected[field], actual[field]
        if saved != current:
            display = oct if field == "mode" else str
            differences.append(f"{label} {display(current)} (expected {display(saved)})")
    if expected["sha"] == actual["sha"]:
        return ", ".join(differences) or "matches"
    if str(path) != CONFIG:
        return ", ".join([*differences, "file content changed"])

    try:
        saved, current = config_values(expected), config_values(actual)
    except Conflict as error:
        return ", ".join([*differences, str(error)])
    saved_schema, current_schema = config_schema(saved), config_schema(current)
    common = saved.keys() & current.keys()
    for label, keys in (
        ("added settings", current.keys() - saved.keys()),
        ("missing settings", saved.keys() - current.keys()),
        ("changed setting definitions", [k for k in common if json_content(saved_schema[k]) != json_content(current_schema[k])]),
        ("changed setting values", [k for k in common if json_content(saved[k]["value"]) != json_content(current[k]["value"])]),
    ):
        if keys:
            names = ", ".join(json.dumps(k[:64]) for k in sorted(keys)[:8])
            suffix = f" and {len(keys) - 8} more" if len(keys) > 8 else ""
            differences.append(f"{label}: {names}{suffix}")
    if json_content(saved) == json_content(current):
        differences.append("only JSON formatting or key order changed")
    return ", ".join(differences)


def copy_recovery_timestamps(saved, current):
    settings = config_schema(saved)
    current_settings = config_schema(current)
    for key in RECOVERY_TIMESTAMPS:
        if key not in saved or key not in current:
            continue
        if settings[key].get("type") != "str-datetime" or settings[key] != current_settings[key]:
            continue
        try:
            for entry in (saved[key], current[key]):
                datetime.fromisoformat(entry["value"])
        except (TypeError, ValueError):
            continue
        saved[key]["value"] = current[key]["value"]
    return saved


def recovery_config_frames(old, target):
    """Accept formatting and the two timestamps written automatically by SG1."""
    actual = file(Path(CONFIG))
    candidates = [s["files"][CONFIG] for s in (old, target)]
    if actual is None:
        return old, target
    try:
        current = config_values(actual)
        if not any(
            saved and all(saved[k] == actual[k] for k in FILE_METADATA)
            and json_content(copy_recovery_timestamps(config_values(saved), current)) == json_content(current)
            for saved in candidates
        ):
            return old, target
        if not any(same(actual, saved) for saved in candidates):
            old = {**old, "files": {**old["files"], CONFIG: actual}}
        saved_target = candidates[1]
        if saved_target:
            wanted = copy_recovery_timestamps(config_values(saved_target), current)
            if json_content(wanted) != json_content(config_values(saved_target)):
                if json_content(wanted) == json_content(current) and all(
                    saved_target[k] == actual[k] for k in FILE_METADATA
                ):
                    updated = actual
                else:
                    data = (json.dumps(wanted, ensure_ascii=False, indent=2) + "\n").encode()
                    updated = record(data, (saved_target["uid"], saved_target["gid"]),
                                     saved_target["mode"], saved_target)
                target = {**target, "files": {**target["files"], CONFIG: updated}}
    except Conflict:
        # Leave invalid JSON to the conflict report below.
        return old, target
    return old, target


def capture_settings(frame):
    """Accept normal configuration values; still reject schema and file metadata edits."""
    expected = frame["files"][CONFIG]
    actual = file(Path(CONFIG))
    if not expected or not actual or any(expected[k] != actual[k] for k in FILE_METADATA):
        raise Conflict(f"Configuration conflict at {CONFIG}: {file_difference(Path(CONFIG), expected, actual)}")
    if json_content(config_schema(config_values(expected))) != json_content(config_schema(config_values(actual))):
        raise Conflict(f"Configuration definitions changed at {CONFIG}: {file_difference(Path(CONFIG), expected, actual)}")
    return {**frame, "files": {**frame["files"], CONFIG: actual}}


def preserve_settings(old, target, original, previous):
    current = config_values(old["files"][CONFIG])
    wanted = config_values(target["files"][CONFIG])
    baseline = config_values(original["files"][CONFIG])
    schema = config_schema(current)
    previous_values = config_values(previous["files"][CONFIG])
    for key in wanted.keys() & current.keys():
        # Standard SG1 preferences survive uninstall, rollback and update.
        # Plugin preferences survive when the target has a compatible schema
        # and the operation did not explicitly change that setting.
        if schema[key] != config_schema({key: wanted[key]})[key]:
            continue
        if key in baseline or key == "audio_spoken_messages_enabled" or (key in previous_values and wanted[key]["value"] == previous_values[key]["value"]):
            wanted[key]["value"] = current[key]["value"]
    saved = target["files"][CONFIG]
    if wanted == config_values(saved):
        return target
    data = (json.dumps(wanted, ensure_ascii=False, indent=2) + "\n").encode()
    return {**target, "files": {**target["files"], CONFIG: record(
        data, (saved["uid"], saved["gid"]), saved["mode"], saved)}}


def verify_files(frame, *, running=False):
    for p in FILES:
        actual, expected = file(p), frame["files"][str(p)]
        if not same(actual, expected):
            if running and str(p) == CONFIG and actual and expected and all(
                actual[k] == expected[k] for k in FILE_METADATA
            ):
                current = config_values(actual)
                planned = copy_recovery_timestamps(config_values(expected), current)
                if json_content(planned) == json_content(current):
                    frame = {**frame, "files": {**frame["files"], CONFIG: actual}}
                    continue
            raise Conflict(f"File differs from the saved installation at {p}: {file_difference(p, expected, actual)}")
    for name, digest in frame["deps"].items():
        require(tree(Path(name)) == digest, "Modified runtime: " + name)
    require(safe(BRIDGE).is_dir() == frame["directory"], "Receiver directory changed")
    return frame


def apply_files(old, new, progress=lambda fraction: None):
    compatible(old, new)
    if new["directory"] and not BRIDGE.exists():
        BRIDGE.mkdir(mode=0o755)
        BRIDGE.chmod(0o755)
        syncdir(BRIDGE.parent)
    total = len(FILES) + len(TREES) + 1
    for index, p in enumerate(FILES):
        progress(index / total)
        now = file(p)
        want = new["files"][str(p)]
        if same(now, want):
            continue
        require(same(now, old["files"][str(p)]), "Changed during write: " + str(p))
        if want and p in RETRO_FILES:
            safe(p.parent).mkdir(parents=True, exist_ok=True)
        put(p, want)
        syncdir(p.parent)
    for index, (p, q) in enumerate(TREES.items(), len(FILES)):
        progress(index / total)
        name = str(p)
        if old["deps"].get(name) == new["deps"].get(name):
            continue
        src, dst = (q, p) if name in new["deps"] else (p, q)
        if not dst.exists():
            require(
                tree(src) == (old["deps"].get(name) or new["deps"].get(name)),
                "Modified dependency",
            )
            src.rename(dst)
            syncdir(src.parent)
            syncdir(dst.parent)
    if not any(new["files"][str(p)] for p in RETRO_FILES) and RETRO_ROOT.is_dir():
        for directory in sorted({p.parent for p in RETRO_FILES}, key=lambda p: len(p.parts), reverse=True):
            if directory.is_dir() and not any(directory.iterdir()):
                directory.rmdir()
    if not new["directory"] and BRIDGE.exists():
        BRIDGE.rmdir()
        syncdir(BRIDGE.parent)
    progress((total - 1) / total)
    verify_files(new)
    progress(1)


def states(svc):
    return {name: svc.read(name) for name in UNITS}


def stabilize(svc):
    # Only for an interrupted operation while holding the private journal lock.
    for name in reversed(UNITS):
        state = svc.run("show", name, "-p", "ActiveState", "--value").strip()
        if state in ("failed", "activating", "deactivating"):
            svc.run("stop", name)
            svc.run("reset-failed", name)


def stop(svc):
    for n in reversed(UNITS):
        if svc.read(n)[1] == "active":
            svc.run("stop", n)
    if svc.read(SERVICE)[0] == "enabled":
        svc.run("disable", SERVICE)


def start(svc, target):
    svc.run("daemon-reload")
    svc.activate(target["services"], [SERVICE, DAEMON])


def check_audio(frame):
    if frame["version"] == "original":
        return
    codes = set(frame["languages"].split(","))
    voices = GATE / ".spoken-messages-voices"
    env = {"PATH": "/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1", "LANG": "C.UTF-8"}

    def invoke(args):
        r = subprocess.run(
            ["/usr/sbin/runuser", "-u", "pi", "--", *map(str, args)],
            env=env,
            cwd="/",
            capture_output=True,
            input=b"Test.",
            timeout=35,
        )
        require(r.returncode == 0, "Runtime verification failed")
        return r.stdout

    require((voices / ".venv/bin/piper").is_file(), "Piper runtime missing")
    if (voices / ".venv/bin/piper").is_file():
        from spoken_messages import VOICE_MODELS
        for code in codes:
            models = [voices / (name + ".onnx") for name in VOICE_MODELS[code]]
            models = [p for p in models if p.is_file() and Path(str(p) + ".json").is_file()]
            require(bool(models), "Voice model missing")
            model = safe(models[0])
            require(safe(Path(str(model) + ".json")).is_file(), "Voice config missing")
            data = invoke([voices / ".venv/bin/piper", "-m", model, "-f", "-"])
            require(data.startswith(b"RIFF") and len(data) > 44, "Piper returned no WAV")
    if frame.get("offline"):
        pairs = [pair for code in codes - {"en"} for pair in ("en-" + code, code + "-en")]
        require(bool(pairs), "No translation pairs")
        for pair in pairs:
            loc = BRIDGE / "opus" / pair
            require(
                all(
                    (loc / n).is_file()
                    for n in ("model.bin", "config.json", "source.spm", "target.spm")
                ),
                "OPUS model incomplete",
            )
            require(
                invoke(
                    [
                        BRIDGE / "opus/.venv/bin/python",
                        "-I",
                        "-B",
                        BRIDGE / "translate_opus.py",
                        loc,
                        pair,
                    ]
                ).strip(),
                "No translation",
            )


def postflight(svc, target, addr, emit, progress=lambda step, fraction: None):
    target = verify_files(target, running=True)
    progress(7, 1 / 3)
    require(states(svc) == target["services"], "Service verification failed")
    progress(7, 2 / 3)
    check_audio(target)
    progress(7, 1)
    emit(8)
    idle(addr, 35)
    progress(8, 1 / 12)
    if target["services"][SERVICE][1] == "active":
        # A Type=simple receiver may exit after the manager reports "active".
        for index in range(10):
            time.sleep(1)
            require(states(svc) == target["services"], "Receiver unstable")
            progress(8, (index + 2) / 12)
        require(
            svc.run("show", SERVICE, "-p", "NRestarts", "--value").strip() == "0",
            "Receiver restarting",
        )
    idle(addr)
    target = verify_files(target, running=True)
    require(states(svc) == target["services"], "Final service check failed")
    progress(8, 1)
    return target


def ensure_removable(target, reference):
    if not target["directory"] and BRIDGE.is_dir():
        owned = {p for p in FILES if p.parent == BRIDGE and reference["files"][str(p)]}
        owned.update(Path(p) for p in reference["deps"])
        require(not (set(BRIDGE.iterdir()) - owned - {BRIDGE / "__pycache__"}), "Unmanaged receiver files present")


def removal_paths(delete_conversations, reset_pairing=False):
    """Only explicit data choices, not arbitrary pre-existing directories."""
    receiver_state = Path("/var/lib/sg1-spoken-messages")
    paths = []
    if reset_pairing:
        paths.append(receiver_state / "pairing.json")
        paths.append(receiver_state / "enrollment-probe.json")
    if delete_conversations:
        for db in (GATE / ".spoken-messages-inbox/inbox.sqlite3", receiver_state / "sent.sqlite3"):
            paths.extend(Path(str(db) + suffix) for suffix in ("", "-wal", "-shm", "-journal"))
    return paths


def owned_voice(path, digest):
    p = Path(path)
    require(p.parent == GATE / ".spoken-messages-voices", "Invalid voice ownership path")
    if not p.is_file() or p.is_symlink() or p.stat().st_nlink != 1:
        return False
    h = hashlib.sha256()
    with safe(p).open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            h.update(chunk)
    return h.hexdigest() == digest


def cleanup_plan(journal, old, delete_conversations, reset_pairing):
    assets = dict(journal.get("voice_assets", {}))
    removable = {p: h for p, h in assets.items() if owned_voice(p, h)}
    directory = GATE / ".spoken-messages-voices"
    preserved = sorted(str(p) for p in directory.iterdir()
                       if p.is_file() and str(p) not in removable) if safe(directory).is_dir() else []
    return dict(delete_conversations=delete_conversations, reset_pairing=reset_pairing,
                voices=removable,
                preserved_voices=preserved,
                runtimes={str(TREES[Path(p)]): digest for p, digest in old["deps"].items()})


def cleanup_changes(cleanup):
    return ([dict(change="remove", path=str(p)) for p in removal_paths(
                cleanup["delete_conversations"], cleanup.get("reset_pairing", False))]
            + [dict(change="remove", path=p) for p in cleanup.get("voices", {})]
            + [dict(change="preserve", path=p) for p in cleanup.get("preserved_voices", [])]
            + [dict(change="remove verified runtime", path=p) for p in cleanup.get("runtimes", {})])


def finish_removal(journal):
    # A durable cleanup flag makes partial deletions retryable.
    cleanup = journal["cleanup"]
    for path, digest in cleanup.get("voices", {}).items():
        if owned_voice(path, digest):
            Path(path).unlink()
    allowed = set(TREES.values())
    for name, digest in cleanup.get("runtimes", {}).items():
        path = Path(name)
        require(path in allowed, "Invalid runtime ownership path")
        if safe(path).is_dir() and tree(path) == digest:
            shutil.rmtree(path)
    for path in removal_paths(cleanup["delete_conversations"], cleanup.get("reset_pairing", False)):
        if safe(path).is_file():
            path.unlink()
    prepared = STATE / "prepared"
    if safe(prepared).is_dir():
        for item in prepared.iterdir():
            if item.is_dir() and not item.is_symlink() and re.fullmatch(r"[a-f0-9]{32,64}", item.name):
                shutil.rmtree(item)
    for path in (prepared, GATE / ".spoken-messages-voices",
                 GATE / ".spoken-messages-inbox", Path("/var/lib/sg1-spoken-messages")):
        if safe(path).is_dir() and not any(path.iterdir()):
            path.rmdir()
    JOURNAL.unlink(missing_ok=True)
    syncdir(STATE)


def run(args, report, before_commit=None):
    def progress(step, fraction):
        if args.commit:
            report(dict(status="subprogress", step=step, percent=round(fraction * 100)))

    def emit(i, label=None):
        label = label or STEPS[i - 1]
        if args.commit:
            report(dict(step=i, status="verified" if i == 9 else "done", label=label))
        elif i in (1, 2):
            report(dict(step=i + 5, status="preview-progress", label=label))

    require(
        not args.adopt or args.action in ("update", "install"),
        "Only install or update can adopt runtimes",
    )
    local(args.address)
    with locked() as identity:
        svc = Services(STATE)
        action = args.action
        j = read(identity, allow_interrupted_rebind=action == "recover")
        changed_identity = identity_changes(j["identity"], identity) if j else []
        if j and j.get("cleanup"):
            require(action == "recover", "Finish interrupted removal first")
            require(j["current"]["version"] == "original" and not j.get("pending"),
                    "Invalid removal recovery state")
            cleanup = j["cleanup"]
            digest = sha(json.dumps([identity, args.address, "cleanup", cleanup], sort_keys=True).encode())
            if not args.commit:
                report(dict(status="preview", plan=digest,
                            changes=cleanup_changes(cleanup),
                            services=j["current"]["services"]))
                return
            require(args.commit == digest, "Preview expired")
            verify_files(capture_settings(j["current"]))
            require(states(svc) == j["current"]["services"], "Service drift")
            for step in range(1, 9):
                emit(step)
            finish_removal(j)
            emit(9)
            return
        recovering = action == "recover"
        require(
            bool(j and j.get("pending")) == recovering,
            "Recovery required or no interrupted operation",
        )
        existing_assets = dict(j.get("voice_assets", {})) if j else {}
        if j and j["current"]["version"] == "original" and not recovering:
            if action == "uninstall":
                verify_files(capture_settings(j["current"]))
                require(states(svc) == j["current"]["services"], "Service drift")
                report(dict(status="unchanged"))
                return
            require(action == "install", "Already removed")
            j = None
        if not j:
            require(action == "install", "Missing original backup")
            require(
                safe(GATE / "main.py").is_file() and (GATE / "web/js").is_dir(),
                "Unsupported SG1 layout",
            )
            base = dict(
                files=files(),
                services=states(svc),
                directory=safe(BRIDGE).is_dir(),
                deps={},
                version="original",
            )
            require(base["services"][SERVICE] == ["missing", "inactive"], "Unmanaged receiver")
            j = dict(schema=2, identity=identity, base=base, current=base, previous=None, pending=None, voice_assets=existing_assets)
        emit(1, ("Recovery record identity changed: " + ", ".join(changed_identity) +
                 ". Confirm recovery only if this is the same Raspberry Pi.") if changed_identity else None)
        old = j["current"]
        preserved_runtimes = []
        if action == "uninstall":
            # A pre-existing or changed runtime cannot be safely erased.
            retained = set()
            for name, digest in old["deps"].items():
                try:
                    unchanged = tree(Path(name)) == digest
                except Conflict:
                    unchanged = False
                if not unchanged:
                    retained.add(name)
            if retained:
                old = {**old, "deps": {name: digest for name, digest in old["deps"].items() if name not in retained}}
                preserved_runtimes = sorted(retained)
        if recovering:
            target = old
            old, target = recovery_config_frames(j["pending"], target)
            compatible(old, target, labels=("pending operation", "last completed state"))
            if svc.run("show", DAEMON, "-p", "ActiveState", "--value").strip() == "active":
                idle(args.address)
        else:
            old = capture_settings(old)
            verify_files(old)
            require(
                states(svc) == old["services"] and old["services"][DAEMON][1] == "active",
                "Service drift or gate offline",
            )
            idle(args.address)
        emit(2)
        if action in ("install", "update"):
            if action == "install" and old["version"] not in ("original", args.version):
                raise Conflict("Use update to change versions")
            if action == "update":
                require(old["version"] != "original", "Install first")
            require(
                re.fullmatch(r"(?:pl|cs|en|fr|sk|de)(?:,(?:pl|cs|en|fr|sk|de))*", args.languages),
                "Unsupported voice",
            )
            deps = dict(old["deps"])
            for p, q in TREES.items():
                if ("piper" if p.name == ".venv" else "opus") in args.adopt and str(p) not in deps:
                    require(
                        not safe(p).exists()
                        and safe(q).is_dir()
                        and q.stat().st_dev
                        == (p.parent if p.parent.exists() else p.parent.parent).stat().st_dev,
                        "Invalid runtime staging",
                    )
                    require(
                        (q / "bin/piper" if p.name == ".venv" else q / ".runtime-ready").is_file(),
                        "Missing runtime",
                    )
                    if p.name == "opus":
                        codes = set(args.languages.split(",")) - {"en"}
                        require(
                            codes and (q / ".venv/bin/python").is_file(), "OPUS runtime missing"
                        )
                        for code in codes:
                            for pair in (code + "-en", "en-" + code):
                                require(
                                    all(
                                        (q / pair / n).is_file()
                                        for n in (
                                            "model.bin",
                                            "config.json",
                                            "source.spm",
                                            "target.spm",
                                        )
                                    ),
                                    "OPUS model incomplete",
                                )
                    deps[str(p)] = tree(q)
            target = dict(
                files=build(args.version, j["base"]["files"], STATE, args.languages, getattr(args, "endpoint_override", ""),
                            getattr(args, "install_retro", False) or old.get("retro_installed", False)),
                services={DAEMON: old["services"][DAEMON], SERVICE: ["enabled", "active"]},
                directory=True,
                deps=deps,
                version=args.version,
                languages=args.languages,
                offline=getattr(args, "offline", False),
                retro_installed=bool(getattr(args, "install_retro", False) or old.get("retro_installed", False)),
            )
            if old.get("retro_installed"):
                for path in RETRO_FILES:
                    if path not in RETRO_PANEL_FILES:
                        target["files"][str(path)] = old["files"][str(path)]
        elif action == "uninstall":
            target = retain_retro_on_uninstall(j["base"], old)
            if str(BRIDGE / "opus") in preserved_runtimes:
                target = {**target, "directory": True}
        elif action == "rollback":
            target = j["previous"]
            require(target is not None, "No previous generation")
        if not recovering:
            target = preserve_settings(old, target, j["base"], j["current"])
        deleting = action == "uninstall"
        delete_conversations = getattr(args, "delete_conversations", False)
        reset_pairing = getattr(args, "reset_pairing", False)
        cleanup = cleanup_plan(j, old, delete_conversations, reset_pairing) if deleting else None
        new_assets = getattr(args, "voice_assets", {}) if action in ("install", "update") else {}
        for path, digest in new_assets.items():
            require(Path(path).parent == GATE / ".spoken-messages-voices" and re.fullmatch(r"[a-f0-9]{64}", digest),
                    "Invalid planned voice asset")
        ensure_removable(target, old)
        for dep in [] if recovering else old["deps"].keys() - target["deps"].keys():
            require(not safe(TREES[Path(dep)]).exists(), "Restore destination occupied")
        changes = [
            dict(
                path=str(p),
                change="remove"
                if not target["files"][str(p)]
                else "create"
                if not old["files"][str(p)]
                else "replace",
            )
            for p in FILES
            if not same(old["files"][str(p)], target["files"][str(p)])
        ]
        if cleanup:
            changes.extend(cleanup_changes(cleanup))
            changes.extend(dict(change="preserve modified runtime", path=p) for p in preserved_runtimes)
        if changed_identity:
            changes.append(dict(change="Back up and rebind recovery record", path=str(JOURNAL)))
        changes.extend(dict(path=p, change="create voice") for p in new_assets)
        if (
            not changes
            and old["services"] == target["services"]
            and old["deps"] == target["deps"]
            and old["version"] == target["version"]
            and old.get("languages") == target.get("languages")
            and old.get("offline") == target.get("offline")
            and not recovering
        ):
            report(dict(status="unchanged"))
            return

        def stable(f):
            return {
                **f,
                "files": {
                    p: ({k: v for k, v in x.items() if k not in ("time", "data")} if x else None)
                    for p, x in f["files"].items()
                },
            }

        digest = sha(
            json.dumps(
                [identity, j["identity"], args.address, action, stable(old), stable(target), cleanup, new_assets], sort_keys=True
            ).encode()
        )
        if not args.commit:
            report(dict(step=8, status="preview-progress", label="Calculated the exact recovery plan"))
            report(
                dict(
                    status="preview",
                    plan=digest,
                    changes=changes,
                    services=target["services"],
                    runtime_moves=sorted(set(old["deps"]) ^ set(target["deps"])),
                )
            )
            return
        require(args.commit == digest, "Preview expired")
        emit(3)
        if changed_identity:
            compatible(old, target)
            backup_recovery_record()
        elif not recovering:
            verify_files(old)
            require(states(svc) == old["services"], "Service drift")
            j["current"] = old
            j["pending"] = target
            persist(j)
            read(identity)
        emit(4)
        entered = False
        try:
            if before_commit is not None:
                before_commit()
                j.setdefault("voice_assets", {}).update(new_assets)
                persist(j)
            if svc.run("show", DAEMON, "-p", "ActiveState", "--value").strip() == "active":
                idle(args.address)
            entered = True
            if recovering:
                stabilize(svc)
            stop(svc)
            if deleting and not target["directory"] and (BRIDGE / "__pycache__").is_dir():
                shutil.rmtree(safe(BRIDGE / "__pycache__"))
            emit(5)
            apply_files(old, target, lambda fraction: progress(5, fraction))
            emit(6)
            start(svc, target)
            emit(7)
            target = postflight(svc, target, args.address, emit, progress)
        except BaseException:
            if recovering:
                raise
            if entered:
                compatible(old, target)
                stabilize(svc)
                stop(svc)
                apply_files(target, old)
                start(svc, old)
                j["current"] = postflight(svc, old, args.address, lambda _: None)
            j["pending"] = None
            persist(j)
            if entered:
                report(dict(status="reverted"))
            raise
        j.update(
            identity=identity,
            current=target,
            previous=(
                j["previous"] if recovering else old if action in ("install", "update") else None
            ),
            pending=None,
            removed=target["version"] == "original",
        )
        if deleting:
            j["cleanup"] = cleanup
        persist(j)
        if deleting:
            finish_removal(j)
        emit(9)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("action", choices=["install", "update", "rollback", "uninstall", "recover"])
    p.add_argument("--address", default="127.0.0.1")
    p.add_argument("--run", required=True, type=str)
    p.add_argument("--commit")
    p.add_argument("--version", choices=PINS, default="github")
    p.add_argument("--languages", default="pl")
    p.add_argument("--delete-conversations", action="store_true")
    p.add_argument("--adopt", choices=["opus", "piper"], action="append", default=[])
    args = p.parse_args()
    if not re.fullmatch("[a-zA-Z0-9_-]{1,64}", args.run):
        p.error("invalid run")

    def report(d):
        try:
            print(json.dumps(dict(run=args.run, action=args.action, **d)), flush=True)
        except OSError:
            pass

    try:
        run(args, report)
    except Exception as e:
        report(
            dict(status="failed", reason=str(e) if isinstance(e, Conflict) else type(e).__name__)
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
