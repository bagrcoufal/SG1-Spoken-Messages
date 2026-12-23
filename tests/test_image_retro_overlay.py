import re
import tarfile
import tempfile
import unittest
from pathlib import Path
from retro_home import changes, OPEN, CLOSE


class ImageRetroOverlayTests(unittest.TestCase):
    def test_existing_standard_and_custom_panel(self):
        snapshot = Path(__file__).resolve().parents[1] / "desktop-installer/retro-snapshot/retro-8531100.tar"
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory)
            with tarfile.open(snapshot) as archive:
                archive.extractall(target / "web", filter="data")
            first = changes(target)
            for path, (data, _) in first.items():
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
            self.assertEqual({p: d[0] for p,d in first.items()},
                             {p: d[0] for p,d in changes(target).items()})
            page = target / "web/retro/dial.html"
            original = page.read_text()
            self.assertEqual(original.count('id="home-spoken-toolbar"'), 1)
            page.write_text(original.replace(OPEN, '').replace(CLOSE, ''))
            with self.assertRaisesRegex(ValueError, "Customized Spoken Messages panel"):
                changes(target)
