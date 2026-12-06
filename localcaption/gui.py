"""Native, network-free desktop interface for Local Caption."""

from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, Signal, QObject, QRectF
from PySide6.QtGui import QColor, QCloseEvent, QFont, QFontMetricsF, QIcon
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog,
    QFileDialog, QFormLayout, QFrame, QGridLayout,
    QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMainWindow,
    QPlainTextEdit, QProgressBar, QPushButton,
    QScrollArea, QSizeGrip, QSlider, QSpinBox,
    QTabWidget, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from .config import defaults, load_config, resource_dir, save_config, settings_path, validate
from .service import SubtitleService
from .storage import LogStore


BG = "#0c1421"
PANEL = "#121f30"
TEXT = "#edf3fa"
MUTED = "#96a8bd"
TEAL = "#50dac1"
AMBER = "#f3bd6b"

STYLE = """
QMainWindow, QDialog { background: #0c1421; }
QWidget#settingsContent { background: #0c1421; }
QWidget { color: #edf3fa; font-family: 'Yu Gothic UI', 'Noto Sans CJK JP', 'Segoe UI'; font-size: 13px; }
QLabel { background: transparent; }
QLabel#eyebrow { color: #50dac1; font-size: 11px; font-weight: 700; }
QLabel#title { font-size: 29px; font-weight: 700; }
QLabel#muted { color: #96a8bd; }
QLabel#tag { background: #16332f; color: #71e5cf; padding: 6px 12px; border-radius: 11px; font-size: 11px; font-weight: 700; }
QLabel#section { font-size: 15px; font-weight: 700; }
QFrame#panel { background: #121f30; border: 1px solid #26364b; border-radius: 13px; }
QFrame#stage { background: #152637; border: 1px solid #2c4b5a; border-radius: 13px; }
QPushButton { background: #1c2c40; border: 1px solid #35465b; border-radius: 7px; padding: 9px 14px; font-weight: 600; }
QPushButton:hover { background: #2a3b51; border-color: #668096; }
QPushButton:pressed { background: #34465c; }
QPushButton:disabled { color: #61758b; background: #162234; border-color: #223249; }
QPushButton#primary { color: #062b26; background: #50dac1; border-color: #50dac1; }
QPushButton#primary:hover { background: #7ce6d2; }
QPushButton#primary:disabled { color: #69847f; background: #28453f; border-color: #28453f; }
QPushButton#stop { color: #f0c9c5; border-color: #71504f; }
QLineEdit, QPlainTextEdit, QComboBox, QSpinBox, QDoubleSpinBox { background: #0e1929; border: 1px solid #35465b; border-radius: 6px; padding: 7px; selection-background-color: #2a766d; }
QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus { border-color: #50dac1; }
QLineEdit:disabled, QComboBox:disabled { color: #71849a; }
QComboBox::drop-down { width: 23px; border: none; }
QComboBox QAbstractItemView { background: #162437; selection-background-color: #28564f; }
QTabWidget::pane { border: none; }
QTabBar::tab { color: #96a8bd; padding: 12px 24px; margin-right: 7px; border-bottom: 2px solid transparent; }
QTabBar::tab:selected { color: #50dac1; border-bottom: 2px solid #50dac1; }
QTabBar::tab:hover { color: #edf3fa; }
QTableWidget { background: #111e2e; alternate-background-color: #152333; border: 1px solid #26364b; border-radius: 7px; gridline-color: #253548; selection-background-color: #254b4c; selection-color: #fff; }
QTableWidget::item { padding: 7px; }
QHeaderView::section { background: #19293b; color: #9eb0c4; border: none; border-bottom: 1px solid #304155; padding: 9px; font-size: 11px; }
QProgressBar { background: #26364a; border: none; border-radius: 3px; max-height: 6px; min-height: 6px; }
QProgressBar::chunk { background: #50dac1; border-radius: 3px; }
QCheckBox { spacing: 8px; }
QCheckBox::indicator { width: 16px; height: 16px; border: 1px solid #52677d; border-radius: 4px; background: #122034; }
QCheckBox::indicator:checked { background: #50dac1; border-color: #50dac1; image: none; }
QSlider::groove:horizontal { height: 5px; background: #344457; border-radius: 2px; }
QSlider::sub-page:horizontal { background: #50dac1; border-radius: 2px; }
QSlider::handle:horizontal { background: #edf3fa; width: 15px; margin: -5px 0; border-radius: 7px; }
QScrollArea { border: none; background: transparent; }
QScrollBar:vertical { background: #101c2c; width: 8px; }
QScrollBar::handle:vertical { background: #3a4e64; border-radius: 4px; min-height: 30px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0px; }
QToolTip { background: #263a50; border: 1px solid #587085; color: #edf3fa; padding: 5px; }
"""


def label(text: str, kind: str | None = None, wrap: bool = False) -> QLabel:
    widget = QLabel(text)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    if kind:
        widget.setObjectName(kind)
    widget.setWordWrap(wrap)
    return widget


def panel(kind: str = "panel") -> QFrame:
    frame = QFrame()
    frame.setObjectName(kind)
    return frame


def table(headers: list[str]) -> QTableWidget:
    widget = QTableWidget(0, len(headers))
    widget.setHorizontalHeaderLabels(headers)
    widget.verticalHeader().hide()
    widget.setAlternatingRowColors(True)
    widget.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
    widget.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
    widget.setWordWrap(True)
    widget.setShowGrid(False)
    widget.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
    return widget


