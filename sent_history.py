"""Local outgoing message history shared by both bridge layouts."""
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path
import re
from base64 import b64encode
from hashlib import sha256
import sqlite3


class SentHistory:
    """Local composer history. Only the actual outbound body is saved."""
    def __init__(self, request, path=Path("/var/lib/sg1-spoken-messages/sent.sqlite3")):
        self.request = request
        self.path = path
        self.labels = {}

    @contextmanager
    def connect(self):
        with closing(sqlite3.connect(self.path, timeout=2)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA secure_delete = ON")
            db.execute("""CREATE TABLE IF NOT EXISTS sent (
                seq INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT UNIQUE NOT NULL,
                sent_at TEXT NOT NULL, recipient TEXT NOT NULL, label TEXT NOT NULL,
                language TEXT NOT NULL, body TEXT NOT NULL, state TEXT NOT NULL)""")
            db.execute("""CREATE TABLE IF NOT EXISTS sent_images (
                id TEXT PRIMARY KEY REFERENCES sent(id) ON DELETE CASCADE,
                width INTEGER NOT NULL, height INTEGER NOT NULL, digest TEXT NOT NULL,
                image BLOB NOT NULL)""")
            db.execute("""CREATE TRIGGER IF NOT EXISTS clear_sent_image AFTER DELETE ON sent
                          BEGIN DELETE FROM sent_images WHERE id=OLD.id; END""")
            yield db

    def __call__(self, action, data):
        if action == "recipients":
            result = self.request(action, data)
            self.labels = {g["id"]: g["label"][:120] for g in result.get("recipients", [])}
            return result
        if action not in ("sent", "delete_sent", "sent_image_read", "send", "status"):
            return self.request(action, data)
        try:
            return self.handle(action, data)
        except sqlite3.Error as error:
            if action in ("send", "status"):
                print("Sent history unavailable; forwarding message operation", flush=True)
                return self.request(action, data)
            raise OSError("Sent history unavailable") from error

    def handle(self, action, data):
        if action == "sent":
            before = data.get("before", 2**63 - 1)
            if type(before) is not int or not 0 < before < 2**63:
                raise ValueError("Invalid page")
            with self.connect() as db:
                rows = db.execute("""SELECT s.seq,s.id,s.sent_at,s.recipient AS peer_id,s.label,s.language,s.body,s.state,
                    CASE WHEN i.id IS NULL THEN 'text' ELSE 'image' END AS kind,
                    i.width,i.height,length(i.image) AS size
                    FROM sent s LEFT JOIN sent_images i ON s.id=i.id
                    WHERE s.seq < ? ORDER BY s.seq DESC LIMIT 21""", (before,)).fetchall()
                return {"messages": [dict(row) for row in rows[:20]],
                        "next": rows[19]["seq"] if len(rows) > 20 else None,
                        "image_storage": self.image_storage(db)}
        key = data["id"]
        if not isinstance(key, str) or not re.fullmatch("[0-9a-f]{32}", key):
            raise ValueError("Invalid ID")
        if action == "sent_image_read":
            with self.connect() as db:
                row = db.execute("SELECT image FROM sent_images WHERE id=?", (key,)).fetchone()
                if row is None:
                    return {"error": "missing"}
                return {"image": b64encode(row["image"]).decode("ascii")}
        if action == "delete_sent":
            with self.connect() as db:
                db.execute("DELETE FROM sent WHERE id = ?", (key,))
            return {}
        if action == "send":
            target, lang, text = data["recipient"], data["language"], data["text"]
            if not all(isinstance(v, str) and v.strip() and len(v) <= n
                       for v, n in ((target, 128), (lang, 32), (text, 300))):
                raise ValueError("Invalid message")
            with self.connect() as db:
                db.execute("""INSERT INTO sent (id,sent_at,recipient,label,language,body,state)
                    VALUES (?,?,?,?,?,?,'unconfirmed') ON CONFLICT(id) DO NOTHING""",
                    (key, datetime.now(timezone.utc).isoformat(), target,
                     self.labels.get(target, target), lang, text))
                row = db.execute("SELECT recipient,language,body FROM sent WHERE id=?", (key,)).fetchone()
                if tuple(row) != (target, lang, text):
                    raise ValueError("Request ID reused for a different message")
        result = self.request(action, data)
        state = result.get("status")
        if state in ("queued", "ready", "sending", "accepted", "expired", "failed"):
            try:
                with self.connect() as db:
                    db.execute("""UPDATE sent SET state=? WHERE id=?
                        AND state NOT IN ('accepted','failed','expired')""", (state, key))
            except sqlite3.Error:
                print("Unable to update local sent status", flush=True)
        return result

    @staticmethod
    def image_storage(db):
        from spoken_images import MAX_STORAGE
        used = db.execute("SELECT COALESCE(SUM(length(image)),0) FROM sent_images").fetchone()[0]
        return {"used": used, "limit": MAX_STORAGE}

    def image_request(self, relay, action, data, binary=None, *, history_enabled=False):
        """Keep local image history without changing the binary relay protocol."""
        if action == "recipients":
            result = relay(action, data, binary)
            self.labels = {g["id"]: g["label"][:120] for g in result.get("recipients", [])}
            return result
        if not history_enabled:
            return relay(action, data, binary)
        warning = None
        key = data["id"]
        if action == "send":
            from spoken_images import validate_image
            width, height = validate_image(binary)
            digest = sha256(binary).hexdigest()
            target = data["recipient"]
            try:
                with self.connect() as db:
                    db.execute("BEGIN IMMEDIATE")
                    existing = db.execute("""SELECT s.recipient,i.digest FROM sent s
                        LEFT JOIN sent_images i ON s.id=i.id WHERE s.id=?""", (key,)).fetchone()
                    if existing:
                        if tuple(existing) != (target, digest):
                            raise ValueError("Request ID reused for a different message")
                    else:
                        storage = self.image_storage(db)
                        if storage["used"] + len(binary) > storage["limit"]:
                            warning = "image_history_full"
                        else:
                            db.execute("""INSERT INTO sent (id,sent_at,recipient,label,language,body,state)
                                VALUES (?,?,?,?,?,?,'unconfirmed')""",
                                (key, datetime.now(timezone.utc).isoformat(), target,
                                 self.labels.get(target, target), "", ""))
                            db.execute("INSERT INTO sent_images VALUES (?,?,?,?,?)",
                                       (key, width, height, digest, sqlite3.Binary(binary)))
            except sqlite3.Error:
                warning = "image_history_unavailable"
        result = relay(action, data, binary)
        if result.get("status") in ("queued", "ready", "sending", "accepted", "expired", "failed"):
            try:
                with self.connect() as db:
                    db.execute("""UPDATE sent SET state=? WHERE id=?
                        AND id IN (SELECT id FROM sent_images)
                        AND state NOT IN ('accepted','failed','expired')""", (result["status"], key))
            except sqlite3.Error:
                warning = warning or "image_history_unavailable"
        if warning:
            result = dict(result, history_warning=warning)
        return result
