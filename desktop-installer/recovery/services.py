"""Offline-testable systemd adapter. Caller must confirm gate idle and hold installer lock."""

import json
import subprocess

from uninstall import Conflict, save, sha

ALLOWED = {"sg1-spoken-messages.service", "sg1-subspace-verifier.service", "stargate.service"}


def systemctl(*args):
    return subprocess.run(
        ["systemctl", *args], check=True, text=True, stdout=subprocess.PIPE, timeout=90
    ).stdout


class Services:
    def __init__(self, state, run=systemctl):
        self.path = state / "units.json"
        self.run = run

    def read(self, name):
        if name not in ALLOWED:
            raise Conflict("Unexpected unit")
        data = dict(
            line.split("=", 1)
            for line in self.run(
                "show", name, "--property=LoadState,UnitFileState,ActiveState"
            ).splitlines()
            if "=" in line
        )
        if data["LoadState"] == "not-found" and data["ActiveState"] == "inactive":
            return ["missing", "inactive"]
        if (
            data["LoadState"] != "loaded"
            or data["UnitFileState"] not in ("enabled", "disabled", "static")
            or data["ActiveState"] not in ("active", "inactive")
        ):
            raise Conflict("Unsupported unit state: " + name)
        return [data["UnitFileState"], data["ActiveState"]]

    def record(self, names):
        if self.path.exists():
            raise Conflict("Keep first service snapshot across upgrades")
        save(self.path, {name: self.read(name) for name in names})

    def restore(self, files, installed, commit=False, progress=None):
        def emit(step):
            if commit and progress is not None:
                try:
                    progress(step)
                except Exception:
                    # A broken UI connection must never interrupt recovery.
                    pass

        checksum, raw = json.loads(self.path.read_bytes())
        if sha(raw.encode()) != checksum:
            raise Conflict("Service snapshot damaged")
        before = json.loads(raw)
        if set(before) != set(installed) or not set(before) <= ALLOWED:
            raise Conflict("Service list mismatch")
        emit(1)  # service snapshot checked for corruption
        now = {name: self.read(name) for name in before}
        if now == before and not files.uninstall():
            return []
        if now != installed:
            raise Conflict("Service state changed since installation")
        if any(now[n][0] == "missing" and b[0] != "missing" for n, b in before.items()):
            raise Conflict("Missing pre-existing service")
        emit(2)  # service states checked
        plan = files.uninstall()
        if not commit:
            return plan
        emit(3)  # file plan checked
        order = sorted(before, key=lambda n: n == "stargate.service")
        try:
            for name in order:
                if now[name][1] == "active":
                    self.run("stop", name)
                if now[name][0] == "enabled" and before[name][0] != "enabled":
                    self.run("disable", name)
            emit(4)
            files.uninstall(True)
            emit(5)
        except BaseException:
            self.run("daemon-reload")
            self.activate(now, order)
            raise
        self.run("daemon-reload")
        emit(6)  # daemon reloaded
        self.activate(before, order)
        emit(7)
        if any(self.read(n) != before[n] for n in order):
            raise Conflict("Verify service recovery manually")
        emit(8)  # caller must verify files and gate readiness before step 9
        return plan

    def activate(self, states, order):
        for n in reversed(order):
            mode, active = states[n]
            if mode == "enabled" and self.read(n)[0] != "enabled":
                self.run("enable", n)
            if active == "active" and self.read(n)[1] != "active":
                self.run("start", n)
