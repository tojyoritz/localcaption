"""Verify local resources against the preparation manifest, without networking."""
import argparse
import hashlib
import json
from pathlib import Path
from _local_only import enforce_local_only


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def main():
    enforce_local_only()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    args = parser.parse_args()
    root = args.root.resolve()
    manifest_path = root / "resource_manifest.json"
    if not manifest_path.is_file():
        print("No resource_manifest.json: local resources cannot be hash-verified.")
        print("Proceeding with your manually supplied local files.")
        return 0
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    files = manifest.get("files", [])
    if not isinstance(files, list) or not files:
        print("ERROR: Manifest contains no file records.")
        return 1
    bad = []
    for item in files:
        path = (root / item["path"]).resolve()
        if not path.is_relative_to(root) or not path.is_file():
            bad.append(item["path"] + " (missing or unsafe)")
        elif path.stat().st_size != item["size"] or sha256(path) != item["sha256"]:
            bad.append(item["path"] + " (hash/size mismatch)")
    if bad:
        print("ERROR: Resource verification failed:\n" + "\n".join(bad))
        return 1
    print(f"Verified {len(files)} local resource files.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
