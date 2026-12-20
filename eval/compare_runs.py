"""Compare two gold_predictions.csv files (e.g. roberta_v2_1 vs roberta_v2_2).
Usage: python3 eval/compare_runs.py A/gold_predictions.csv B/gold_predictions.csv [--top 15]
Prints overall + per-category P/R/F1 for A and B with deltas (B - A), then the biggest
disagreements. Reads only; writes nothing."""
import argparse

import numpy as np
import pandas as pd

CATS = ["insult", "exclusion", "threat", "sexual", "self_harm", "identity_hate"]


def labels(s):
    return set(str(s).split("|")) - {"none", "nan", "", "safe"}


def prf(y, p):
    tp, fp, fn = int((y & p).sum()), int((~y & p).sum()), int((y & ~p).sum())
    P = tp / (tp + fp) if tp + fp else 0.0
    R = tp / (tp + fn) if tp + fn else 0.0
    return P, R, (2 * P * R / (P + R) if P + R else 0.0)


def summarise(df):
    true = df.categories.map(labels)
    pred = df.pred.map(labels)
    harmful = true.map(bool).values
    flag = pred.map(bool).values
    hn = df.hard_negative.fillna(0).astype(bool).values if "hard_negative" in df else np.zeros(len(df), bool)
    out = {"harmful caught": flag[harmful].mean() if harmful.any() else np.nan,
           "safe wrongly flagged": flag[~harmful].mean() if (~harmful).any() else np.nan,
           "banter wrongly flagged": flag[hn].mean() if hn.any() else np.nan}
    f1s = []
    for c in CATS:
        y = true.map(lambda s: c in s).values
        p = pred.map(lambda s: c in s).values
        P, R, F = prf(y, p)
        f1s.append(F)
        out[f"{c} P"], out[f"{c} R"], out[f"{c} F1"] = P, R, F
    out["macro F1"] = float(np.mean(f1s))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("a")
    ap.add_argument("b")
    ap.add_argument("--top", type=int, default=15)
    args = ap.parse_args()
    A, B = pd.read_csv(args.a), pd.read_csv(args.b)
    k = "id" if "id" in A and "id" in B else "text"
    m = A.merge(B, on=k, suffixes=("_a", "_b"))
    if k == "id":
        m["text"] = m["text_a"]
    m["categories"] = m["categories_a"]
    print(f"A = {args.a}\nB = {args.b}\nmatched rows: {len(m)} (A {len(A)}, B {len(B)}, key '{k}')\n")

    sa = summarise(m.assign(pred=m.pred_a, hard_negative=m.get("hard_negative_a")))
    sb = summarise(m.assign(pred=m.pred_b, hard_negative=m.get("hard_negative_a")))
    t = pd.DataFrame({"A": sa, "B": sb})
    t["delta (B-A)"] = t.B - t.A
    pd.set_option("display.width", 160)
    print(t.round(3).to_string(), "\n")

    pa = [f"p_{c}_a" for c in CATS]
    pb = [f"p_{c}_b" for c in CATS]
    if all(c in m for c in pa + pb):
        m["gap"] = (m[pb].values - m[pa].values).__abs__().max(1)
    else:
        m["gap"] = (m.max_prob_b - m.max_prob_a).abs()
    m["changed"] = m.pred_a.map(labels) != m.pred_b.map(labels)
    m["who_right"] = [("B" if labels(pb_) == labels(t_) else "A" if labels(pa_) == labels(t_) else "neither")
                      for pa_, pb_, t_ in zip(m.pred_a, m.pred_b, m.categories)]
    d = m[m.changed].sort_values("gap", ascending=False)
    print(f"{int(m.changed.sum())} rows where the predicted categories differ; "
          f"B right {int((d.who_right == 'B').sum())}, A right {int((d.who_right == 'A').sum())}, "
          f"neither {int((d.who_right == 'neither').sum())}")
    print(f"\n=== {args.top} biggest disagreements ===")
    pd.set_option("display.max_colwidth", 80)
    print(d[["text", "categories", "pred_a", "pred_b", "gap", "who_right"]].head(args.top).round(3).to_string(index=False))


if __name__ == "__main__":
    main()
