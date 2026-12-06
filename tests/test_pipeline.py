"""Regression checks for revisions, utterance boundaries, and worker shutdown."""

from __future__ import annotations

import os
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from localcaption.config import defaults
from localcaption.core import CaptionCore, paragraphs
from localcaption.service import SubtitleService


def complete_jobs(core):
    for index in range(100):
        job = core.next_job(now=index * 10.0)
        if job is None:
            if not core.has_pending():
                return
            continue
        core.apply(job, ("REVIEW " if job.refined else "QUICK ") + job.text)
    raise AssertionError("caption jobs failed to drain")


class PipelineCoreTests(unittest.TestCase):
    def test_first_translation_then_review_overwrites_same_row(self):
        core = CaptionCore("s", target=25, interval_ms=0)
        core.feed("今日の打ち合わせでは建物の配置を確認したいと思います", False, 0, 4000)
        first_rows = core.snapshot()
        self.assertEqual(len(first_rows[0]["source"]), 25)
        closed_row_id = first_rows[0]["id"]
        complete_jobs(core)
        row = next(row for row in core.snapshot() if row["id"] == closed_row_id)
        self.assertEqual(row["state"], "reviewed")
        self.assertEqual(row["translation"], "REVIEW " + row["source"])
        self.assertEqual(row["revision"], 1)

    def test_short_unfinished_fragment_gets_quick_pass_without_review(self):
        core = CaptionCore("s", interval_ms=0)
        core.feed("今日の会議では", False, 0, 1200)
        job = core.next_job(now=0)
        self.assertFalse(job.refined)
        core.apply(job, "At today's meeting")
        self.assertIsNone(core.next_job(now=1))
        core.finish()
        job = core.next_job(now=2)
        self.assertTrue(job.refined)
        core.apply(job, "At today's meeting")
        self.assertEqual(core.snapshot()[0]["state"], "final")

    def test_retracting_a_second_paragraph_rejects_its_inflight_result(self):
        core = CaptionCore("s", interval_ms=0)
        core.feed("あ" * 25 + "仮の認識", False, 0, 1000)
        retired_job = core.next_job(now=0)
        self.assertEqual(retired_job.text, "仮の認識")
        retired_id = retired_job.row_id
        core.feed("本当の認識", False, 0, 1400)
        self.assertFalse(core.apply(retired_job, "wrong old text"))
        self.assertNotIn(retired_id, {row["id"] for row in core.snapshot()})
        self.assertTrue(any(row["id"] == retired_id and not row["active"] for row in core.changes()))

    def test_stale_review_cannot_overwrite_corrected_japanese(self):
        core = CaptionCore("s", interval_ms=0)
        core.feed("旧" * 25, False, 0, 1000)
        quick = core.next_job(now=0)
        core.apply(quick, "old quick")
        old_review = core.next_job(now=1)
        self.assertTrue(old_review.refined)
        core.feed("新" * 25, False, 0, 1300)
        self.assertFalse(core.apply(old_review, "stale review"))
        complete_jobs(core)
        self.assertEqual(core.snapshot()[0]["translation"], "REVIEW " + "新" * 25)

    def test_empty_final_retracts_partial_and_next_utterance_is_preserved(self):
        core = CaptionCore("s", interval_ms=0)
        core.feed("誤認識", False, 0, 1000)
        job = core.next_job(now=0)
        core.feed("", True, 0, 1300)
        self.assertFalse(core.apply(job, "wrong"))
        self.assertEqual(core.snapshot(), [])
        core.feed("正しい発言", True, 1300, 2300)
        complete_jobs(core)
        self.assertEqual([row["source"] for row in core.snapshot()], ["正しい発言"])

    def test_repeated_final_utterances_are_distinct_rows(self):
        core = CaptionCore("s", interval_ms=0)
        core.feed("はい", True, 0, 1000)
        core.feed("はい", True, 1000, 2000)
        complete_jobs(core)
        rows = core.snapshot()
        self.assertEqual([row["source"] for row in rows], ["はい", "はい"])
        self.assertNotEqual(rows[0]["id"], rows[1]["id"])
        self.assertTrue(all(row["state"] == "final" for row in rows))

    def test_punctuation_and_long_sentence_cover_all_source_characters(self):
        text = "はい。" + "長" * 63
        pieces = paragraphs(text, target=25, final=True)
        self.assertEqual("".join(piece for piece, _ in pieces), text)
        self.assertEqual([len(piece) for piece, _ in pieces], [3, 25, 25, 13])
        self.assertTrue(all(closed for _, closed in pieces))

    def test_continuous_new_partials_do_not_starve_earlier_paragraph_reviews(self):
        core = CaptionCore("s", target=25, interval_ms=250)
        stable_prefix = "甲" * 25 + "乙" * 25
        observed = []
        for index in range(12):
            # Recognition changes while each translation takes longer than the
            # draft interval; there is always another newest quick job pending.
            core.feed(stable_prefix + f"現在の話題{index}", False, 0, 1000 + index * 500)
            job = core.next_job(now=index * 1.0)
            self.assertIsNotNone(job)
            observed.append(job)
            core.apply(job, ("review: " if job.refined else "quick: ") + job.text)
        rows = core.snapshot()
        self.assertEqual([row["state"] for row in rows[:2]], ["reviewed", "reviewed"])
        self.assertTrue(any(job.text.startswith("現在の話題") and not job.refined for job in observed))


class PipelineServiceTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        environment = patch.dict(os.environ, {"LOCALCAPTION_DATA_DIR": temporary.name})
        environment.start()
        self.addCleanup(environment.stop)
        self.updates, self.statuses, self.errors = [], [], []
        self.service = SubtitleService(defaults(), self.updates.append,
                                       self.statuses.append, lambda level: None,
                                       self.errors.append)

    def test_coalescing_preserves_finals_and_repeated_utterances(self):
        service = self.service
        service._core = CaptionCore("test", interval_ms=0)
        service._enqueue("こ", False, 0, 100)
        service._enqueue("こんにちは", False, 0, 500)
        service._enqueue("こんにちは", True, 0, 900)
        service._enqueue("こんにちは", False, 900, 1300)
        service._enqueue("こんにちは", True, 900, 1700)
        self.assertEqual(len(service._events), 2)
        service._drain()
        self.assertEqual([row["source"] for row in service._core.snapshot()], ["こんにちは", "こんにちは"])

    def test_native_final_arriving_at_shutdown_does_not_duplicate_partial(self):
        """Producer exits just after the service drains events: drain once more."""
        service = self.service
        registry = {}

        class Translator:
            def __init__(self, *args, **kwargs):
                service._core.interval = 0

            def translate(self, text, refined=False):
                return ("review: " if refined else "quick: ") + text

        class Audio:
            def __init__(self, model_dir, device, on_hypothesis, *callbacks):
                self.hypothesis = on_hypothesis
                self.final_sent = False
                registry["audio"] = self

            def run(self, stop):
                self.hypothesis("途中の発言", False, 0, 800)
                stop.set()

            def complete_between_drain_and_liveness_check(self):
                if not self.final_sent:
                    self.final_sent = True
                    self.hypothesis("途中の発言を最後まで確認します", True, 0, 1100)

        class AudioThread:
            def __init__(self, target, args, **kwargs):
                self.target, self.args = target, args

            def start(self):
                self.target(*self.args)

            def is_alive(self):
                registry["audio"].complete_between_drain_and_liveness_check()
                return False

            def join(self, timeout=None):
                pass

        with patch("localcaption.engines.LocalTranslator", Translator), \
             patch("localcaption.engines.AudioRecognizer", Audio), \
             patch("localcaption.service.threading.Thread", AudioThread):
            service._run(None)
        self.assertFalse(self.errors, self.errors)
        rows = self.updates[-1]["rows"]
        self.assertEqual([row["source"] for row in rows], ["途中の発言を最後まで確認します"])
        self.assertEqual(rows[0]["state"], "final")
        self.assertEqual(rows[0]["translation"], "review: 途中の発言を最後まで確認します")
        self.assertFalse(self.updates[-1]["running"])

    def test_revision_received_during_translation_replaces_stale_result(self):
        service = self.service
        service._text_only = True
        count = 0

        class Translator:
            def __init__(self, *args, **kwargs):
                service._core.interval = 0
                service._enqueue("誤った途中結果", False, 0, 800)

            def translate(self, text, refined=False):
                nonlocal count
                count += 1
                if count == 1:
                    service._enqueue("正しく修正された発言", True, 0, 1100)
                    service.stop()
                    return "STALE ENGLISH"
                return ("REVIEW " if refined else "QUICK ") + text

        with patch("localcaption.engines.LocalTranslator", Translator):
            service._run(None)
        self.assertFalse(self.errors, self.errors)
        self.assertFalse(any(row["translation"] == "STALE ENGLISH" for update in self.updates for row in update["rows"]))
        self.assertEqual(self.updates[-1]["rows"][0]["translation"], "REVIEW 正しく修正された発言")


if __name__ == "__main__":
    unittest.main()
