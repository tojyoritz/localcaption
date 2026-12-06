"""Local health report. Never opens microphone streams or writes audio files."""
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import struct
import sys
from datetime import datetime, timezone
from _local_only import enforce_local_only


def main():
    enforce_local_only()
    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root))
    from localcaption.config import data_dir as get_data_dir, load_config
    data_dir = get_data_dir()
    packages = {}
    missing = []
    for name in ("PySide6-Essentials", "numpy", "sounddevice", "vosk", "ctranslate2", "sentencepiece", "sacremoses"):
        try:
            packages[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            packages[name] = "MISSING"
            missing.append(name)
    config = load_config()
    asr = Path(config.get("asr_model") or root / "models" / "asr").expanduser().resolve()
    mt = Path(config.get("translation_model") or root / "models" / "translation").expanduser().resolve()
    expected = [asr / "am" / "final.mdl", asr / "conf" / "mfcc.conf",
                mt / "model.bin", mt / "config.json", mt / "source.spm", mt / "target.spm"]
    absent_models = [str(p) for p in expected if not p.is_file()]
    if not ((mt / "shared_vocabulary.json").is_file() or
            ((mt / "source_vocabulary.json").is_file() and (mt / "target_vocabulary.json").is_file())):
        absent_models.append(str(mt / "*vocabulary.json"))
    audio_devices, audio_error = [], None
    try:
        import sounddevice as sd
        for index, device in enumerate(sd.query_devices()):
            if device["max_input_channels"] > 0:
                audio_devices.append({"index": index, "name": device["name"],
                                      "channels": device["max_input_channels"],
                                      "default_samplerate": device["default_samplerate"]})
    except Exception as exc:
        audio_error = f"{type(exc).__name__}: {exc}"
    report = {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "platform": platform.platform(), "python": platform.python_version(),
        "bits": struct.calcsize("P") * 8, "packages": packages,
        "model_files_missing": absent_models, "input_devices": audio_devices,
        "audio_error": audio_error, "data_directory": str(data_dir),
        "network": "disabled", "audio_recorded": False,
    }
    data_dir.mkdir(parents=True, exist_ok=True)
    output = data_dir / "LocalCaption.diagnostics.json"
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print(f"\nSaved diagnostic report: {output}")
    if missing or absent_models:
        print("Live subtitles are not ready. Supply the missing local resources.")
        return 1
    if not audio_devices:
        print("No microphone found. Connect/select a microphone and check Windows permissions.")
    print("Dependency metadata and model file layout checked; this is not a live-audio accuracy test.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
