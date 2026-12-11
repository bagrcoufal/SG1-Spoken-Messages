import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
import wave

from install_voices import voice_manifest
from spoken_messages import SpokenMessages


class VoiceTests(unittest.TestCase):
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
