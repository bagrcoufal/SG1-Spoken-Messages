"""Local outgoing message history shared by both bridge layouts."""
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path
import re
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
            yield db

    def __call__(self, action, data):
        if action == "recipients":
            result = self.request(action, data)
            self.labels = {g["id"]: g["label"][:120] for g in result.get("recipients", [])}
            return result
        if action not in ("sent", "delete_sent", "send", "status"):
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
                rows = db.execute("""SELECT seq,id,sent_at,recipient AS peer_id,label,language,body,state
                    FROM sent WHERE seq < ? ORDER BY seq DESC LIMIT 21""", (before,)).fetchall()
                return {"messages": [dict(row) for row in rows[:20]],
                        "next": rows[19]["seq"] if len(rows) > 20 else None}
        key = data["id"]
        if not isinstance(key, str) or not re.fullmatch("[0-9a-f]{32}", key):
            raise ValueError("Invalid ID")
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
