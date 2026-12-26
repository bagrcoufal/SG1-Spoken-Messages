"""Prepare the desktop bundle's selected voice dependencies and run Matelv's transaction."""
import argparse
import contextlib
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys
import tarfile
import tempfile
import venv

import helper
from desktop_pin import PIN, VERSION
from package import BRIDGE, GATE, OVERLAY, SERVICE, TREES, retro_status
from uninstall import Conflict

ROOT = Path(__file__).parent
VOICES = GATE / ".spoken-messages-voices"
PIPER = VOICES / ".venv"
OPUS = BRIDGE / "opus"


def extract_addon():
    archive = ROOT / "desktop.tar"
    if hashlib.sha256(archive.read_bytes()).hexdigest() != PIN:
        raise Conflict("Unrecognized desktop add-on")
    with tarfile.open(archive) as source:
        for member in source:
            path = Path(member.name)
            if not member.isfile():
                continue
            if path.parts[0] != "addon" or ".." in path.parts or path.is_absolute():
                raise Conflict("Unsafe archive entry")
            dest = ROOT / path
            dest.parent.mkdir(parents=True, exist_ok=True)
            with dest.open("xb") as target:
                target.write(source.extractfile(member).read())
    sys.path.insert(0, str(ROOT / "addon"))


def relocate(environment, final, source=None):
    # venv copies its interpreter; console scripts must point to the final path.
    for path in (environment / "bin").iterdir():
        if path.is_file() and not path.is_symlink() and path.stat().st_size < 128 * 1024:
            data = path.read_bytes()
            if b"\x00" not in data:
                revised = data.replace(os.fsencode(source or environment), os.fsencode(final))
                if revised != data:
                    path.write_bytes(revised)
    link = environment / "lib64"
    if link.is_symlink() and os.readlink(link) == "lib":
        link.unlink()


def safe_dir(path):
    helper.safe(path)
    path.mkdir(mode=0o755, exist_ok=True)
    if not path.is_dir():
        raise Conflict("Not a directory")


def runtime_dependencies(commit=False):
    checks = {
        "python3-pil": "from PIL import features; assert features.check('webp')",
        "python3-cryptography": "from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey; Ed25519PrivateKey.generate()",
    }
    def missing_packages():
        return [package for package, check in checks.items()
                if subprocess.run(["/usr/bin/python3", "-c", check], capture_output=True).returncode]

    missing = missing_packages()
    if not missing:
        return
    command = ["apt-get", "-y", "--no-install-recommends"]
    if not commit:
        command.append("--simulate")
    command += ["install", *missing]
    if subprocess.run(command, capture_output=True, timeout=180).returncode:
        raise Conflict("Required Pi packages unavailable: " + ", ".join(missing))
    if commit and (remaining := missing_packages()):
        raise Conflict("Pi runtime check failed after installation: " + ", ".join(remaining))


