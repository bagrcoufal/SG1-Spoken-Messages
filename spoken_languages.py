"""Language codes and speech capabilities shared by SG1 receivers and bridges."""
from functools import lru_cache
import subprocess

LANGUAGES = frozenset(("cs", "en", "sk", "de", "fr", "pl"))
LEGACY_LANGUAGES = frozenset(("cs", "en"))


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
