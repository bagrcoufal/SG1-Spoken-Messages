"""Install or remove the Spoken Messages overlay from an SG1 v4 checkout."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
from tempfile import NamedTemporaryFile
from urllib.parse import urljoin

from install_bridge import COMMUNITY, destination_exists, install_bridge, validate_bridge
from install_voices import install_voices, select_catalog_voices, show_catalog_voices, voice_manifest
from spoken_languages import INSTALLED_LANGUAGES, LANGUAGE_NAMES, LANGUAGE_SETTINGS

KEY = "audio_spoken_messages_enabled"
PREVIOUS_MODULES = {"39311da623138a800c80b0efc1e3c36327d1f06bfcc91036fe37197f4417b936", "3bdbdbc067d83c16e1eb261ed413d9869271ebb9a921a5613cafd866590fbf7d", "9e0ec610731c873f14040939183823a2f4b3d35d716d8affdbf09d3875247247",
    "16009c47f8ce4f6288cc07d82b226c37b3573313d2d007d2e985caa946b324e3",
    "5e74fbbeba91b5e0dd8aaf728f1fdecbde67dec214b6ecec4b4aaecfd7f6456d",
    "87c5dcba0cade082e117c01e153abbd932cbb6f99415b420a5d979ec25b7907f",
    "0a03fb48a773f6ca2e6e6db53f7ac8987de240723223c832f0519ba8c1f7db3a",
    "d8a6a98a85617938e260c5e8b2ce195c43b6d1b612dc50db2135843a02a97a00",
    "382413996f9bf9b90490db4e48dcd925dd9873b32f9fce0eb4ab3bb5391d84ac",
    "8157b9fd0d6bb8cd9287213cbf129a46b7591521f1abd7e567e57ca6411461c4",
    "360896cd81681841221f9206275d4d7e9674617f83906a111e4af8fbe6f1ac6f",
}
PREVIOUS_DHD = {"ab035e79ac5a2f3cd94faebf43aed4e05ccc93ba14b45a3c8773741bccf5a5a3"}
PREVIOUS_LANGUAGES = {"a7462393275bc54f108d15db1020a9ca0555244dd78c6dddd496ecb708792c14", "e3e1a27f828d59a6263ba137e89f25f856923ec9fc612fd7ff319001c3e0405f", "e2662fda5fe670c09ce7fd9a5716dd8ccc5f3322024ce143379533b7e728b887", "69e5ddae0bdc7633b2082d7c8c6ed5d2a4aedb9a3223b428cc6d1f1a7f7f9a72"}
PREVIOUS_MAILBOX = {"9ee2e3b0a8ed0945a2807809e2dbfe303caddab1c4fe6ae2142934d60de83dbe", "6fe120f64aa0257633cd645a7b97c37d0795063bf9a3481ef77baa281ccbc3e9", "69ac46496ab293b90629f89bfcdc3adb14496f12df16b9e772a7abe314bfcb15", "260488b76f6642d36f652727408e3bf8af4726bc34ef8e2093ab1200f3f02c50", "54b9a80af07e960f0570a934973dcb577b6e0f254db137afe55e4af3dd70c342"}
PREVIOUS_LAUNCH = {"3441f7008b04a3f9a8241629ee61da59c86f7c5b72584c31e41ae99dba65776f", "6cc01c1533582f2b5a2a110fe683860f04acf2fdf66712dad50d9bb6a652b657", "0642255ab2a9998e6ec0c481968198ea8c7a0116d19c8797c3e04e7e859c3749", "1139869e8a5dd413d5a650f3ed4bd3cf804911a256c3585b86317478ba664511"}
PREVIOUS_PAIRING = {"7c6875ef384d261b2509b3671bbbc711df154bd1c1566f0c49f97c3ad0197635"}
PREVIOUS_SCRIPTS = {"acce9832c3b10142c8bb0d33a2e42fd255f022c150c5ef02effb4230a3f42891", "e275f8c9e40b5e1808e02345287441a81cc400d05a3b74372ac617265aa8a56f", "c37dcaa029b259d918277ff31c3e06fb60b07f9a53a3f3a2198f0f32210af716", "278a2428c041bcf9eaa2ac4b0dad4d070256b56c1d0e3626c8b946e230c4160e", "b7d347c4b3d60031a4203f751e7a42f121df1821ee2d36461a4dc199448897f2", "d1aa333a81ba332760942d40fa3e48cd3ca6ca93068d104f8c184f179588583c", "c6ef0e42e0b9894b9b096c7c413564b2db1da7478532f378c64adb320d3ce9cb", "a339f773de1da1a703606753f55f443e34f0c63c1b9757cd513a38a671d4e106", "0e6fe04491a2884208ab3dc097fef61af66b0680979c01f887e84d766b6951aa", "ffca7926037e493020afaac7b100dc69e9f7c3be0c8109d76faeebd5a5b28994", "a5454b45e0e045993bbe843c91f3f97888fdbf0a17ed3eb69f166c4900bf0ebe", "6a28f5917a5690e36423d417df10d45043d39d250a1a57a454b46287c4c8ad55"}
SETTINGS = {
    "audio_spoken_messages_dhd_all": {
        "value": False,
        "desc": "DHD message light and center button include all stored messages. Off selects unheard messages only.",
        "type": "bool",
    },
    KEY: {
        "value": True,
        "desc": "Allow the local Spoken Messages add-on to dial and read text aloud.",
        "type": "bool",
    },
    "audio_spoken_messages_url": {
        "value": "",
        "desc": "Optional HTTPS check for the community form. Leave blank to use the paired queue URL.",
        "type": "str",
    },
}
SETTINGS.update({
    key: {"value": True, "desc": f"Accept spoken messages in {LANGUAGE_NAMES[code]} if a voice is available.",
          "type": "bool"}
    for code, key in LANGUAGE_SETTINGS.items()
})
UI_ANCHOR = '<script src="/js/config.js"></script>'
LEGACY_UI_TAG = '<script src="/js/spoken-messages.js"></script>'
PREVIOUS_UI_TAG = '<script src="/js/spoken-messages.js?v=2"></script>'
PREVIOUS_UI_TAG_V3 = '<script src="/js/spoken-messages.js?v=3"></script>'
PREVIOUS_UI_TAG_V4 = '<script src="/js/spoken-messages.js?v=4"></script>'
PREVIOUS_UI_TAG_V5 = '<script src="/js/spoken-messages.js?v=5"></script>'
PREVIOUS_UI_TAG_V6 = '<script src="/js/spoken-messages.js?v=6"></script>'
PREVIOUS_UI_TAG_V7 = '<script src="/js/spoken-messages.js?v=7"></script>'
PREVIOUS_UI_TAG_V8 = '<script src="/js/spoken-messages.js?v=8"></script>'
PREVIOUS_UI_TAG_V9 = '<script src="/js/spoken-messages.js?v=9"></script>'
PREVIOUS_UI_TAG_V10 = '<script src="/js/spoken-messages.js?v=10"></script>'
PREVIOUS_UI_TAG_V11 = '<script src="/js/spoken-messages.js?v=11"></script>'
UI_TAG = '<script src="/js/spoken-messages.js?v=12"></script>'
LAUNCH_ONLY = (
    "            if self.path in ('/do/spoken_messages_launch', '/stargate/do/spoken_messages_launch'):\n"
    "                launch_browser(self)\n"
    "                return\n\n"
)
PREVIOUS_WEB_EDITS = (
    ("from http.server import SimpleHTTPRequestHandler\n",
     "from http.server import SimpleHTTPRequestHandler\nfrom sender_launch import launch_browser\n"),
    (
        "    def do_POST(self): # pylint: disable=invalid-name\n        try:\n",
        "    def do_POST(self): # pylint: disable=invalid-name\n        try:\n"
        "            if self.path in ('/do/spoken_messages_launch', '/stargate/do/spoken_messages_launch',\n"
        "                             '/do/spoken_messages_pair', '/stargate/do/spoken_messages_pair'):\n"
        "                launch_browser(self)\n"
        "                return\n\n",
    ),
)
WEB_EDITS = (
    (PREVIOUS_WEB_EDITS[0][0], PREVIOUS_WEB_EDITS[0][1]
     + "from spoken_mailbox import API_PATH as MAILBOX_API, serve_mailbox\n"),
    (
        PREVIOUS_WEB_EDITS[1][0],
        PREVIOUS_WEB_EDITS[1][1] + "            if self.path in (MAILBOX_API, '/stargate' + MAILBOX_API):\n"
        "                serve_mailbox(self)\n"
        "                return\n\n",
    ),
    (
        '            elif request_path == "/get/config":\n'
        '                data = collections.OrderedDict(sorted(self.stargate.cfg.get_all_configs().items()))',
        '            elif request_path == "/get/config":\n'
        '                from spoken_languages import visible_language_settings\n'
        '                available = getattr(self.stargate, "spoken_available_languages", lambda: set())()\n'
        '                data = collections.OrderedDict(sorted(visible_language_settings(\n'
        '                    self.stargate.cfg.get_all_configs(), available).items()))',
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

ENROLLMENT_EDITS = (
    ("import subspace_messages\n", "import subspace_messages\nimport enrollment_probe\n"),
    ("                if self.spoken_messages.handle(conn, addr[0], msg):\n",
     "                if msg.startswith(enrollment_probe.PREFIX):\n"
     "                    enrollment_probe.respond(conn, addr[0], msg,\n"
     "                                             lambda: self.spoken_messages.readiness() == 'idle',\n"
     "                                             local_subspace=self.stargate.cfg.get('subspace_ip_address'))\n"
     "                    break\n"
     "                if self.spoken_messages.handle(conn, addr[0], msg):\n"),
)


DHD_KEYBOARD_EDITS = (
    ("import subspace_messages\n", "import subspace_messages\nfrom dhd_mailbox import DHDMailbox\n"),
    ("        if is_daemon", "        self.dhd_mailbox = DHDMailbox(self)\n\n        if is_daemon"),
    ('        stargate.log.log("Listening for input from the DHD/Keyboard via direct input.',
     '        keyboard.on_release_key("a", self.dhd_mailbox.release)\n\n'
     '        stargate.log.log("Listening for input from the DHD/Keyboard via direct input.'),
    ("        # Center Button\n",
     "        if key == self.center_button_key and self.dhd_mailbox.press():\n"
     "            return\n\n        # Center Button\n"),
    (
        "            self.stargate.centre_button_outgoing = True\n"
        "            self.stargate.dialer.hardware.set_center_on()",
        "            with self.dhd_mailbox.lock:\n"
        "                self.stargate.centre_button_outgoing = True\n"
        "                self.stargate.dialer.hardware.set_center_on()",
    ),
    (
        "            self.stargate.dialer.hardware.clear_lights()\n",
        "            self.dhd_mailbox.clear_lights()\n",
    ),
)
DHD_GATE_EDITS = (
    ("            ### The Dialing phase###\n",
     "            self.keyboard.dhd_mailbox.update()\n\n            ### The Dialing phase###\n"),
    ("        self.dialer.hardware.clear_lights()\n", "        self.keyboard.dhd_mailbox.clear_lights()\n"),
)


CALL_GATE_EDITS = (
    ("from dialing_log import DialingLog\n",
     "from dialing_log import DialingLog\nfrom spoken_mailbox import record_stock_call\n"),
    ("                self.dialing_log.established_outbound(self.address_buffer_outgoing)\n",
     "                self.dialing_log.established_outbound(self.address_buffer_outgoing)\n"
     "                record_stock_call(self, 'Outbound')\n"),
    ("                self.dialing_log.dialing_fail(self.address_buffer_outgoing)\n",
     "                self.dialing_log.dialing_fail(self.address_buffer_outgoing)\n"
     "                record_stock_call(self, 'Failed')\n"),
    ("                self.log.log(f'INCOMING Wormhole from {self.connected_planet_name} established')\n",
     "                self.log.log(f'INCOMING Wormhole from {self.connected_planet_name} established')\n"
     "                record_stock_call(self, 'Inbound')\n"),
)


OFFICIAL_INBOUND = (
    "                self.dialing_log.established_inbound(\n"
    '                    getattr(self, "fan_gate_incoming_address", None),\n'
    '                    getattr(self, "connected_planet_name", None),\n'
    '                    getattr(self, "fan_gate_incoming_ip", None)\n'
    "                )\n"
)
FILTERED_OFFICIAL_INBOUND = (
    '                if self.fan_gate_incoming_ip not in ("127.0.0.1", "::1"):\n'
    + "".join("    " + line for line in OFFICIAL_INBOUND.splitlines(keepends=True))
)


def transform_call_hooks(raw, remove):
    raw = transform_server(raw, remove, DHD_GATE_EDITS + CALL_GATE_EDITS)
    newline = b"\r\n" if b"\r\n" in raw else b"\n"
    original, patched = (line.encode().replace(b"\n", newline)
                         for line in (OFFICIAL_INBOUND, FILTERED_OFFICIAL_INBOUND))
    if remove:
        return raw.replace(patched, original, 1)
    if patched in raw:
        return raw
    return raw.replace(original, patched, 1)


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
        "self.spoken_messages", "from spoken_messages import", "from sender_launch import", "launch_browser(self)", "from spoken_mailbox import", "serve_mailbox(self)",
        "visible_language_settings", "from dhd_mailbox import", "self.dhd_mailbox", "self.keyboard.dhd_mailbox"
    )):
        raise ValueError("The installed speech overlay was modified. Restore the backup manually.")
    return text.replace("\n", newline).encode("utf-8")


def transform_subspace_server(raw, remove):
    newline = b"\r\n" if b"\r\n" in raw else b"\n"
    for original, patched in ENROLLMENT_EDITS:
        raw = raw.replace(patched.encode().replace(b"\n", newline),
                          original.encode().replace(b"\n", newline), 1)
    if b"enrollment_probe" in raw:
        raise ValueError("The enrollment probe overlay was modified")
    base = transform_server(raw, remove, EDITS)
    return base if remove else transform_server(base, False, ENROLLMENT_EDITS)


def change_settings(raw, remove, selected_languages=None, community_endpoint=None):
    data = json.loads(raw)
    original = data.copy()
    # Older installs already offered these six languages when voices were available.
    previously_supported = {"cs", "en", "sk", "de", "fr", "pl"} if KEY in original else set()
    language_values = {
        key: code in (selected_languages | previously_supported)
        for code, key in LANGUAGE_SETTINGS.items()
    } if selected_languages is not None else {}
    for key, record in SETTINGS.items():
        if remove:
            data.pop(key, None)
        else:
            value = data[key]["value"] if key in data else language_values.get(key, record["value"])
            if key == "audio_spoken_messages_url" and not value and community_endpoint:
                # The sender authorization expects the portal directory, not the API script.
                value = urljoin(community_endpoint, "./")
            data[key] = {**record, "value": value}
    if remove:
        data.pop(INSTALLED_LANGUAGES, None)
    elif selected_languages is not None:
        data[INSTALLED_LANGUAGES] = {
            "value": ",".join(sorted(selected_languages)), "type": "str",
            "desc": "Voice languages selected by the installer.",
        }
    if data == original:
        return raw
    return (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode()


def change_config_page(raw, remove):
    newline = b"\r\n" if b"\r\n" in raw else b"\n"
    linked = UI_ANCHOR.encode() + newline + b"    " + UI_TAG.encode()
    previous = [UI_ANCHOR.encode() + newline + b"    " + tag.encode()
                for tag in (LEGACY_UI_TAG, PREVIOUS_UI_TAG, PREVIOUS_UI_TAG_V3, PREVIOUS_UI_TAG_V4, PREVIOUS_UI_TAG_V5, PREVIOUS_UI_TAG_V6, PREVIOUS_UI_TAG_V7, PREVIOUS_UI_TAG_V8, PREVIOUS_UI_TAG_V9, PREVIOUS_UI_TAG_V10, PREVIOUS_UI_TAG_V11)]
    for tag in (*previous, linked):
        if tag in raw:
            return raw.replace(tag, UI_ANCHOR.encode() if remove else linked, 1)
    if remove:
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


def apply(target, remove=False, selected_languages=None, community_endpoint=None):
    classes = target / "classes"
    server = classes / "subspace_server.py"
    keyboard = classes / "keyboard_manager.py"
    gate = classes / "StargateMilkyWay/stargate.py"
    dhd = classes / "dhd_mailbox.py"
    module = classes / "spoken_messages.py"
    web_server = classes / "web_server.py"
    launch = classes / "sender_launch.py"
    page = target / "web/config.htm"
    script = target / "web/js/spoken-messages.js"
    history = classes / "sent_history.py"
    mailbox = classes / "spoken_mailbox.py"
    images = classes / "spoken_images.py"
    pairing = classes / "community_pairing.py"
    languages = classes / "spoken_languages.py"
    mailbox_page = target / "web/spoken-mailbox.htm"
    mailbox_script = target / "web/js/spoken-mailbox.js"
    overlay = {
        classes / "enrollment_probe.py": (Path(__file__).with_name("enrollment_probe.py").read_bytes(), server),
        dhd: (Path(__file__).with_name(dhd.name).read_bytes(), keyboard),
        languages: (Path(__file__).with_name(languages.name).read_bytes(), server),
        module: (Path(__file__).with_name(module.name).read_bytes(), server),
        launch: (Path(__file__).with_name(launch.name).read_bytes(), web_server),
        script: (Path(__file__).with_name(script.name).read_bytes() + b"\n"
                 + Path(__file__).with_name("stock-composer.js").read_bytes() + b"\n"
                 + (Path(__file__).parent / "retro-home/image.js").read_bytes(), page),
        history: (Path(__file__).with_name(history.name).read_bytes(), web_server),
        mailbox: (Path(__file__).with_name(mailbox.name).read_bytes(), web_server),
        images: (Path(__file__).with_name(images.name).read_bytes(), web_server),
        pairing: (Path(__file__).with_name(pairing.name).read_bytes(), web_server),
        mailbox_page: (Path(__file__).with_name(mailbox_page.name).read_bytes(), page),
        mailbox_script: (Path(__file__).with_name(mailbox_script.name).read_bytes(), page),
    }
    defaults = target / "config/defaults-milkyway/config.json.dist"
    actual = target / "config/milkyway-config.json"
    backup = target / "backups/spoken-messages"
    server_raw = server.read_bytes()
    for path, (data, _) in overlay.items():
        if path.exists() and path.read_bytes() != data:
            allowed = {dhd: PREVIOUS_DHD, module: PREVIOUS_MODULES, script: PREVIOUS_SCRIPTS, launch: PREVIOUS_LAUNCH, mailbox: PREVIOUS_MAILBOX,
                       mailbox_script: {"8d6d1383dc30e87d8eebec4255302b850928e51dfca2f0bc889d172cf6e05dc7"},
                       mailbox_page: {"e0d402b041db0d92c27c1a46f1d3579331d4be1a6fe7634764d34fb62b845e67"},
                       languages: PREVIOUS_LANGUAGES, pairing: PREVIOUS_PAIRING}.get(path, set())
            allowed = allowed | {module: {'5408cdc0516c36599339a4b12907edce06e10a913b944703790e0283b98da8c3', '0cee43d1bb65ce689ed4e3cba2527397f6e7e7fb7c5c8eb7e4b6e9e4fd547860'}, launch: {'6f721675e042f75a987c98100d0fcc0ce5b4df748e9339f49e49a76a133d7796', 'fc08abef58f971c59826f74e5ac0982f2877a3d881aae0b097a6e2d04b9dd44f'}, mailbox: {'0c83763b5aea670f5c9f2846c3c82cd0ab0efd6f21a627cbe990620ac6e0ba6c', '440cc3d596696bb8874e75a00715baa7ab6dcf73688961c50d92ced282d7e667'}, mailbox_script: {'d7a255c76dde6064624404225b037174fdf8472b79c263a166e346196341390f', 'e4dc99004d9d4dd375ecd3dd6314d60bb13b46064ea482eddba4e94b0d03e905'}, mailbox_page: {'892fd7c25a5e3ac213a9983eeea1d4b2a19f9b0ec6f40ba6f4b0392437f30a39', '897802cf6965847b833d70108d182defd631c96cada8c22541c48081877cb758'}, history: {'bbda68f3487c0eb04c47472953b5ee2a9b283aa8c0ed1c1ca434abc3ec05e1be'}, images: {'e2716298f09a87082d277ab678f680fc144485feb551b02c671d96c08b118ade'}}.get(path, set())
            allowed = allowed | {
                mailbox: {"061debc697ee11a3bde16d8de78a3826dea591e904f453bea2a7d477b99777fb"},
                mailbox_script: {"593de0e07f3ea3a726b124f75fad9ffd6c5a51c8af994d22e1bf37232bc61927"},
                mailbox_page: {"fffa661d473ffd2efe8ab430d21697e0621f088ac60e5a6bc8218fd2826229c3"},
            }.get(path, set())
            if sha256(path.read_bytes()).hexdigest() not in allowed:
                raise ValueError(f"Different overlay file already exists at {path}")
    raw_web = web_server.read_bytes()
    newline = b"\r\n" if b"\r\n" in raw_web else b"\n"
    legacy = LAUNCH_ONLY.replace("\n", newline.decode()).encode()
    web_base = raw_web.replace(legacy, b"", 1)
    if b"from spoken_mailbox import" not in web_base and b"from sender_launch import" in web_base:
        web_base = transform_server(web_base, True, PREVIOUS_WEB_EDITS)
    changed = {
        keyboard: transform_server(keyboard.read_bytes(), remove, DHD_KEYBOARD_EDITS),
        gate: transform_call_hooks(gate.read_bytes(), remove),
        server: transform_subspace_server(server_raw, remove),
        web_server: transform_server(web_base, remove, WEB_EDITS),
        page: change_config_page(page.read_bytes(), remove),
    }
    for path in (defaults, actual):
        if path.exists() or path == defaults:
            changed[path] = change_settings(path.read_bytes(), remove, selected_languages, community_endpoint)
    for path in (server, web_server, keyboard, gate):
        compile(changed[path], str(path), "exec")
    for path in (module, launch, mailbox, pairing, languages, dhd, history, images):
        compile(overlay[path][0], str(path), "exec")
    if not remove:
        # Check backup paths before the first file is replaced.
        backups = {}
        for path, data in changed.items():
            if path.read_bytes() != data:
                backups[path] = backup / path.relative_to(target)
        for path, (data, _) in overlay.items():
            if path.exists() and path.read_bytes() != data:
                backups[path] = backup / path.relative_to(target)
        for copy in backups.values():
            for parent in copy.parents:
                if parent == target:
                    break
                destination_exists(parent, directory=True)
            destination_exists(copy)
        for path, copy in backups.items():
            if not copy.exists():
                copy.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, copy)
        for path, (data, reference) in overlay.items():
            if not path.exists() or path.read_bytes() != data:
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
                         help="install supported local Piper files")
    options.add_argument("--download-voices", metavar="LANG[,LANG...]",
                         help="download only these catalogue voices, for example cs,en")
    options.add_argument("--list-voices", action="store_true", help="list downloadable catalogue voices and exit")
    parser.add_argument("--community-bridge", nargs="?", const=COMMUNITY, metavar="HTTPS_ENDPOINT",
                        help="install the community bridge service, optionally for a different community")
    parser.add_argument("--download-opus", action="store_true",
                        help="install both English directions for the selected non-English voices")
    args = parser.parse_args()
    if args.list_voices:
        show_catalog_voices()
        return
    if args.remove and args.community_bridge:
        parser.error("--remove and --community-bridge cannot be combined")
    if args.download_opus and not args.community_bridge:
        parser.error("--download-opus requires --community-bridge")
    try:
        if args.community_bridge:
            validate_bridge(args.community_bridge)
        local_voices = voice_manifest(args.piper_voices) if args.piper_voices else {}
        choice = args.download_voices
        if choice is None:
            if args.remove or args.skip_piper or args.piper_voices:
                choice = ""
            elif sys.stdin.isatty():
                show_catalog_voices()
                try:
                    choice = input("Choose languages to download [en] (type none to skip): ").strip()
                except EOFError:
                    choice = ""
                choice = "en" if not choice else ("" if choice.lower() == "none" else choice)
            else:
                choice = "en"
        catalogue = select_catalog_voices(choice or "")
        selected = {name.split("_", 1)[0] for name in (*catalogue, *local_voices)}
        apply(args.target, args.remove, selected, args.community_bridge)
        try:
            install_voices(args.target, catalogue=catalogue, local=local_voices)
        except (OSError, RuntimeError, ValueError) as error:
            if args.piper_voices:
                raise
            print(f"Piper voices could not be installed: {error}. Using available voices or eSpeak NG.")
        if args.community_bridge:
            from install_opus import install_models
            from opus_models import selected_pairs
            pairs = selected_pairs(selected)
            download = args.download_opus
            if pairs and sys.stdin.isatty() and not download:
                print("Offline OPUS models: " + ", ".join(pairs))
                try:
                    download = input("Download both translation directions? [y/N]: ").strip().lower() in {"y", "yes"}
                except EOFError:
                    pass
            if download:
                install_models(pairs)
            install_bridge(args.community_bridge)
    except (OSError, RuntimeError, ValueError, SyntaxError, subprocess.SubprocessError) as error:
        parser.exit(1, f"{error}\n")
    print("Overlay removed." if args.remove else "Overlay installed. Spoken Messages is off by default.")
    print("Restart your SG1 service to load the change.")


if __name__ == "__main__":
    main()
