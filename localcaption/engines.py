"""On-device speech recognition and translation.

Only absolute, existing local model directories reach third-party loaders.  This
module does not download models, contact a service, or import Hugging Face.
The translation model is Helsinki-NLP/opus-mt-ja-en converted with
``ct2-transformers-converter``; copy source.spm and target.spm alongside it.
"""

from __future__ import annotations

from array import array
from dataclasses import dataclass
import importlib
import json
import math
from pathlib import Path
import queue
import re
import threading
import time
import wave
from contextlib import contextmanager
import unicodedata
from typing import Callable


class EngineError(RuntimeError):
    """An actionable local model, dependency, or audio-device error."""


_JAPANESE = r"\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\u3005\u3006\u3007"
_JAPANESE_GAPS = re.compile(rf"(?<=[{_JAPANESE}])\s+|\s+(?=[{_JAPANESE}])")


def normalize_japanese(text: str) -> str:
    """Remove Vosk's Japanese word spacing without joining English words.

    No semantic correction, number conversion, or punctuation is invented here.
    NFC preserves width and case, which can matter for names and identifiers.
    """
    text = " ".join(unicodedata.normalize("NFC", text).split())
    text = _JAPANESE_GAPS.sub("", text)
    return re.sub(r"\s+([、。！？])", r"\1", text).strip()


def _local_directory(value: str, label: str) -> Path:
    raw = str(value).strip()
    if not raw or "://" in raw or raw.startswith(("\\\\", "//")):
        raise EngineError(f"{label}には、このPC内のフォルダーを指定してください。")
    path = Path(raw).expanduser().resolve()
    if str(path).startswith(("\\\\", "//")) or not path.is_dir():
        raise EngineError(f"{label}のフォルダーが見つかりません: {raw}")
    return path


def _require_files(path: Path, names: tuple[str, ...], label: str) -> None:
    missing = [name for name in names if not (path / name).is_file() or (path / name).stat().st_size == 0]
    if missing:
        raise EngineError(f"{label}に必要なファイルがありません: {', '.join(missing)}\n{path}")


def _dependency(name: str):
    try:
        return importlib.import_module(name)
    except (ImportError, OSError) as exc:
        raise EngineError(
            f"{name}を読み込めません。オフラインセットアップとWindowsランタイムを確認してください。\n{exc}"
        ) from exc


class LocalTranslator:
    """CPU int8 Marian inference with greedy and beam-search passes.

    Construction loads the local model; construct this class on a worker thread.
    Calls are serialized, including the SentencePiece processors.  The longer
    phrase supplied by the caller provides the context for the refined pass.
    """

    def __init__(self, model_dir: str, threads: int = 4):
        path = _local_directory(model_dir, "翻訳モデル")
        _require_files(path, ("model.bin", "config.json", "source.spm", "target.spm"), "翻訳モデル")
        if not (path / "shared_vocabulary.json").is_file():
            _require_files(path, ("source_vocabulary.json", "target_vocabulary.json"), "翻訳モデル")
        else:
            _require_files(path, ("shared_vocabulary.json",), "翻訳モデル")
        try:
            config = json.loads((path / "config.json").read_text(encoding="utf-8"))
            if not isinstance(config, dict):
                raise ValueError("config.json must contain an object")
        except (OSError, ValueError) as exc:
            raise EngineError(f"翻訳モデルのconfig.jsonを読み込めません: {exc}") from exc
        ct2 = _dependency("ctranslate2")
        spm = _dependency("sentencepiece")
        try:
            self._source = spm.SentencePieceProcessor(model_file=str(path / "source.spm"))
            self._target = spm.SentencePieceProcessor(model_file=str(path / "target.spm"))
            self._translator = ct2.Translator(
                str(path), device="cpu", compute_type="int8",
                inter_threads=1, intra_threads=max(1, min(32, int(threads))),
            )
        except Exception as exc:
            raise EngineError(f"ローカル翻訳モデルを読み込めません: {exc}") from exc
        # HF MarianTokenizer normally supplies </s>.  SentencePiece alone does
        # not, so explicitly supply it for Transformers-converted models.
        self._append_eos = not bool(config.get("add_source_eos", False))
        self._lock = threading.Lock()
        self.model_dir = str(path)

    def translate(self, text: str, refined: bool = False) -> str:
        text = normalize_japanese(text)
        if not text:
            return ""
        with self._lock:
            source = self._source.encode(text, out_type=str)
            if self._append_eos:
                source.append("</s>")
            # Normal subtitle phrases are much shorter.  Reject instead of
            # silently truncating unusually long input and losing transcript.
            if len(source) > 512:
                raise EngineError("翻訳対象が長すぎます。512トークン以内に分割してください。")
            try:
                results = self._translator.translate_batch(
                    [source], beam_size=4 if refined else 1,
                    max_input_length=0, max_decoding_length=256,
                    num_hypotheses=1, return_end_token=False,
                )
                pieces = results[0].hypotheses[0]
                pieces = [piece for piece in pieces if piece not in {"</s>", "<s>", "<pad>"}]
                return self._target.decode(pieces).strip()
            except Exception as exc:
                raise EngineError(f"ローカル翻訳に失敗しました: {exc}") from exc


