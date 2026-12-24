"""Private inbox for spoken messages on the local SG1 gate."""
from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone
import ipaddress
from pathlib import Path
import json
import re
import sqlite3
import subprocess
from threading import Lock, Thread
from uuid import uuid4
import spoken_images

from community_pairing import local_access
from sender_launch import browser_source, response as mailbox_response

API_PATH = "/do/spoken_messages_mailbox"
MESSAGE_ID = re.compile(r"[0-9a-f]{32}")


def call_database(gate):
    return sqlite3.connect(Path(gate.base_path) / "config" / "sg1-activity.sqlite3", timeout=0.1)


def record_stock_call(gate, activity):
    """Keep recent call rows on stock SG1, which provides only aggregate counters."""
    if callable(getattr(gate.dialing_log, "get_history", None)):
        return
    inbound = activity == "Inbound"
    source = getattr(gate, "fan_gate_incoming_ip", None) if inbound else None
    if inbound and source in ("127.0.0.1", "::1"):
        return
    address = [] if inbound else list(gate.address_buffer_outgoing)
    name = "" if activity == "Failed" else getattr(gate, "connected_planet_name", "") or ""
    try:
        with closing(call_database(gate)) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS calls (
                seq INTEGER PRIMARY KEY, start_time TEXT, activity TEXT,
                gate_address TEXT, gate_name TEXT, source_ip TEXT)""")
            db.execute("INSERT INTO calls VALUES (NULL,?,?,?,?,?)",
                       (datetime.now(timezone.utc).isoformat(), activity,
                        json.dumps(address), name, source))
            db.execute("DELETE FROM calls WHERE seq <= (SELECT MAX(seq) - 500 FROM calls)")
    except (OSError, sqlite3.Error):
        gate.log.log("Connection History: call could not be recorded")


def call_history(gate):
    existing = getattr(gate.dialing_log, "get_history", None)
    if callable(existing):
        return existing()
    if not (Path(gate.base_path) / "config" / "sg1-activity.sqlite3").is_file():
        return []
    with closing(call_database(gate)) as db:
        db.row_factory = sqlite3.Row
        rows = [dict(row) for row in db.execute(
            "SELECT start_time,activity,gate_address,gate_name,source_ip FROM calls ORDER BY seq DESC")]
    for row in rows:
        row["gate_address"] = json.loads(row["gate_address"])
        row["status"] = "Failed" if row["activity"] == "Failed" else "Established"
    return rows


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
            fresh = db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='messages'"
            ).fetchone() is None
            db.execute("""CREATE TABLE IF NOT EXISTS messages (
                id TEXT PRIMARY KEY, received_at TEXT NOT NULL, sender TEXT NOT NULL,
                language TEXT NOT NULL, body TEXT NOT NULL, heard INTEGER NOT NULL DEFAULT 0
            )""")
            # Existing inboxes predate the heard flag. Preserve all saved messages.
            if "heard" not in {row["name"] for row in db.execute("PRAGMA table_info(messages)")}:
                try:
                    db.execute("ALTER TABLE messages ADD COLUMN heard INTEGER NOT NULL DEFAULT 0")
                except sqlite3.OperationalError:
                    if "heard" not in {row["name"] for row in db.execute("PRAGMA table_info(messages)")}:
                        raise
            db.execute("""CREATE TABLE IF NOT EXISTS inbox_cursor (
                name TEXT PRIMARY KEY, message_id TEXT NOT NULL
            )""")
            db.execute("""CREATE TABLE IF NOT EXISTS inbox_settings (
                name TEXT PRIMARY KEY, value INTEGER NOT NULL
            )""")
            if fresh:
                db.execute("INSERT OR IGNORE INTO inbox_settings VALUES ('history_enabled', 1)")
            db.execute("CREATE TABLE IF NOT EXISTS message_peers (message_id TEXT PRIMARY KEY, peer_id TEXT NOT NULL)")
            db.execute("""CREATE TRIGGER IF NOT EXISTS clear_message_peer AFTER DELETE ON messages
                          BEGIN DELETE FROM message_peers WHERE message_id = OLD.id; END""")
            yield db

    @staticmethod
    def muted_until(db):
        row = db.execute("SELECT value FROM inbox_settings WHERE name = 'muted_until'").fetchone()
        if row and row["value"] > datetime.now().timestamp():
            return row["value"]
        return None

    def muted(self):
        with self.connect() as db:
            return self.muted_until(db) is not None

    def set_mute(self, enabled):
        with self.connect() as db:
            if enabled:
                now = datetime.now()
                morning = now.replace(hour=7, minute=0, second=0, microsecond=0)
                if morning <= now:
                    morning += timedelta(days=1)
                db.execute("""INSERT INTO inbox_settings VALUES ('muted_until', ?)
                              ON CONFLICT(name) DO UPDATE SET value = excluded.value""",
                           (int(morning.timestamp()),))
            else:
                db.execute("DELETE FROM inbox_settings WHERE name = 'muted_until'")
            return self.muted_until(db)

    @staticmethod
    def history_setting(db):
        row = db.execute("SELECT value FROM inbox_settings WHERE name = 'history_enabled'").fetchone()
        return row is not None and row["value"] == 1

    def history_enabled(self):
        with self.connect() as db:
            return self.history_setting(db)

    def save(self, body, language, sender, identifier=None, *, peer_id=None):
        identifier = identifier or uuid4().hex
        with self.connect() as db:
            saved = db.execute("""INSERT INTO messages (id, received_at, sender, language, body) VALUES (?, ?, ?, ?, ?)
                                 ON CONFLICT(id) DO NOTHING""", (
                identifier, datetime.now(timezone.utc).isoformat(), sender, language, body,
            )).rowcount == 1

            if saved and peer_id and self.history_setting(db):
                db.execute("INSERT INTO message_peers VALUES (?,?)", (identifier, peer_id))
            return saved

    def has_messages(self, all_messages=False):
        if not self.path.is_file():
            return False
        with self.connect() as db:
            query = "SELECT 1 FROM messages" + ("" if all_messages else " WHERE heard = 0") + " LIMIT 1"
            if db.execute(query).fetchone() is not None:
                return True
            return any(all_messages or not entry["heard"] for entry in spoken_images.messages(db))

    @staticmethod
    def next_message(db, all_messages):
        rows = [dict(row) for row in db.execute(
            "SELECT id, body, language, received_at, heard, 'text' AS kind FROM messages ORDER BY received_at, rowid"
        )]
        rows.extend(spoken_images.messages(db))
        rows.sort(key=lambda row: row["received_at"])
        if not all_messages:
            return next((row for row in rows if not row["heard"]), None)
        if not rows:
            return None
        cursor = db.execute("SELECT message_id FROM inbox_cursor WHERE name = 'dhd'").fetchone()
        if cursor:
            for index, row in enumerate(rows):
                if row["id"] == cursor["message_id"]:
                    return rows[(index + 1) % len(rows)]
        return rows[0]

    def dispatch(self, action, identifier, all_messages=False):
        with self.lock:
            if action in ("history_settings", "history_enable", "history_disable"):
                with self.connect() as db:
                    if action != "history_settings":
                        db.execute("""INSERT INTO inbox_settings VALUES ('history_enabled', ?)
                                      ON CONFLICT(name) DO UPDATE SET value = excluded.value""",
                                   (int(action == "history_enable"),))
                    return 200, {"history_enabled": self.history_setting(db)}
            if action in ("mute_until_morning", "unmute"):
                return 200, {"muted_until": self.set_mute(action == "mute_until_morning")}
            if action in ("list", "home_list"):
                columns = "id, received_at, sender, language, heard"
                if action == "home_list":
                    columns += ", body, (SELECT peer_id FROM message_peers WHERE message_id=messages.id) AS peer_id"
                with self.connect() as db:
                    rows = db.execute(f"SELECT {columns} FROM messages ORDER BY received_at DESC, rowid DESC")
                    messages = [dict(row) for row in rows] + spoken_images.messages(db)
                    messages.sort(key=lambda row: row["received_at"], reverse=True)
                    response = {"messages": messages, "playing": self.current_id, "image_storage": spoken_images.storage(db)}
                    if action == "home_list":
                        response["muted_until"] = self.muted_until(db)
                        response["history_enabled"] = self.history_setting(db)
                    return 200, response
            if action == "status":
                return 200, {"status": self.results.get(identifier, "unknown")}
            if action in ("play", "listen") and (self.current_id or not self.ready()):
                return 409, {"error": "busy"}
            if action == "delete" and identifier == self.current_id:
                return 409, {"error": "busy"}
            with self.connect() as db:
                if action == "delete":
                    db.execute("DELETE FROM messages WHERE id = ?", (identifier,))
                    spoken_images.table(db)
                    db.execute("DELETE FROM image_messages WHERE id = ?", (identifier,))
                    return 200, {}
                if action == "image_viewed":
                    spoken_images.table(db)
                    spoken_images.mark_viewed(self, db, identifier)
                    return 200, {}
                if action == "play_next":
                    row = self.next_message(db, all_messages)
                    if row and row.get("kind") == "image":
                        if self.current_id or not self.ready():
                            return 409, {"error": "busy"}
                        spoken_images.request_view(db, row["id"])
                        db.execute("""INSERT INTO inbox_cursor VALUES ('dhd', ?)
                            ON CONFLICT(name) DO UPDATE SET message_id = excluded.message_id""", (row["id"],))
                        return 202, {"kind": "image"}
                else:
                    row = db.execute("SELECT body, language FROM messages WHERE id = ?", (identifier,)).fetchone()
            if row is None:
                return 404, {"error": "missing"}
            if action == "play_next":
                if self.current_id or not self.ready():
                    return 409, {"error": "busy"}
                identifier = row["id"]
            self.current_id = identifier
            self.results[identifier] = "playing"
            try:
                Thread(target=self.play_message, args=(identifier, row, action == "play", action == "play_next"), daemon=True).start()
            except RuntimeError:
                self.current_id = None
                self.results.pop(identifier, None)
                raise
            return 202, {}

    def play_message(self, identifier, row, report_played=True, dhd=False):
        outcome = "retained"
        try:
            if self.play(row["body"], row["language"], self.ready):
                with self.connect() as db:
                    if report_played and not self.history_setting(db):
                        db.execute("DELETE FROM messages WHERE id = ?", (identifier,))
                    else:
                        db.execute("UPDATE messages SET heard = 1 WHERE id = ?", (identifier,))
                    if dhd:
                        db.execute("""INSERT INTO inbox_cursor VALUES ('dhd', ?)
                            ON CONFLICT(name) DO UPDATE SET message_id = excluded.message_id""", (identifier,))
                outcome = "played" if report_played else "listened"
        except (OSError, sqlite3.Error, subprocess.SubprocessError):
            self.log.log("Spoken mailbox: playback or receipt failed")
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
        if action not in ("list", "home_list", "mute_until_morning", "unmute",
                          "history_settings", "history_enable", "history_disable", "call_history") and (action not in ("play", "listen", "status", "delete", "image_read", "image_viewed")
                                or not isinstance(identifier, str) or not MESSAGE_ID.fullmatch(identifier)):
            raise ValueError
    except (ValueError, KeyError, TypeError, RecursionError):
        mailbox_response(handler, 400, {"error": "invalid"})
        return
    if action == "call_history":
        try:
            mailbox_response(handler, 200, {"history": call_history(handler.stargate)})
        except (OSError, sqlite3.Error):
            mailbox_response(handler, 503, {"error": "unavailable"})
        return
    mailbox = getattr(handler.stargate, "spoken_mailbox", None)
    if mailbox is None:
        mailbox_response(handler, 503, {"error": "unavailable"})
        return
    try:
        if action == "image_read":
            image = spoken_images.read_image(mailbox, identifier)
            if image is None:
                mailbox_response(handler, 404, {"error": "missing"})
            else:
                spoken_images.binary_response(handler, image)
            return
        status, response = mailbox.dispatch(action, identifier)
    except (OSError, sqlite3.Error, RuntimeError):
        status, response = 503, {"error": "unavailable"}
    mailbox_response(handler, status, response)
