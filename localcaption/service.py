"""Nonblocking UI facade; inference and audio capture run off the GUI thread."""
from __future__ import annotations

from collections import deque
import threading
import time

from .config import validate
from .core import CaptionCore
from .storage import LogStore


class SubtitleService:
    def __init__(self, config, on_update, on_status, on_level, on_error):
        self.config = validate(config)
        self.on_update, self.on_status = on_update, on_status
        self.on_level, self.on_error = on_level, on_error
        self._thread = None
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._events = deque()
        self._events_lock = threading.Lock()
        self._ready = False
        self._text_only = False
        self._started = 0
        self._text_start = 0
        self._session_id = None
        self._store = None
        self._core = None
        self._demo = False
        self._wav = None

    @property
    def is_running(self):
        return self._thread is not None and self._thread.is_alive()

    def start(self, device=None, text_only=False, wav_file=None):
        if self.is_running:
            return
        self._demo = False
        self._wav = wav_file
        self._text_only = text_only
        self._launch(device)

    def start_demo(self):
        if self.is_running:
            return
        self._demo = True
        self._wav = None
        self._text_only = True
        self._launch(None)

    def _launch(self, device):
        self._stop.clear()
        self._wake.clear()
        self._events.clear()
        self._thread = threading.Thread(target=self._run, args=(device,), name="LocalCaption-Service", daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        self._wake.set()

    def submit_text(self, text, final=True):
        if not self._ready or not self._text_only or self._demo:
            self.on_error("文字入力で起動し、モデルの準備完了を待ってください。")
            return
        elapsed = round((time.monotonic() - self._started) * 1000)
        self._enqueue(text, final, self._text_start, elapsed)
        if final:
            self._text_start = elapsed

    def _enqueue(self, text, final, start_ms, end_ms):
        with self._events_lock:
            # Coalesce only adjacent partials belonging to the same utterance.
            if self._events and not self._events[-1][1] and self._events[-1][2] == start_ms:
                self._events[-1] = (text, final, start_ms, end_ms)
            else:
                self._events.append((text, final, start_ms, end_ms))
        self._wake.set()

    def _drain(self):
        with self._events_lock:
            events = list(self._events)
            self._events.clear()
        for event in events:
            self._core.feed(*event)
        return bool(events)

    def _publish(self, running=True):
        dirty = self._core.changes()
        if dirty:
            self._store.save_rows(dirty)
        self.on_update(dict(session_id=self._session_id, rows=self._core.snapshot(), running=running, demo=self._demo))

    def _status(self, text):
        if self._store and self._session_id:
            self._store.event(self._session_id, text)
        self.on_status(text)

    def _error(self, text):
        if self._store and self._session_id:
            self._store.event(self._session_id, text, "error")
        self.on_error(text)

    def _audio_error(self, text):
        self._error(text)
        self._stop.set()
        self._wake.set()

    def _run(self, device):
        audio_thread = None
        self._ready = False
        try:
            self._store = LogStore()
            self._session_id = self._store.new_session("demo" if self._demo else "text" if self._text_only else "wav" if self._wav else "microphone")
            self._core = CaptionCore(self._session_id, 25 if self._demo else self.config["paragraph_chars"], self.config["draft_interval_ms"])
            self._publish()
            if self._demo:
                self._play_demo()
                return
            self._status("PC 内の翻訳モデルを読み込んでいます…")
            from .engines import LocalTranslator, AudioRecognizer
            translator = LocalTranslator(self.config["translation_model"], threads=self.config["cpu_threads"])
            if self._stop.is_set():
                return
            self._started = time.monotonic()
            self._text_start = 0
            self._ready = True
            if not self._text_only:
                audio = AudioRecognizer(self.config["asr_model"], device, self._enqueue, self.on_level, self._status, self._audio_error)
                audio_thread = threading.Thread(target=audio.run, args=(self._stop, self._wav) if self._wav else (self._stop,), daemon=True, name="LocalCaption-Audio")
                audio_thread.start()
            else:
                self._status("文字入力待ち・ローカル翻訳")
            finished = False
            while True:
                changed = self._drain()
                if self._stop.is_set() and (audio_thread is None or not audio_thread.is_alive()) and not finished:
                    # The producer may have enqueued a native final between the
                    # first drain and the liveness check. It is now quiescent.
                    self._drain()
                    self._core.finish()
                    finished = True
                    changed = True
                if changed:
                    self._publish()
                job = self._core.next_job()
                if job:
                    try:
                        translated = translator.translate(job.text, refined=job.refined)
                        error = not bool(translated.strip())
                        if error:
                            translated = "翻訳結果が空でした。モデルを確認してください。"
                    except Exception as exc:
                        translated = f"翻訳エラー: {exc}"
                        error = True
                        self._error(translated)
                    # Inference may be slower than incoming speech; process corrections
                    # before accepting its result so stale English never overwrites it.
                    self._drain()
                    self._core.apply(job, translated, error)
                    self._publish()
                    continue
                if finished and not self._core.has_pending():
                    break
                if audio_thread is not None and not audio_thread.is_alive() and not self._stop.is_set():
                    if not self._wav:
                        self._error("マイクの処理が終了しました。入力機器を確認してください。")
                    self._stop.set()
                self._wake.wait(0.03)
                self._wake.clear()
        except Exception as exc:
            self._error(str(exc))
        finally:
            self._stop.set()
            self._ready = False
            if audio_thread and audio_thread.is_alive():
                audio_thread.join(timeout=5)
            if self._store and self._session_id:
                try:
                    if self._core:
                        self._drain()
                        self._core.finish()
                        self._publish(False)
                    self._store.end_session(self._session_id)
                    self._store.close()
                except Exception as exc:
                    self.on_error(f"ログ保存エラー: {exc}")
            self._store = None
            self.on_level(0)
            self.on_status("デモ終了・マイク未使用" if self._demo else "停止 · WAV 入力終了" if self._wav else "停止中")

    def _play_demo(self):
        self._status("表示デモ・固定例 / マイクと翻訳モデルは未使用")
        # Fixed examples demonstrate overwriting only; not a fallback translator.
        examples = [
            ("今日の打ち合わせでは", "At today's meeting", "今日の打ち合わせでは建物の配置を確認します。", "We will review the building layout at today's meeting."),
            ("雨水の排水計画を", "The rainwater drainage plan", "雨水の排水計画を見直して安全性を高めます。", "We will improve safety by revising the rainwater drainage plan."),
            ("この字幕は", "These subtitles", "この字幕は通信を使わずパソコン内で処理します。", "These subtitles are processed locally without a network connection."),
        ]
        for index, (fragment, quick, full, reviewed) in enumerate(examples):
            if self._stop.is_set():
                break
            start = index * 6000
            self._core.feed(fragment, False, start, start+1300)
            job = self._core.next_job(now=index*10.)
            if job:
                self._core.apply(job, quick)
            self._publish()
            if self._stop.wait(1.0):
                break
            self._core.feed(full, True, start, start+4400)
            # Sentences are shorter than 25 chars, so each is exactly one row.
            while self._core.has_pending():
                job = self._core.next_job(now=index*10.+5)
                if not job:
                    break
                self._core.apply(job, reviewed if job.refined else quick + "…")
                self._publish()
                if self._stop.wait(0.35):
                    break
            if self._stop.wait(3.0):
                break
