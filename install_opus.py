"""Download and convert only the OPUS directions selected during installation."""

from pathlib import Path
import http.client
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from urllib.request import urlopen
from urllib.error import URLError
from install_voices import DependencyPreparationError
from zipfile import BadZipFile, ZipFile

from opus_models import ARCHIVES, INSTALL_DIR, REQUIRED

MAX_DOWNLOAD = 512 * 1024**2
MAX_EXPANDED = 768 * 1024**2
MIN_FREE = 1024 * 1024**2


def download(url, archive, progress=None):
    with urlopen(url, timeout=45) as source, archive.open("wb") as target:
        size = 0
        try:
            total = int(getattr(source, "headers", {}).get("Content-Length") or 0)
        except (ValueError, TypeError):
            total = 0
        while block := source.read(1024 * 1024):
            size += len(block)
            if size > MAX_DOWNLOAD:
                raise ValueError("OPUS model archive is larger than expected")
            target.write(block)
            if progress and total > 0:
                progress(min(size / total, 1))
    if progress:
        progress(1)


def unpack(archive, directory):
    directory.mkdir()
    with ZipFile(archive) as source:
        entries = [item for item in source.infolist() if not item.is_dir()]
        if sum(item.file_size for item in entries) > MAX_EXPANDED:
            raise ValueError("OPUS model requires more space than expected")
        for entry in entries:
            name = Path(entry.filename).name
            if name in {"decoder.yml", "source.spm", "target.spm"} or name.endswith((".npz", ".yml", ".yaml", ".json")):
                with source.open(entry) as model_file, (directory / name).open("xb") as target:
                    shutil.copyfileobj(model_file, target)


def install_models(pairs, root=Path(INSTALL_DIR), progress=None):
    if not pairs:
        return
    root.mkdir(parents=True, exist_ok=True)
    python = root / ".venv/bin/python"
    converter = python.with_name("ct2-opus-mt-converter")
    if not converter.is_file() or not (root / ".runtime-ready").is_file():
        try:
            if not python.is_file():
                subprocess.run([sys.executable, "-m", "venv", str(root / ".venv")], check=True)
            subprocess.run([str(python), "-m", "pip", "install",
                            "ctranslate2>=4.6,<5", "sentencepiece>=0.2,<1", "PyYAML>=6,<7"], check=True)
        except (OSError, subprocess.SubprocessError) as error:
            raise DependencyPreparationError(
                "Could not prepare the OPUS-MT translation runtime. Check the Pi's internet connection "
                "and Python dependencies, then run Preview again."
            ) from error
        (root / ".runtime-ready").touch()
    total = 1 + 4 * len(pairs)
    completed = 1
    if progress:
        progress(completed / total)
    for pair in pairs:
        model = root / pair
        if all((model / name).is_file() for name in REQUIRED):
            completed += 4
            if progress:
                progress(completed / total)
            continue
        if model.exists():
            raise ValueError(f"Incomplete OPUS model already exists at {model}")
        if shutil.disk_usage(root).free < MIN_FREE:
            raise ValueError("At least 1 GiB of free space is needed to prepare the next OPUS model")
        print(f"Preparing OPUS-MT {pair}…", flush=True)
        with TemporaryDirectory(prefix="opus-", dir=root) as work:
            temp = Path(work)
            archive = temp / "source.zip"
            try:
                if progress:
                    download(ARCHIVES[pair], archive, lambda fraction: progress((completed + fraction) / total))
                else:
                    download(ARCHIVES[pair], archive)
            except (URLError, TimeoutError, ConnectionError, http.client.HTTPException) as error:
                raise DependencyPreparationError(
                    f"Could not download the OPUS-MT model {pair}. "
                    "Check the Pi's internet connection and run Preview again."
                ) from error
            completed += 1
            if progress:
                progress(completed / total)
            try:
                unpack(archive, temp / "source")
            except BadZipFile as error:
                raise ValueError(f"Invalid OPUS archive for {pair}") from error
            archive.unlink()
            completed += 1
            if progress:
                progress(completed / total)
            output = temp / "converted"
            subprocess.run([str(converter), "--model_dir", str(temp / "source"),
                            "--output_dir", str(output), "--quantization", "int8"], check=True)
            completed += 1
            if progress:
                progress(completed / total)
            for name in ("source.spm", "target.spm"):
                shutil.copyfile(temp / "source" / name, output / name)
            sample = "Hello." if pair.startswith("en-") else "Test."
            command = [str(python), "-I", str(Path(__file__).with_name("translate_opus.py")),
                       str(output), pair]
            result = subprocess.run(command, input=sample, text=True, capture_output=True,
                                    timeout=30, check=True)
            if not result.stdout.strip():
                raise ValueError(f"OPUS returned an empty translation for {pair}")
            output.chmod(0o755)
            for file in output.iterdir():
                file.chmod(0o644)
            output.rename(model)
            completed += 1
            if progress:
                progress(completed / total)
