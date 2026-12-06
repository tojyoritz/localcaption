"""Revision-aware two-pass scheduling. No GUI or inference dependencies."""
from __future__ import annotations

from dataclasses import dataclass
from itertools import islice
import re
import time


def clean_text(text: str) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    # Vosk separates Japanese lexical units with spaces. Preserve English word spaces.
    text = re.sub(r"(?<=[\u3000-\u30ff\u3400-\u9fff]) +| +(?=[\u3000-\u30ff\u3400-\u9fff])", "", text)
    return text


def paragraphs(text: str, target: int = 25, final: bool = False) -> list[tuple[str, bool]]:
    """Stable prefix cuts at punctuation or target. Short utterance tails are allowed."""
    target = max(20, min(30, int(target)))
    result = []
    while text:
        # A sentence terminator ends a thought even before 20 characters.
        marks = [i + 1 for i, c in enumerate(text[:target]) if c in "。！？!?\n"]
        if marks:
            cut = marks[0]
            closed = True
        elif final and target < len(text) <= min(30, target + 6) and not any(c in text for c in "。！？!?\n"):
            # Keep short utterance endings together (e.g. 変更します), instead
            # of translating a stranded suffix as an independent sentence.
            cut, closed = len(text), True
        elif len(text) >= target:
            commas = [i + 1 for i, c in enumerate(text[:target]) if i >= 19 and c in "、，,；;"]
            cut = commas[-1] if commas else target
            closed = True
        else:
            cut, closed = len(text), final
        piece = text[:cut]
        if piece.strip():
            result.append((piece, closed))
        text = text[cut:]
    return result


@dataclass
class Caption:
    id: str
    session_id: str
    ordinal: int
    source: str
    translation: str = ""
    state: str = "draft"
    start_ms: int = 0
    end_ms: int = 0
    revision: int = 1
    active: bool = True
    closed: bool = False
    final: bool = False
    quick_done: int = 0
    review_done: int = 0

    def public(self) -> dict:
        return {k: getattr(self, k) for k in (
            "id", "session_id", "ordinal", "source", "translation",
            "state", "start_ms", "end_ms", "revision", "active"
        )}


@dataclass(frozen=True)
class Job:
    row_id: str
    revision: int
    text: str
    refined: bool


class CaptionCore:
    def __init__(self, session_id: str, target: int = 25, interval_ms: int = 250):
        self.session_id = session_id
        self.target = max(20, min(30, int(target)))
        self.interval = max(0, interval_ms) / 1000
        self.rows: dict[str, Caption] = {}
        self.utterance = 0
        self._keys: list[str] = []
        self._ordinal = 0
        self._last_quick = -float("inf")
        self._foreground_quicks = 0
        self._forced_review_key: str | None = None
        self._dirty: set[str] = set()
        self._pending: dict[str, Caption] = {}
        self._last_text = ""
        self._last_times = (0, 0)

    def _track(self, row: Caption) -> None:
        if row.active and (row.quick_done != row.revision or (row.closed and row.review_done != row.revision)):
            self._pending[row.id] = row
        else:
            self._pending.pop(row.id, None)

    def feed(self, text: str, final: bool, start_ms: int, end_ms: int) -> None:
        text = clean_text(text)
        self._last_text, self._last_times = text, (start_ms, end_ms)
        pieces = paragraphs(text, self.target, final)
        keys = []
        offset = 0
        duration = max(1, end_ms - start_ms)
        for idx, (piece, closed) in enumerate(pieces):
            key = f"{self.session_id}:{self.utterance}:{idx}"
            keys.append(key)
            row = self.rows.get(key)
            if row is None:
                self._ordinal += 1
                row = Caption(key, self.session_id, self._ordinal, piece)
                self.rows[key] = row
            elif row.source != piece or not row.active:
                row.source = piece
                row.revision += 1
                row.translation = ""
                row.state = "draft"
            row.active, row.closed, row.final = True, closed, final
            # Estimated within-utterance timings; native word alignment is not claimed.
            row.start_ms = start_ms + round(duration * offset / max(1, len(text)))
            offset += len(piece)
            row.end_ms = max(row.start_ms + 1, start_ms + round(duration * offset / max(1, len(text))))
            if row.review_done == row.revision and row.state != "error":
                row.state = "final" if final else "reviewed"
            self._track(row)
            self._dirty.add(key)
        for key in set(self._keys) - set(keys):
            row = self.rows[key]
            row.active = False
            row.revision += 1  # Reject in-flight work for a removed hypothesis.
            self._track(row)
            self._dirty.add(key)
        self._keys = keys
        if final:
            self.utterance += 1
            self._keys = []
            self._last_text = ""

    def finish(self) -> None:
        if self._keys:
            self.feed(self._last_text, True, *self._last_times)

    def next_job(self, now: float | None = None) -> Job | None:
        now = time.monotonic() if now is None else now
        # Idle work does not grow with completed session history.
        active = self._pending.values()
        quick = [r for r in active if r.quick_done != r.revision]
        # Do not starve earlier paragraphs when inference takes longer than the
        # draft interval and speech keeps arriving. After two foreground drafts,
        # give the oldest closed paragraph a quick + review pair.
        if self._forced_review_key:
            row = self.rows.get(self._forced_review_key)
            self._forced_review_key = None
            if row and row.active and row.closed and row.quick_done == row.revision and row.review_done != row.revision:
                return Job(row.id, row.revision, row.source, True)
        backlog = [r for r in active if r.closed and r.review_done != r.revision]
        if backlog and self._foreground_quicks >= 2:
            row = backlog[0]
            if row.quick_done == row.revision:
                self._foreground_quicks = 0
                return Job(row.id, row.revision, row.source, True)
            if now - self._last_quick >= self.interval:
                self._last_quick = now
                self._foreground_quicks = 0
                self._forced_review_key = row.id
                return Job(row.id, row.revision, row.source, False)
        if quick and now - self._last_quick >= self.interval:
            # Show the newest speech first. Retired draft versions are never queued.
            row = quick[-1]
            self._last_quick = now
            self._foreground_quicks += 1
            return Job(row.id, row.revision, row.source, False)
        for row in active:
            if row.closed and row.quick_done == row.revision and row.review_done != row.revision:
                self._foreground_quicks = 0
                return Job(row.id, row.revision, row.source, True)
        return None

    def has_pending(self) -> bool:
        return bool(self._pending)

    def apply(self, job: Job, translation: str, error: bool = False) -> bool:
        row = self.rows.get(job.row_id)
        if row is None or not row.active or row.revision != job.revision or row.source != job.text:
            return False
        if not job.refined and row.review_done == row.revision:
            return False
        row.translation = translation.strip()
        if error:
            row.state = "error"
            row.quick_done = row.review_done = row.revision
        elif job.refined:
            row.review_done = row.revision
            row.state = "final" if row.final else "reviewed"
        else:
            row.quick_done = row.revision
            row.state = "draft"
        self._track(row)
        self._dirty.add(row.id)
        return True

    def changes(self) -> list[dict]:
        result = [self.rows[k].public() for k in self._dirty]
        self._dirty.clear()
        return sorted(result, key=lambda r: r["ordinal"])

    def snapshot(self, limit: int = 200) -> list[dict]:
        # Dict insertion order is ordinal order; convert only the visible suffix.
        tail = islice((r for r in reversed(self.rows.values()) if r.active), max(0, limit))
        return [r.public() for r in reversed(list(tail))]
