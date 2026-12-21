"""Download the model at boot from plain HTTPS URLs (used by start.sh when MODEL_URLS is set).

MODEL_URLS   space-separated URLs of a .tar.gz, or of its parts in order (they are joined)
MODEL_SHA256 optional sha256 of the joined .tar.gz; the boot fails loudly on a mismatch
MODEL_DIR    where the model files end up (flat: config.json, model.onnx, ...)

The archive may hold the files flat or inside one top folder; both end up flat in MODEL_DIR.
Standard library only, so it runs before anything else is imported.
"""
import hashlib
import os
import shutil
import sys
import tarfile
import tempfile
import urllib.request


def main() -> int:
    urls = os.environ.get("MODEL_URLS", "").split()
    model_dir = os.environ.get("MODEL_DIR", "/data/model")
    want = os.environ.get("MODEL_SHA256", "").strip().lower()
    if not urls:
        print("fetch_model: MODEL_URLS is empty", flush=True)
        return 1

    os.makedirs(model_dir, exist_ok=True)
    work = tempfile.mkdtemp(prefix="model_", dir=os.path.dirname(model_dir.rstrip("/")) or None)
    archive = os.path.join(work, "model.tar.gz")
    digest = hashlib.sha256()
    with open(archive, "wb") as out:
        for i, url in enumerate(urls):
            print(f"fetch_model: part {i + 1}/{len(urls)} ...", flush=True)
            with urllib.request.urlopen(url, timeout=120) as r:
                while True:
                    chunk = r.read(1 << 20)
                    if not chunk:
                        break
                    out.write(chunk)
                    digest.update(chunk)

    got = digest.hexdigest()
    if want and got != want:
        print(f"fetch_model: sha256 mismatch (got {got}, want {want})", flush=True)
        return 1

    extract = os.path.join(work, "x")
    with tarfile.open(archive, "r:gz") as tar:
        for m in tar.getmembers():          # refuse absolute paths and ../ in the archive
            if m.name.startswith("/") or ".." in m.name.split("/") or not (m.isfile() or m.isdir()):
                print(f"fetch_model: unsafe archive member {m.name!r}", flush=True)
                return 1
        tar.extractall(extract)

    src = extract
    entries = os.listdir(extract)
    if len(entries) == 1 and os.path.isdir(os.path.join(extract, entries[0])):
        src = os.path.join(extract, entries[0])
    for name in os.listdir(src):
        shutil.move(os.path.join(src, name), os.path.join(model_dir, name))
    shutil.rmtree(work, ignore_errors=True)
    print(f"fetch_model: ok ({got[:12]}) -> {model_dir}: {' '.join(sorted(os.listdir(model_dir)))}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
