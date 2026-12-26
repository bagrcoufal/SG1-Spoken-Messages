"""Build a plan using only a reviewed Jan archive and copies of the SG1 inputs."""

import base64
import io
import pwd
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path

from uninstall import Conflict, decode, same, sha
from desktop_pin import VERSION, PIN

GATE = Path("/home/pi/sg1_v4")
BRIDGE = Path("/opt/sg1-spoken-messages")
ENV = Path("/etc/sg1-spoken-messages.env")
SERVICE = "sg1-spoken-messages.service"
UNIT = Path("/etc/systemd/system") / SERVICE
DAEMON = "stargate.service"
PINS = {VERSION: ("desktop.tar", PIN)}
INPUTS = "classes/subspace_server.py classes/keyboard_manager.py classes/StargateMilkyWay/stargate.py classes/web_server.py web/config.htm config/defaults-milkyway/config.json.dist config/milkyway-config.json".split()
OVERLAY = "classes/dhd_mailbox.py classes/spoken_messages.py classes/sender_launch.py classes/sent_history.py classes/spoken_mailbox.py classes/spoken_images.py classes/community_pairing.py classes/spoken_languages.py classes/enrollment_probe.py web/js/spoken-messages.js web/spoken-mailbox.htm web/js/spoken-mailbox.js".split()
HELPERS = "community_pairing subspace_enrollment enrollment_probe sender_launch sent_history dispatch_heartbeat spoken_translation opus_models translate_opus spoken_messages spoken_mailbox spoken_languages spoken_images image_relay_client bridge".split()
FILES = (
    [GATE / n for n in INPUTS + OVERLAY] + [BRIDGE / (n + ".py") for n in HELPERS] + [UNIT, ENV]
)
for p in [UNIT] + [BRIDGE / (n + ".py") for n in HELPERS]:
    FILES.append(BRIDGE / ("." + p.name + ".packaged-sha256"))
CORE_FILES = tuple(FILES)
PROBE_FILES = tuple(p for p in CORE_FILES if p.name in ("enrollment_probe.py", ".enrollment_probe.py.packaged-sha256"))
IMAGE_FILES = tuple(p for p in CORE_FILES if p.name in (
    "spoken_images.py", "image_relay_client.py",
    ".spoken_images.py.packaged-sha256", ".image_relay_client.py.packaged-sha256"))
LEGACY_CORE_FILES = tuple(p for p in CORE_FILES if p not in IMAGE_FILES)
RETRO_ROOT = GATE / "web/retro"
RETRO_NAMES = """address_book.html css/address_book.css css/crt.css css/dial.css css/dial9.css
css/gdo.css css/info.css css/navigation.css css/startup.css css/styles.css css/symbol_overview.css
css/timer.css dial.html dial9.html fonts/7SEGMENTALDIGITALDISPLAY.ttf images/dhd.svg
images/shield.gif info.html js/address_book.js js/config.js js/crt.js js/dial.js js/gdo.js
js/helpers.js js/info.js js/navigation.js js/startup.js js/symbol_overview.js js/timer.js
symbol_overview.html js/home-messages.js css/home-messages.css""".split()
ACTIVITY_NAMES = ("activity.html", "js/activity.js", "css/activity.css")
ACTIVITY_FILES = tuple(RETRO_ROOT / name for name in ACTIVITY_NAMES)
HISTORY_NAMES = ("history.html", "js/history.js")
HISTORY_FILES = tuple(RETRO_ROOT / name for name in HISTORY_NAMES)
RETRO_FILES = tuple(RETRO_ROOT / name for name in RETRO_NAMES) + ACTIVITY_FILES + HISTORY_FILES
RETRO_REQUIRED = ("dial.html", "dial9.html", "js/dial.js", "css/dial.css", "css/dial9.css")
RETRO_PANEL_FILES = frozenset(RETRO_ROOT / name for name in (
    "dial.html", "dial9.html", "js/dial.js", "js/navigation.js", "js/home-messages.js", "css/home-messages.css", *ACTIVITY_NAMES, *HISTORY_NAMES
))
FILES.extend(RETRO_FILES)


def retro_status():
    if all((RETRO_ROOT / name).is_file() for name in RETRO_REQUIRED):
        return "present"
    return "partial" if RETRO_ROOT.exists() else "absent"


def retro_snapshot():
    raw = Path(__file__).with_name("retro.tar").read_bytes()
    expected = Path(__file__).with_name("retro-pin.txt").read_text()
    if sha(raw) != expected:
        raise Conflict("Unrecognized Retro snapshot")
    result = {}
    with tarfile.open(fileobj=io.BytesIO(raw)) as archive:
        for entry in archive:
            relative = Path(entry.name)
            if entry.isfile() and relative.parts[0] == "retro":
                name = str(Path(*relative.parts[1:]))
                if name not in RETRO_NAMES:
                    raise Conflict("Unexpected Retro asset")
                result[name] = archive.extractfile(entry).read()
    return result


def retain_retro_on_uninstall(base, installed):
    """Keep the original standalone Retro UI, including unrelated assets."""
    if not installed.get("retro_installed"):
        return base
    snapshot = retro_snapshot()
    files = dict(base["files"])
    for path in RETRO_FILES:
        key = str(path)
        current = installed["files"][key]
        if path not in RETRO_PANEL_FILES:
            files[key] = current
        elif files[key] is None:
            data = snapshot.get(str(path.relative_to(RETRO_ROOT)))
            if data is not None and current is not None:
                files[key] = record(data, (current["uid"], current["gid"]), current["mode"], current)
    return {**base, "files": files}


