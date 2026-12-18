"""Language codes and speech capabilities shared by SG1 receivers and bridges."""
from functools import lru_cache
import subprocess

LANGUAGE_NAMES = {
    "cs": "Czech", "en": "English", "sk": "Slovak",
    "de": "German", "fr": "French", "pl": "Polish",
    "nl": "Dutch", "sv": "Swedish",
}
LANGUAGES = frozenset(LANGUAGE_NAMES)
INSTALLED_LANGUAGES = "audio_spoken_messages_installed_languages"
LANGUAGE_SETTINGS = {code: "audio_spoken_messages_" + name.lower()
                     for code, name in LANGUAGE_NAMES.items()}


def selected_voice_languages(config):
    try:
        selected = config.get(INSTALLED_LANGUAGES)
    except (KeyError, TypeError):
        selected = None
    if isinstance(selected, str) and selected:
        return LANGUAGES & set(selected.split(","))
    return LANGUAGES


def configured_languages(config):
    enabled = set()
    for code, key in LANGUAGE_SETTINGS.items():
        try:
            allow = config.get(key)
        except (KeyError, TypeError):
            # Configurations created before the language filters allow all voices.
            allow = True
        if allow is not False:
            enabled.add(code)
    return enabled


def visible_language_settings(config, available):
    hidden = {key for code, key in LANGUAGE_SETTINGS.items() if code not in available}
    visible = {key: value for key, value in config.items()
               if key not in hidden and key != INSTALLED_LANGUAGES}
    if isinstance(available, dict):
        for code, details in available.items():
            key = LANGUAGE_SETTINGS.get(code)
            if key in visible:
                visible[key] = {**visible[key], "voice": details}
    return visible


@lru_cache(maxsize=1)
def espeak_languages():
    try:
        table = subprocess.check_output(["espeak-ng", "--voices"], text=True, timeout=3)
    except (OSError, subprocess.SubprocessError):
        return frozenset()
    codes = {parts[1].split("-", 1)[0] for line in table.splitlines()
             if len(parts := line.split()) >= 2 and parts[0].isdigit()}
    return LANGUAGES & codes


def bridge_languages(read_capabilities):
    """Treat responses from older receivers as missing capability data."""
    try:
        response = read_capabilities()
    except OSError:
        return None
    if response == "none":
        return []
    codes = response.split(",")
    return sorted(set(codes)) if set(codes) <= LANGUAGES else None
