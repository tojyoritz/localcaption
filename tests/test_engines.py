"""Engine boundary tests; no microphone, internet, or model weights required."""

from __future__ import annotations

import json
from pathlib import Path
import struct
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from localcaption.engines import (
    AudioRecognizer, EngineError, LocalTranslator, _AudioBuffer,
    _local_directory, _rms_level, enumerate_devices, normalize_japanese,
)


class ModelFiles(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name)

    def files(self, *names):
        for name in names:
            item = self.path / name
            item.parent.mkdir(parents=True, exist_ok=True)
            item.write_bytes(b"placeholder")

    def translation_files(self):
        self.files("model.bin", "source.spm", "target.spm", "shared_vocabulary.json")
        (self.path / "config.json").write_text("{}", encoding="utf-8")

    def speech_files(self):
        self.files("am/final.mdl", "conf/model.conf")


class TranslatorTests(ModelFiles):
    def fake_modules(self):
        calls = []
        source_text = []

        class FakeSP:
            def __init__(self, model_file):
                self.model_file = model_file

            def encode(self, text, out_type):
                source_text.append(text)
                return ["▁" + char for char in text]

            def decode(self, pieces):
                return " ".join(piece.replace("▁", "") for piece in pieces)

        class FakeTranslator:
            def __init__(self, model_dir, **kwargs):
                calls.append((model_dir, kwargs))

            def translate_batch(self, sources, **kwargs):
                calls.append((sources, kwargs))
                return [SimpleNamespace(hypotheses=[["<pad>", "▁Hello", "▁world", "</s>"]])]

        return {"sentencepiece": SimpleNamespace(SentencePieceProcessor=FakeSP),
                "ctranslate2": SimpleNamespace(Translator=FakeTranslator)}, calls, source_text

    def test_local_model_greedy_refined_and_eos(self):
        self.translation_files()
        modules, calls, source_text = self.fake_modules()
        with patch("localcaption.engines._dependency", side_effect=modules.__getitem__):
            translator = LocalTranslator(str(self.path), threads=4)
            self.assertEqual(translator.translate("今日 は New York に 行きます"), "Hello world")
            self.assertEqual(translator.translate("今日 は New York に 行きます", refined=True), "Hello world")
            self.assertEqual(translator.translate("  "), "")
        self.assertEqual(calls[0][0], str(self.path.resolve()))
        self.assertEqual(calls[0][1]["device"], "cpu")
        self.assertEqual(calls[1][0][0][-1], "</s>")
        self.assertEqual(calls[1][1]["beam_size"], 1)
        self.assertEqual(calls[2][1]["beam_size"], 4)
        self.assertEqual(source_text[0], "今日はNew Yorkに行きます")

    def test_overlength_rejected_instead_of_silently_truncated(self):
        self.translation_files()
        modules, calls, _ = self.fake_modules()
        with patch("localcaption.engines._dependency", side_effect=modules.__getitem__):
            translator = LocalTranslator(str(self.path))
            with self.assertRaisesRegex(EngineError, "512"):
                translator.translate("日" * 513)
        self.assertEqual(len(calls), 1)

    def test_missing_model_fails_before_import_or_loader(self):
        with patch("localcaption.engines._dependency") as dependency:
            with self.assertRaisesRegex(EngineError, "model.bin"):
                LocalTranslator(str(self.path))
        dependency.assert_not_called()

    def test_bad_config_is_actionable(self):
        self.translation_files()
        (self.path / "config.json").write_text("not json", encoding="utf-8")
        with self.assertRaisesRegex(EngineError, "config.json"):
            LocalTranslator(str(self.path))

    def test_local_paths_only(self):
        for value in ("https://example.com/model", "hf://model", "//server/model", "\\\\server\\model", ""):
            with self.subTest(value=value), self.assertRaises(EngineError):
                _local_directory(value, "モデル")


class AudioBufferTests(unittest.TestCase):
    def test_overrun_retains_newest_audio_and_marks_gap(self):
        buffer = _AudioBuffer(max_blocks=2)
        buffer.push(b"first", 100)
        buffer.push(b"second", 100)
        buffer.push(b"third", 100)
        self.assertEqual(buffer.blocks.qsize(), 1)
        block = buffer.blocks.get_nowait()
        self.assertEqual(block.data, b"third")
        self.assertEqual((block.start_frame, block.end_frame), (200, 300))
        self.assertTrue(block.discontinuity)
        self.assertTrue(block.status)

    def test_hardware_overflow_marks_gap(self):
        buffer = _AudioBuffer()
        buffer.push(b"\x00\x00", 1, SimpleNamespace(input_overflow=True))
        self.assertTrue(buffer.blocks.get_nowait().discontinuity)

    def test_rms_is_finite_and_normalized(self):
        self.assertEqual(_rms_level(b""), 0.0)
        self.assertEqual(_rms_level(struct.pack("4h", 0, 0, 0, 0)), 0.0)
        self.assertEqual(_rms_level(struct.pack("2h", -16384, 16384)), 0.5)
        self.assertEqual(_rms_level(struct.pack("h", -32768)), 1.0)

    def test_normalization_preserves_english_word_boundaries_and_identifiers(self):
        self.assertEqual(normalize_japanese("  今日 は New York で BIM A-01 を 確認 します 。 "),
                         "今日はNew YorkでBIM A-01を確認します。")
        self.assertEqual(normalize_japanese("12 30 ＡＢＣ"), "12 30 ＡＢＣ")


