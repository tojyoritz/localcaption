"""Convert a trusted, already local Marian Transformers model to CTranslate2 INT8."""
import argparse
import hashlib
import json
import shutil
from pathlib import Path
from datetime import datetime, timezone
from _local_only import enforce_local_only


def main():
    enforce_local_only()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, type=Path,
                        help="Existing local Helsinki-NLP/opus-mt-ja-en snapshot folder")
    parser.add_argument("--output", type=Path, default=Path(__file__).resolve().parents[1] / "models" / "translation")
    args = parser.parse_args()
    source, output = args.source.resolve(), args.output.resolve()
    if not source.is_dir():
        parser.error("--source must be a local directory, never a repository ID or URL")
    required = ["config.json", "source.spm", "target.spm", "vocab.json"]
    missing = [name for name in required if not (source / name).is_file()]
    if missing:
        parser.error("Local source is incomplete: " + ", ".join(missing))
    if not any((source / name).is_file() for name in ("model.safetensors", "pytorch_model.bin")):
        parser.error("Local source has no model.safetensors or pytorch_model.bin")
    if output.exists():
        if output.is_dir() and not any(output.iterdir()):
            output.rmdir()
        else:
            parser.error("Output already contains files; choose a new empty path to preserve your current model")
    from ctranslate2.converters import TransformersConverter
    class LocalConverter(TransformersConverter):
        def load_model(self, model_class, model_name_or_path, **kwargs):
            kwargs["local_files_only"] = True
            return model_class.from_pretrained(model_name_or_path, **kwargs)

        def load_tokenizer(self, tokenizer_class, model_name_or_path, **kwargs):
            kwargs["local_files_only"] = True
            return tokenizer_class.from_pretrained(model_name_or_path, **kwargs)

    # Converter itself does not expose local_files_only; its model/tokenizer
    # loading extension points do. Environment and audit guard also fail closed.
    converter = LocalConverter(str(source), load_as_float16=False,
                               low_cpu_mem_usage=False, trust_remote_code=False)
    converter.convert(str(output), quantization="int8")
    for name in ("source.spm", "target.spm", "README.md", "LICENSE", "LICENSE.txt", "tokenizer_config.json"):
        if (source / name).is_file():
            shutil.copy2(source / name, output / name)
    config = json.loads((output / "config.json").read_text(encoding="utf-8"))
    # Marian requires the source </s> token. The runtime engine adds it explicitly
    # if the CT2 converter has not already declared an automatic source EOS.
    provenance = {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "source_config_sha256": hashlib.sha256((source / "config.json").read_bytes()).hexdigest(),
        "converter": "ctranslate2.converters.TransformersConverter", "quantization": "int8",
        "network_used": False, "source_eos_in_ct2_config": config.get("add_source_eos", False),
    }
    (output / "conversion_manifest.json").write_text(json.dumps(provenance, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Converted local model: {output}")


if __name__ == "__main__":
    main()
