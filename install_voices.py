"""Install automatically downloadable or operator-provided Piper voices."""
from hashlib import sha256
import http.client
import json
import os
from pathlib import Path
import subprocess
from tempfile import NamedTemporaryFile
from urllib.error import URLError
from urllib.request import urlopen
import venv

from spoken_messages import VOICE_MODELS

PIPER_PACKAGE = "piper-tts==1.8.0"
VOICE_DIR_NAME = ".spoken-messages-voices"
REVISION = "0e65c26a78e9a841beb05f417d0240aca74d38cb"
VOICE_SOURCE = f"https://huggingface.co/rhasspy/piper-voices/resolve/{REVISION}"
CATALOG_VOICES = {
    "cs_CZ-jirka-medium": ("cs/cs_CZ/jirka/medium", {
        "MODEL_CARD": "c78a2da422eef121685d066d7c3b0ad1ce28394ba279dbd7b8c2e02b6e6ac74d",
        "cs_CZ-jirka-medium.onnx.json": "0f3e02a631b1c17b4d6bb2fda7f113d5d52788c6494884f4e376b4b6f50cea1e",
        "cs_CZ-jirka-medium.onnx": "9bc0b76bb8f26e1d542bf7ed2ce8a6c764605a5f6edcc7663bd637d0b684c5d9",
    }),
    "en_US-kristin-medium": ("en/en_US/kristin/medium", {
        "MODEL_CARD": "8c181b1d5f7d8152b914faab941fcbe6b8f0495e63e5189d6f27b8c68c8393fc",
        "en_US-kristin-medium.onnx.json": "5681426d4aead22195de70531eeeeddb46493cfaffc5764b2ea3db73428b651c",
        "en_US-kristin-medium.onnx": "5849957f929cbf720c258f8458692d6103fff2f0e3d3b19c8259474bb06a18d4",
    }),
    "sk_SK-lili-medium": ("sk/sk_SK/lili/medium", {
        "MODEL_CARD": "adabb92f43f3a02b2312e328731cd2d0161126c028988fa77cd4939cf91253d1",
        "sk_SK-lili-medium.onnx.json": "3dd2ed090b681d8ddd9117c8413d9c8a5b56e6845b7bdcae8e2269447917e464",
        "sk_SK-lili-medium.onnx": "5e157712483b66d99289e663ca5728bceb4b4e48d84d837c58796b2f9690de16",
    }),
    "de_DE-thorsten-medium": ("de/de_DE/thorsten/medium", {
        "MODEL_CARD": "c638118fb06eb07d59e60270097c250cf2de81a037320a8a6306fec652ad13b0",
        "de_DE-thorsten-medium.onnx.json": "e5bb7410dcbbcc0be6f4544f6bc66612b315ab5cb3099ec44bb46d860bc7cca9",
        "de_DE-thorsten-medium.onnx": "fd270eb3d1ebf91d763f8a0f949b1b1bebdfefaea18c3aaf8577dd34536e064f",
    }),
    "fr_FR-siwis-medium": ("fr/fr_FR/siwis/medium", {
        "MODEL_CARD": "f75d76ec577b5e7a49a7462883d31ef65383022387818a9a0b75bdaf90b9010c",
        "fr_FR-siwis-medium.onnx.json": "3b3efdbcdcae930c40d8255527170ec5c87bf05e510b67f53d75fd028df40f43",
        "fr_FR-siwis-medium.onnx": "b1d946fd68d0347155fa59bce0a018924abbef3c1561181db45ca463d83963ef",
    }),
    "pl_PL-darkman-medium": ("pl/pl_PL/darkman/medium", {
        "MODEL_CARD": "a2c89d3059a830d47fb0159973088c02ae3a4c7e56235a3abe63b9507340bdab",
        "pl_PL-darkman-medium.onnx.json": "1208a7d257daba8d0a421e9f55ec8210db009d785cd4f7e0b0c9936b3168f1a0",
        "pl_PL-darkman-medium.onnx": "cf757ee307e3a7c23d5d8f69934deab51683d01c1c6be376d3e13146020f1530",
    }),
}


CATALOG_CODES = {model.split("_", 1)[0]: model for model in CATALOG_VOICES}


def select_catalog_voices(value):
    choices = dict.fromkeys(value.replace(",", " ").lower().split())
    unknown = choices.keys() - CATALOG_CODES.keys()
    if unknown:
        raise ValueError(f"Unknown catalogue language: {', '.join(sorted(unknown))}. Use --list-voices.")
    return {CATALOG_CODES[code]: CATALOG_VOICES[CATALOG_CODES[code]] for code in choices}


def show_catalog_voices():
    for code, model in CATALOG_CODES.items():
        print(f"  {code}  {model}")


