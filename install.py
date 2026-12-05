"""Install or remove the Spoken Messages overlay from an SG1 v4 checkout."""
import argparse
import json
import os
from pathlib import Path
import shutil
import stat
from tempfile import NamedTemporaryFile

KEY = "audio_spoken_messages_enabled"
RECORD = {
    "value": False,
    "desc": "Allow the local Spoken Messages add-on to dial and read text aloud.",
    "type": "bool",
}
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
    if remove:
        if KEY not in data:
            return raw
        del data[KEY]
    else:
        if KEY in data:
            return raw
        data[KEY] = RECORD
    return (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode()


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
    source = Path(__file__).with_name(module.name).read_bytes()
    defaults = target / "config/defaults-milkyway/config.json.dist"
    actual = target / "config/milkyway-config.json"
    backup = target / "backups/spoken-messages"
    server_raw = server.read_bytes()
    if module.exists() and module.read_bytes() != source:
        raise ValueError(f"Different speech module already exists at {module}")
    changed = {server: transform_server(server_raw, remove)}
    for path in (defaults, actual):
        if path.exists() or path == defaults:
            changed[path] = change_settings(path.read_bytes(), remove)
    compile(changed[server], str(server), "exec")
    compile(source, str(module), "exec")
    if not remove:
        for path, data in changed.items():
            copy = backup / path.relative_to(target)
            if path.read_bytes() != data and not copy.exists():
                copy.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, copy)
        if not module.exists():
            write_file(module, source, server)
    for path, data in changed.items():
        if path.read_bytes() != data:
            write_file(path, data)
    if remove:
        module.unlink(missing_ok=True)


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