class AudioRecognizerTests(ModelFiles):
    def make_fake_audio(self, texts, final_text="", overflow_at=None, stop_on_enter=True):
        stop = threading.Event()
        hypotheses, statuses, errors, levels = [], [], [], []
        state = SimpleNamespace(stream_kwargs=None, reset_count=0, model_path=None, rate=None, index=-1)

        class FakeRecognizer:
            def __init__(self, model, rate):
                state.rate = rate

            def SetWords(self, value):
                pass

            def AcceptWaveform(self, data):
                state.index += 1
                return texts[state.index][1]

            def PartialResult(self):
                return json.dumps({"partial": texts[state.index][0]})

            def Result(self):
                return json.dumps({"text": texts[state.index][0]})

            def FinalResult(self):
                text = final_text if state.index >= len(texts) - 1 else ""
                return json.dumps({"text": text})

            def Reset(self):
                state.reset_count += 1

        class FakeStream:
            active = False

            def __init__(self, **kwargs):
                state.stream_kwargs = kwargs

            def __enter__(self):
                frames = state.stream_kwargs["blocksize"]
                for index, _ in enumerate(texts):
                    status = SimpleNamespace(input_overflow=True) if index == overflow_at else None
                    state.stream_kwargs["callback"](struct.pack("h", 8192) * frames, frames, None, status)
                if stop_on_enter:
                    stop.set()
                return self

            def __exit__(self, *args):
                pass

        def model_loader(model_path):
            state.model_path = model_path
            return object()

        input_device = {"name": "テストマイク", "default_samplerate": 48000.0, "max_input_channels": 1}
        modules = {
            "vosk": SimpleNamespace(Model=model_loader, KaldiRecognizer=FakeRecognizer),
            "sounddevice": SimpleNamespace(
                query_devices=lambda *args: input_device,
                check_input_settings=lambda **kwargs: None,
                RawInputStream=FakeStream,
            ),
        }
        self.speech_files()
        engine = AudioRecognizer(str(self.path), 2, lambda *args: hypotheses.append(args),
                                 levels.append, statuses.append, errors.append)
        return engine, stop, modules, state, hypotheses, statuses, errors, levels

    def test_stop_drains_capture_and_finalizes_with_stable_timestamps(self):
        engine, stop, modules, state, hypotheses, _, errors, levels = self.make_fake_audio(
            [("今日", False), ("今日 は", True), ("次", False)], final_text="次 の 話")
        with patch("localcaption.engines._dependency", side_effect=modules.__getitem__):
            engine.run(stop)
        self.assertFalse(errors)
        self.assertEqual(state.rate, 48000)
        self.assertEqual(state.stream_kwargs["channels"], 1)
        self.assertEqual(state.stream_kwargs["dtype"], "int16")
        self.assertEqual(hypotheses, [
            ("今日", False, 0, 80), ("今日は", True, 0, 160),
            ("次", False, 160, 240), ("次の話", True, 160, 240),
        ])
        self.assertEqual(levels[-1], 0.0)

    def test_unchanged_partials_not_repeated(self):
        engine, stop, modules, _, hypotheses, _, errors, _ = self.make_fake_audio(
            [("今日", False), ("今日", False), ("今日", False)], final_text="今日")
        with patch("localcaption.engines._dependency", side_effect=modules.__getitem__):
            engine.run(stop)
        self.assertFalse(errors)
        self.assertEqual(len(hypotheses), 2)
        self.assertFalse(hypotheses[0][1])
        self.assertTrue(hypotheses[1][1])

    def test_hardware_overflow_resets_and_reports_gap(self):
        engine, stop, modules, state, _, statuses, errors, _ = self.make_fake_audio(
            [("前", False), ("後", False)], final_text="後", overflow_at=1)
        with patch("localcaption.engines._dependency", side_effect=modules.__getitem__):
            engine.run(stop)
        self.assertFalse(errors)
        self.assertEqual(state.reset_count, 1)
        self.assertTrue(any("欠落" in item for item in statuses))

    def test_device_disconnect_is_reported(self):
        engine, stop, modules, _, _, _, errors, levels = self.make_fake_audio([], stop_on_enter=False)
        with patch("localcaption.engines._dependency", side_effect=modules.__getitem__):
            engine.run(stop)
        self.assertEqual(len(errors), 1)
        self.assertIn("マイク入力が停止", errors[0])
        self.assertEqual(levels[-1], 0.0)

    def test_already_stopped_does_not_load_models(self):
        engine, stop, _, _, _, _, _, _ = self.make_fake_audio([])
        stop.set()
        with patch("localcaption.engines._dependency") as dependency:
            engine.run(stop)
        dependency.assert_not_called()

    def test_enumeration_excludes_output_only_devices(self):
        sd = SimpleNamespace(query_devices=lambda: [
            {"name": "Speakers", "max_input_channels": 0, "default_samplerate": 44100},
            {"name": "Mic", "max_input_channels": 2, "default_samplerate": 48000},
        ])
        with patch("localcaption.engines._dependency", return_value=sd):
            self.assertEqual(enumerate_devices(), [{"index": 1, "name": "Mic", "default_samplerate": 48000.0}])


if __name__ == "__main__":
    unittest.main()
