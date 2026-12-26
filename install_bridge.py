"""Install the optional community bridge and retain local configuration."""
from hashlib import sha256
import os
from pathlib import Path
import re
import subprocess
import stat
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


# Older published helpers were installed without a receipt.
LEGACY_HELPERS = {
    "enrollment_probe.py": set(),
    "spoken_images.py": set(),
    "image_relay_client.py": set(),
    "community_pairing.py": {
        "7c6875ef384d261b2509b3671bbbc711df154bd1c1566f0c49f97c3ad0197635",
        "86adf0a420e43ee4ac610ebc384e9fc3a7c9fb83edbeb81abdde2633c2fb9a70",
        "e204a88bd6a63b7292a2d2b55c4ef7d61c48416f8b28cf219ec11d806c698731",
    },
    "subspace_enrollment.py": {
        "2951548b2e531daa22315aea96a4f20aec4f67aa79a64f1b14914cbb62928806",
    },
    "sender_launch.py": {
        "3441f7008b04a3f9a8241629ee61da59c86f7c5b72584c31e41ae99dba65776f",
        "0642255ab2a9998e6ec0c481968198ea8c7a0116d19c8797c3e04e7e859c3749",
        "1139869e8a5dd413d5a650f3ed4bd3cf804911a256c3585b86317478ba664511",
        "6cc01c1533582f2b5a2a110fe683860f04acf2fdf66712dad50d9bb6a652b657",
        "6f721675e042f75a987c98100d0fcc0ce5b4df748e9339f49e49a76a133d7796",
    },
    "sent_history.py": {
        "bbda68f3487c0eb04c47472953b5ee2a9b283aa8c0ed1c1ca434abc3ec05e1be",
    },
    "dispatch_heartbeat.py": {
        "89f148ecd86499b6ca045313c74b633795e89cd5c5dc8790d215553f4775776d",
        "cb76e64823d0ca537ae2c72e95ef6639035de6448df45354b31e0d866625bd62",
    },
    "spoken_translation.py": {
        "790c86d6c18c289a9dfbe42e69fc62f6838aa6753f2a797885759ec7240d26bc",
        "bebafd6395f0d1d738ea9ccf5a7044f3d3843fd9bd009655a66936f8468382e9",
    },
    "opus_models.py": {
        "62264cc8c19d819be97ae6e909218235397fb6b09412dac2907c2b58a0adde72",
    },
    "translate_opus.py": {
        "5c842d4b37d250d0bb99695fc6011fd94a29d36b95cfda179b8fad03ac373041",
        "905c40e615fbb7a7627e6a4f3c15bdc747ba7bddf01c49d0c5ce1b96db20175b",
    },
    "spoken_messages.py": {
        "39311da623138a800c80b0efc1e3c36327d1f06bfcc91036fe37197f4417b936",
        "0a03fb48a773f6ca2e6e6db53f7ac8987de240723223c832f0519ba8c1f7db3a",
        "16009c47f8ce4f6288cc07d82b226c37b3573313d2d007d2e985caa946b324e3",
        "360896cd81681841221f9206275d4d7e9674617f83906a111e4af8fbe6f1ac6f",
        "382413996f9bf9b90490db4e48dcd925dd9873b32f9fce0eb4ab3bb5391d84ac",
        "3bdbdbc067d83c16e1eb261ed413d9869271ebb9a921a5613cafd866590fbf7d",
        "5e74fbbeba91b5e0dd8aaf728f1fdecbde67dec214b6ecec4b4aaecfd7f6456d",
        "8157b9fd0d6bb8cd9287213cbf129a46b7591521f1abd7e567e57ca6411461c4",
        "87c5dcba0cade082e117c01e153abbd932cbb6f99415b420a5d979ec25b7907f",
        "9e0ec610731c873f14040939183823a2f4b3d35d716d8affdbf09d3875247247",
        "d8a6a98a85617938e260c5e8b2ce195c43b6d1b612dc50db2135843a02a97a00",
    },
    "spoken_mailbox.py": {
        "9ee2e3b0a8ed0945a2807809e2dbfe303caddab1c4fe6ae2142934d60de83dbe",
        "260488b76f6642d36f652727408e3bf8af4726bc34ef8e2093ab1200f3f02c50",
        "54b9a80af07e960f0570a934973dcb577b6e0f254db137afe55e4af3dd70c342",
        "69ac46496ab293b90629f89bfcdc3adb14496f12df16b9e772a7abe314bfcb15",
        "6fe120f64aa0257633cd645a7b97c37d0795063bf9a3481ef77baa281ccbc3e9",
        "9ee2e3b0a8ed0945a2807809e2dbfe303caddab1c4fe6ae2142934d60de83dbe",
    },
    "spoken_languages.py": {
        "a7462393275bc54f108d15db1020a9ca0555244dd78c6dddd496ecb708792c14",
        "69e5ddae0bdc7633b2082d7c8c6ed5d2a4aedb9a3223b428cc6d1f1a7f7f9a72",
        "e2662fda5fe670c09ce7fd9a5716dd8ccc5f3322024ce143379533b7e728b887",
        "e3e1a27f828d59a6263ba137e89f25f856923ec9fc612fd7ff319001c3e0405f",
    },
}


