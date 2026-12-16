import ipaddress
import unittest
from unittest.mock import patch

from sender_launch import authorize
from spoken_translation import LANGUAGES, translate_draft


class TranslationTest(unittest.TestCase):
    def test_gpt_uses_each_selected_language(self):
        for language in LANGUAGES:
            with self.subTest(language=language), patch(
                "spoken_translation.gpt_key", return_value="simulation-key"
            ), patch("spoken_translation.translate", return_value="Translated text") as translate:
                status, result = translate_draft(
                    {"provider": "gpt", "language": language, "text": "Zpráva"}
                )
                self.assertEqual((status, result), (200, {"text": "Translated text"}))
                translate.assert_called_once_with("Zpráva", language, "simulation-key")

    def test_opus_only_allows_english_output(self):
        with patch("spoken_translation.providers", return_value={"opus": ["en"]}), patch(
            "spoken_translation.translate_offline", return_value="The Iris is closed."
        ) as translate:
            for language in LANGUAGES:
                if language != "en":
                    status, result = translate_draft(
                        {"provider": "opus", "language": language, "text": "Clona je zavřená."}
                    )
                    self.assertEqual((status, result["error"]), (400, "unsupported_translation_language"))
            translate.assert_not_called()
            self.assertEqual(translate_draft(
                {"provider": "opus", "language": "en", "text": "Clona je zavřená."}
            ), (200, {"text": "The Iris is closed."}))

    def test_overlong_translation_is_rejected(self):
        with patch("spoken_translation.providers", return_value={"opus": ["en"]}), patch(
            "spoken_translation.translate_offline", return_value="x" * 301
        ):
            status, result = translate_draft(
                {"provider": "opus", "language": "en", "text": "Zpráva"}
            )
        self.assertEqual((status, result["error"]), (422, "translation_too_long"))

    def test_send_without_translation_preserves_text(self):
        calls = []

        def relay(action, data):
            calls.append((action, data))
            return {"status": "queued"}

        origin = "http://stargate.local"
        fields = {"id": "1" * 32, "recipient": "highlander", "language": "en", "text": "Hello."}
        status, _ = authorize(
            {"source": "192.168.1.8", "origin": origin, "sender": "",
             "composer": {"action": "send", **fields}},
            [origin], [ipaddress.ip_network("192.168.1.0/24")], "", relay,
        )
        self.assertEqual(status, 200)
        self.assertEqual(calls, [("send", fields)])
