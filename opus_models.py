"""Known OPUS-MT model archives, keyed by source and target language."""

BASE = "https://object.pouta.csc.fi"
DATES = {
    "en-cs": "2019-12-18", "cs-en": "2019-12-18",
    "en-sk": "2020-01-08", "sk-en": "2020-01-16",
    "en-de": "2020-02-26", "de-en": "2020-02-26",
    "en-fr": "2020-02-26", "fr-en": "2020-02-26",
    "pl-en": "2019-12-18",
    "en-nl": "2019-12-04", "nl-en": "2019-12-05",
    "en-sv": "2020-02-26", "sv-en": "2020-02-26",
}
ARCHIVES = {pair: f"{BASE}/OPUS-MT-models/{pair}/opus-{date}.zip" for pair, date in DATES.items()}
ARCHIVES["en-pl"] = f"{BASE}/Tatoeba-MT-models/eng-zlw/opus2m-2020-08-02.zip"
REQUIRED = ("model.bin", "config.json", "source.spm", "target.spm")
INSTALL_DIR = "/opt/sg1-spoken-messages/opus"


def selected_pairs(voices):
    return [pair for pair in sorted(ARCHIVES) if any(code != "en" and code in voices
                                                      for code in pair.split("-"))]