def validate_bridge(endpoint):
    parts = urlsplit(endpoint)
    if (parts.scheme != "https" or not parts.hostname or parts.username is not None
            or parts.query or parts.fragment or not parts.path
            or not re.fullmatch(r"https://[A-Za-z0-9._:/~%-]+", endpoint)):
        raise ValueError("Provide the direct HTTPS community API URL.")
    if os.geteuid() != 0:
        raise ValueError("Run the community bridge installation with sudo.")
    bridge_plan()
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


def destination_exists(path, *, directory=False):
    try:
        mode = path.lstat().st_mode
    except FileNotFoundError:
        return False
    valid = stat.S_ISDIR(mode) if directory else stat.S_ISREG(mode)
    if not valid:
        raise ValueError(f"Unexpected receiver installation destination: {path}")
    return True


def bridge_plan():
    """Validate all receiver destinations before changing the SG1 overlay."""
    destination_exists(BRIDGE, directory=True)
    backup_root = BRIDGE / ".pre-upgrade"
    destination_exists(backup_root, directory=True)
    unit = SYSTEMD / SERVICE
    files = [BRIDGE / name for name in LEGACY_HELPERS] + [BRIDGE / "bridge.py", unit]
    checked = [BRIDGE, backup_root]
    writes = {}
    for target in files:
        customizable = target.name in LEGACY_PACKAGED
        packaged = (SOURCE / target.name).read_bytes()
        digest = sha256(packaged).hexdigest()
        record = BRIDGE / f".{target.name}.packaged-sha256"
        previous = record.read_text().strip() if destination_exists(record) else None
        checked.extend((target, record))
        if customizable and target.is_symlink():
            print(f"Keeping locally configured {target}")
            continue
        original = target.read_bytes() if destination_exists(target) else None
        if original != packaged and original is not None:
            current = sha256(original).hexdigest()
            legacy = ({LEGACY_PACKAGED[target.name]} if customizable else LEGACY_HELPERS[target.name])
            if current != previous and current not in legacy:
                if customizable:
                    print(f"Keeping locally configured {target}")
                    continue
                raise ValueError(f"Locally modified receiver helper: {target}. Review it before upgrading.")
            backup_dir = backup_root / current
            backup = backup_dir / target.name
            destination_exists(backup_dir, directory=True)
            checked.extend((backup_dir, backup))
            if destination_exists(backup):
                if backup.read_bytes() != original:
                    raise ValueError(f"Receiver backup has unexpected contents: {backup}")
            else:
                writes[backup] = original
        if original != packaged:
            writes[target] = packaged
        if previous != digest:
            writes[record] = (digest + "\n").encode()
    return checked, writes


def install_bridge(endpoint):
    _, writes = bridge_plan()
    BRIDGE.mkdir(parents=True, exist_ok=True)
    for path, data in writes.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        write_atomic(path, data)
    if not ENVIRONMENT.exists():
        with os.fdopen(os.open(ENVIRONMENT, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as stream:
            stream.write(f"STARGATE_MESSENGER_URL={endpoint}\n")
    for args in (("daemon-reload",), ("enable", SERVICE), ("restart", SERVICE)):
        subprocess.run(["systemctl", *args], check=True)
