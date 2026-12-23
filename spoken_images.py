"""Experimental, loopback-only binary image transport for the SG1 mailbox."""
from datetime import datetime, timezone
from hashlib import sha256
from io import BytesIO
import re
import sqlite3
import sys
from pathlib import Path


MAX_BYTES = 100 * 1024
MAX_DIMENSION = 480
MAX_STORAGE = 10 * 1024 * 1024
ID = re.compile(r"[a-f0-9]{32}")
DIGEST = re.compile(r"[a-f0-9]{64}")


def pillow():
    """Use the Debian Pillow package also from the SG1 system-Python venv."""
    try:
        from PIL import Image, features
    except ImportError:
        system_packages = Path("/usr/lib/python3/dist-packages")
        if not (system_packages / "PIL").is_dir():
            raise
        sys.path.append(str(system_packages))
        try:
            from PIL import Image, features
        finally:
            sys.path.remove(str(system_packages))
    return Image, features


def available():
    try:
        _, features = pillow()
        return features.check("webp")
    except (ImportError, OSError):
        return False


def validate_image(data):
    Image, _ = pillow()
    if not 1 <= len(data) <= MAX_BYTES:
        raise ValueError("Image exceeds the 100 KiB limit")
    with Image.open(BytesIO(data), formats=["WEBP"]) as image:
        if image.format != "WEBP" or image.is_animated:
            raise ValueError("Only still WebP images are supported")
        width, height = image.size
        if not (1 <= width <= MAX_DIMENSION and 1 <= height <= MAX_DIMENSION):
            raise ValueError("Image is larger than 480 × 480")
        image.load()
    return width, height


def table(db):
    db.execute("""CREATE TABLE IF NOT EXISTS image_messages (
        id TEXT PRIMARY KEY, received_at TEXT NOT NULL, sender TEXT NOT NULL,
        width INTEGER NOT NULL, height INTEGER NOT NULL, digest TEXT NOT NULL,
        viewed INTEGER NOT NULL DEFAULT 0, image BLOB NOT NULL, requested_at TEXT, peer_id TEXT
    )""")
    if "requested_at" not in {row["name"] for row in db.execute("PRAGMA table_info(image_messages)")}:
        try:
            db.execute("ALTER TABLE image_messages ADD COLUMN requested_at TEXT")
        except sqlite3.OperationalError:
            if "requested_at" not in {row["name"] for row in db.execute("PRAGMA table_info(image_messages)")}:
                raise
    if "peer_id" not in {row["name"] for row in db.execute("PRAGMA table_info(image_messages)")}:
        try:
            db.execute("ALTER TABLE image_messages ADD COLUMN peer_id TEXT")
        except sqlite3.OperationalError:
            if "peer_id" not in {row["name"] for row in db.execute("PRAGMA table_info(image_messages)")}:
                raise


def store(mailbox, identifier, sender, data, digest, still_connected, peer_id=None):
    width, height = validate_image(data)
    if sha256(data).hexdigest() != digest:
        raise ValueError("Image checksum mismatch")
    with mailbox.connect() as db:
        table(db)
        if not db.in_transaction:
            db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT digest FROM image_messages WHERE id=?", (identifier,)).fetchone()
        if row:
            if row["digest"] != digest:
                raise ValueError("Image identifier conflict")
            return
        total = db.execute("SELECT COALESCE(SUM(length(image)),0) FROM image_messages").fetchone()[0]
        if total + len(data) > MAX_STORAGE:
            raise ValueError("Image inbox is full")
        if not still_connected():
            raise ValueError("Incoming wormhole closed")
        db.execute("INSERT INTO image_messages (id, received_at, sender, width, height, digest, viewed, image, peer_id) VALUES (?,?,?,?,?,?,0,?,?)",
                   (identifier, datetime.now(timezone.utc).isoformat(), sender,
                    width, height, digest, sqlite3.Binary(data), peer_id if mailbox.history_setting(db) else None))


def storage(db):
    table(db)
    used = db.execute("SELECT COALESCE(SUM(length(image)),0) FROM image_messages").fetchone()[0]
    return {"used": used, "limit": MAX_STORAGE}


def messages(db):
    table(db)
    return [dict(row) for row in db.execute("""SELECT id, received_at, sender,
        width, height, viewed AS heard, length(image) AS size, requested_at, peer_id,
        'image' AS kind FROM image_messages""")]


def request_view(db, identifier):
    db.execute("UPDATE image_messages SET requested_at=? WHERE id=?",
               (datetime.now(timezone.utc).isoformat(), identifier))


def mark_viewed(mailbox, db, identifier, *, keep=False):
    if keep or mailbox.history_setting(db):
        db.execute("UPDATE image_messages SET viewed=1, requested_at=NULL WHERE id=?", (identifier,))
    else:
        db.execute("DELETE FROM image_messages WHERE id=?", (identifier,))


def prepare_webp(data):
    """Encode the browser's already resized canvas image without retaining it."""
    Image, _ = pillow()
    if len(data) > 1024 * 1024:
        raise ValueError("Source image exceeds 1 MiB")
    with Image.open(BytesIO(data), formats=["PNG", "JPEG"]) as image:
        if image.is_animated or not (1 <= image.width <= 480 and 1 <= image.height <= 480):
            raise ValueError("Invalid source image dimensions")
        image.load()
        image = image.convert("RGBA" if "A" in image.getbands() else "RGB")
        for maximum in (480, 400, 320, 240, 160):
            image.thumbnail((maximum, maximum), Image.Resampling.LANCZOS)
            for quality in (80, 65, 50, 35):
                output = BytesIO()
                image.save(output, format="WEBP", quality=quality, method=4)
                result = output.getvalue()
                if len(result) <= MAX_BYTES:
                    validate_image(result)
                    return result
    raise ValueError("Image cannot be reduced below 100 KiB.")


def binary_response(handler, data):
    handler.send_response(200)
    handler.send_header("Content-Type", "image/webp")
    handler.send_header("Content-Length", str(len(data)))
    handler.send_header("Cache-Control", "no-store")
    handler.send_header("X-Content-Type-Options", "nosniff")
    handler.end_headers()
    handler.wfile.write(data)


def read_image(mailbox, identifier):
    with mailbox.connect() as db:
        table(db)
        row = db.execute("SELECT image FROM image_messages WHERE id=?", (identifier,)).fetchone()
        return row["image"] if row else None