def state_name(state: str) -> str:
    return {"draft": "速報 / Draft", "reviewed": "見直し済 / Revised", "final": "確定 / Final", "error": "エラー / Error"}.get(state, state)


def timecode(value: object) -> str:
    try:
        seconds = max(0, int(value or 0)) // 1000
        return f"{seconds // 60:02d}:{seconds % 60:02d}"
    except (ValueError, TypeError):
        return "00:00"


class Bridge(QObject):
    updated = Signal(dict)
    status = Signal(str)
    level = Signal(float)
    error = Signal(str)


class SubtitleOverlay(QWidget):
    hidden = Signal()

    def __init__(self, config: dict):
        super().__init__(None)
        self.setWindowTitle("Local Caption — 字幕")
        self.setWindowFlags(Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setMinimumSize(460, 170)
        self.resize(940, 290)
        self._drag = None
        self._config = config
        root = QVBoxLayout(self)
        root.setContentsMargins(1, 1, 1, 1)
        self.body = QFrame()
        self.body.setStyleSheet("QFrame { background: #101c2b; border: 1px solid #456170; border-radius: 13px; } QLabel { background: transparent; border: none; }")
        root.addWidget(self.body)
        layout = QVBoxLayout(self.body)
        layout.setContentsMargins(24, 13, 20, 10)
        top = QHBoxLayout()
        self.caption = label("LOCAL CAPTION  /  JA → EN", "eyebrow")
        self.caption.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        top.addWidget(self.caption)
        top.addStretch()
        self.state = label("待機中", "muted")
        self.state.setStyleSheet("color: #96a8bd; font-size: 11px;")
        top.addWidget(self.state)
        close = QPushButton("×")
        close.setToolTip("字幕ウィンドウを隠す")
        close.setFixedSize(26, 25)
        close.setStyleSheet("QPushButton { padding: 0; background: transparent; border: none; color: #96a8bd; font-size: 20px; }")
        close.clicked.connect(self.close)
        top.addWidget(close)
        layout.addLayout(top)
        self.previous = label("", wrap=True)
        self.previous.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.previous.hide()
        layout.addWidget(self.previous)
        self.japanese = label("マイクを開始すると、ここに字幕が表示されます。", wrap=True)
        self.english = label("Ready when you are.", wrap=True)
        self.japanese.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.english.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        layout.addWidget(self.japanese)
        layout.addWidget(self.english, 1)
        lower = QHBoxLayout()
        self.hint = label("ドラッグで移動  ·  右下でサイズ変更", "muted")
        self.hint.setStyleSheet("font-size: 10px; color: #71879e;")
        self.hint.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        lower.addWidget(self.hint)
        lower.addStretch()
        lower.addWidget(QSizeGrip(self))
        layout.addLayout(lower)
        self.apply_config(config)

    def apply_config(self, config: dict):
        self._config = config
        self.japanese.setVisible(bool(config.get("show_japanese", True)))
        opacity = float(config.get("overlay_opacity", 92)) / 100
        self.setWindowOpacity(max(0.30, min(1.0, opacity)))
        self.fit_text()

    def update_rows(self, rows: list[dict], demo: bool = False):
        if not rows:
            self.previous.clear()
            self.previous.hide()
            self.japanese.setText("音声を待っています…")
            self.english.setText("Listening…")
            self.state.setText("デモ · 待機中" if demo else "待機中")
            self.fit_text()
            return
        row = rows[-1]
        prior = rows[-2] if len(rows) > 1 else None
        self.previous.setText(prior.get("translation", "") if prior else "")
        self.previous.setVisible(bool(self.previous.text()))
        self.japanese.setText(row.get("source", ""))
        self.english.setText(row.get("translation", "") or "翻訳しています…")
        state = row.get("state", "draft")
        self.state.setText(("デモ  ·  " if demo else "") + state_name(state))
        color = AMBER if state == "draft" else ("#f0a39e" if state == "error" else TEAL)
        self.state.setStyleSheet(f"color: {color}; font-size: 12px;")
        self.fit_text()

    def fit_text(self):
        if not hasattr(self, "english"):
            return
        maximum = int(self._config.get("font_size", 32))
        width = max(250, self.width() - 50)
        available = max(65, self.height() - 91)
        size = maximum
        def measured(text, pixels, bold=False):
            if not text:
                return 0
            font = QFont(self.english.font())
            font.setPixelSize(pixels)
            font.setBold(bold)
            rect = QFontMetricsF(font).boundingRect(QRectF(0, 0, width, 100000), int(Qt.TextFlag.TextWordWrap), text)
            return rect.height() + 8
        while size > 13:
            required = measured(self.english.text(), size, True)
            required += measured(self.previous.text(), max(12, int(size * .77)))
            if self._config.get("show_japanese", True):
                required += measured(self.japanese.text(), max(12, int(size * .60)))
            if required <= available:
                break
            size -= 1
        self.english.setStyleSheet(f"font-size: {size}px; font-weight: 600; color: #f4f7fb;")
        self.previous.setStyleSheet(f"font-size: {max(12, int(size * .77))}px; color: #a9c5d1; padding-bottom: 3px;")
        self.japanese.setStyleSheet(f"font-size: {max(12, int(size * .60))}px; color: #b4c4d4;")

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit_text()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event):
        if self._drag is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag)
            event.accept()

    def mouseReleaseEvent(self, event):
        self._drag = None

    def closeEvent(self, event):
        self.hide()
        self.hidden.emit()
        event.ignore()


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.config = load_config()
        self.store = LogStore()
        self.service: SubtitleService | None = None
        self._snapshot: dict = {}
        self._closing = False
        self._closed = False
        self._mode = ""
        self._last_error = ""
        self._was_running = False
        self.setWindowTitle("Local Caption | 日本語から英語へ、ローカル字幕")
        self.resize(1180, 850)
        self.setMinimumSize(930, 700)
        self.bridge = Bridge(self)
        self.bridge.updated.connect(self.on_update)
        self.bridge.status.connect(self.set_status)
        self.bridge.level.connect(self.on_level)
        self.bridge.error.connect(self.on_error)
        self.overlay = SubtitleOverlay(self.config)
        self.overlay.hidden.connect(self._overlay_hidden)
        self._build()
        self.refresh_devices()
        self.refresh_sessions()
        self.poll = QTimer(self)
        self.poll.timeout.connect(self.poll_service)
        self.poll.start(180)

    def _build(self):
        base = QWidget()
        self.setCentralWidget(base)
        root = QVBoxLayout(base)
        root.setContentsMargins(27, 23, 27, 15)
        root.setSpacing(16)
        header = QHBoxLayout()
        titles = QVBoxLayout()
        titles.setSpacing(3)
        titles.addWidget(label("ON-DEVICE CAPTIONS  /  JAPANESE → ENGLISH", "eyebrow"))
        titles.addWidget(label("Local Caption", "title"))
        titles.addWidget(label("日本語を聞きながら、英語を表示。まとまった文で訳を更新。", "muted"))
        header.addLayout(titles)
        header.addStretch()
        badge = label("●  OFFLINE  /  完全ローカル", "tag")
        badge.setToolTip("音声認識・翻訳・履歴保存はこの PC 内で処理します。")
        header.addWidget(badge, 0, Qt.AlignmentFlag.AlignTop)
        help_button = QPushButton("使い方・ライセンス")
        help_button.clicked.connect(self.show_help)
        header.addWidget(help_button, 0, Qt.AlignmentFlag.AlignTop)
        root.addLayout(header)

        controls = panel()
        grid = QGridLayout(controls)
        grid.setContentsMargins(17, 15, 17, 14)
        grid.setHorizontalSpacing(10)
        grid.addWidget(label("入力マイク", "muted"), 0, 0)
        self.devices = QComboBox()
        self.devices.setMinimumWidth(240)
        grid.addWidget(self.devices, 1, 0)
        self.refresh_button = QPushButton("更新")
        self.refresh_button.setToolTip("接続されたマイクを読み直す")
        self.refresh_button.clicked.connect(self.refresh_devices)
        grid.addWidget(self.refresh_button, 1, 1)
        self.start_button = QPushButton("●  マイク開始")
        self.start_button.setObjectName("primary")
        self.start_button.clicked.connect(lambda: self.start_mode("microphone"))
        grid.addWidget(self.start_button, 1, 2)
        self.stop_button = QPushButton("■  停止")
        self.stop_button.setObjectName("stop")
        self.stop_button.setEnabled(False)
        self.stop_button.clicked.connect(self.stop)
        grid.addWidget(self.stop_button, 1, 3)
        self.demo_button = QPushButton("表示例")
        self.demo_button.clicked.connect(lambda: self.start_mode("demo"))
        self.wav_button = QPushButton("WAV を開く")
        self.wav_button.setToolTip("手元の WAV をこの PC だけで日本語認識し、英語に翻訳します（PCM16・モノラル）。")
        self.wav_button.clicked.connect(self.pick_wav)
        grid.addWidget(self.wav_button, 1, 4)
        self.demo_button.setToolTip("固定文の表示例です。認識と翻訳は行いません。")
        self.overlay_check = QCheckBox("字幕ウィンドウ")
        self.overlay_check.setChecked(False)
        self.overlay_check.toggled.connect(self.toggle_overlay)
        grid.addWidget(self.overlay_check, 1, 5)
        self.meter = QProgressBar()
        self.meter.setRange(0, 100)
        self.meter.setTextVisible(False)
        grid.addWidget(self.meter, 2, 0, 1, 2)
        self.status_label = label("待機中  ·  入力マイクを選び、「マイク開始」を押してください。", "muted")
        self.status_label.setWordWrap(True)
        grid.addWidget(self.status_label, 2, 2, 1, 4)
        grid.setColumnStretch(0, 1)
        root.addWidget(controls)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._live_tab(), "ライブ字幕")
        self.tabs.addTab(self._log_tab(), "ログ")
        self.tabs.addTab(self._settings_tab(), "設定")
        self.tabs.currentChanged.connect(lambda index: self.refresh_sessions() if index == 1 else None)
        root.addWidget(self.tabs, 1)
        footer = QHBoxLayout()
        footer.addWidget(label("JA → EN", "eyebrow"))
        footer.addWidget(label("音声は送信されません  ·  履歴はこの PC に保存", "muted"))
        footer.addStretch()
        self.footer_state = label("READY", "eyebrow")
        footer.addWidget(self.footer_state)
        root.addLayout(footer)

    def _live_tab(self):
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(0, 15, 0, 0)
        layout.setSpacing(13)
        stage = panel("stage")
        content = QVBoxLayout(stage)
        content.setContentsMargins(23, 17, 23, 20)
        top = QHBoxLayout()
        top.addWidget(label("LIVE CAPTION  /  現在の字幕", "section"))
        top.addStretch()
        self.live_state = label("待機中", "tag")
        top.addWidget(self.live_state)
        content.addLayout(top)
        self.live_ja = label("日本語の音声が、ここに文字として表示されます。", wrap=True)
        self.live_ja.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.live_ja.setStyleSheet("font-size: 17px; color: #b7c8d8; padding-top: 5px;")
        content.addWidget(self.live_ja)
        self.live_en = label("Your words, translated as you speak.", wrap=True)
        self.live_en.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.live_en.setStyleSheet("font-size: 27px; font-weight: 600; padding: 3px 0 8px 0;")
        content.addWidget(self.live_en, 1)
        self.revision_label = label("速報を表示 → 約 25 文字で見直し → 同じ字幕を上書き", "muted")
        content.addWidget(self.revision_label)
        stage.setMinimumHeight(190)
        layout.addWidget(stage)
        history_header = QHBoxLayout()
        history_header.addWidget(label("このセッション", "section"))
        history_header.addStretch()
        self.row_count = label("0 件", "muted")
        history_header.addWidget(self.row_count)
        history_header.addWidget(label("速報  /  見直し済  /  確定", "muted"))
        layout.addLayout(history_header)
        self.live_table = table(["時間", "日本語", "英語", "状態"])
        self.live_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        self.live_table.setColumnWidth(0, 66)
        self.live_table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        self.live_table.setColumnWidth(3, 134)
        self.live_table.setMinimumHeight(125)
        layout.addWidget(self.live_table, 1)
        text_row = QHBoxLayout()
        self.text_start_button = QPushButton("文字入力で起動")
        self.text_start_button.setToolTip("マイクを使わず、ローカル翻訳モデルで入力文をテストします。")
        self.text_start_button.clicked.connect(lambda: self.start_mode("text"))
        text_row.addWidget(self.demo_button)
        text_row.addWidget(self.text_start_button)
        self.text_input = QLineEdit()
        self.text_input.setPlaceholderText("文字入力モードで日本語を入力して Enter（実際の翻訳モデルを使用）")
        self.text_input.setEnabled(False)
        self.text_input.returnPressed.connect(self.submit_text)
        text_row.addWidget(self.text_input, 1)
        self.send_button = QPushButton("翻訳")
        self.send_button.setEnabled(False)
        self.send_button.clicked.connect(self.submit_text)
        text_row.addWidget(self.send_button)
        layout.addLayout(text_row)
        return widget

    def _log_tab(self):
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(0, 16, 0, 0)
        top = QHBoxLayout()
        top.addWidget(label("セッション", "muted"))
        self.sessions = QComboBox()
        self.sessions.setMinimumWidth(290)
        self.sessions.currentIndexChanged.connect(self.load_log)
        top.addWidget(self.sessions, 1)
        refresh = QPushButton("再読み込み")
        refresh.clicked.connect(self.refresh_sessions)
        top.addWidget(refresh)
        self.search = QLineEdit()
        self.search.setPlaceholderText("日本語・英語を検索")
        self.search.textChanged.connect(self.load_log)
        top.addWidget(self.search, 1)
        layout.addLayout(top)
        self.log_table = table(["時間", "日本語", "英語", "状態", "更新"])
        for column, width in [(0, 70), (3, 90), (4, 56)]:
            self.log_table.horizontalHeader().setSectionResizeMode(column, QHeaderView.ResizeMode.Fixed)
            self.log_table.setColumnWidth(column, width)
        self.log_table.cellDoubleClicked.connect(self.show_revisions)
        layout.addWidget(self.log_table, 1)
        bottom = QHBoxLayout()
        self.log_count = label("保存されたセッションはありません。", "muted")
        bottom.addWidget(self.log_count, 1)
        for format_name in ("csv", "json", "srt"):
            button = QPushButton(format_name.upper() + " 出力")
            button.clicked.connect(lambda _checked=False, fmt=format_name: self.export_log(fmt))
            bottom.addWidget(button)
        layout.addLayout(bottom)
        layout.addWidget(label("行をダブルクリックすると、速報から確定までの書き換え履歴を確認できます。", "muted"))
        location = label(f"保存先: {self.store.path}", "muted", True)
        location.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(location)
        return widget

    def _settings_tab(self):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        widget = QWidget()
        widget.setObjectName("settingsContent")
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(0, 16, 0, 3)
        layout.setSpacing(14)
        models = panel()
        ml = QVBoxLayout(models)
        ml.setContentsMargins(19, 16, 19, 17)
        ml.addWidget(label("音声認識・翻訳モデル", "section"))
        ml.addWidget(label("モデルは同梱済み。マイクを選ぶだけで、日本語の音声認識と英訳を PC 内で実行します。", "muted", True))
        model_defaults = defaults()
        self.asr_path = QLineEdit("" if self.config.get("asr_model") == model_defaults["asr_model"] else str(self.config.get("asr_model", "")))
        self.translation_path = QLineEdit("" if self.config.get("translation_model") == model_defaults["translation_model"] else str(self.config.get("translation_model", "")))
        self.asr_path.setPlaceholderText("空欄で同梱の日本語音声認識モデルを使用")
        self.translation_path.setPlaceholderText("空欄で同梱の日本語 → 英語モデルを使用")
        advanced_button = QPushButton("詳細設定: 別のローカルモデルを使う")
        advanced_button.setCheckable(True)
        advanced = QWidget()
        form = QFormLayout()
        form.setContentsMargins(0, 4, 0, 0)
        form.setHorizontalSpacing(24)
        for name, field in (("音声認識", self.asr_path), ("翻訳", self.translation_path)):
            row = QHBoxLayout()
            row.addWidget(field, 1)
            button = QPushButton("参照…")
            button.clicked.connect(lambda _checked=False, target=field: self.pick_folder(target))
            row.addWidget(button)
            form.addRow(name, row)
        reset = QPushButton("同梱モデルに戻す")
        reset.clicked.connect(lambda: (self.asr_path.clear(), self.translation_path.clear()))
        form.addRow("", reset)
        form.addRow("", label("任意の設定です。指定する場合は互換形式のモデルを使用してください。", "muted", True))
        advanced.setLayout(form)
        has_override = bool(self.asr_path.text() or self.translation_path.text())
        advanced_button.setChecked(has_override)
        advanced.setVisible(has_override)
        advanced_button.toggled.connect(advanced.setVisible)
        ml.addWidget(advanced_button)
        ml.addWidget(advanced)
        layout.addWidget(models)
        middle = QHBoxLayout()
        processing = panel()
        pl = QVBoxLayout(processing)
        pl.setContentsMargins(19, 16, 19, 17)
        pl.addWidget(label("翻訳のタイミング", "section"))
        pf = QFormLayout()
        self.paragraph = QSpinBox()
        self.paragraph.setRange(20, 30)
        self.paragraph.setSuffix(" 文字")
        self.paragraph.setValue(int(self.config.get("paragraph_chars", 25)))
        self.interval = QSpinBox()
        self.interval.setRange(100, 1000)
        self.interval.setSingleStep(50)
        self.interval.setSuffix(" ms")
        self.interval.setValue(int(self.config.get("draft_interval_ms", 250)))
        self.threads = QSpinBox()
        self.threads.setRange(1, 32)
        self.threads.setValue(int(self.config.get("cpu_threads", 4)))
        pf.addRow("見直しの目安", self.paragraph)
        pf.addRow("速報の最短更新間隔", self.interval)
        pf.addRow("CPU スレッド数", self.threads)
        pl.addLayout(pf)
        pl.addWidget(label("実際の遅延は PC とモデルに依存します。設定変更は次の起動から反映されます。", "muted", True))
        pl.addStretch()
        middle.addWidget(processing, 1)
        appearance = panel()
        al = QVBoxLayout(appearance)
        al.setContentsMargins(19, 16, 19, 17)
        al.addWidget(label("字幕ウィンドウ", "section"))
        af = QFormLayout()
        self.font_size = QSpinBox()
        self.font_size.setRange(16, 80)
        self.font_size.setSuffix(" px")
        self.font_size.setValue(int(self.config.get("font_size", 29)))
        self.opacity = QSlider(Qt.Orientation.Horizontal)
        self.opacity.setRange(30, 100)
        self.opacity.setValue(int(self.config.get("overlay_opacity", 92)))
        self.opacity_value = label(str(self.opacity.value()) + "%", "muted")
        opacity_row = QHBoxLayout()
        opacity_row.addWidget(self.opacity, 1)
        opacity_row.addWidget(self.opacity_value)
        self.show_ja = QCheckBox("英語の上に日本語も表示")
        self.show_ja.setChecked(bool(self.config.get("show_japanese", True)))
        af.addRow("英語の文字サイズ", self.font_size)
        af.addRow("不透明度", opacity_row)
        af.addRow("", self.show_ja)
        al.addLayout(af)
        al.addWidget(label("直近 2 段落を最前面に表示します。ドラッグで移動できます。長文は枠内に収まるよう文字サイズを調整します。", "muted", True))
        al.addStretch()
        middle.addWidget(appearance, 1)
        layout.addLayout(middle)
        self.font_size.valueChanged.connect(self.apply_appearance)
        self.opacity.valueChanged.connect(self.apply_appearance)
        self.show_ja.toggled.connect(self.apply_appearance)
        bottom = QHBoxLayout()
        self.saved_label = label("EXE と同じフォルダーに LocalCaption.settings.json / LocalCaption.logs.sqlite3 を保存します。", "muted", True)
        bottom.addWidget(self.saved_label, 1)
        save = QPushButton("設定を保存")
        save.setObjectName("primary")
        save.clicked.connect(self.save_settings)
        bottom.addWidget(save)
        layout.addLayout(bottom)
        layout.addStretch()
        scroll.setWidget(widget)
        return scroll

    def pick_folder(self, field: QLineEdit):
        folder = QFileDialog.getExistingDirectory(self, "モデルのフォルダーを選択", field.text() or str(Path.home()))
        if folder:
            field.setText(folder)

    def read_settings(self) -> dict:
        updated = dict(self.config)
        updated.update({
            "asr_model": self.asr_path.text().strip(),
            "translation_model": self.translation_path.text().strip(),
            "paragraph_chars": self.paragraph.value(),
            "draft_interval_ms": self.interval.value(),
            "cpu_threads": self.threads.value(),
            "font_size": self.font_size.value(),
            "overlay_opacity": self.opacity.value(),
            "show_japanese": self.show_ja.isChecked(),
        })
        return validate(updated)

    def show_help(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("Local Caption — 使い方・ライセンス")
        dialog.resize(820, 590)
        layout = QVBoxLayout(dialog)
        tabs = QTabWidget()
        instructions = QPlainTextEdit()
        instructions.setReadOnly(True)
        instructions.setPlainText(
            "Local Caption | 日本語 → 英語のローカル字幕\n\n"
            "1. ローカルのモデルと依存パッケージを準備し、start.bat で起動します。\n"
            "2. 「マイク開始」または「WAV を開く」で音声を入力します。\n"
            "3. 日本語で話すと、英語の速報字幕が表示されます。約 25 文字で見直して上書きします。\n"
            "4. 字幕ウィンドウはドラッグで移動、右下でサイズ変更できます。\n"
            "5. 「停止」を押すと残りの字幕を確定し、ログを保存します。\n\n"
            "実行時の API キー・ネット接続は不要です。\n"
            "履歴・修正前の字幕は暗号化されていない SQLite ファイルに保存されます。\n"
            "履歴の保存先には公開・同期フォルダーを指定しないでください。\n\n"
            "ログ: 「ログ」タブで閲覧・検索、行をダブルクリックして修正履歴を確認できます。\n"
            "CSV / JSON / SRT で書き出せます。録音ファイルは保存しません。\n"
            f"ログ保存先: {self.store.path}\n"
            f"設定保存先: {settings_path()}\n\n"
            "マイクが見つからないとき: Windows の入力デバイスとデスクトップアプリの\n"
            "マイク利用許可を確認し、「更新」を押してください。\n\n"
            "実際の遅延は PC の性能によって変わります。途中の訳は文脈によって変わります。\n"
            "「デモを見る」は固定文章の表示確認です。実音声の認識精度を示すものではありません。"
        )
        tabs.addTab(instructions, "使い方")
        licenses_widget = QWidget()
        ll = QVBoxLayout(licenses_widget)
        ll.setContentsMargins(0, 12, 0, 0)
        ll.addWidget(label("同梱ライブラリ・モデルのライセンスと出典", "section"))
        license_choice = QComboBox()
        license_text = QPlainTextEdit()
        license_text.setReadOnly(True)
        license_files = [resource_dir() / "THIRD_PARTY.md"]
        license_root = resource_dir() / "licenses"
        if license_root.is_dir():
            license_files.extend(sorted(p for p in license_root.rglob("*") if p.is_file()))
        license_files = [p for p in license_files if p.is_file()]
        for path in license_files:
            license_choice.addItem(str(path.relative_to(resource_dir())).replace("\\", "/"), str(path))
        def show_license(_index=0):
            path = license_choice.currentData()
            if not path:
                license_text.setPlainText("ライセンス文書が見つかりません。配布パッケージを確認してください。")
                return
            try:
                license_text.setPlainText(Path(path).read_text(encoding="utf-8", errors="replace"))
            except OSError as exc:
                license_text.setPlainText(f"文書を開けません: {exc}")
        license_choice.currentIndexChanged.connect(show_license)
        ll.addWidget(license_choice)
        ll.addWidget(license_text, 1)
        show_license()
        tabs.addTab(licenses_widget, "ライセンス")
        layout.addWidget(tabs, 1)
        close = QPushButton("閉じる")
        close.clicked.connect(dialog.accept)
        layout.addWidget(close, 0, Qt.AlignmentFlag.AlignRight)
        dialog.exec()

    def save_settings(self):
        try:
            self.config = self.read_settings()
            save_config(self.config)
            self.overlay.apply_config(self.config)
            self.saved_label.setText("設定を保存しました。処理の設定は次の起動から反映されます。")
        except Exception as exc:
            self.on_error(f"設定を保存できませんでした: {exc}")

    def apply_appearance(self, *_):
        self.opacity_value.setText(f"{self.opacity.value()}%")
        self.overlay.apply_config(self.read_settings())

    def refresh_devices(self):
        previous = self.devices.currentData()
        self.devices.clear()
        self.devices.addItem("システム既定のマイク", None)
        try:
            from .engines import enumerate_devices
            for device in enumerate_devices():
                self.devices.addItem(device["name"], device["index"])
            selected = self.devices.findData(previous)
            if selected >= 0:
                self.devices.setCurrentIndex(selected)
        except Exception as exc:
            self.set_status(f"マイク一覧を取得できません: {exc}")

    def pick_wav(self):
        filename, _ = QFileDialog.getOpenFileName(self, "日本語音声を開く", "", "PCM WAV (*.wav)")
        if filename:
            self.start_mode("wav", filename)

    def start_mode(self, mode: str, wav_file=None):
        if self.service is not None and self.service.is_running:
            return
        self.config = self.read_settings()
        try:
            save_config(self.config)
        except Exception as exc:
            self.on_error(f"設定を保存できませんでした: {exc}")
            return
        self._mode = mode
        self._last_error = ""
        self.status_label.setStyleSheet("")
        self._snapshot = {}
        self.live_table.setRowCount(0)
        self.row_count.setText("0 件")
        self.service = SubtitleService(
            self.config,
            on_update=self.bridge.updated.emit,
            on_status=self.bridge.status.emit,
            on_level=self.bridge.level.emit,
            on_error=self.bridge.error.emit,
        )
        self.set_status("デモを開始しています…" if mode == "demo" else "ローカルモデルを読み込んでいます…")
        try:
            if mode == "demo":
                self.service.start_demo()
                self.footer_state.setText("DEMO · 固定文章")
            else:
                self.service.start(device=self.devices.currentData(), text_only=mode == "text", wav_file=wav_file)
                self.footer_state.setText("WAV · FILE INPUT" if mode == "wav" else "TEXT INPUT" if mode == "text" else "LISTENING")
            self.overlay_check.setChecked(True)
            self.tabs.setCurrentIndex(0)
            self.poll_service()
        except Exception as exc:
            self.on_error(str(exc))
            self.poll_service()

    def stop(self):
        if self.service is not None:
            self.stop_button.setEnabled(False)
            self.set_status("停止しています。残りの文を確定しています…")
            self.service.stop()

    def submit_text(self):
        text = self.text_input.text().strip()
        if text and self.service is not None and self.service.is_running and self._mode == "text":
            self.service.submit_text(text, final=True)
            self.text_input.clear()

    def set_status(self, message: str):
        if self._last_error and not self._closing and (message.startswith("停止") or message.startswith("デモ終了")):
            self.status_label.setText("停止  ·  " + self._last_error)
            return
        self.status_label.setText(message)

    def on_level(self, level: float):
        self.meter.setValue(int(max(0.0, min(1.0, level)) * 100))

    def on_error(self, message: str):
        self._last_error = message
        self.status_label.setText("エラー  ·  " + message)
        self.status_label.setStyleSheet("color: #f0a39e;")
        self.footer_state.setText("ERROR")

    def poll_service(self):
        running = bool(self.service is not None and self.service.is_running)
        if self._was_running and not running:
            self.refresh_sessions()
        self._was_running = running
        for button in (self.start_button, self.demo_button, self.wav_button, self.text_start_button, self.refresh_button):
            button.setEnabled(not running and not self._closing)
        self.stop_button.setEnabled(running and not self._closing)
        self.devices.setEnabled(not running)
        self.text_input.setEnabled(running and self._mode == "text")
        self.send_button.setEnabled(running and self._mode == "text")
        if not running:
            self.meter.setValue(0)
        if self._closing and not running:
            self._closed = True
            self.overlay.hide()
            self.poll.stop()
            self.store.close()
            self.close()
            QApplication.instance().quit()

    def on_update(self, snapshot: dict):
        self._snapshot = snapshot
        if not self._last_error:
            self.status_label.setStyleSheet("")
        rows = snapshot.get("rows", [])
        self.row_count.setText(f"{len(rows)} 件" + (" · 最新 200 件を表示" if len(rows) == 200 else ""))
        if rows:
            latest = rows[-1]
            self.live_ja.setText(latest.get("source", ""))
            self.live_en.setText(latest.get("translation", "") or "翻訳しています…")
            state = latest.get("state", "draft")
            self.live_state.setText(("デモ · " if self._mode == "demo" else "") + state_name(state))
            color = AMBER if state == "draft" else ("#f0a39e" if state == "error" else TEAL)
            self.live_state.setStyleSheet(f"color: {color}; background: #233548; padding: 6px 12px; border-radius: 10px;")
            self.revision_label.setText(f"{timecode(latest.get('start_ms'))}  ·  更新 {latest.get('revision', 0)}  ·  " + ("固定文章による表示デモ" if self._mode == "demo" else "文がまとまると、この字幕を見直して上書きします。"))
        else:
            self.live_ja.setText("音声を待っています…")
            self.live_en.setText("Listening…")
            self.live_state.setText("デモ · 待機中" if self._mode == "demo" else "待機中")
            self.revision_label.setText("速報を表示 → 約 25 文字で見直し → 同じ字幕を上書き")
        self.overlay.update_rows(rows[-2:], self._mode == "demo")
        self.populate_rows(self.live_table, rows[-200:], log=False)
        if snapshot.get("running") is False:
            self.refresh_sessions()
            if self.footer_state.text() != "ERROR":
                self.footer_state.setText("STOPPED" + (" · DEMO" if self._mode == "demo" else ""))

    def populate_rows(self, widget: QTableWidget, rows: list[dict], log: bool):
        scrollbar = widget.verticalScrollBar()
        old_position = scrollbar.value()
        at_bottom = scrollbar.maximum() - old_position < 8
        widget.setUpdatesEnabled(False)
        widget.setRowCount(len(rows))
        for index, row in enumerate(rows):
            state = row.get("state", "draft")
            values = [timecode(row.get("start_ms")), row.get("source", ""), row.get("translation", ""), state_name(state)]
            if log:
                values.append(str(row.get("revision", 0)))
            changed = False
            for column, value in enumerate(values):
                item = widget.item(index, column)
                if item is None:
                    item = QTableWidgetItem()
                    widget.setItem(index, column, item)
                    changed = True
                value = str(value or "")
                if item.text() != value:
                    item.setText(value)
                    changed = True
                if column == 0 and item.data(Qt.ItemDataRole.UserRole) != row.get("id"):
                    item.setData(Qt.ItemDataRole.UserRole, row.get("id"))
                    item.setForeground(QColor(MUTED))
                if column == 3:
                    item.setForeground(QColor(AMBER if state == "draft" else "#f0a39e" if state == "error" else TEAL))
            if changed:
                widget.resizeRowToContents(index)
                widget.setRowHeight(index, max(48, widget.rowHeight(index)))
        widget.setUpdatesEnabled(True)
        if at_bottom and not log:
            widget.scrollToBottom()
        else:
            scrollbar.setValue(old_position)

    def refresh_sessions(self):
        previous = self.sessions.currentData()
        try:
            sessions = self.store.sessions()
            self.sessions.blockSignals(True)
            self.sessions.clear()
            for session in sessions:
                raw_stamp = str(session.get("started_at", ""))
                try:
                    stamp = datetime.fromisoformat(raw_stamp).astimezone().strftime("%Y-%m-%d %H:%M:%S")
                except ValueError:
                    stamp = raw_stamp[:19].replace("T", " ")
                mode = {"demo": "表示例", "text": "文字入力", "microphone": "マイク", "wav": "WAV 入力"}.get(session.get("mode"), "")
                name = stamp + ("  ·  " + mode if mode else "") + ("  ·  進行中" if not session.get("ended_at") else "")
                self.sessions.addItem(name, session["id"])
            index = self.sessions.findData(previous)
            self.sessions.setCurrentIndex(index if index >= 0 else 0)
            self.sessions.blockSignals(False)
            self.load_log()
        except Exception as exc:
            self.sessions.blockSignals(False)
            self.log_count.setText(f"履歴を読めません: {exc}")

    def load_log(self, *_):
        session_id = self.sessions.currentData()
        if session_id is None:
            self.log_table.setRowCount(0)
            self.log_count.setText("保存されたセッションはありません。")
            return
        try:
            rows = self.store.rows(session_id, search=self.search.text().strip())
            self.populate_rows(self.log_table, rows, log=True)
            self.log_count.setText(f"{len(rows)} 件  ·  ダブルクリックで更新履歴")
        except Exception as exc:
            self.log_count.setText(f"履歴を読めません: {exc}")

    def show_revisions(self, row: int, _column: int):
        item = self.log_table.item(row, 0)
        if item is None:
            return
        try:
            revisions = self.store.revisions(item.data(Qt.ItemDataRole.UserRole))
        except Exception as exc:
            self.on_error(f"更新履歴を読めません: {exc}")
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("字幕の書き換え履歴")
        dialog.resize(880, 520)
        layout = QVBoxLayout(dialog)
        layout.addWidget(label("速報から確定まで", "section"))
        layout.addWidget(label("同じ字幕が、どのように書き換わったかを確認できます。", "muted"))
        revisions_table = table(["更新", "日本語", "英語", "状態"])
        revisions_table.setRowCount(len(revisions))
        for index, revision in enumerate(revisions):
            values = [str(revision.get("revision", index + 1)), revision.get("source", ""), revision.get("translation", ""), state_name(revision.get("state", ""))]
            for column, value in enumerate(values):
                revisions_table.setItem(index, column, QTableWidgetItem(str(value or "")))
        revisions_table.resizeRowsToContents()
        layout.addWidget(revisions_table, 1)
        close = QPushButton("閉じる")
        close.clicked.connect(dialog.accept)
        layout.addWidget(close, 0, Qt.AlignmentFlag.AlignRight)
        dialog.exec()

    def export_log(self, format_name: str):
        session_id = self.sessions.currentData()
        if session_id is None:
            self.log_count.setText("出力するセッションを選択してください。")
            return
        filename, _ = QFileDialog.getSaveFileName(self, "字幕ログを保存", f"local-caption-{str(session_id)[:8]}.{format_name}", f"{format_name.upper()} (*.{format_name})")
        if not filename:
            return
        if not filename.lower().endswith("." + format_name):
            filename += "." + format_name
        try:
            self.store.export(session_id, filename, format_name)
            self.log_count.setText(f"保存しました: {Path(filename).name}")
        except Exception as exc:
            self.log_count.setText(f"出力できません: {exc}")

    def toggle_overlay(self, show: bool):
        if show:
            self.overlay.apply_config(self.read_settings())
            if not self.overlay.isVisible():
                screen = self.screen().availableGeometry()
                self.overlay.move(screen.x() + (screen.width() - self.overlay.width()) // 2,
                                  screen.y() + screen.height() - self.overlay.height() - 55)
            self.overlay.show()
            self.overlay.raise_()
        else:
            self.overlay.hide()

    def _overlay_hidden(self):
        self.overlay_check.blockSignals(True)
        self.overlay_check.setChecked(False)
        self.overlay_check.blockSignals(False)

    def closeEvent(self, event: QCloseEvent):
        if self._closed:
            event.accept()
            return
        event.ignore()
        if not self._closing:
            self._closing = True
            try:
                save_config(self.read_settings())
            except Exception:
                pass
            self.set_status("終了しています。残りの字幕とログを保存しています…")
            if self.service is not None:
                self.service.stop()
        self.poll_service()


def run(demo: bool = False, screenshot: str | None = None, wav_file=None) -> int:
    """Start desktop UI; an optional screenshot run shuts down automatically."""
    app = QApplication.instance() or QApplication(sys.argv[:1])
    app.setApplicationName("Local Caption")
    app.setOrganizationName("LocalCaption")
    icon = resource_dir() / "assets" / "LocalCaption.ico"
    if icon.is_file():
        app.setWindowIcon(QIcon(str(icon)))
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    window = MainWindow()
    window.show()
    if demo:
        QTimer.singleShot(180, lambda: window.start_mode("demo"))
    if wav_file:
        QTimer.singleShot(180, lambda: window.start_mode("wav", wav_file))
    if screenshot:
        def capture():
            target = Path(screenshot)
            target.parent.mkdir(parents=True, exist_ok=True)
            window.grab().save(str(target))
            if window.overlay.isVisible():
                window.overlay.grab().save(str(target.with_name(target.stem + "-overlay" + target.suffix)))
            window.close()
        QTimer.singleShot(3000, capture)
    return app.exec()
