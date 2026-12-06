from pathlib import Path
import json
import tempfile
import unittest

from localcaption.core import CaptionCore
from localcaption.storage import LogStore, srt_time


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name)
        self.store = LogStore(self.path / "log.db")
        self.session = self.store.new_session("text")
        self.core = CaptionCore(self.session, interval_ms=0)

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def test_current_row_overwritten_but_history_preserved(self):
        self.core.feed("今日は会議があります。", True, 1200, 4400)
        self.store.save_rows(self.core.changes())
        self.core.apply(self.core.next_job(), "Today meeting")
        self.store.save_rows(self.core.changes())
        self.core.apply(self.core.next_job(), "There is a meeting today.")
        self.store.save_rows(self.core.changes())
        rows = self.store.rows(self.session)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["translation"], "There is a meeting today.")
        revisions = self.store.revisions(rows[0]["id"])
        self.assertEqual([r["state"] for r in revisions], ["draft", "draft", "final"])
        self.assertEqual(len(self.store.rows(self.session, "MEETING")), 1)
        self.assertEqual(len(self.store.rows(self.session, "%")), 0)

    def test_retracted_caption_excluded_from_export_but_kept_in_json_history(self):
        self.core.feed("仮の音声", False, 0, 1000)
        self.store.save_rows(self.core.changes())
        self.core.feed("", True, 0, 1100)
        self.store.save_rows(self.core.changes())
        self.assertEqual(self.store.rows(self.session), [])
        dest = self.path / "export.json"
        self.store.export(self.session, dest, "json")
        doc = json.loads(dest.read_text())
        self.assertEqual(doc["captions"], [])
        self.assertFalse(doc["revisions"][-1]["active"])

    def test_exports_unicode_csv_formula_and_srt_timing(self):
        self.core.feed("=テスト", True, 1200, 4400)
        self.core.apply(self.core.next_job(), "+formula")
        self.core.apply(self.core.next_job(), "Final text.")
        self.store.save_rows(self.core.changes())
        self.store.export(self.session, self.path / "test.csv", "csv")
        csv = (self.path / "test.csv").read_text(encoding="utf-8-sig")
        self.assertIn("'=テスト", csv)
        self.store.export(self.session, self.path / "test.srt", "srt")
        self.assertEqual((self.path / "test.srt").read_text(), "1\n00:00:01,200 --> 00:00:04,400\nFinal text.\n")
        self.assertEqual(srt_time(3661001), "01:01:01,001")

    def test_reopen_logs_and_read_during_writer(self):
        self.core.feed("建物を確認します。", True, 0, 3000)
        self.store.save_rows(self.core.changes())
        reader = LogStore(self.path / "log.db")
        self.assertEqual(len(reader.rows(self.session)), 1)
        self.store.end_session(self.session)
        self.assertIsNotNone(reader.sessions()[0]["ended_at"])
        reader.close()


if __name__ == "__main__":
    unittest.main()
