"""SG1 managed file recovery. Use only with a trusted installer-owned private state directory."""

import argparse
import base64
import fcntl
import hashlib
import json
import os
import stat
import tempfile
from contextlib import contextmanager
from pathlib import Path


class Conflict(Exception):
    pass


def sha(data):
    return hashlib.sha256(data).hexdigest()


def capture(path):
    try:
        st = path.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
        raise Conflict(f"Not a single regular file: {path}")
    data = path.read_bytes()
    return dict(
        data=base64.b64encode(data).decode(),
        sha=sha(data),
        mode=stat.S_IMODE(st.st_mode),
        uid=st.st_uid,
        gid=st.st_gid,
        time=st.st_mtime_ns,
    )


def decode(record):
    data = base64.b64decode(record["data"], validate=True)
    if sha(data) != record["sha"]:
        raise Conflict("Corrupt backup")
    return data


def same(a, b):
    if a is None or b is None:
        return a is b
    return all(a[k] == b[k] for k in ("sha", "mode", "uid", "gid"))


def put(path, record):
    if record is None:
        path.unlink()
        return
    data = decode(record)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(data)
            f.flush()
            st = os.fstat(f.fileno())
            if (st.st_uid, st.st_gid) != (record["uid"], record["gid"]):
                os.fchown(f.fileno(), record["uid"], record["gid"])
            os.fchmod(f.fileno(), record["mode"])
            os.utime(tmp, ns=(record["time"], record["time"]))
            os.fsync(f.fileno())
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)


def save(path, obj):
    raw = json.dumps(obj, sort_keys=True).encode()
    data = json.dumps([sha(raw), raw.decode()]).encode()
    put(
        path,
        dict(
            data=base64.b64encode(data).decode(),
            sha=sha(data),
            mode=0o600,
            uid=os.geteuid(),
            gid=os.getegid(),
            time=__import__("time").time_ns(),
        ),
    )


class Recovery:
    def __init__(self, root, state):
        self.root = Path(root).resolve(strict=True)
        self.state = Path(state).resolve()
        if (
            self.root == self.state
            or self.root in self.state.parents
            or self.state in self.root.parents
        ):
            raise Conflict("Use a separate private backup directory")
        self.journal = self.state / "baseline.json"

    def target(self, name):
        rel = Path(name)
        if rel.is_absolute() or ".." in rel.parts or not rel.parts or str(rel) != name:
            raise Conflict("Invalid path")
        p = self.root / rel
        if p.resolve() != p or not p.parent.is_dir():
            raise Conflict("Symlink or missing parent: " + name)
        return p

    def read(self):
        if self.journal.is_symlink():
            raise Conflict("Unsafe journal")
        checksum, raw = json.loads(self.journal.read_bytes())
        if sha(raw.encode()) != checksum:
            raise Conflict("Damaged manifest")
        info = json.loads(raw)
        st = self.root.stat()
        if info["root"] != [str(self.root), st.st_dev, st.st_ino] or info["version"] != 1:
            raise Conflict("Gate directory mismatch")
        for name, item in info["files"].items():
            self.target(name)
            for rec in item.values():
                if rec is not None:
                    decode(rec)
        return info

    @contextmanager
    def lock(self):
        st = self.state.stat()
        if st.st_uid != os.geteuid() or st.st_mode & 0o077:
            raise Conflict("Private state directory required (0700)")
        fd = os.open(self.state, os.O_RDONLY | os.O_DIRECTORY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            yield
        finally:
            os.close(fd)

    def install(self, changes):
        """Mapping relative paths -> (expected SHA256 or None, desired bytes, mode for new files).
        The caller manages directories, service state and gate idle checks separately."""
        self.state.mkdir(mode=0o700, exist_ok=True)
        with self.lock():
            st = self.root.stat()
            info = (
                self.read()
                if self.journal.exists()
                else dict(
                    root=[str(self.root), st.st_dev, st.st_ino], version=1, files={}, phase="ready"
                )
            )
            if info["phase"] not in ("ready", "installed"):
                raise Conflict("Recover interrupted transaction or start a fresh generation")
            for name, item in info["files"].items():
                if not same(capture(self.target(name)), item["after"]):
                    raise Conflict(name)
            plan = []
            for name, (expected, data, mode) in changes.items():
                p = self.target(name)
                old = capture(p)
                if (old and old["sha"]) != expected:
                    raise Conflict(name)
                new = dict(old or dict(uid=os.geteuid(), gid=os.getegid(), mode=mode))
                new.update(
                    data=base64.b64encode(data).decode(),
                    sha=sha(data),
                    time=__import__("time").time_ns(),
                )
                if same(old, new):
                    continue
                item = info["files"].setdefault(name, dict(before=old))
                item.update(previous=old, after=new)
                plan.append((p, old, new))
            if not plan:
                return
            info["phase"] = "installing"
            save(self.journal, info)
            self.read()
            self.apply(plan)
            info["phase"] = "installed"
            save(self.journal, info)

    @staticmethod
    def apply(plan):
        done = []
        try:
            for p, old, new in plan:
                if not same(capture(p), old):
                    raise Conflict(str(p))
                put(p, new)
                done.append((p, old, new))
                if not same(capture(p), new):
                    raise Conflict("Verification failed: " + str(p))
        except BaseException:
            for p, old, new in reversed(done):
                if same(capture(p), new):
                    put(p, old)
            raise

    def uninstall(self, commit=False):
        with self.lock():
            info = self.read()
            plan = []
            for name, item in info["files"].items():
                p = self.target(name)
                current = capture(p)
                if same(current, item["before"]):
                    continue
                if info["phase"] == "restored" or not (
                    same(current, item["after"])
                    or (info["phase"] == "installing" and same(current, item["previous"]))
                ):
                    raise Conflict("Changed since installation: " + name)
                plan.append((p, current, item["before"]))
            if commit:
                self.apply(plan)
                info["phase"] = "restored"
                save(self.journal, info)
            return [
                ("remove" if new is None else "restore", str(p.relative_to(self.root)))
                for p, old, new in plan
            ]


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--root", required=True)
    cli.add_argument("--state", required=True)
    cli.add_argument(
        "--apply", action="store_true", help="Commit the verified plan. Default is preview only."
    )
    args = cli.parse_args()
    try:
        plan = Recovery(args.root, args.state).uninstall(args.apply)
        print("Applied" if args.apply else "Preview only", json.dumps(plan, indent=2))
    except (OSError, Conflict, ValueError, KeyError, TypeError) as err:
        cli.exit(1, "Recovery stopped: " + str(err) + "\n")
