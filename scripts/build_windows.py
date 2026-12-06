"""Build a native Windows console/one-folder release from installed local resources; no download."""
from __future__ import annotations

import os
from pathlib import Path
import struct
import subprocess
import sys

from _local_only import enforce_local_only


def main():
    enforce_local_only()
    if sys.platform != "win32" or struct.calcsize("P") != 8:
        raise SystemExit("Build this Windows x64 application on Windows x64.")
    root = Path(__file__).resolve().parents[1]
    for relative in ("models/asr/am/final.mdl", "models/translation/model.bin",
                     "models/translation/source.spm", "models/translation/target.spm",
                     "THIRD_PARTY.md", "README_JA.md"):
        if not (root / relative).is_file():
            raise SystemExit(f"Required local resource missing: {root / relative}")
    if not (root / "licenses").is_dir():
        raise SystemExit("Supply the corresponding third-party license files in licenses/.")
    executable = root / "dist" / "LocalCaption" / "LocalCaption.exe"
    if executable.exists():
        raise SystemExit(f"Existing executable preserved: {executable}. Move it elsewhere before rebuilding.")

    # PyInstaller collects the Python/Qt runtime. Explicit collection covers native
    # inference/audio DLLs and tokenization resources. All models/notices are data
    # inside the EXE, read through config.resource_dir() after automatic extraction.
    command = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean",
               "--onedir", "--console", "--noupx", "--name", "LocalCaption",
               "--distpath", str(root / "dist"), "--workpath", str(root / "build"),
               "--specpath", str(root / "build"), "--paths", str(root),
               "--collect-all", "vosk", "--collect-all", "ctranslate2",
               "--collect-all", "sentencepiece", "--collect-all", "sacremoses",
               "--collect-all", "sounddevice", "--collect-all", "_sounddevice_data",
               "--hidden-import", "_cffi_backend", "--hidden-import", "pkg_resources",
               "--hidden-import", "PySide6.QtSvg",
               "--exclude-module", "torch", "--exclude-module", "tensorflow",
               "--exclude-module", "transformers", "--exclude-module", "huggingface_hub"]
    for package in ("ctranslate2", "sentencepiece", "sacremoses", "sounddevice", "setuptools"):
        command.extend(["--copy-metadata", package])
    for source, destination in (("models", "models"), ("licenses", "licenses"),
                                ("README_JA.md", "."), ("THIRD_PARTY.md", ".")):
        command.extend(["--add-data", f"{root / source}{os.pathsep}{destination}"])
    # Include the matching Microsoft runtime if supplied beside this Python.
    # PyInstaller's dependency analysis also resolves runtime DLLs shipped with
    # installed binary wheels. An end user should not need a separate installer.
    python_dir = Path(sys.executable).resolve().parent
    for pattern in ("vcruntime*.dll", "msvcp*.dll", "concrt*.dll"):
        for library in sorted(python_dir.glob(pattern)):
            command.extend(["--add-binary", f"{library}{os.pathsep}."])
    manifest = root / "resource_manifest.json"
    if manifest.is_file():
        command.extend(["--add-data", f"{manifest}{os.pathsep}."])
    icon = root / "assets" / "LocalCaption.ico"
    if icon.is_file():
        command.extend(["--icon", str(icon), "--add-data", f"{icon}{os.pathsep}assets"])
    command.append(str(root / "app.py"))
    subprocess.run(command, cwd=root, env=os.environ.copy(), check=True)
    print(f"Created {executable}")
    print("Keep the entire dist/LocalCaption directory together. Validate this build on your target Windows machine.")
    print("Keep source and license materials available for inspection and rebuilding.")
    print("Verify physical microphone input on Windows before claiming live-audio validation.")


if __name__ == "__main__":
    main()
