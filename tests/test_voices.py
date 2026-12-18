from hashlib import sha256
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
import wave

from install_voices import copy, install_voices, select_catalog_voices, voice_manifest, download_voice, DependencyPreparationError
from urllib.error import URLError
from spoken_messages import SpokenMessages


class VoiceTests(unittest.TestCase):
    def test_offline_voice_error_identifies_model_and_retry(self):
        with TemporaryDirectory() as work, patch("install_voices.urlopen", side_effect=URLError("offline")):
            target = Path(work) / "en_US-kristin-medium.onnx"
            with self.assertRaisesRegex(DependencyPreparationError, "Piper voice file en_US-kristin-medium.onnx.*Preview again"):
                download_voice("https://example.invalid/voice", target, "0" * 64)
            self.assertFalse(target.exists())

    def test_atomically_copies_a_voice_file_and_checks_its_digest(self):
        with TemporaryDirectory() as work:
            target = Path(work) / "voice.onnx"
            sample = b"voice model"
            copy(lambda: io.BytesIO(sample), target, sha256(sample).hexdigest())
            self.assertEqual(target.read_bytes(), sample)
            with self.assertRaisesRegex(ValueError, "checksum"):
                copy(lambda: io.BytesIO(sample), target, sha256(b"corrupted").hexdigest())
            self.assertEqual(target.read_bytes(), sample)
            self.assertEqual(list(target.parent.iterdir()), [target])

    def test_only_explicitly_selected_catalogue_voices_download(self):
        with TemporaryDirectory() as work:
            root = Path(work)
            bin_dir = root / ".spoken-messages-voices/.venv/bin"
            bin_dir.mkdir(parents=True)
            for executable in ("python", "piper"):
                (bin_dir / executable).touch()
            (bin_dir.parent / ".spoken-piper-version").write_text("piper-tts==1.8.0\n")
            with patch("install_voices.copy") as copy:
                install_voices(root, catalogue=select_catalog_voices(""))
                copy.assert_not_called()
                install_voices(root, catalogue=select_catalog_voices("fr,en,fr"))
                files = [call.args[1].name for call in copy.call_args_list]
                self.assertEqual(len(files), 6)
                self.assertTrue(all(name.startswith(("fr_FR-siwis-", "en_US-kristin-")) for name in files))
            with self.assertRaisesRegex(ValueError, "Unknown catalogue language: nl"):
                select_catalog_voices("nl")

    def test_selects_language_and_falls_back(self):
        with TemporaryDirectory() as work:
            root = Path(work)
            cli = root / ".venv/bin/piper"
            cli.parent.mkdir(parents=True)
            cli.touch()
            extra = {"sk": "sk_SK-lili-medium", "de": "de_DE-thorsten-medium",
                     "fr": "fr_FR-siwis-medium", "pl": "pl_PL-darkman-medium"}
            for model in ("cs_CZ-jirka-medium", "en_US-kristin-medium", *extra.values()):
                (root / f"{model}.onnx").write_bytes(b"model")
                (root / f"{model}.onnx.json").write_text("{}")
            gate = SimpleNamespace(log=Mock(), base_path=root)
            addon = SpokenMessages(gate)
            commands = []

            def synth(command, source, destination, allowed, timeout):
                commands.append(command)
                if "kristin" in command[2]:
                    return False
                if command[0] == "espeak-ng":
                    self.assertEqual(source.read(), b"test")
                    return True
                with wave.open(command[-1], "wb") as audio:
                    audio.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
                    audio.writeframes(b"\0\0")
                return True

            addon.run_audio = synth
            with patch("spoken_messages.VOICE_DIR", root):
                self.assertTrue(addon.synthesize(io.BytesIO(b"test"), io.BytesIO(), "cs", lambda: True))
                self.assertIn("jirka", commands[0][2])
                self.assertTrue(addon.synthesize(io.BytesIO(b"test"), io.BytesIO(), "en", lambda: True))
                self.assertIn("kristin", commands[1][2])
                self.assertEqual(commands[2][:3], ["espeak-ng", "-v", "en"])
                for language, model in extra.items():
                    with self.subTest(language=language):
                        self.assertTrue(addon.synthesize(io.BytesIO(b"test"), io.BytesIO(), language, lambda: True))
                        self.assertEqual(Path(commands[-1][2]).stem, model)

    def test_local_voice_pair_requires_correct_language(self):
        with TemporaryDirectory() as work:
            root = Path(work)
            name = "en_US-lessac-medium"
            (root / f"{name}.onnx").write_bytes(b"model")
            settings = root / f"{name}.onnx.json"
            settings.write_text(json.dumps({"language": {"code": "cs_CZ"}}))
            with self.assertRaisesRegex(ValueError, "must declare en_US"):
                voice_manifest(root)
            settings.write_text(json.dumps({"language": {"code": "en_US"}}))
            self.assertEqual(list(voice_manifest(root)), [name])


if __name__ == "__main__":
    unittest.main()
