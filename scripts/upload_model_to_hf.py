"""
Push a trained model folder from Google Drive to a PRIVATE Hugging Face repo,
then print the MODEL_ID to set on Render.

In Colab (after mounting Drive), either
    %run /content/cyberbully-api/scripts/upload_model_to_hf.py --folder /content/drive/MyDrive/CyberBullying_2.0/models/roberta_v2_1
or paste this whole file into a cell and edit FOLDER / REPO_ID below.
(Use %run or paste, not "!python": Colab secrets are only readable inside the notebook.)

Token: Colab secret HF_TOKEN (key icon in the left bar, "Notebook access" on), or the
HF_TOKEN environment variable. It needs WRITE access. The script refuses to run without one
and never prints it.

What is uploaded: config.json, the weights, the tokenizer files, thresholds.json and
metrics.json (plus a short model card). Not uploaded: prediction CSVs, split manifests,
checkpoints, training_args.bin.
"""
import argparse
import json
import os
import sys
from pathlib import Path

FOLDER = "/content/drive/MyDrive/CyberBullying_2.0/models/roberta_v2_1"   # or .../roberta_v2_2
REPO_ID = "IdoCohen220/cyberbully-roberta-v2"
CATEGORIES = ["insult", "exclusion", "threat", "sexual", "self_harm", "identity_hate"]

ALLOW = [
    "config.json", "*.safetensors", "pytorch_model.bin", "model.safetensors.index.json",
    "tokenizer.json", "tokenizer_config.json", "special_tokens_map.json", "added_tokens.json",
    "vocab.json", "vocab.txt", "merges.txt", "spm.model", "sentencepiece.bpe.model",
    "thresholds.json", "metrics.json",
]


def fail(msg):
    print("ERROR:", msg)
    raise SystemExit(1)


def get_token():
    try:  # Colab secret
        from google.colab import userdata  # type: ignore
        try:
            t = userdata.get("HF_TOKEN")
            if t:
                return t.strip()
        except Exception:  # secret missing or notebook access not granted
            pass
    except ImportError:
        pass
    return (os.getenv("HF_TOKEN") or os.getenv("HUGGING_FACE_HUB_TOKEN") or "").strip() or None


def check_folder(folder: Path, allow_missing_thresholds: bool):
    if not folder.is_dir():
        fail(f"{folder} is not a folder. Mount Drive first (from google.colab import drive; drive.mount('/content/drive')).")
    names = {p.name for p in folder.iterdir()}
    if "config.json" not in names:
        fail(f"no config.json in {folder}")
    if not ({"model.safetensors", "pytorch_model.bin", "model.safetensors.index.json"} & names):
        fail(f"no model weights (model.safetensors / pytorch_model.bin) in {folder}")
    if not ({"tokenizer.json", "vocab.json", "vocab.txt", "spm.model"} & names):
        fail(f"no tokenizer files in {folder} (did the notebook run tok.save_pretrained?)")

    cfg = json.loads((folder / "config.json").read_text())
    id2label = {int(k): v for k, v in (cfg.get("id2label") or {}).items()}
    labels = [id2label.get(i) for i in range(len(id2label))]
    print("problem_type:", cfg.get("problem_type"), "| labels:", labels)
    if cfg.get("problem_type") != "multi_label_classification":
        fail("config.json problem_type is not multi_label_classification - the server would treat it as binary")
    if labels != CATEGORIES:
        fail(f"config.json id2label must be {CATEGORIES} in this order, got {labels}")

    if "thresholds.json" not in names:
        if not allow_missing_thresholds:
            fail("thresholds.json missing - the server would fall back to 0.5 for every category. "
                 "Re-run the threshold + save cells, or pass --allow-missing-thresholds.")
        print("WARNING: no thresholds.json; the server will use 0.5 per category")
    else:
        th = json.loads((folder / "thresholds.json").read_text())
        if set(th) != set(CATEGORIES):
            fail(f"thresholds.json keys {sorted(th)} != categories {sorted(CATEGORIES)}")
        bad = {k: v for k, v in th.items() if not (isinstance(v, (int, float)) and 0 < v < 1)}
        if bad:
            fail(f"thresholds must be between 0 and 1: {bad}")
        print("thresholds:", th)
    if "metrics.json" not in names:
        print("WARNING: no metrics.json in the folder (uploading without it)")
    return cfg


