from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import tempfile


def app_dir() -> Path:
    """Directory containing the portable executable, never its extraction cache."""
    return Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent.parent


def resource_dir() -> Path:
    """Read-only resources bundled into the PyInstaller one-file executable."""
    if getattr(sys, "frozen", False) and getattr(sys, "_MEIPASS", None):
        return Path(sys._MEIPASS).resolve()
    return app_dir()


def data_dir() -> Path:
    """Logs/settings live beside the executable; no silent AppData fallback."""
    override = os.environ.get("LOCALCAPTION_DATA_DIR")
    base = Path(override).expanduser().resolve() if override else app_dir()
    base.mkdir(parents=True, exist_ok=True)
    return base


def ensure_data_writable() -> Path:
    """Fail before showing the GUI if its portable log directory is read-only."""
    try:
        base = data_dir()
        with tempfile.NamedTemporaryFile(prefix=".LocalCaption-write-", dir=base):
            pass
        return base
    except OSError as exc:
        raise PermissionError(
            "EXE と同じフォルダーにログ・設定を書き込めません。\n"
            "LocalCaption.exe をドキュメントなど、書き込み可能なフォルダーに移動してから起動してください。\n"
            f"{exc}"
        ) from exc


def settings_path() -> Path:
    return data_dir() / "LocalCaption.settings.json"


def defaults() -> dict:
    root = resource_dir() / "models"
    override = os.environ.get("LOCALCAPTION_MODEL_DIR", "").strip()
    if not getattr(sys, "frozen", False) and override and "://" not in override and not override.replace(chr(92), "/").startswith("//"):
        root = Path(override).expanduser().resolve()
    return dict(asr_model=str(root / "asr"),
                translation_model=str(root / "translation"),
                paragraph_chars=25, draft_interval_ms=250, cpu_threads=4,
                font_size=32, overlay_opacity=92, show_japanese=True)


def load_config() -> dict:
    config = defaults()
    path = settings_path()
    if path.exists():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                config.update({k: loaded[k] for k in config if k in loaded})
        except (OSError, ValueError):
            pass
    return validate(config)


def validate(config: dict) -> dict:
    clean = defaults()
    for key in ("asr_model", "translation_model"):
        value = config.get(key)
        if isinstance(value, str) and value.strip() and "://" not in value and not value.replace(chr(92), "/").startswith("//") and not _temporary_bundle_path(value):
            clean[key] = str(Path(value).expanduser().resolve())
    for key, low, high in (("paragraph_chars",20,30), ("draft_interval_ms",100,1000),
                           ("cpu_threads",1,32), ("font_size",16,80), ("overlay_opacity",30,100)):
        try:
            clean[key] = max(low, min(high, int(config.get(key, clean[key]))))
        except (ValueError, TypeError, OverflowError):
            pass
    clean["show_japanese"] = bool(config.get("show_japanese", True))
    return clean


def _temporary_bundle_path(value: str) -> bool:
    """Older settings may contain a previous launch's deleted _MEI directory."""
    if not getattr(sys, "frozen", False):
        return False
    # Normalize separators as settings can be inspected or moved across OSes.
    parts = value.replace("\\", "/").split("/")
    return any(part.upper().startswith("_MEI") for part in parts)


def save_config(config: dict) -> None:
    path = settings_path()
    clean = validate(config)
    bundled = defaults()
    for key in ("asr_model", "translation_model"):
        if clean[key] == bundled[key]:
            # A blank value means "use the model included with this EXE".
            # Never persist the random one-file extraction directory.
            clean[key] = ""
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(clean, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)
