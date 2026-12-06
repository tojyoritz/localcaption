# Model provenance for the recording

Weights are not distributed in this source repository.

- **ASR:** Alpha Cephei / Vosk contributors, [vosk-model-small-ja-0.22](https://alphacephei.com/vosk/models), Apache 2.0. Weights unchanged.
- **Translation:** Helsinki-NLP / University of Helsinki and the OPUS-MT contributors, [original Japanese–English archive (2019-12-18)](https://object.pouta.csc.fi/OPUS-MT-models/ja-en/opus-2019-12-18.zip), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Original Marian parameters converted to CTranslate2 4.6 CPU INT8; SentencePiece tokenizers unmodified. Source archive SHA-256: `64cba8697989961ff02bda5834b978345f72635b172f03b55eb4b9464004ced9`.
- The opt-in preparation script uses a related [Hugging Face snapshot](https://huggingface.co/Helsinki-NLP/opus-mt-ja-en), not exactly the original OPUS archive used in the recording. Do not assume identical output or license terms.
- The Japanese audio in the demo is synthetic and does not record a real person or meeting. The clip preserves actual provisional and final model output, including mistakes. Neither Vosk nor Helsinki-NLP endorses LocalCaption.
