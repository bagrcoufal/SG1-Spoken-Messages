"""Install the optional community bridge and retain local configuration."""
from hashlib import sha256
import os
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import NamedTemporaryFile

from subspace_enrollment import COMMUNITY
from urllib.parse import urlsplit

SOURCE = Path(__file__).resolve().parent
BRIDGE = Path("/opt/sg1-spoken-messages")
ENVIRONMENT = Path("/etc/sg1-spoken-messages.env")
SERVICE = "sg1-spoken-messages.service"
SYSTEMD = Path("/etc/systemd/system")

# Fingerprints from the release before the installer started tracking its files.
LEGACY_PACKAGED = {
    "bridge.py": "04fc6e7b03b113cfb04433655247fcfccaed1531daa4965010039a889a4d9d4e",
    SERVICE: "feaa2ec3de28f637b955e1cc7be31c9f77d0fe440fb88f83152031c50557ed7b",
}


def validate_bridge(endpoint):
    parts = urlsplit(endpoint)
    if (parts.scheme != "https" or not parts.hostname or parts.username is not None
            or parts.query or parts.fragment or not parts.path
            or not re.fullmatch(r"https://[A-Za-z0-9._:/~%-]+", endpoint)):
        raise ValueError("Provide the direct HTTPS community API URL.")
    if os.geteuid() != 0:
        raise ValueError("Run the community bridge installation with sudo.")
    if ENVIRONMENT.exists():
        line = re.search(r"^\s*STARGATE_MESSENGER_URL\s*=\s*(.*?)\s*$",
                         ENVIRONMENT.read_text(), re.MULTILINE)
        if not line or line[1].strip("'\042") != endpoint:
            raise ValueError(f"The existing bridge uses a different endpoint in {ENVIRONMENT}.")


def write_atomic(path, data):
    with NamedTemporaryFile(dir=path.parent, delete=False) as temporary:
        staged = Path(temporary.name)
        try:
            temporary.write(data)
            temporary.flush()
            staged.chmod(0o644)
            staged.replace(path)
        finally:
            staged.unlink(missing_ok=True)


def install_customizable_file(target):
    packaged = (SOURCE / target.name).read_bytes()
    fingerprint = sha256(packaged).hexdigest()
    record = BRIDGE / f".{target.name}.packaged-sha256"
    previous = record.read_text().strip() if record.exists() else None
    known = {fingerprint, previous, LEGACY_PACKAGED[target.name]}
    if target.is_symlink() or (target.exists() and sha256(target.read_bytes()).hexdigest() not in known):
        print(f"Keeping locally configured {target}")
        return
    write_atomic(target, packaged)
    write_atomic(record, (fingerprint + "\n").encode())


def install_bridge(endpoint):
    BRIDGE.mkdir(parents=True, exist_ok=True)
    for name in ("community_pairing.py", "subspace_enrollment.py", "sender_launch.py", "sent_history.py",
                 "dispatch_heartbeat.py", "spoken_translation.py", "opus_models.py", "translate_opus.py", "spoken_messages.py", "spoken_mailbox.py", "spoken_languages.py"):
        shutil.copyfile(SOURCE / name, BRIDGE / name)
        (BRIDGE / name).chmod(0o644)
    install_customizable_file(BRIDGE / "bridge.py")
    install_customizable_file(SYSTEMD / SERVICE)
    if not ENVIRONMENT.exists():
        with os.fdopen(os.open(ENVIRONMENT, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as stream:
            stream.write(f"STARGATE_MESSENGER_URL={endpoint}\n")
    for args in (("daemon-reload",), ("enable", SERVICE), ("restart", SERVICE)):
        subprocess.run(["systemctl", *args], check=True)
