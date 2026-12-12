"""Install the optional community bridge without replacing existing credentials."""
import os
from pathlib import Path
import re
import shutil
import subprocess

from subspace_enrollment import COMMUNITY
from urllib.parse import urlsplit

SOURCE = Path(__file__).resolve().parent
BRIDGE = Path("/opt/sg1-spoken-messages")
ENVIRONMENT = Path("/etc/sg1-spoken-messages.env")
SERVICE = "sg1-spoken-messages.service"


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


def install_bridge(endpoint):
    BRIDGE.mkdir(parents=True, exist_ok=True)
    for name in ("bridge.py", "community_pairing.py", "subspace_enrollment.py", "sender_launch.py",
                 "dispatch_heartbeat.py", "spoken_messages.py", "spoken_mailbox.py", "spoken_languages.py"):
        shutil.copyfile(SOURCE / name, BRIDGE / name)
        (BRIDGE / name).chmod(0o644)
    unit = Path("/etc/systemd/system") / SERVICE
    shutil.copyfile(SOURCE / SERVICE, unit)
    unit.chmod(0o644)
    if not ENVIRONMENT.exists():
        with os.fdopen(os.open(ENVIRONMENT, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as stream:
            stream.write(f"STARGATE_MESSENGER_URL={endpoint}\n")
    for args in (("daemon-reload",), ("enable", SERVICE), ("restart", SERVICE)):
        subprocess.run(["systemctl", *args], check=True)
