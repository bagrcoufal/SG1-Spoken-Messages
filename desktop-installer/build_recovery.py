"""Bundle the reviewed recovery helper and pin the exact add-on revision."""
import hashlib
import io
from pathlib import Path
import subprocess
import sys
import tarfile

root = Path(__file__).parent
source = Path(sys.argv[1])
if source.is_file():
    # The review source package contains the exact git archive embedded in
    # the released installer. No GitHub checkout is needed to reproduce it.
    addon = source.read_bytes()
else:
    revision = subprocess.check_output(["git", "-C", str(source), "rev-parse", "HEAD"], text=True).strip()
    entries = subprocess.check_output(["git", "-C", str(source), "ls-tree", "--name-only", revision], text=True).splitlines()
    entries = [name for name in entries if name != "desktop-installer"]
    addon = subprocess.check_output(["git", "-C", str(source), "archive", "--prefix=addon/", revision, "--", *entries])
pin = hashlib.sha256(addon).hexdigest()
# Reviewed upstream snapshot. Do not fetch a changing branch at install time.
retro = (root / "retro-snapshot/retro-8531100.tar").read_bytes()
retro_pin = hashlib.sha256(retro).hexdigest()
if retro_pin != "3f83d88d286951538fcb230308e1834f67026bb4db9609288b00133026284f22":
    raise ValueError("Unexpected bundled Retro snapshot")



def include(archive, name, data):
    member = tarfile.TarInfo(name)
    member.size = len(data)
    member.mode = 0o644
    archive.addfile(member, io.BytesIO(data))


with tarfile.open(root / "recovery.tar", "w") as archive:
    for name in ("adapter.py", "helper.py", "package.py", "services.py", "uninstall.py"):
        include(archive, name, (root / "recovery" / name).read_bytes())
    include(archive, "desktop.tar", addon)
    include(archive, "retro.tar", retro)
    include(archive, "retro-pin.txt", retro_pin.encode())
    include(archive, "desktop_pin.py", f"VERSION = 'desktop-{pin[:12]}'\nPIN = '{pin}'\n".encode())
