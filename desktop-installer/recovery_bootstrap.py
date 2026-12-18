"""Receive a reviewed bundled helper over SSH and launch it from root-owned storage."""
import hashlib
import pathlib
import subprocess
import sys
import tempfile

ROOT = '''
import hashlib, io, os, pathlib, runpy, stat, sys, tarfile, tempfile
if os.geteuid() != 0:
    sys.exit("Root required")
path, expected, *args = sys.argv[1:]
fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
with os.fdopen(fd, "rb") as stream:
    info = os.fstat(stream.fileno())
    if not stat.S_ISREG(info.st_mode) or info.st_size > 8 * 1024 * 1024:
        sys.exit("Invalid recovery bundle")
    raw = stream.read(8 * 1024 * 1024 + 1)
if hashlib.sha256(raw).hexdigest() != expected:
    sys.exit("Recovery bundle checksum mismatch")
with tempfile.TemporaryDirectory(prefix="sg1-recovery-", dir="/run") as work:
    root = pathlib.Path(work)
    with tarfile.open(fileobj=io.BytesIO(raw)) as archive:
        for member in archive:
            relative = pathlib.Path(member.name)
            if relative.is_absolute() or ".." in relative.parts or not member.isfile():
                sys.exit("Unsafe bundle entry")
            path = root / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as target:
                target.write(archive.extractfile(member).read())
    sys.path.insert(0, work)
    entry = root / "adapter.py"
    sys.argv = [str(entry), *args]
    runpy.run_path(str(entry), run_name="__main__")
'''

def main():
    source = sys.stdin.buffer
    password = source.readline(4097)
    if not password.endswith(b"\n"):
        sys.exit("Invalid sudo input")
    expected = sys.argv[1]
    raw = source.read(8 * 1024 * 1024 + 1)
    if hashlib.sha256(raw).hexdigest() != expected:
        sys.exit("Recovery bundle checksum mismatch")
    with tempfile.TemporaryDirectory(prefix="sg1-recovery-input-") as work:
        bundle = pathlib.Path(work) / "bundle.tar"
        bundle.write_bytes(raw)
        allowed = subprocess.run(["sudo", "-n", "true"], stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL).returncode == 0
        if not allowed and password == b"\n":
            sys.exit("Enter the separate sudo password.")
        command = ["sudo", "-n"] if allowed else ["sudo", "-S", "-p", ""]
        command += ["/usr/bin/python3", "-I", "-B", "-u", "-c", ROOT, str(bundle), expected, *sys.argv[2:]]
        sys.exit(subprocess.run(command, input=None if allowed else password).returncode)

if __name__ == "__main__":
    main()