def prepare(args, report_progress, journal):
    from install_voices import install_voices, select_catalog_voices
    from opus_models import REQUIRED, selected_pairs
    from install_opus import install_models

    catalogue = select_catalog_voices(args.languages)
    pairs = selected_pairs(set(args.languages.split(","))) if args.offline else ()
    voice_weight = 0.5 if pairs else 1.0

    def voices_progress(value):
        report_progress(value * voice_weight)

    def opus_progress(value):
        report_progress(voice_weight + value * (1 - voice_weight))

    helper.safe(VOICES)
    for model, (_, assets) in catalogue.items():
        for asset, digest in assets.items():
            path = VOICES / (model + ".MODEL_CARD" if asset == "MODEL_CARD" else asset)
            if path.exists() and (not path.is_file() or path.is_symlink() or
                                  hashlib.sha256(path.read_bytes()).hexdigest() != digest):
                raise Conflict("Existing local voice differs: " + path.name)
    directory = helper.STATE / "prepared"
    directory.mkdir(mode=0o700, exist_ok=True)
    run = directory / args.run
    if args.commit:
        if not run.is_dir():
            raise Conflict("Missing prepared voice files. Run a new preview.")
        report_progress(1)
    else:
        # Only the newest preview can be confirmed by this installer session.
        # Remove superseded private staging directories under the gate lock.
        for previous in directory.iterdir():
            if previous.is_dir() and not previous.is_symlink() and re.fullmatch(r"[a-f0-9]{32,64}", previous.name):
                shutil.rmtree(previous)
        run.mkdir(mode=0o700, exist_ok=False)
        safe_dir(VOICES)
        staged = TREES[PIPER]
        if not PIPER.exists() and not staged.exists():
            # Reuse the existing installer against a temporary SG1 layout.
            with tempfile.TemporaryDirectory(prefix=".prepare-", dir=VOICES) as temp:
                root = Path(temp)
                install_voices(root, catalogue=catalogue, progress=voices_progress)
                source = root / VOICES.name
                environment = source / ".venv"
                relocate(environment, PIPER)
                environment.rename(staged)
                for file in source.iterdir():
                    if file.is_file():
                        shutil.copy2(file, run / file.name)
        else:
            # Existing or prepared runtime is kept; only selected model files are staged.
            from install_voices import VOICE_SOURCE, download_voice
            total = sum(len(assets) for _, assets in catalogue.values())
            completed = 0
            for name, (folder, assets) in catalogue.items():
                for asset, digest in assets.items():
                    filename = name + ".MODEL_CARD" if asset == "MODEL_CARD" else asset
                    current = VOICES / filename
                    if current.is_file() and hashlib.sha256(current.read_bytes()).hexdigest() == digest:
                        completed += 1
                        voices_progress(completed / total)
                        continue
                    url = f"{VOICE_SOURCE}/{folder}/{asset}?download=true"
                    download_voice(url, run / filename, digest,
                                   lambda fraction: voices_progress((completed + fraction) / total))
                    completed += 1
        if pairs:
            existing = OPUS if OPUS.is_dir() else TREES[OPUS]
            if existing.exists():
                missing = [pair for pair in pairs if not all((existing / pair / name).is_file() for name in REQUIRED)]
                if missing:
                    if existing == OPUS or (journal and any(
                        str(OPUS) in (journal.get(key) or {}).get("deps", {})
                        for key in ("current", "previous", "pending")
                    )):
                        raise Conflict("Existing managed OPUS runtime does not contain all requested directions")
                    # An uncommitted preview may have staged fewer directions.
                    # Extend it in place, restoring final venv paths even after a failure.
                    relocate(existing / ".venv", existing / ".venv", source=OPUS / ".venv")
                    try:
                        install_models(pairs, root=existing, progress=opus_progress)
                    finally:
                        relocate(existing / ".venv", OPUS / ".venv")
                else:
                    opus_progress(1)
            else:
                work = Path(tempfile.mkdtemp(prefix=".sg1-opus-prepare-", dir="/opt"))
                try:
                    venv.EnvBuilder(with_pip=True, symlinks=False).create(work / ".venv")
                    install_models(pairs, root=work, progress=opus_progress)
                    relocate(work / ".venv", OPUS / ".venv")
                    work.chmod(0o755)
                    work.rename(TREES[OPUS])
                finally:
                    if work.exists():
                        shutil.rmtree(work)
    if not PIPER.exists():
        args.adopt.append("piper")
    if pairs and not OPUS.exists():
        args.adopt.append("opus")

    # Record only files that do not exist on the actual gate. An existing
    # matching voice is a user asset, even when it came from the catalogue.
    args.voice_assets = {}
    for name, (_, assets) in catalogue.items():
        for asset, digest in assets.items():
            filename = name + ".MODEL_CARD" if asset == "MODEL_CARD" else asset
            if not (VOICES / filename).exists():
                args.voice_assets[str(VOICES / filename)] = digest

    def install_models_after_confirmation():
        from install_voices import copy
        for name, (_, assets) in catalogue.items():
            for asset, digest in assets.items():
                filename = name + ".MODEL_CARD" if asset == "MODEL_CARD" else asset
                target = VOICES / filename
                source = run / filename
                if target.is_file() and hashlib.sha256(target.read_bytes()).hexdigest() == digest:
                    if str(target) in args.voice_assets:
                        raise Conflict("Voice appeared after preview: " + filename)
                    continue
                if not source.is_file() or hashlib.sha256(source.read_bytes()).hexdigest() != digest:
                    raise Conflict("Prepared model changed: " + filename)
                if target.exists():
                    raise Conflict("Existing local voice differs: " + filename)
                # Publish only if the destination is still absent. A concurrent
                # user-created file must never be replaced or claimed.
                with tempfile.TemporaryDirectory(prefix=".voice-", dir=VOICES) as temp:
                    staged = Path(temp) / filename
                    copy(lambda path=source: path.open("rb"), staged, digest)
                    os.link(staged, target)
    return install_models_after_confirmation, run