def stage_retro(src, dst, base, install_retro):
    retro = dst / "web/retro"
    existing = any(base[str(p)] for p in RETRO_FILES)
    if existing:
        if not all(base[str(RETRO_ROOT / name)] for name in RETRO_REQUIRED):
            if install_retro:
                raise Conflict("Incomplete existing Retro installation. Restore the original Retro files first.")
            return
        for path in RETRO_FILES:
            old = base[str(path)]
            if old:
                relative = path.relative_to(RETRO_ROOT)
                dest = retro / relative
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(decode(old))
    elif install_retro:
        for name, data in retro_snapshot().items():
            dest = retro / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)
    else:
        return
    code = """import sys
from pathlib import Path
sys.path.insert(0,sys.argv[1])
import retro_home
for path, (data, _) in retro_home.changes(Path(sys.argv[2])).items():
    if path.name in ("home-messages.js", "home-messages.css", "activity.html", "activity.js", "activity.css") and path.exists() and path.read_bytes() != data:
        raise ValueError("Existing custom Retro panel: " + path.name)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
"""
    result = subprocess.run([sys.executable, "-I", "-B", "-c", code, str(src), str(dst)],
                            capture_output=True, timeout=30)
    if result.returncode:
        raise Conflict("Retro panel incompatible with the existing layout")


TREES = {
    GATE / ".spoken-messages-voices/.venv": GATE / ".spoken-messages-voices/.sg1-prepared-venv",
    BRIDGE / "opus": Path("/opt/.sg1-prepared-opus"),
}


def record(data, owner, mode, old=None):
    return dict(
        sha=sha(data),
        data=base64.b64encode(data).decode(),
        time=time.time_ns(),
        uid=old["uid"] if old else owner[0],
        gid=old["gid"] if old else owner[1],
        mode=old["mode"] if old else mode,
    )


def build(version, base, state, languages, endpoint_override="", install_retro=False):
    archive, pin = PINS[version]
    raw = Path(__file__).with_name(archive).read_bytes()
    if sha(raw) != pin:
        raise Conflict("Unrecognized installer package")
    pi = pwd.getpwnam("pi")
    output = dict(base)
    with tempfile.TemporaryDirectory(dir=state) as tmp:
        src = Path(tmp) / "addon"
        dst = Path(tmp) / "sg1"
        src.mkdir()
        with tarfile.open(fileobj=io.BytesIO(raw)) as tf:
            for entry in tf:
                name = Path(entry.name)
                if entry.isfile() and (len(name.parts) == 2 or name.parts[1] == "retro-home"):
                    relative = Path(*name.parts[1:])
                    if ".." in relative.parts or relative.is_absolute():
                        raise Conflict("Unsafe add-on asset")
                    dest = src / relative
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.write_bytes(tf.extractfile(entry).read())
        for name in INPUTS + OVERLAY:
            path = dst / name
            path.parent.mkdir(parents=True, exist_ok=True)
            old = base[str(GATE / name)]
            if old:
                if name in OVERLAY:
                    raise Conflict("Existing unmanaged overlay: " + name)
                path.write_bytes(decode(old))
        code = """import sys
sys.path.insert(0,sys.argv[1])
import install
from pathlib import Path
endpoint = sys.argv[4] or install.COMMUNITY
install.apply(Path(sys.argv[2]),selected_languages=set(sys.argv[3].split(',')),community_endpoint=endpoint)
print(endpoint)
"""
        r = subprocess.run(
            [sys.executable, "-I", "-B", "-c", code, str(src), str(dst), languages, endpoint_override],
            capture_output=True,
            timeout=45,
        )
        if r.returncode:
            raise Conflict("SG1 patch incompatible with this baseline")
        endpoint = r.stdout.strip()
        if not endpoint.startswith(b"https://") or b"\n" in endpoint:
            raise Conflict("Endpoint")
        for name in INPUTS + OVERLAY:
            key = str(GATE / name)
            if (dst / name).is_file():
                output[key] = record(
                    (dst / name).read_bytes(), (pi.pw_uid, pi.pw_gid), 0o644, base[key]
                )
        stage_retro(src, dst, base, install_retro)
        for p in RETRO_FILES:
            staged = dst / "web/retro" / p.relative_to(RETRO_ROOT)
            if staged.is_file():
                output[str(p)] = record(staged.read_bytes(), (pi.pw_uid, pi.pw_gid), 0o644, base[str(p)])
        for p in [BRIDGE / (n + ".py") for n in HELPERS] + [UNIT]:
            data = (src / p.name).read_bytes()
            key = str(p)
            if base[key] and decode(base[key]) != data:
                raise Conflict("Existing custom file: " + key)
            output[key] = record(data, (0, 0), 0o644, base[key])
            k = str(BRIDGE / ("." + p.name + ".packaged-sha256"))
            if base[k] and decode(base[k]).strip() != sha(data).encode():
                raise Conflict("Custom bridge marker")
            output[k] = record((sha(data) + "\n").encode(), (0, 0), 0o644, base[k])
        env = base[str(ENV)]
        line = b"STARGATE_MESSENGER_URL=" + endpoint
        if env:
            settings = [
                x.strip()
                for x in decode(env).splitlines()
                if x.strip().startswith(b"STARGATE_MESSENGER_URL")
            ]
            if settings != [line]:
                raise Conflict("Custom endpoint")
        else:
            output[str(ENV)] = record(line + b"\n", (0, 0), 0o600)
    for key in output:
        if same(base[key], output[key]):
            output[key] = base[key]
    return output
