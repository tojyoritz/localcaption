"""OPTIONAL, separate preparation PC ONLY: acquire resources for an offline PC.

Nothing downloads unless --allow-network is explicitly supplied. This file is
never imported or invoked by the app, offline installer, demo or build script.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import urllib.request
import venv
import zipfile

ROOT = Path(__file__).resolve().parents[1]
ASR_URL = "https://alphacephei.com/vosk/models/vosk-model-small-ja-0.22.zip"
ASR_SHA256 = "efa092d280153a77615e9e0c7d7283e93e600de3d19d3bec686c57ef19d52eac"
MT_REVISION = "0770961a39ba6bd66305b149c3f4110bcafca2e6"
MT_REPOSITORY = "Helsinki-NLP/opus-mt-ja-en"


def hash_file(path):
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def fetch(url, destination):
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_suffix(destination.suffix + ".partial")
    with urllib.request.urlopen(url, timeout=120) as response, temporary.open("wb") as out:
        shutil.copyfileobj(response, out, 1024 * 1024)
    temporary.replace(destination)


def extract_safe(archive, destination):
    base = destination.resolve()
    with zipfile.ZipFile(archive) as zipped:
        items = zipped.infolist()
        if len(items) > 1000 or sum(i.file_size for i in items) > 512 * 1024 * 1024:
            raise RuntimeError("Unexpected ASR archive size or entry count")
        for item in items:
            target = (base / item.filename).resolve()
            if not target.is_relative_to(base) or "\\" in item.filename:
                raise RuntimeError(f"Unsafe archive entry: {item.filename}")
            if (item.external_attr >> 16) & 0o170000 == 0o120000:
                raise RuntimeError("Archive symbolic links are not accepted")
        zipped.extractall(base)


def collect_wheel_licenses(wheelhouse, destination):
    for wheel in sorted(wheelhouse.glob("*.whl")):
        with zipfile.ZipFile(wheel) as zipped:
            for name in zipped.namelist():
                leaf = Path(name).name
                if ".dist-info/" not in name or name.endswith("/"):
                    continue
                if leaf == "METADATA" or any(token in name.lower() for token in ("license", "copying", "notice")):
                    target = destination / wheel.stem / name.replace("/", "__")
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(zipped.read(name))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--allow-network", action="store_true",
                        help="Explicitly allow downloads on THIS preparation PC")
    parser.add_argument("--output", type=Path, default=ROOT,
                        help="Application folder to receive wheelhouse, models and licenses")
    parser.add_argument("--revision", default=MT_REVISION,
                        help="HF revision to resolve once and record as an immutable commit")
    args = parser.parse_args()
    if not args.allow_network:
        parser.error("No network action taken. This OPTIONAL online tool requires --allow-network.")
    if sys.platform != "win32" or sys.version_info[:2] != (3, 12) or struct.calcsize("P") != 8:
        parser.error("Use Python 3.12 x64 on a separate Windows preparation PC.")
    output = args.output.resolve()
    for path in (output / "models" / "asr", output / "models" / "translation"):
        if path.exists() and any(path.iterdir()):
            parser.error(f"Existing model preserved: {path}. Use an empty output folder.")
    print("NETWORK ENABLED ONLY FOR THIS OPTIONAL RESOURCE PREPARATION PROCESS.")
    output.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    for name in ("PIP_NO_INDEX", "HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE"):
        env.pop(name, None)
    env.update({"HF_HUB_DISABLE_TELEMETRY": "1", "PIP_DISABLE_PIP_VERSION_CHECK": "1", "DO_NOT_TRACK": "1"})
    prep = output / ".prepare-venv"
    if not (prep / "Scripts" / "python.exe").is_file():
        venv.EnvBuilder(with_pip=True).create(prep)
    python = prep / "Scripts" / "python.exe"
    subprocess.run([str(python), "-m", "pip", "--isolated", "install",
                    "--disable-pip-version-check", "-r", str(ROOT / "requirements-prepare.txt")],
                   env=env, check=True)
    wheelhouse = output / "wheelhouse"
    wheelhouse.mkdir(exist_ok=True)
    # pip wheel resolves all transitive requirements and produces the srt wheel
    # (Vosk depends on srt, whose pinned upstream may supply only an sdist).
    subprocess.run([str(python), "-m", "pip", "--isolated", "wheel",
                    "--disable-pip-version-check", "--wheel-dir", str(wheelhouse),
                    "-r", str(ROOT / "requirements-build.txt")], env=env, check=True)
    sources = output / "preparation_sources"
    sources.mkdir(exist_ok=True)
    asr_zip = sources / "vosk-model-small-ja-0.22.zip"
    fetch(ASR_URL, asr_zip)
    if hash_file(asr_zip) != ASR_SHA256:
        raise RuntimeError("Vosk archive hash differs from the pinned release; no extraction performed.")
    with tempfile.TemporaryDirectory(prefix="localcaption-asr-") as temporary:
        extract_safe(asr_zip, Path(temporary))
        extracted = Path(temporary) / "vosk-model-small-ja-0.22"
        if not (extracted / "am" / "final.mdl").is_file():
            raise RuntimeError("Downloaded Vosk archive has an unexpected structure")
        asr_target = output / "models" / "asr"
        if asr_target.exists():
            asr_target.rmdir()  # preflight permits an empty folder only
        asr_target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(extracted, asr_target)
    # Executed only in preparation Python with hub installed; snapshot download
    # uses the resolved immutable commit, and does not execute repository code.
    snapshot_script = sources / "download_snapshot.py"
    snapshot_script.write_text('''import json,sys
from pathlib import Path
from huggingface_hub import HfApi,snapshot_download
repository,revision,destination=sys.argv[1:]
info=HfApi().model_info(repository,revision=revision)
commit=info.sha
snapshot_download(repo_id=repository,revision=commit,local_dir=destination,
allow_patterns=["config.json","generation_config.json","tokenizer_config.json","special_tokens_map.json","source.spm","target.spm","vocab.json","model.safetensors","pytorch_model.bin","README.md","LICENSE*"])
card=info.card_data.to_dict() if info.card_data else {}
Path(destination,"upstream_revision.json").write_text(json.dumps({"repository":repository,"commit":commit,"card":card},indent=2),encoding="utf-8")
''', encoding="utf-8")
    snapshot = sources / "opus-mt-ja-en"
    subprocess.run([str(python), str(snapshot_script), MT_REPOSITORY, args.revision, str(snapshot)],
                   env=env, check=True)
    subprocess.run([str(python), str(ROOT / "scripts" / "convert_local_model.py"),
                    "--source", str(snapshot), "--output", str(output / "models" / "translation")],
                   env=env, check=True)
    licenses = output / "licenses"
    collect_wheel_licenses(wheelhouse, licenses / "wheels")
    for directory in (snapshot, output / "models" / "asr"):
        for item in directory.rglob("*"):
            if item.is_file() and (item.name.lower().startswith(("license", "copying", "notice")) or item.name == "README.md"):
                target = licenses / directory.name / item.relative_to(directory)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(item, target)
    license_note = licenses / "VOSK_MODEL_SOURCE.txt"
    license_note.parent.mkdir(parents=True, exist_ok=True)
    license_note.write_text("Model: vosk-model-small-ja-0.22\nLicense listed by publisher: Apache-2.0\nSource: https://alphacephei.com/vosk/models\nArchive: " + ASR_URL + "\n", encoding="utf-8")
    revision = json.loads((snapshot / "upstream_revision.json").read_text(encoding="utf-8"))
    manifest = {
        "created_at": datetime.now(timezone.utc).isoformat(), "target": "Windows x64 CPython 3.12",
        "asr": {"url": ASR_URL, "archive_sha256": hash_file(asr_zip), "license": "Apache-2.0"},
        "translation": revision, "files": [],
        "note": "Hashes detect transfer changes; they are not an independent upstream signature.",
    }
    for folder in (wheelhouse, output / "models", licenses):
        for path in sorted(folder.rglob("*")):
            if path.is_file():
                manifest["files"].append({"path": path.relative_to(output).as_posix(),
                                          "size": path.stat().st_size, "sha256": hash_file(path)})
    (output / "resource_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    subprocess.run([str(python), str(ROOT / "scripts" / "verify_resources.py"), "--root", str(output)], env=env, check=True)
    print("Resources prepared. Transfer wheelhouse, models, licenses and resource_manifest.json to the offline app folder.")
    print("Do not transfer .prepare-venv; it is specific to the preparation PC.")
    print("Python 3.12 x64 and the Visual C++ x64 runtime installer, if needed, must be prepared separately.")


if __name__ == "__main__":
    main()
