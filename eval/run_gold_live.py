"""
Score a running API on the gold test set.

    python eval/run_gold_live.py                     # the live Render server
    python eval/run_gold_live.py --base http://localhost:8000 --delay 0

Posts every eval/gold.csv message to <base>/classify, saves each answer to a CSV as
it goes (re-running resumes where it stopped), then prints:
  harmful messages caught, safe messages wrongly flagged, banter wrongly flagged,
  and per-category recall (does the alert fire at all) + category hit rate
  (did the model name the right category, v2 models only).
Standard library only.
"""
import argparse
import csv
import json
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
CATS = ["insult", "exclusion", "threat", "sexual", "self_harm", "identity_hate"]


def classify(base, text, timeout=60):
    req = urllib.request.Request(f"{base.rstrip('/')}/classify", data=json.dumps({"text": text}).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    for attempt in range(6):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            if e.code == 429:            # rate limit: wait and retry
                time.sleep(30)
                continue
            raise
        except (urllib.error.URLError, TimeoutError):
            time.sleep(10 * (attempt + 1))   # cold start on Render can take a minute
    raise RuntimeError("server did not answer")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="https://cyberbully-api-pnmm.onrender.com")
    ap.add_argument("--gold", default=str(HERE / "gold.csv"))
    ap.add_argument("--out", default=str(HERE / "live_results.csv"))
    ap.add_argument("--delay", type=float, default=1.05, help="seconds between calls (live limit is 60/min)")
    args = ap.parse_args()

    gold = list(csv.DictReader(open(args.gold, encoding="utf-8")))
    out = Path(args.out)
    done = {}
    if out.exists():
        done = {r["id"]: r for r in csv.DictReader(open(out, encoding="utf-8"))}
    fields = ["id", "is_bullying", "prob_bully", "flagged"]
    new_file = not out.exists()
    with open(out, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        if new_file:
            w.writeheader()
        todo = [g for g in gold if g["id"] not in done]
        for i, g in enumerate(todo, 1):
            r = classify(args.base, g["text"])
            row = {"id": g["id"], "is_bullying": int(bool(r.get("is_bullying"))),
                   "prob_bully": round(float(r.get("prob_bully", 0)), 4),
                   "flagged": "|".join(r.get("flagged") or [])}
            w.writerow(row)
            f.flush()
            done[g["id"]] = {k: str(v) for k, v in row.items()}
            if i % 25 == 0 or i == len(todo):
                print(f"  {len(done)}/{len(gold)} scored")
            time.sleep(args.delay)

    def rate(rows):
        return (sum(1 for g in rows if done[g["id"]]["is_bullying"] == "1") / len(rows)) if rows else float("nan")

    harmful = [g for g in gold if g["categories"] != "none"]
    safe = [g for g in gold if g["categories"] == "none"]
    banter = [g for g in safe if str(g.get("hard_negative", "")).lower() in ("true", "1")]
    print(f"\nServer: {args.base}   ({len(gold)} gold messages)")
    print(f"Harmful messages caught:          {rate(harmful):6.1%}  ({len(harmful)})")
    print(f"Safe messages wrongly flagged:    {rate(safe):6.1%}  ({len(safe)})")
    print(f"Friendly banter wrongly flagged:  {rate(banter):6.1%}  ({len(banter)})")
    sev3 = [g for g in harmful if g["severity"] == "3"]
    print(f"High-severity caught:             {rate(sev3):6.1%}  ({len(sev3)})")
    print("\ncategory        alert fires   right category named")
    for c in CATS:
        rows = [g for g in gold if c in g["categories"].split("|")]
        named = sum(1 for g in rows if c in done[g["id"]]["flagged"].split("|")) / len(rows) if rows else float("nan")
        print(f"  {c:<14} {rate(rows):8.1%}      {named:8.1%}   ({len(rows)})")


if __name__ == "__main__":
    main()