def voice_manifest(source):
    if not source.is_dir():
        raise ValueError(f"Voice directory does not exist: {source}")
    voices = {}
    for names in VOICE_MODELS.values():
        for name in names:
            expected = name.split("-", 1)[0]
            flat = source / f"{name}.onnx"
            model = flat if flat.is_file() else source / name / flat.name
            config = model.with_suffix(".onnx.json")
            if not model.exists() and not config.exists():
                continue
            if not model.is_file() or model.stat().st_size == 0 or not config.is_file():
                raise ValueError(f"Provide both {model.name} and {config.name}")
            try:
                code = json.loads(config.read_text())["language"]["code"]
            except (KeyError, TypeError) as error:
                raise ValueError(f"{config.name} does not declare a language") from error
            if code != expected:
                raise ValueError(f"{config.name} must declare {expected}")
            voice_card = model.parent / (f"{name}.MODEL_CARD" if model.parent == source else "MODEL_CARD")
            voices[name] = (model, config, voice_card)
    if not voices:
        raise ValueError("Supply the local Piper model and its companion JSON file")
    return voices


def copy(source, destination, expected=None, progress=None):
    if expected and destination.is_file():
        digest = sha256()
        with destination.open("rb") as current:
            while chunk := current.read(1024 * 1024):
                digest.update(chunk)
        if digest.hexdigest() == expected:
            if progress:
                progress(1)
            return
    with NamedTemporaryFile(dir=destination.parent, delete=False) as handle:
        temporary = Path(handle.name)
        digest = sha256()
        try:
            with source() as original:
                length = getattr(original, "headers", {}).get("Content-Length")
                try:
                    total = int(length) if length else os.fstat(original.fileno()).st_size
                except (AttributeError, OSError, TypeError, ValueError):
                    total = 0
                copied = 0
                while chunk := original.read(1024 * 1024):
                    handle.write(chunk)
                    digest.update(chunk)
                    copied += len(chunk)
                    if progress and total > 0:
                        progress(min(copied / total, .99))
            if expected and digest.hexdigest() != expected:
                raise ValueError(f"Downloaded {destination.name} did not match its published checksum")
            handle.flush()
            os.fchmod(handle.fileno(), 0o644)
            os.replace(temporary, destination)
            if progress:
                progress(1)
        finally:
            temporary.unlink(missing_ok=True)


class DependencyPreparationError(RuntimeError):
    """A safe, actionable error suitable for the installer report."""


def download_voice(url, destination, expected, progress=None):
    try:
        if progress:
            copy(lambda: urlopen(url, timeout=60), destination, expected, progress)
        else:
            copy(lambda: urlopen(url, timeout=60), destination, expected)
    except (URLError, TimeoutError, ConnectionError, http.client.HTTPException) as error:
        raise DependencyPreparationError(
            f"Could not download Piper voice file {destination.name}. "
            "Check the Pi's internet connection and run Preview again."
        ) from error


def install_voices(target, *, catalogue=None, local=None, progress=None):
    if not (catalogue or local):
        return
    target = target / VOICE_DIR_NAME
    target.mkdir(mode=0o755, exist_ok=True)
    env = target / ".venv"
    cli = env / "bin/piper"
    package = env / ".spoken-piper-version"
    try:
        if not (env / "bin/python").is_file():
            venv.EnvBuilder(with_pip=True).create(env)
        if not cli.is_file() or not package.is_file() or package.read_text().strip() != PIPER_PACKAGE:
            subprocess.run(
                [str(env / "bin/python"), "-m", "pip", "install", "--disable-pip-version-check", PIPER_PACKAGE],
                check=True,
            )
            subprocess.run([str(cli), "--help"], check=True, stdout=subprocess.DEVNULL)
            package.write_text(PIPER_PACKAGE + "\n")
    except (OSError, subprocess.SubprocessError) as error:
        raise DependencyPreparationError(
            "Could not prepare the Piper runtime. Check the Pi's internet connection and python3-venv support, then run Preview again."
        ) from error
    total = 1 + sum(len(files) for _, files in (catalogue or {}).values())
    completed = 1
    if progress:
        progress(completed / total)
    if catalogue:
        for name, (directory, files) in catalogue.items():
            for asset, digest in files.items():
                dest = f"{name}.MODEL_CARD" if asset == "MODEL_CARD" else asset
                url = f"{VOICE_SOURCE}/{directory}/{asset}?download=true"
                if progress:
                    download_voice(url, target / dest, digest,
                                   lambda fraction: progress((completed + fraction) / total))
                else:
                    download_voice(url, target / dest, digest)
                completed += 1
            print(f"Installed Piper voice {name}")
    if local:
        for name, (model, config, voice_card) in local.items():
            copy(lambda: config.open("rb"), target / config.name)
            if voice_card.is_file():
                copy(lambda: voice_card.open("rb"), target / f"{name}.MODEL_CARD")
            copy(lambda: model.open("rb"), target / model.name)
            print(f"Installed Piper voice {name}")
