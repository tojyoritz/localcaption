# LocalCaption

Japanese speech in, live English subtitles out. LocalCaption shows a provisional translation while a person is speaking, then revises the **same caption** once the Japanese phrase settles. No speech or translation API is used at runtime.

**Inputs:** microphone, mono PCM16 WAV, or typed Japanese. **Outputs:** movable subtitle overlay, searchable history, and CSV / JSON / SRT. The Japanese-first interface uses bilingual status labels. This is not a multilingual speech model.

## Start on Windows

Use **64-bit Python 3.12**. This is the application source, not a standalone installer: third-party binaries, dependency wheels, models, recordings and transcripts are excluded.

1. Prepare compatible local resources on a separate connected Windows machine. The optional script below downloads dependencies and models **only** when explicitly requested. Allow time and disk space for conversion.
2. Place the prepared `wheelhouse/`, `models/`, `licenses/` and `resource_manifest.json` alongside the app. Run `install_offline.bat`, then `start.bat`. Installation uses only the local wheelhouse.
3. Click **マイク開始** (microphone) or **WAV を開く** (a local mono 16-bit PCM WAV, 8–192 kHz). **表示例** is a fixed-text preview, not recognition. **文字入力で起動** translates typed Japanese.
4. Open **ログ** to find sessions, inspect a caption's revision history, or export. Configure the overlay in **設定**.

```bat
:: Separate, connected preparation PC only:
py -3.12 scripts\prepare_resources_online.py --allow-network
:: Local source run from a prepared virtual environment:
.venv\Scripts\python.exe app.py --play-wav sample.wav
:: Regression tests; no network, models or microphone required:
py -3.12 app.py --self-test
```

The default model folders are `models/asr` (Vosk Japanese) and `models/translation` (CTranslate2 INT8 OPUS-MT ja-en, with SentencePiece). To keep them outside the checkout, set `LOCALCAPTION_MODEL_DIR` to a local folder containing `asr/` and `translation/`. Settings can also select compatible local directories.

## Privacy and limitations

Microphone audio is processed in memory and is not recorded. A supplied WAV is not copied. **Session text, interim revisions and error events are saved unencrypted** in a local SQLite database. JSON includes corrected/retracted phrases. Review exports before sharing. Set `LOCALCAPTION_DATA_DIR` to a private, non-synced folder before launch; otherwise the database and settings live beside the app. The runtime offline guard is not an OS firewall.

Drafts and final translations can be wrong, especially with names, negation, or times. SRT timings are estimates, not word alignments. The portfolio clip uses a synthetic Japanese WAV passed through this Windows source application, not a physical microphone, a Grok API or prewritten subtitle playback.

`build_windows.bat` prepares a native **one-folder console build**. Keep its entire folder and validate it independently. The older cross-assembled single-file EXE did not pass Windows startup verification; it is not distributed here.

[日本語ガイド](README_JA.md) · [Third-party notices](THIRD_PARTY.md) · [Demo model provenance](docs/MODEL_PROVENANCE.md)