def enumerate_devices() -> list[dict]:
    """Return capture devices only; numeric IDs match sounddevice/PortAudio."""
    sd = _dependency("sounddevice")
    try:
        return [
            {"index": index, "name": str(device["name"]),
             "default_samplerate": float(device["default_samplerate"])}
            for index, device in enumerate(sd.query_devices())
            if int(device["max_input_channels"]) > 0
        ]
    except Exception as exc:
        raise EngineError(f"マイク一覧を取得できません: {exc}") from exc


@dataclass(frozen=True)
class _AudioBlock:
    data: bytes
    start_frame: int
    end_frame: int
    discontinuity: bool = False
    status: str = ""


class _AudioBuffer:
    """Bounded single-producer queue; preserve freshness on an overrun.

    Audio callbacks never run recognition, translation, RMS calculations, or UI
    callbacks.  Old queued blocks are dropped together, and the next consumed
    block explicitly marks the gap so recognition cannot join unrelated audio.
    """

    def __init__(self, max_blocks: int = 24):
        self.blocks: queue.Queue[_AudioBlock] = queue.Queue(maxsize=max_blocks)
        self.frames = 0

    def push(self, data: bytes, frames: int, status=None) -> None:
        start = self.frames
        self.frames += frames
        gap = bool(getattr(status, "input_overflow", False))
        message = str(status) if status else ""
        block = _AudioBlock(data, start, self.frames, gap, message)
        try:
            self.blocks.put_nowait(block)
        except queue.Full:
            while True:
                try:
                    self.blocks.get_nowait()
                except queue.Empty:
                    break
            block = _AudioBlock(data, start, self.frames, True, "音声処理が追いつかず、待機中の音声を破棄しました。")
            self.blocks.put_nowait(block)


def _rms_level(data: bytes) -> float:
    samples = array("h")
    samples.frombytes(data)
    if not samples:
        return 0.0
    # Native int16 bytes are interpreted in native byte order, matching
    # sounddevice. The display meter is normalized RMS, not a speech threshold.
    return min(1.0, math.sqrt(sum(value * value for value in samples) / len(samples)) / 32768.0)


@contextmanager
def open_pcm_wav(filename):
    """Validate an explicit local WAV without opening any microphone."""
    raw = str(filename).strip()
    if not raw or "://" in raw or raw.replace(chr(92), "/").startswith("//"):
        raise EngineError("この PC 内の WAV ファイルを選んでください。")
    path = Path(raw).expanduser().resolve()
    if str(path).replace(chr(92), "/").startswith("//"):
        raise EngineError("ネットワーク上の WAV には対応していません。")
    with wave.open(str(path), "rb") as source:
        if (source.getnchannels(), source.getsampwidth(), source.getcomptype()) != (1, 2, "NONE"):
            raise EngineError("WAV は非圧縮 PCM、16 bit、モノラルで指定してください。")
        if not 8000 <= source.getframerate() <= 192000 or not source.getnframes():
            raise EngineError("WAV は 8–192 kHz、音声データありで指定してください。")
        yield source


def timed_wav_blocks(source, stop):
    """Pace decoded PCM against a monotonic clock, including the final short block."""
    rate = source.getframerate()
    started = time.monotonic()
    cursor = 0
    while not stop.is_set() and (data := source.readframes(max(1, round(rate * .08)))):
        end = cursor + len(data) // 2
        if stop.wait(max(0.0, started + end / rate - time.monotonic())):
            return
        yield _AudioBlock(data, cursor, end)
        cursor = end