def model_card(repo_id, cfg, folder: Path):
    th = (folder / "thresholds.json").read_text() if (folder / "thresholds.json").exists() else "{}"
    base = cfg.get("_name_or_path", "?")
    try:
        base = json.loads((folder / "metrics.json").read_text()).get("base_model", base)
    except Exception:
        pass
    return f"""---
license: mit
language: en
pipeline_tag: text-classification
---
# {repo_id.split('/')[-1]}

CyberBully Guard multi-label classifier (fine-tuned from `{base}`).
Labels (sigmoid, one per category): {', '.join(CATEGORIES)}.
Inputs are cleaned like `api/predictor.py:clean()` and tokenized with max_length=96.

Per-category thresholds (`thresholds.json`, calibrated on the validation split):

```json
{th}
```

Evaluation: see `metrics.json`.
"""


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--folder", default=FOLDER)
    ap.add_argument("--repo", default=REPO_ID, help="owner/name on the Hub")
    ap.add_argument("--public", action="store_true", help="make a NEW repo public (default: private)")
    ap.add_argument("--allow-missing-thresholds", action="store_true")
    ap.add_argument("--dry-run", action="store_true", help="check the folder and token, upload nothing")
    args, _ = ap.parse_known_args(argv)   # parse_known_args: Colab cells add their own argv (-f kernel.json)

    token = get_token()
    if not token:
        fail("no Hugging Face token. Create a WRITE token at https://huggingface.co/settings/tokens and add it "
             "as the Colab secret HF_TOKEN (left bar, key icon, enable Notebook access) or set the HF_TOKEN env var.")

    folder = Path(args.folder)
    cfg = check_folder(folder, args.allow_missing_thresholds)

    from huggingface_hub import HfApi
    api = HfApi(token=token)
    me = api.whoami()
    user = me.get("name")
    orgs = [o.get("name") for o in me.get("orgs", [])]
    owner = args.repo.split("/")[0]
    print(f"Hugging Face user: {user}")
    if owner not in [user] + orgs:
        fail(f"this token belongs to '{user}', which cannot write to '{owner}'. "
             f"Use --repo {user}/{args.repo.split('/')[-1]} (or edit REPO_ID).")

    if args.dry_run:
        print("dry run OK - nothing uploaded")
        return args.repo

    api.create_repo(args.repo, repo_type="model", private=not args.public, exist_ok=True)
    info = api.model_info(args.repo)
    if getattr(info, "private", None) is False and not args.public:
        print(f"WARNING: {args.repo} already exists and is PUBLIC. Make it private in its Settings "
              "on huggingface.co if the model should not be public.")

    print(f"uploading {folder} -> {args.repo} ...")
    api.upload_folder(folder_path=str(folder), repo_id=args.repo, repo_type="model",
                      allow_patterns=ALLOW, commit_message=f"Upload {folder.name}")
    if not (folder / "README.md").exists():
        api.upload_file(path_or_fileobj=model_card(args.repo, cfg, folder).encode(), path_in_repo="README.md",
                        repo_id=args.repo, repo_type="model", commit_message="Model card")

    files = set(api.list_repo_files(args.repo))
    for need in ["config.json", "thresholds.json", "metrics.json"]:
        print(f"  {need:<16} {'OK' if need in files else 'MISSING'}")
    private = getattr(api.model_info(args.repo), "private", None)
    print(f"\nDone: https://huggingface.co/{args.repo}  (private={private})")
    print("\nOn Render -> cyberbully-api -> Environment, set:")
    print(f"  MODEL_ID={args.repo}")
    if private:
        print("  HF_TOKEN=<a separate READ-only token, not this write token>")
    return args.repo


if __name__ == "__main__":
    main()
