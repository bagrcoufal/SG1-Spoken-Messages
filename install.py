"""Install or remove the Spoken Messages overlay from an SG1 v4 checkout."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import stat
from tempfile import NamedTemporaryFile

KEY = "audio_spoken_messages_enabled"
PREVIOUS_MODULES = {"8157b9fd0d6bb8cd9287213cbf129a46b7591521f1abd7e567e57ca6411461c4"}
SETTINGS = {
    KEY: {
        "value": False,
        "desc": "Allow the local Spoken Messages add-on to dial and read text aloud.",
        "type": "bool",
    },
    "audio_spoken_messages_url": {
        "value": "",
        "desc": "HTTPS address of the community message form. Leave blank to hide its button.",
        "type": "str",
    },
}
UI_ANCHOR = '<script src="/js/config.js"></script>'
UI_TAG = '<script src="/js/spoken-messages.js"></script>'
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


def transform_server(raw, remove):
    newline = "\r\n" if b"\r\n" in raw else "\n"
    text = raw.decode("utf-8").replace("\r\n", "\n")
    for original, patched in EDITS:
        if remove:
            text = text.replace(patched, original, 1)
        elif patched not in text:
            if text.count(original) != 1:
                raise ValueError(f"Unsupported SubspaceServer near {original.splitlines()[0].strip()}")
            text = text.replace(original, patched, 1)
    if remove and ("self.spoken_messages" in text or "from spoken_messages import" in text):
        raise ValueError("The installed speech overlay was modified. Restore the backup manually.")
    return text.replace("\n", newline).encode("utf-8")


def change_settings(raw, remove):
    data = json.loads(raw)
    original = data.copy()
    for key, record in SETTINGS.items():
        if remove:
            data.pop(key, None)
        else:
            data.setdefault(key, record)
    if data == original:
        return raw
    return (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode()


def change_config_page(raw, remove):
    newline = b"\r\n" if b"\r\n" in raw else b"\n"
    linked = UI_ANCHOR.encode() + newline + b"    " + UI_TAG.encode()
    if remove:
        return raw.replace(linked, UI_ANCHOR.encode(), 1)
    if linked in raw:
        return raw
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
    page = target / "web/config.htm"
    script = target / "web/js/spoken-messages.js"
    overlay = {
        module: (Path(__file__).with_name(module.name).read_bytes(), server),
        script: (Path(__file__).with_name(script.name).read_bytes(), page),
    }
    defaults = target / "config/defaults-milkyway/config.json.dist"
    actual = target / "config/milkyway-config.json"
    backup = target / "backups/spoken-messages"
    server_raw = server.read_bytes()
    for path, (data, _) in overlay.items():
        if path.exists() and path.read_bytes() != data:
            if path != module or sha256(path.read_bytes()).hexdigest() not in PREVIOUS_MODULES:
                raise ValueError(f"Different overlay file already exists at {path}")
    changed = {
        server: transform_server(server_raw, remove),
        page: change_config_page(page.read_bytes(), remove),
    }
    for path in (defaults, actual):
        if path.exists() or path == defaults:
            changed[path] = change_settings(path.read_bytes(), remove)
    compile(changed[server], str(server), "exec")
    compile(overlay[module][0], str(module), "exec")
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
    parser.add_argument("--remove", action="store_true")
    args = parser.parse_args()
    try:
        apply(args.target, args.remove)
    except (OSError, ValueError, SyntaxError) as error:
        parser.exit(1, f"{error}\n")
    print("Overlay removed." if args.remove else "Overlay installed. Spoken Messages is off by default.")
    print("Restart your SG1 service to load the change.")


if __name__ == "__main__":
    main()
