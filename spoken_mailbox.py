"""Private inbox for spoken messages on the local SG1 gate."""
from contextlib import closing, contextmanager
from datetime import datetime, timezone
import ipaddress
import json
import re
import sqlite3
import subprocess
from threading import Lock, Thread
from uuid import uuid4

from community_pairing import local_access
from sender_launch import browser_source, response as mailbox_response

API_PATH = "/do/spoken_messages_mailbox"
MESSAGE_ID = re.compile(r"[0-9a-f]{32}")


class SpokenMailbox:
    def __init__(self, path, ready, play, logger):
        self.path = path
        self.ready = ready
        self.play = play
        self.log = logger
        self.lock = Lock()
        self.current_id = None
        self.results = {}

    @contextmanager
    def connect(self):
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path, timeout=1)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA secure_delete = ON")
            db.execute("""CREATE TABLE IF NOT EXISTS messages (
                id TEXT PRIMARY KEY, received_at TEXT NOT NULL, sender TEXT NOT NULL,
                language TEXT NOT NULL, body TEXT NOT NULL
            )""")
            yield db

    def save(self, body, language, sender, identifier=None):
        with self.connect() as db:
            return db.execute("""INSERT INTO messages VALUES (?, ?, ?, ?, ?)
                                 ON CONFLICT(id) DO NOTHING""", (
                identifier or uuid4().hex, datetime.now(timezone.utc).isoformat(), sender, language, body,
            )).rowcount == 1

    def dispatch(self, action, identifier):
        with self.lock:
            if action == "list":
                with self.connect() as db:
                    rows = db.execute("""SELECT id, received_at, sender, language FROM messages
                                         ORDER BY received_at DESC, rowid DESC""")
                    return 200, {"messages": [dict(row) for row in rows], "playing": self.current_id}
            if action == "status":
                return 200, {"status": self.results.get(identifier, "unknown")}
            if action == "play" and (self.current_id or not self.ready()):
                return 409, {"error": "busy"}
            if action == "delete" and identifier == self.current_id:
                return 409, {"error": "busy"}
            with self.connect() as db:
                if action == "delete":
                    db.execute("DELETE FROM messages WHERE id = ?", (identifier,))
                    return 200, {}
                row = db.execute("SELECT body, language FROM messages WHERE id = ?", (identifier,)).fetchone()
            if row is None:
                return 404, {"error": "missing"}
            self.current_id = identifier
            self.results[identifier] = "playing"
            try:
                Thread(target=self.play_message, args=(identifier, row), daemon=True).start()
            except RuntimeError:
                self.current_id = None
                self.results.pop(identifier, None)
                raise
            return 202, {}

    def play_message(self, identifier, row):
        outcome = "retained"
        try:
            if self.play(row["body"], row["language"], self.ready):
                with self.connect() as db:
                    db.execute("DELETE FROM messages WHERE id = ?", (identifier,))
                outcome = "played"
        except (OSError, sqlite3.Error, subprocess.SubprocessError):
            self.log.log("Spoken mailbox: playback or removal failed")
        finally:
            with self.lock:
                self.results.pop(identifier, None)
                self.results[identifier] = outcome
                if len(self.results) > 16:
                    del self.results[next(iter(self.results))]
                self.current_id = None


def allowed_browser(handler):
    if (handler.headers.get("X-SG1-Spoken-Mailbox") != "1"
            or handler.headers.get("Sec-Fetch-Site", "").lower() not in ("", "same-origin")
            or handler.headers.get("Transfer-Encoding")
            or handler.headers.get_content_type() != "application/json"):
        return False
    try:
        source = browser_source(handler)
        origins, networks = local_access()
        return (handler.headers.get("Origin") in origins
                and any(source in ipaddress.ip_network(network.strip()) for network in networks.split(",")))
    except (OSError, ValueError, subprocess.SubprocessError):
        return False


def serve_mailbox(handler):
    if not allowed_browser(handler):
        mailbox_response(handler, 403, {"error": "local_only"})
        return
    try:
        length = int(handler.headers.get("Content-Length", "0"))
        if not 1 <= length <= 256:
            raise ValueError
        data = json.loads(handler.rfile.read(length))
        action = data["action"]
        identifier = data.get("id")
        if action != "list" and (action not in ("play", "status", "delete")
                                or not isinstance(identifier, str) or not MESSAGE_ID.fullmatch(identifier)):
            raise ValueError
    except (ValueError, KeyError, TypeError, RecursionError):
        mailbox_response(handler, 400, {"error": "invalid"})
        return
    mailbox = getattr(handler.stargate, "spoken_mailbox", None)
    if mailbox is None:
        mailbox_response(handler, 503, {"error": "unavailable"})
        return
    try:
        status, response = mailbox.dispatch(action, identifier)
    except (OSError, sqlite3.Error, RuntimeError):
        status, response = 503, {"error": "unavailable"}
    mailbox_response(handler, status, response)
