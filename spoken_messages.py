"""Loopback-only speech companion for SG1 v4 Milky Way."""
import json
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
from tempfile import TemporaryDirectory, TemporaryFile
from threading import Lock, Thread
from time import monotonic, sleep
import wave

from spoken_mailbox import SpokenMailbox
import spoken_images
from spoken_languages import configured_languages, espeak_languages, selected_voice_languages

SETTING = "audio_spoken_messages_enabled"
PREFIX = "SG1_SPEECH_V1:"
LOOPBACK = "127.0.0.1"
JOB_ID = re.compile(r"[a-f0-9]{32}")
VOICE_MODELS = {
    "cs": ("cs_CZ-kasandra-medium", "cs_CZ-jirka-medium"),
    "en": ("en_US-lessac-medium", "en_US-kristin-medium"),
    "sk": ("sk_SK-lili-medium",),
    "de": ("de_DE-thorsten-medium",),
    "fr": ("fr_FR-siwis-medium",),
    "pl": ("pl_PL-darkman-medium",),
    "nl": ("nl_NL-pim-medium",),
    "sv": ("sv_SE-nst-medium",),
}
VOICE_DIR = Path(__file__).resolve().parents[1] / ".spoken-messages-voices"
GATE_ID = re.compile(r"[a-z][a-z0-9-]{0,62}")


def clean_sender(sender):
    if not isinstance(sender, dict):
        return None
    identifier = sender.get("id")
    if not isinstance(identifier, str) or not GATE_ID.fullmatch(identifier):
        return {"id": None, "name": "Web form"}
    name = sender.get("name")
    if not isinstance(name, str) or not 1 <= len(name) <= 120:
        name = identifier
    name = "".join(char for char in name if char.isprintable() and char not in '<>&"')
    return {"id": identifier, "name": name.strip() or identifier}


def read_exact(connection, length):
    data = bytearray()
    while len(data) < length:
        chunk = connection.recv(min(length - len(data), 4096))
        if not chunk:
            return bytes()
        data.extend(chunk)
    return bytes(data)


def valid_text(text):
    return (
        isinstance(text, str) and 1 <= len(text) <= 300 and bool(text.strip())
        and all(char.isprintable() for char in text)
    )


