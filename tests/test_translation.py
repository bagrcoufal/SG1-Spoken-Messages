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

    def test_opus_uses_installed_direction(self):
        locations = {"cs-en": ("python", "cs-model"), "en-cs": ("python", "en-model")}
        with patch("spoken_translation.opus_locations", return_value=locations), patch(
            "spoken_translation.translate_offline", return_value="Translated text"
        ) as translate:
            for source, target in (("cs", "en"), ("en", "cs")):
                pair = f"{source}-{target}"
                status, result = translate_draft({
                    "provider": "opus", "source_language": source, "language": target, "text": "Test",
                })
                self.assertEqual((status, result), (200, {"text": "Translated text"}))
                translate.assert_called_with("Test", pair, locations[pair])
            status, result = translate_draft({
                "provider": "opus", "source_language": "en", "language": "de", "text": "Hello.",
            })
            self.assertEqual((status, result["error"]), (503, "translation_not_configured"))
            status, result = translate_draft({
                "provider": "opus", "source_language": "cs", "language": "de", "text": "Ahoj.",
            })
            self.assertEqual((status, result["error"]), (400, "unsupported_translation_language"))
            self.assertEqual(translate.call_count, 2)

    def test_voice_selection_installs_both_directions(self):
        from opus_models import ARCHIVES, selected_pairs

        self.assertEqual(selected_pairs({"en"}), [])
        self.assertEqual(selected_pairs({"fr", "de"}), ["de-en", "en-de", "en-fr", "fr-en"])
        self.assertEqual(set(selected_pairs(set(LANGUAGES))), set(ARCHIVES))

    def test_overlong_translation_is_rejected(self):
        with patch("spoken_translation.opus_locations", return_value={"cs-en": ("python", "model")}), patch(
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