def gate_name(address):
    # The name comes from the authenticated Pi, not just LAN discovery.
    connection = http.client.HTTPConnection(address, 80, timeout=2)
    try:
        connection.request("GET", "/stargate/get/dialing_status")
        response = connection.getresponse()
        if response.status == 200:
            name = json.loads(response.read(65536)).get("gate_name")
            if isinstance(name, str) and name.strip():
                return name.strip()[:160]
    except (OSError, ValueError, AttributeError, http.client.HTTPException):
        pass
    finally:
        connection.close()
    return socket.gethostname()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["inspect", "install", "update", "rollback", "uninstall", "recover"])
    parser.add_argument("--address", required=True)
    parser.add_argument("--run", required=True)
    parser.add_argument("--commit")
    parser.add_argument("--languages", default="en")
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--delete-conversations", action="store_true")
    parser.add_argument("--reset-pairing", action="store_true")
    parser.add_argument("--install-retro", action="store_true")
    args = parser.parse_args()
    args.version, args.adopt = VERSION, []
    args.endpoint_override = ""
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", args.run):
        parser.error("Invalid run ID")

    unchanged = False
    reported_errors = (Conflict,)
    protocol_output = sys.stdout

    def report(event):
        nonlocal unchanged
        unchanged = unchanged or event.get("status") == "unchanged"
        print(json.dumps(dict(run=args.run, action=args.action, **event)), file=protocol_output, flush=True)

    try:
        if args.action == "inspect":
            helper.local(args.address)
            with helper.locked() as identity:
                journal = helper.read(identity, allow_interrupted_rebind=True)
                if journal and (journal.get("pending") or journal.get("cleanup")):
                    state = "pending"
                elif journal and journal["current"]["version"] != "original":
                    state = "managed"
                elif (not journal and
                      (helper.Services(helper.STATE).read(SERVICE) != ["missing", "inactive"]
                       or any((GATE / path).exists() for path in OVERLAY))):
                    state = "unmanaged"
                else:
                    state = "clean"
                report(dict(status="inspection", state=state,
                            rollback=bool(state == "managed" and journal.get("previous")), retro=retro_status(), name=gate_name(args.address)))
            return 0
        def progress(step, label):
            if not args.commit:
                report(dict(status="preview-progress", step=step, label=label))
            else:
                report(dict(status="preparing", label=label))

        extract_addon()
        from install_voices import DependencyPreparationError
        reported_errors = (Conflict, DependencyPreparationError)
        progress(2, "Verified and unpacked installation bundle")
        callback, prepared = None, None
        if args.action in ("install", "update"):
            # Never spend time downloading files for an unmanaged or interrupted install.
            with helper.locked() as identity:
                journal = helper.read(identity)
                if journal and (journal.get("pending") or journal.get("cleanup")):
                    raise Conflict("Interrupted transaction. Use Recover.")
                if not journal and helper.Services(helper.STATE).read(SERVICE) != ["missing", "inactive"]:
                    raise Conflict("Existing unmanaged receiver. Original backup is not available.")
                progress(3, "Checked existing installation and recovery state")
                progress(4, "Preparing selected voice models and translation dependencies")
                runtime_dependencies()
                with contextlib.redirect_stdout(sys.stderr):
                    callback, prepared = prepare(args, lambda fraction: report(dict(
                        status="subprogress", step=0 if args.commit else 4, percent=round(fraction * 100))), journal)
                progress(5, "Voice models and dependencies ready")
        else:
            progress(5, "Preparing selected recovery operation")
        def commit_dependencies():
            runtime_dependencies(commit=True)
            callback()
        helper.run(args, report, commit_dependencies if args.commit and callback else None)
        if (args.commit or unchanged) and prepared is not None:
            shutil.rmtree(prepared, ignore_errors=True)
            if prepared.parent.is_dir() and not any(prepared.parent.iterdir()):
                prepared.parent.rmdir()
    except Exception as error:
        if args.action in ("install", "update") and not args.commit:
            failed = helper.STATE / "prepared" / args.run
            if failed.is_dir() and not failed.is_symlink():
                shutil.rmtree(failed, ignore_errors=True)
        report(dict(status="failed", reason=str(error) if isinstance(error, reported_errors) else type(error).__name__))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
