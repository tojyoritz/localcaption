import tempfile, threading, unittest, wave
from pathlib import Path
from unittest.mock import patch
from localcaption.core import CaptionCore, paragraphs
from localcaption.engines import open_pcm_wav, timed_wav_blocks, EngineError
from localcaption.config import validate, defaults

class PlaybackTests(unittest.TestCase):
    def fixture(self, n=1300, channels=1):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        f=Path(tmp.name)/"clip.wav"
        with wave.open(str(f),"wb") as w:
            w.setparams((channels,2,16000,n,"NONE","NONE"))
            w.writeframes(b"\x00\x00"*n*channels)
        return f

    def test_pcm_frames_not_padded(self):
        with open_pcm_wav(self.fixture()) as wav:
            blocks=list(timed_wav_blocks(wav, threading.Event()))
        self.assertEqual([(b.start_frame,b.end_frame) for b in blocks],[(0,1280),(1280,1300)])
        self.assertEqual(sum(len(b.data) for b in blocks),2600)

    def test_cancel_before_playback(self):
        stop=threading.Event();stop.set()
        with open_pcm_wav(self.fixture()) as wav:
            self.assertEqual(list(timed_wav_blocks(wav,stop)),[])

    def test_stereo_and_empty_rejected(self):
        for f in (self.fixture(channels=2), self.fixture(n=0)):
            with self.assertRaises(EngineError), open_pcm_wav(f): pass

    def test_remote_paths_rejected_before_open(self):
        for name in ("https://example.invalid/test.wav", "//server/private/test.wav"):
            with self.assertRaises(EngineError), open_pcm_wav(name): pass
            self.assertEqual(validate({"asr_model":name})["asr_model"],defaults()["asr_model"])

    def test_natural_short_tail_keeps_whole_sentence(self):
        s="次の打ち合わせは木曜日ではなく金曜日の午後三時に変更します"
        self.assertEqual(paragraphs(s,25,True),[(s,True)])
        self.assertGreater(len(paragraphs(s,25,False)),1)

    def test_history_window_does_not_copy_older_rows(self):
        c=CaptionCore("id",interval_ms=0)
        for i in range(260):
            c.feed(str(i),True,i,i+1)
        with patch.object(type(next(iter(c.rows.values()))),"public",autospec=True,side_effect=lambda r:r.ordinal) as f:
            self.assertEqual(c.snapshot(2),[259,260])
            self.assertEqual(f.call_count,2)
            self.assertEqual(c.snapshot(0),[])

    def test_completed_records_are_not_reviewed_again(self):
        c=CaptionCore("id",interval_ms=0)
        for i in range(240):
            c.feed(str(i),True,i,i+1)
            while c.has_pending():
                job=c.next_job(); c.apply(job,"done")
        self.assertFalse(c.has_pending()); self.assertFalse(c._pending)
        self.assertIsNone(c.next_job())