class AudioRecognizer:
    """Blocking Vosk microphone worker with recording-relative timestamps.

    All callbacks occur on the run() worker, never the PortAudio callback. Route
    them to Qt through signals. start_ms stays fixed throughout a Vosk utterance
    and includes any leading silence. Stop closes the input stream, drains the
    bounded captured queue, and finalizes the decoder. Raw audio is not saved.
    """

    def __init__(
        self, model_dir: str, device: int | None,
        on_hypothesis: Callable[[str, bool, int, int], None],
        on_level: Callable[[float], None], on_status: Callable[[str], None],
        on_error: Callable[[str], None],
    ):
        self.model_dir = str(_local_directory(model_dir, "音声認識モデル"))
        _require_files(Path(self.model_dir), ("am/final.mdl", "conf/model.conf"), "音声認識モデル")
        self.device = device
        self.on_hypothesis = on_hypothesis
        self.on_level = on_level
        self.on_status = on_status
        self.on_error = on_error

    @staticmethod
    def enumerate_devices() -> list[dict]:
        return enumerate_devices()

    def run(self, stop_event: threading.Event, wav_file=None) -> None:
        if stop_event.is_set():
            return
        recognizer = None
        utterance_start = 0
        end_frame = 0
        last_partial = ""
        sample_rate = 16000

        def emit_final(payload: str) -> None:
            nonlocal last_partial, utterance_start
            text = normalize_japanese(str(json.loads(payload).get("text", "")))
            # Empty finals can explicitly retract an earlier provisional result.
            if text or last_partial:
                self.on_hypothesis(text, True, round(utterance_start * 1000 / sample_rate), round(end_frame * 1000 / sample_rate))
            last_partial = ""
            utterance_start = end_frame

        try:
            self.on_status("ローカル音声認識モデルを読み込んでいます…")
            vosk = _dependency("vosk")
            model = vosk.Model(model_path=self.model_dir)
            if stop_event.is_set():
                return

            def consume(block: _AudioBlock) -> None:
                nonlocal end_frame, utterance_start, last_partial
                if block.discontinuity:
                    emit_final(recognizer.FinalResult())
                    recognizer.Reset()
                    utterance_start = block.start_frame
                    self.on_status(f"音声の欠落を検出し認識を再開しました。{block.status}")
                elif block.status:
                    self.on_status(f"マイクからの通知: {block.status}")
                end_frame = block.end_frame
                self.on_level(_rms_level(block.data))
                if recognizer.AcceptWaveform(block.data):
                    emit_final(recognizer.Result())
                else:
                    partial = normalize_japanese(str(json.loads(recognizer.PartialResult()).get("partial", "")))
                    if partial != last_partial:
                        self.on_hypothesis(partial, False, round(utterance_start * 1000 / sample_rate), round(end_frame * 1000 / sample_rate))
                        last_partial = partial

            if wav_file is not None:
                with open_pcm_wav(wav_file) as source:
                    sample_rate = source.getframerate()
                    recognizer = vosk.KaldiRecognizer(model, sample_rate)
                    self.on_status(f"WAV ファイルを認識中 · {sample_rate} Hz · マイク未使用")
                    for block in timed_wav_blocks(source, stop_event):
                        consume(block)
            else:
                sd = _dependency("sounddevice")
                device = sd.query_devices(self.device, "input")
                sample_rate = int(round(float(device["default_samplerate"])))
                if int(device["max_input_channels"]) < 1 or not 8000 <= sample_rate <= 192000:
                    raise EngineError("選択した機器の音声入力形式は使用できません。")
                sd.check_input_settings(device=self.device, channels=1, dtype="int16", samplerate=sample_rate)
                recognizer = vosk.KaldiRecognizer(model, sample_rate)
                audio = _AudioBuffer()

                def callback(indata, frames, timing, status):
                    if not stop_event.is_set():
                        audio.push(bytes(indata), frames, status)

                with sd.RawInputStream(
                    samplerate=sample_rate, blocksize=max(1, round(sample_rate * 0.08)),
                    device=self.device, dtype="int16", channels=1, callback=callback, latency="low",
                ) as stream:
                    self.on_status(f"マイク入力中: {device['name']} / {sample_rate} Hz / オフライン")
                    while not stop_event.is_set():
                        try:
                            consume(audio.blocks.get(timeout=0.15))
                        except queue.Empty:
                            if not stream.active:
                                raise EngineError("マイク入力が停止しました。接続とマイクのアクセス許可を確認してください。")
                while True:
                    try:
                        consume(audio.blocks.get_nowait())
                    except queue.Empty:
                        break
            emit_final(recognizer.FinalResult())
            recognizer = None
            self.on_status("音声認識を停止しました。")
        except Exception as exc:
            if recognizer is not None:
                try:
                    emit_final(recognizer.FinalResult())
                except Exception:
                    pass
            self.on_error(str(exc))
        finally:
            self.on_level(0.0)
