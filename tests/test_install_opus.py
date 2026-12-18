from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import install_opus
from install_voices import DependencyPreparationError
from urllib.error import URLError
from opus_models import REQUIRED


class InstallOpusTest(unittest.TestCase):
    def test_offline_error_names_translation_direction(self):
        with TemporaryDirectory() as work:
            root = Path(work)
            bin_dir = root / ".venv/bin"
            bin_dir.mkdir(parents=True)
            (bin_dir / "ct2-opus-mt-converter").touch()
            (root / ".runtime-ready").touch()
            with patch.object(install_opus, "download", side_effect=URLError("offline")), patch.object(install_opus, "MIN_FREE", 0):
                with self.assertRaisesRegex(DependencyPreparationError, "OPUS-MT model en-cs.*Preview again"):
                    install_opus.install_models(["en-cs"], root)
            self.assertFalse((root / "en-cs").exists())

    def test_installs_and_reuses_model(self):
        with TemporaryDirectory() as work:
            root = Path(work)
            bin_dir = root / ".venv/bin"
            bin_dir.mkdir(parents=True)
            (bin_dir / "ct2-opus-mt-converter").touch()
            (root / ".runtime-ready").touch()

            def download(url, archive):
                self.assertEqual(url, install_opus.ARCHIVES["en-cs"])
                with ZipFile(archive, "w") as file:
                    for name in ("source.spm", "target.spm", "decoder.yml", "model.npz"):
                        file.writestr(name, "fixture")

            def command(args, **kwargs):
                if args[0].endswith("ct2-opus-mt-converter"):
                    output = Path(args[args.index("--output_dir") + 1])
                    output.mkdir()
                    for name in ("model.bin", "config.json"):
                        (output / name).touch()
                    return None
                self.assertEqual(args[-1], "en-cs")
                return type("Result", (), {"stdout": "Ahoj."})()

            with patch.object(install_opus, "download", side_effect=download) as get, patch.object(
                    install_opus.subprocess, "run", side_effect=command) as convert, patch.object(
                    install_opus, "MIN_FREE", 0):
                install_opus.install_models(["en-cs"], root)
                install_opus.install_models(["en-cs"], root)
            get.assert_called_once()
            self.assertEqual(convert.call_count, 2)
            self.assertTrue(all((root / "en-cs" / name).exists() for name in REQUIRED))
