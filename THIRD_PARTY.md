# Third-party components

This source-only repository does not distribute dependency wheels, binaries, models or prior recordings. Binary redistributors must collect all applicable notices and licenses for their actual components.

| Component | Use | Upstream / license reference |
| --- | --- | --- |
| Python | Runtime | [Python license](https://docs.python.org/3/license.html), PSF license and bundled notices |
| PySide6-Essentials / Qt for Python / Shiboken6 | Desktop UI | [Qt for Python licensing](https://doc.qt.io/qtforpython-6/licenses.html), LGPLv3/GPLv3/commercial; individual Qt modules carry their own licenses |
| NumPy | Audio arrays | [NumPy license](https://numpy.org/doc/stable/license.html), BSD-3-Clause and bundled binary-library notices |
| python-sounddevice / PortAudio | Microphone capture | [python-sounddevice](https://github.com/spatialaudio/python-sounddevice), MIT; [PortAudio](https://www.portaudio.com/license.html), MIT-style license |
| Vosk API | Streaming speech recognition | [Vosk source](https://github.com/alphacep/vosk-api), Apache-2.0 and bundled native dependency notices |
| vosk-model-small-ja-0.22 | Japanese ASR model | [Official Vosk model list](https://alphacephei.com/vosk/models), Apache-2.0 as listed by publisher |
| CTranslate2 | Local translation inference | [CTranslate2](https://github.com/OpenNMT/CTranslate2), MIT and bundled native-library notices |
| SentencePiece | Tokenization | [SentencePiece](https://github.com/google/sentencepiece), Apache-2.0 |
| sacremoses | Text normalization | [sacremoses](https://github.com/alvations/sacremoses), LGPL-2.1 |
| Helsinki-NLP OPUS-MT ja-en, opus-2019-12-18 | Japanese → English translation weights | [OPUS-MT project](https://github.com/Helsinki-NLP/OPUS-MT-train), original archive licensed CC-BY-4.0; converted to CTranslate2 INT8. See `docs/MODEL_PROVENANCE.md` and full license. |
| PyInstaller | Packaging / bootloader | [PyInstaller license](https://pyinstaller.org/en/stable/license.html), GPL-2.0-or-later with an exception for generated distributions |
| setuptools | Runtime compatibility support | [setuptools](https://github.com/pypa/setuptools), MIT |

Transitive dependencies and native libraries carry their own license notices.
Consult the version-specific licenses of the locally installed components.

The translation weights used in the demonstration were obtained from the original OPUS-MT archive,
whose CC-BY-4.0 terms are retained. The related Hugging Face model card separately
labels its own snapshot Apache-2.0; this does not replace the source archive's
license. Model creators, source URLs, original model documentation, and the INT8
conversion modification are recorded in `docs/MODEL_PROVENANCE.md`.

The separately supplied source code and offline build script permit rebuilding
the application with compatible replacement versions of LGPL libraries, including
Qt / PySide6 and sacremoses. Change the relevant dependency pin when rebuilding a
modified library. The application imposes no restriction on reverse engineering
for debugging such modifications, to the extent permitted by the applicable
licenses. Preserve access to corresponding source, library provenance, rebuild
instructions, and license notices when redistributing the executable.

The following tools are used only to prepare models and are not required by the
runtime application: [Transformers](https://github.com/huggingface/transformers)
(Apache-2.0), [huggingface-hub](https://github.com/huggingface/huggingface_hub)
(Apache-2.0), and [PyTorch](https://github.com/pytorch/pytorch) (BSD-style license and
bundled notices). The resource-preparation script is a separate developer tool;
the executable does not use it to download or update resources.

`resource_manifest.json` records resource provenance and SHA-256 values where
available. These hashes detect subsequent transfer changes; they are not an
independent signature from the original publisher.