class SpokenMessages:
    def __init__(self, gate):
        self.gate = gate
        self.lock = Lock()
        self.job = None
        self.status = "unknown"
        self.audio_lock = Lock()
        inbox = Path(gate.base_path) / ".spoken-messages-inbox" / "inbox.sqlite3"
        self.mailbox = SpokenMailbox(inbox, self.mailbox_ready, self.render_and_play, gate.log)
        gate.spoken_mailbox = self.mailbox
        gate.spoken_available_languages = self.voice_details

    def mailbox_ready(self):
        return self.gate.cfg.get("audio_enable") is True and self.idle()

    def enabled(self):
        try:
            return all(self.gate.cfg.get(key) is True for key in
                       (SETTING, "audio_enable", "dialing_incoming_allowed"))
        except (KeyError, TypeError):
            return False

    def idle(self):
        gate = self.gate
        return not any((gate.wormhole_active, gate.address_buffer_incoming,
                        gate.address_buffer_outgoing, gate.centre_button_incoming,
                        gate.centre_button_outgoing))

    def readiness(self):
        if not self.enabled():
            return "disabled"
        if self.status == "running" or not self.idle():
            return "busy"
        return "idle"

    def handle(self, connection, source, message):
        if not message.startswith(PREFIX):
            return False
        if source != LOOPBACK:
            connection.sendall(b"forbidden")
            return True
        command, _, data = message[len(PREFIX):].partition(":")
        if command == "image":
            self.receive_image(connection, data)
            return True
        with self.lock:
            if command == "image_capable":
                reply = "yes" if spoken_images.available() else "no"
            elif command == "ready":
                reply = self.readiness()
            elif command == "languages":
                reply = ",".join(sorted(self.languages())) or "none"
            elif command == "quiet":
                try:
                    reply = "muted" if self.mailbox.muted() else "audible"
                except (OSError, sqlite3.Error):
                    reply = "unknown"
            elif command == "result":
                reply = self.status if data == self.job else "unknown"
            elif command == "start":
                reply = self.start(data)
            else:
                reply = "invalid"
        connection.sendall(reply.encode("ascii"))
        return True

    def receive_image(self, connection, data):
        """Use the ordinary incoming sequence, then receive raw WebP bytes."""
        from hashlib import sha256
        try:
            meta = json.loads(data)
            job, length, digest = meta["id"], meta["size"], meta["sha256"]
            if (not spoken_images.available() or not isinstance(job, str) or not JOB_ID.fullmatch(job)
                    or type(length) is not int or not 1 <= length <= spoken_images.MAX_BYTES
                    or not isinstance(digest, str) or not spoken_images.DIGEST.fullmatch(digest)):
                raise ValueError("Invalid image header")
            sender = clean_sender(meta.get("sender"))
        except (ValueError, KeyError, TypeError):
            connection.sendall(b"IMAGE_REJECTED")
            return
        with self.lock:
            if self.readiness() != "idle":
                connection.sendall(b"IMAGE_BUSY")
                return
            address = self.gate.addr_manager.get_book().get_local_loopback_address()
            if (not isinstance(address, list) or len(address) != 6
                    or any(type(symbol) is not int or not 1 <= symbol <= 39 for symbol in address)
                    or len(set(address)) != 6):
                connection.sendall(b"IMAGE_REJECTED")
                return
            symbols = address + [next(n for n in range(1,40) if n not in address)]
            gate = self.gate
            buffer = gate.address_buffer_incoming
            gate.fan_gate_incoming_ip = LOOPBACK
            buffer.extend(symbols)
            gate.centre_button_incoming = True
            if sender:
                gate.connected_planet_name = sender["name"]
            self.job, self.status = job, "running"

        saved = False
        try:
            deadline = monotonic() + 75
            while self.owns_wormhole(buffer, symbols) and monotonic() < deadline:
                if gate.wormhole_active == "incoming":
                    break
                sleep(0.1)
            if not self.can_speak(buffer, symbols):
                raise ValueError("Wormhole unavailable")
            connection.sendall(b"IMAGE_READY")
            image = bytearray()
            deadline = monotonic() + 8
            while len(image) < length:
                remaining = deadline - monotonic()
                if remaining <= 0 or not self.can_speak(buffer, symbols):
                    raise ValueError("Interrupted image transfer")
                connection.settimeout(remaining)
                chunk = connection.recv(min(8192,length-len(image)))
                if not chunk:
                    raise ValueError("Incomplete image")
                image.extend(chunk)
            if sha256(image).hexdigest() != digest:
                raise ValueError("Image checksum mismatch")
            caller = sender["name"] if sender else "Local sender"
            spoken_images.store(self.mailbox, job, caller, bytes(image), digest,
                                lambda: self.can_speak(buffer, symbols),
                                sender.get("id") if sender else None)
            saved = True
            connection.sendall(b"IMAGE_ACCEPTED")
        except (OSError, ValueError, sqlite3.Error):
            try:
                connection.sendall(b"IMAGE_REJECTED")
            except OSError:
                pass
        finally:
            with self.lock:
                if self.owns_wormhole(buffer, symbols) and gate.wormhole_active == "incoming":
                    gate.centre_button_incoming = False
                    gate.wormhole_active = False
                self.status = "accepted" if saved else "failed"
            gate.log.log("Spoken Messages: binary image " + self.status)

    @staticmethod
    def voice_model(lang):
        models = (VOICE_DIR / f"{name}.onnx" for name in VOICE_MODELS.get(lang, ()))
        return next((candidate for candidate in models
                     if candidate.is_file() and candidate.with_suffix(".onnx.json").is_file()), None)

    def voice_details(self):
        piper = VOICE_DIR / ".venv/bin/piper"
        selected = selected_voice_languages(self.gate.cfg)
        if piper.is_file():
            return {code: {"engine": "Piper", "model": model.stem}
                    for code in VOICE_MODELS if code in selected and (model := self.voice_model(code)) is not None}
        return {code: {"engine": "eSpeak NG"} for code in espeak_languages() & selected}

    def available_languages(self):
        return set(self.voice_details())

    def languages(self):
        return self.available_languages() & configured_languages(self.gate.cfg)

    def start(self, data):
        try:
            payload = json.loads(data)
            job, text, lang = payload["id"], payload["text"], payload.get("lang", "en")
            if not isinstance(job, str) or not JOB_ID.fullmatch(job) or not valid_text(text):
                return "invalid"
            if not isinstance(lang, str) or lang not in self.languages():
                return "invalid"
        except (ValueError, KeyError, TypeError, RecursionError):
            return "invalid"
        if job == self.job:
            return self.status
        readiness = self.readiness()
        if readiness != "idle":
            return readiness
        sender = clean_sender(payload.get("sender"))
        try:
            if self.mailbox.muted():
                self.mailbox.save(text, lang, sender["name"] if sender else "Local sender", job, peer_id=sender.get("id") if sender else None)
                self.job, self.status = job, "accepted"
                self.gate.log.log("Spoken Messages: saved silently")
                return self.status
        except (OSError, sqlite3.Error):
            self.gate.log.log("Spoken Messages: quiet mode or storage unavailable")
            return "failed"
        address = self.gate.addr_manager.get_book().get_local_loopback_address()
        if (not isinstance(address, list) or len(address) != 6
                or any(type(symbol) is not int or not 1 <= symbol <= 39 for symbol in address)
                or len(set(address)) != 6):
            return "address_unavailable"
        origin = next(symbol for symbol in range(1, 40) if symbol not in address)
        symbols = [*address, origin]
        gate = self.gate
        buffer = gate.address_buffer_incoming
        # Use the normal SG1 incoming sequence, as the built-in loopback test does.
        gate.fan_gate_incoming_ip = LOOPBACK
        buffer.extend(symbols)
        gate.centre_button_incoming = True
        if sender:
            gate.connected_planet_name = sender["name"]
        self.job, self.status = job, "running"
        Thread(target=self.speak, args=(buffer, symbols, text, lang, sender), daemon=True).start()
        return "running"

    def owns_wormhole(self, buffer, symbols):
        gate = self.gate
        return (gate.address_buffer_incoming is buffer and buffer == symbols
                and gate.fan_gate_incoming_ip == LOOPBACK)

    def can_speak(self, buffer, symbols):
        return (self.enabled() and self.owns_wormhole(buffer, symbols)
                and self.gate.wormhole_active == "incoming")

    @staticmethod
    def run_audio(command, source, destination, allowed, timeout):
        deadline = monotonic() + timeout
        with subprocess.Popen(command, stdin=source, stdout=destination,
                              stderr=subprocess.DEVNULL) as process:
            try:
                while allowed() and monotonic() < deadline:
                    result = process.poll()
                    if result is not None:
                        return result == 0 and allowed()
                    sleep(0.1)
                return False
            finally:
                if process.poll() is None:
                    process.kill()

    def synthesize(self, source, wav, lang, allowed):
        deadline = monotonic() + 27
        piper = VOICE_DIR / ".venv/bin/piper"
        model = self.voice_model(lang)
        if piper.is_file() and model is not None:
            try:
                with TemporaryDirectory(prefix="sg1-spoken-") as work:
                    clip = Path(work) / "message.wav"
                    generated = self.run_audio(
                        [str(piper), "-m", str(model), "--length-scale", "1.0", "-f", str(clip)],
                        source, subprocess.DEVNULL, allowed, 20,
                    )
                    if generated and allowed():
                        with wave.open(str(clip), "rb") as audio:
                            if audio.getnframes() == 0:
                                raise ValueError("Empty Piper output")
                        with clip.open("rb") as file:
                            shutil.copyfileobj(file, wav)
                        self.gate.log.log(f"Spoken Messages: used Piper {model.stem}")
                        return True
            except (OSError, EOFError, ValueError, wave.Error, subprocess.SubprocessError):
                if allowed():
                    self.gate.log.log("Spoken Messages: Piper unavailable; using eSpeak NG")
        remaining = min(15, deadline - monotonic())
        if remaining <= 0 or not allowed():
            return False
        source.seek(0)
        wav.seek(0)
        wav.truncate()
        return self.run_audio(
            ["espeak-ng", "-v", lang, "--stdin", "--stdout"], source, wav, allowed, remaining
        )

    def render_and_play(self, text, lang, allowed):
        with self.audio_lock:
            if not allowed():
                return False
            with TemporaryFile() as source, TemporaryFile() as wav:
                source.write((text + "\n").encode())
                source.seek(0)
                if self.synthesize(source, wav, lang, allowed) and allowed():
                    wav.seek(0)
                    return self.run_audio(
                        ["aplay", "-q", "-D", "default"], wav, subprocess.DEVNULL, allowed, 45
                    )
            return False

    def speak(self, buffer, symbols, text, lang, sender):
        saved = False
        try:
            deadline = monotonic() + 75
            # Finish or let SG1's own inactivity handling clear interrupted dialing.
            while self.owns_wormhole(buffer, symbols) and monotonic() < deadline:
                if self.gate.wormhole_active == "incoming":
                    break
                sleep(0.1)
            def allowed():
                return self.can_speak(buffer, symbols)
            if allowed():
                if sender:
                    self.gate.connected_planet_name = sender["name"]
                caller = sender["name"] if sender else "Local sender"
                new_message = self.mailbox.save(text, lang, caller, self.job, peer_id=sender.get("id") if sender else None)
                saved = True
                if new_message and not self.mailbox.muted():
                    if not self.render_and_play(text, lang, lambda: allowed() and not self.mailbox.muted()):
                        self.gate.log.log("Spoken Messages: live playback incomplete; message saved")
        except sqlite3.Error:
            self.gate.log.log("Spoken Messages: inbox could not save the message")
        except (OSError, subprocess.SubprocessError):
            self.gate.log.log("Spoken Messages: storage or live playback unavailable")
        finally:
            with self.lock:
                if self.owns_wormhole(buffer, symbols) and self.gate.wormhole_active == "incoming":
                    self.gate.centre_button_incoming = False
                    self.gate.wormhole_active = False
                self.status = "accepted" if saved else "failed"
                if sender:
                    event = {"message": self.job, "sender": sender, "outcome": self.status}
                    self.gate.log.log("Spoken Messages: " + json.dumps(event, ensure_ascii=False))
