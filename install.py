"""Install or remove the Spoken Messages overlay from an SG1 v4 checkout."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import stat
from tempfile import NamedTemporaryFile

from install_voices import install_voices, voice_manifest

KEY = "audio_spoken_messages_enabled"
PREVIOUS_MODULES = {
    "8157b9fd0d6bb8cd9287213cbf129a46b7591521f1abd7e567e57ca6411461c4",
    "360896cd81681841221f9206275d4d7e9674617f83906a111e4af8fbe6f1ac6f",
}
PREVIOUS_SCRIPTS = {"6a28f5917a5690e36423d417df10d45043d39d250a1a57a454b46287c4c8ad55"}
SETTINGS = {
    KEY: {
        "value": False,
        "desc": "Allow the local Spoken Messages add-on to dial and read text aloud.",
        "type": "bool",
    },
    "audio_spoken_messages_url": {
        "value": "",
        "desc": "Optional HTTPS check for the community form. Leave blank to use the paired queue URL.",
        "type": "str",
    },
}
UI_ANCHOR = '<script src="/js/config.js"></script>'
LEGACY_UI_TAG = '<script src="/js/spoken-messages.js"></script>'
UI_TAG = '<script src="/js/spoken-messages.js?v=2"></script>'
WEB_EDITS = (
    ("from http.server import SimpleHTTPRequestHandler\n",
     "from http.server import SimpleHTTPRequestHandler\nfrom sender_launch import launch_browser\n"),
    (
        "    def do_POST(self): # pylint: disable=invalid-name\n        try:\n",
        "    def do_POST(self): # pylint: disable=invalid-name\n        try:\n"
        "            if self.path in ('/do/spoken_messages_launch', '/stargate/do/spoken_messages_launch'):\n"
        "                launch_browser(self)\n"
        "                return\n\n",
    ),
)
EDITS = (
    ("import subspace_messages\n", "import subspace_messages\nfrom spoken_messages import SpokenMessages, read_exact\n"),
    ("        self.stargate = stargate\n",
     "        self.stargate = stargate\n        self.spoken_messages = SpokenMessages(stargate)\n"),
    (
        "            msg_length = conn.recv(self.header).decode(self.encoding_format)\n"
        "            if msg_length:  # if the msg_length is not None\n"
        "                msg_length = int(msg_length)\n"
        "                msg = conn.recv(msg_length).decode(self.encoding_format)\n"
        "                if msg == subspace_messages.DISCONNECT:",
        "            header = read_exact(conn, self.header)\n"
        "            if header:\n"
        "                try:\n"
        "                    msg_length = int(header)\n"
        "                    if not 0 < msg_length <= 65536:\n"
        "                        break\n"
        "                    body = read_exact(conn, msg_length)\n"
        "                    if not body:\n"
        "                        break\n"
        "                    msg = body.decode(self.encoding_format)\n"
        "                except (ValueError, UnicodeError):\n"
        "                    break\n"
        "                if self.spoken_messages.handle(conn, addr[0], msg):\n"
        "                    continue\n"
        "                if msg == subspace_messages.DISCONNECT:",
    ),
    (
        "        conn.close()  # close the connection.\n\n    def start",
        "            else:  # EOF or an interrupted header\n"
        "                break\n"
        "        conn.close()  # close the connection.\n\n    def start",
    ),
)


def transform_server(raw, remove, edits):
    newline = "\r\n" if b"\r\n" in raw else "\n"
    text = raw.decode("utf-8").replace("\r\n", "\n")
    for original, patched in edits:
        if remove:
            text = text.replace(patched, original, 1)
        elif patched not in text:
            if text.count(original) != 1:
                raise ValueError(f"Unsupported SG1 server near {original.splitlines()[0].strip()}")
            text = text.replace(original, patched, 1)
    if remove and any(marker in text for marker in (
        "self.spoken_messages", "from spoken_messages import", "from sender_launch import", "launch_browser(self)"
    )):
        raise ValueError("The installed speech overlay was modified. Restore the backup manually.")
    return text.replace("\n", newline).encode("utf-8")


def change_settings(raw, remove):
    data = json.loads(raw)
    original = data.copy()
    for key, record in SETTINGS.items():
        if remove:
            data.pop(key, None)
        else:
            data[key] = {**record, **({"value": data[key]["value"]} if key in data else {})}
    if data == original:
        return raw
    return (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode()


def change_config_page(raw, remove):
    newline = b"\r\n" if b"\r\n" in raw else b"\n"
    linked = UI_ANCHOR.encode() + newline + b"    " + UI_TAG.encode()
    legacy = UI_ANCHOR.encode() + newline + b"    " + LEGACY_UI_TAG.encode()
    if remove:
        return raw.replace(legacy, UI_ANCHOR.encode(), 1).replace(linked, UI_ANCHOR.encode(), 1)
    if linked in raw:
        return raw
    if legacy in raw:
        return raw.replace(legacy, linked, 1)
    if raw.count(UI_ANCHOR.encode()) != 1:
        raise ValueError("Unsupported SG1 Configuration page")
    return raw.replace(UI_ANCHOR.encode(), linked, 1)


def write_file(path, data, reference=None):
    info = (reference or path).stat()
    with NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        temp = Path(handle.name)
        try:
            handle.write(data)
            handle.flush()
            if os.geteuid() == 0:
                os.fchown(handle.fileno(), info.st_uid, info.st_gid)
            os.fchmod(handle.fileno(), stat.S_IMODE(info.st_mode))
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)


def apply(target, remove=False):
    classes = target / "classes"
    server = classes / "subspace_server.py"
    module = classes / "spoken_messages.py"
    web_server = classes / "web_server.py"
    launch = classes / "sender_launch.py"
    page = target / "web/config.htm"
    script = target / "web/js/spoken-messages.js"
    overlay = {
        module: (Path(__file__).with_name(module.name).read_bytes(), server),
        launch: (Path(__file__).with_name(launch.name).read_bytes(), web_server),
        script: (Path(__file__).with_name(script.name).read_bytes(), page),
    }
    defaults = target / "config/defaults-milkyway/config.json.dist"
    actual = target / "config/milkyway-config.json"
    backup = target / "backups/spoken-messages"
    server_raw = server.read_bytes()
    for path, (data, _) in overlay.items():
        if path.exists() and path.read_bytes() != data:
            allowed = {module: PREVIOUS_MODULES, script: PREVIOUS_SCRIPTS}.get(path, set())
            if sha256(path.read_bytes()).hexdigest() not in allowed:
                raise ValueError(f"Different overlay file already exists at {path}")
    changed = {
        server: transform_server(server_raw, remove, EDITS),
        web_server: transform_server(web_server.read_bytes(), remove, WEB_EDITS),
        page: change_config_page(page.read_bytes(), remove),
    }
    for path in (defaults, actual):
        if path.exists() or path == defaults:
            changed[path] = change_settings(path.read_bytes(), remove)
    for path in (server, web_server):
        compile(changed[path], str(path), "exec")
    for path in (module, launch):
        compile(overlay[path][0], str(path), "exec")
    if not remove:
        for path, data in changed.items():
            copy = backup / path.relative_to(target)
            if path.read_bytes() != data and not copy.exists():
                copy.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, copy)
        for path, (data, reference) in overlay.items():
            if not path.exists() or path.read_bytes() != data:
                if path.exists():
                    copy = backup / path.relative_to(target)
                    if not copy.exists():
                        copy.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(path, copy)
                write_file(path, data, reference)
    for path, data in changed.items():
        if path.read_bytes() != data:
            write_file(path, data)
    if remove:
        for path in overlay:
            path.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", type=Path, default=Path("/home/pi/sg1_v4"))
    options = parser.add_mutually_exclusive_group()
    options.add_argument("--remove", action="store_true")
    options.add_argument("--skip-piper", action="store_true", help="skip Piper and model installation")
    options.add_argument("--piper-voices", type=Path, metavar="DIRECTORY",
                         help="install supported local Piper files instead of downloading Jirka and Kristin")
    args = parser.parse_args()
    try:
        voices = voice_manifest(args.piper_voices) if args.piper_voices else None
        apply(args.target, args.remove)
        if not (args.remove or args.skip_piper):
            try:
                install_voices(args.target, voices)
            except (OSError, RuntimeError, ValueError) as error:
                if args.piper_voices:
                    raise
                print(f"Piper voices could not be installed: {error}. Using available voices or eSpeak NG.")
    except (OSError, RuntimeError, ValueError, SyntaxError) as error:
        parser.exit(1, f"{error}\n")
    print("Overlay removed." if args.remove else "Overlay installed. Spoken Messages is off by default.")
    print("Restart your SG1 service to load the change.")


if __name__ == "__main__":
    main()
