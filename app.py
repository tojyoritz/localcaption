"""Application entry point. Never installs packages or fetches models."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
import time


def _startup_error(message: str) -> None:
    """Windowed EXEs have no stderr, so report startup failures natively."""
    if sys.stderr is not None:
        print(message, file=sys.stderr)
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, message, "LocalCaption — 起動できません", 0x10)
        except Exception:
            pass


def verify_package(output_file: str, wav_file: str | None = None) -> int:
    """Exercise bundled native engines without a GUI, microphone, or network.

    Save the current stage before loading each native library so even a loader
    crash leaves a useful report. A completed report does not claim microphone
    verification; real capture requires a physical Windows input device.
    """
    from localcaption.offline import enforce_offline
    enforce_offline()
    from localcaption.config import app_dir, defaults, resource_dir

    target = Path(output_file).expanduser().resolve()
    report = {
        "ok": False, "stage": "starting", "frozen": bool(getattr(sys, "frozen", False)),
        "python": sys.version, "executable": sys.executable,
        "app_dir": str(app_dir()), "resource_dir": str(resource_dir()),
        "network": "disabled", "microphone_tested": False,
    }
    started = time.perf_counter()

    def checkpoint(stage: str) -> None:
        report["stage"] = stage
        report["elapsed_seconds"] = round(time.perf_counter() - started, 3)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    try:
        checkpoint("loading_runtime")
        from localcaption.engines import LocalTranslator, _dependency, _local_directory, _require_files, normalize_japanese
        # Loading the extension modules verifies packaged DLL resolution.
        qt = _dependency("PySide6.QtCore")
        audio = _dependency("sounddevice")
        report["runtime"] = {"qt": qt.qVersion(), "sounddevice": getattr(audio, "__version__", "loaded")}
        checkpoint("loading_translation_model")
        config = defaults()  # Verify shipped models, never an external override.
        translator = LocalTranslator(config["translation_model"], threads=4)
        source = "今日の会議では建物の設計について説明します。"
        checkpoint("translating_japanese")
        translation_start = time.perf_counter()
        quick = translator.translate("今日の会議では")
        reviewed = translator.translate(source, refined=True)
        if not quick or not reviewed:
            raise RuntimeError("同梱モデルの翻訳結果が空でした。")
        report["translation"] = {"source": source, "draft": quick, "reviewed": reviewed,
                                 "elapsed_seconds": round(time.perf_counter() - translation_start, 3)}
        checkpoint("loading_speech_model")
        vosk = _dependency("vosk")
        speech_path = _local_directory(config["asr_model"], "音声認識モデル")
        _require_files(speech_path, ("am/final.mdl", "conf/model.conf"), "音声認識モデル")
        vosk.SetLogLevel(-1)
        model = vosk.Model(str(speech_path))
        checkpoint("recognizing_wav" if wav_file else "recognizing_silence")
        finals = []
        partial_count = 0
        frame_count = 0
        if wav_file:
            from localcaption.engines import open_pcm_wav
            with open_pcm_wav(wav_file) as stream:
                sample_rate = stream.getframerate()
                recognizer = vosk.KaldiRecognizer(model, sample_rate)
                while block := stream.readframes(max(1, round(sample_rate * 0.08))):
                    frame_count += len(block) // 2
                    if recognizer.AcceptWaveform(block):
                        finals.append(json.loads(recognizer.Result()).get("text", ""))
                    elif json.loads(recognizer.PartialResult()).get("partial"):
                        partial_count += 1
        else:
            sample_rate = 16000
            frame_count = 4000
            recognizer = vosk.KaldiRecognizer(model, sample_rate)
            recognizer.AcceptWaveform(b"\0\0" * frame_count)
        finals.append(json.loads(recognizer.FinalResult()).get("text", ""))
        speech_text = normalize_japanese(" ".join(finals))
        report["speech"] = {"model_loaded": True, "input": "wav" if wav_file else "silence",
                            "seconds": round(frame_count / sample_rate, 3),
                            "partial_count": partial_count, "text": speech_text}
        if wav_file and not speech_text:
            raise RuntimeError("WAV から音声を認識できませんでした。")
        if speech_text:
            report["speech"]["translation"] = translator.translate(speech_text, refined=True)
        report["ok"] = True
        checkpoint("complete")
        return 0
    except Exception as exc:
        report["error"] = f"{type(exc).__name__}: {exc}"
        report["failed_stage"] = report["stage"]
        try:
            checkpoint("failed")
        except OSError:
            pass
        if sys.stderr is not None:
            print(report["error"], file=sys.stderr)
        return 1


def main():
    parser = argparse.ArgumentParser(description="LocalCaption | Japanese → English offline subtitles")
    parser.add_argument("--demo", action="store_true", help="Display fixed examples without a microphone or models")
    parser.add_argument("--screenshot", help="Save a UI screenshot and exit (requires Qt)")
    parser.add_argument("--self-test", action="store_true", help="Run dependency-independent regression tests")
    parser.add_argument("--verify-package", "--diagnose-runtime", metavar="FILE", dest="verify_package",
                        help="Load bundled models and write a JSON diagnostic report without using a microphone")
    parser.add_argument("--wav", metavar="FILE", help="Optional mono PCM16 WAV input for --verify-package")
    parser.add_argument("--play-wav", metavar="FILE", help="Stream a local mono PCM16 WAV through actual recognition and translation; no microphone")
    args = parser.parse_args()
    if args.play_wav and (args.demo or args.verify_package or args.self_test):
        parser.error("--play-wav cannot be combined with demo or diagnostic modes")
    if args.wav and not args.verify_package:
        parser.error("--wav requires --verify-package FILE")
    from localcaption.offline import enforce_offline
    enforce_offline()
    if args.verify_package:
        return verify_package(args.verify_package, args.wav)
    if args.self_test:
        import unittest
        suite = unittest.defaultTestLoader.discover(str(Path(__file__).parent / "tests"))
        return 0 if unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful() else 1
    try:
        from localcaption.config import ensure_data_writable
        ensure_data_writable()
        from localcaption.gui import run
    except ImportError as exc:
        _startup_error(f"起動に必要なローカルライブラリを読み込めません: {exc}\nREADME のローカルセットアップと依存パッケージを確認してください。")
        return 1
    except OSError as exc:
        _startup_error(str(exc))
        return 1
    try:
        return run(demo=args.demo, screenshot=args.screenshot, wav_file=args.play_wav) or 0
    except Exception as exc:
        _startup_error(f"LocalCaption を起動できませんでした。\n{type(exc).__name__}: {exc}\nEXE と同じフォルダーにログを書き込めることを確認してください。")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
