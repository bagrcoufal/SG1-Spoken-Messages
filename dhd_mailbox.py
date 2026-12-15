"""Use the physical DHD center button to indicate and play waiting messages."""
import sqlite3
from threading import Lock
from time import monotonic


class DHDMailbox:
    def __init__(self, keyboard):
        self.keyboard = keyboard
        self.gate = keyboard.stargate
        self.lock = Lock()
        self.indicator_on = False
        self.next_check = 0.0
        self.held = False

    def mailbox(self):
        if self.gate.dialer.type == "DHDv2":
            return getattr(self.gate, "spoken_mailbox", None)
        return None

    def all_messages(self):
        return bool(getattr(self.gate, "cfg", {}).get("audio_spoken_messages_dhd_all") is True)

    def dialing(self):
        gate = self.gate
        return any((gate.wormhole_active, gate.centre_button_outgoing, gate.centre_button_incoming,
                    gate.address_buffer_outgoing, gate.address_buffer_incoming))

    def clear_lights(self):
        with self.lock:
            self.gate.dialer.hardware.clear_lights()
            self.indicator_on = False
            self.next_check = 0.0

    def update(self):
        mailbox = self.mailbox()
        if mailbox is None:
            return
        gate = self.gate
        with self.lock:
            if self.keyboard.dhd_test_enable:
                return
            if gate.wormhole_active or gate.centre_button_outgoing:
                self.indicator_on = False
                return
            dialing = self.dialing()
            now = monotonic()
            if now < self.next_check and not (dialing and self.indicator_on):
                return
            self.next_check = now + 0.5
            hardware = gate.dialer.hardware
            try:
                pending = not dialing and mailbox.has_messages(all_messages=self.all_messages())
                if pending == self.indicator_on:
                    return
                if pending:
                    hardware.set_center_on()
                else:
                    hardware.clear_pixel(0)
                    hardware.latch()
                self.indicator_on = pending
            except (OSError, sqlite3.Error):
                self.keyboard.log.log("DHD: mailbox indicator unavailable")

    def release(self, _event):
        self.held = False

    def press(self):
        mailbox = self.mailbox()
        if mailbox is None or self.dialing():
            return False
        if self.held:
            return True
        self.held = self.keyboard.is_daemon
        try:
            status, _ = mailbox.dispatch("play_next", None, all_messages=self.all_messages())
        except (OSError, sqlite3.Error, RuntimeError):
            self.keyboard.log.log("DHD: mailbox playback could not start")
            self.held = False
            return False
        if status not in (202, 409):
            self.held = False
            return False
        if hasattr(self.keyboard, "_lamp_press_count"):
            self.keyboard._lamp_press_count = 0
        if getattr(self.gate, "lamp_mode", False):
            self.gate.set_lamp_mode(False)
        return True
