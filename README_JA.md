# LocalCaption：日本語音声を英語字幕に

発話中は英語の速報を表示し、日本語がまとまったら**同じ字幕行**を更新します。認識・翻訳は PC 内で行い、実行時のネット接続・API キーは不要です。

1. Windows x64 と Python 3.12 x64 を用意します。このソースにはモデル・依存ライブラリ本体は含みません。準備専用のネット接続 PC で `py -3.12 scripts\prepare_resources_online.py --allow-network` を実行するか、手動で互換モデルとローカルのライブラリを用意してください。
2. 準備した `wheelhouse/`、`models/`、`licenses/`、`resource_manifest.json` を置き、`install_offline.bat` → `start.bat` を実行します。
3. **マイク開始** で音声入力、**WAV を開く** で手元の日本語ファイル（非圧縮 PCM16・モノラル、8～192 kHz）を入力します。**文字入力で起動** は文字から翻訳、**表示例** は固定文のプレビューです。
4. **ログ** タブから検索・修正履歴の確認・SRT/CSV/JSON 書き出しができます。字幕ウィンドウは移動・サイズ変更可能です。

録音ファイルは作りません。字幕・訂正前の文章・エラーは**暗号化していない SQLite** に保存します。JSON には取り消された仮認識文も残るため、公開前に内容を確認してください。保存場所は起動前に `LOCALCAPTION_DATA_DIR` で指定できます。同期先・公開フォルダーは避けてください。

```bat
py -3.12 app.py --self-test
.venv\Scripts\python.exe app.py --play-wav sample.wav
.venv\Scripts\python.exe app.py --verify-package check.json --wav sample.wav
```

モデルが別の場所にある場合は、`LOCALCAPTION_MODEL_DIR` に `asr`・`translation` を含むローカルフォルダーを指定できます。診断 JSON にはローカルパスや認識結果が入ることがあります。公開用には使わないでください。

ポートフォリオの収録は、合成日本語 WAV を Windows 上のソース版で認識・翻訳したものです。実マイクの精度や配布 EXE の起動を示すものではありません。文脈・否定・数詞などは誤訳される場合があります。 [English README](README.md)
