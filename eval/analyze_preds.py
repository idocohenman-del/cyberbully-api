"""
Analyse a model's predictions on the gold set.

    python3 eval/analyze_preds.py gold_predictions.csv [thresholds.json]

gold_predictions.csv is what the training notebook saves (one p_<category>
column per category). Prints per-category P/R/F1, which categories get confused
for which, severity accuracy, worst misses / false positives, and SUGGESTED
per-category thresholds (recall >= 0.85 per category while banter false
positives stay <= 10%). Suggestions are printed only, never written.

Tuning thresholds on gold makes gold scores optimistic - use the suggestions as
a starting point and confirm them on dev data in the notebook.
"""
import json
import sys

import numpy as np
import pandas as pd

CATS = ["insult", "exclusion", "threat", "sexual", "self_harm", "identity_hate"]
BASE_SEVERITY = {"insult": 2, "exclusion": 2, "identity_hate": 2, "threat": 3, "sexual": 3, "self_harm": 3}
TARGET_RECALL, MAX_BANTER_FP = 0.85, 0.10


def truth(df):
    return np.array([[1 if c in str(s).split("|") else 0 for c in CATS] for s in df.categories])


def flags(P, th):
    return np.column_stack([P[:, j] >= th[c] for j, c in enumerate(CATS)])


def prf(y, p):
    tp = int((y & p).sum()); fp = int((~y & p).sum()); fn = int((y & ~p).sum())
    pr = tp / (tp + fp) if tp + fp else 0.0; rc = tp / (tp + fn) if tp + fn else 0.0
    return pr, rc, (2 * pr * rc / (pr + rc) if pr + rc else 0.0), tp, fp, fn


def severity(P, F):
    sev = []
    for i in range(len(P)):
        fl = [CATS[j] for j in range(len(CATS)) if F[i, j]]
        s = max((BASE_SEVERITY[c] for c in fl), default=0)
        if not fl and P[i].max() >= 0.35:
            s = 1
        sev.append(s)
    return np.array(sev)


def summary(df, P, Y, th, title):
    F = flags(P, th)
    harmful = Y.max(1) == 1
    flagged = F.any(1)
    hn = df.get("hard_negative", pd.Series(0, index=df.index)).fillna(0).astype(bool).values
    print(f"\n######## {title} ########")
    print("thresholds:", {c: round(th[c], 2) for c in CATS})
    print(f"harmful caught: {flagged[harmful].mean():.3f} | safe wrongly flagged: {flagged[~harmful].mean():.3f}"
          f" | banter wrongly flagged: {flagged[hn].mean() if hn.any() else float('nan'):.3f}")
    rows = []
    for j, c in enumerate(CATS):
        pr, rc, f1, tp, fp, fn = prf(Y[:, j].astype(bool), F[:, j])
        rows.append((c, round(pr, 3), round(rc, 3), round(f1, 3), tp, fp, fn))
    print(pd.DataFrame(rows, columns=["category", "precision", "recall", "f1", "tp", "fp", "fn"]).to_string(index=False))
    return F


def confusion(Y, F):
    print("\n-- confusion: for messages of TRUE category X, what the model predicted --")
    for j, c in enumerate(CATS):
        m = Y[:, j] == 1
        if not m.any():
            continue
        counts = {CATS[k]: int(F[m, k].sum()) for k in range(len(CATS)) if F[m, k].sum()}
        counts["(nothing)"] = int((~F[m].any(1)).sum())
        print(f"  {c:14s} n={int(m.sum()):3d} ->", ", ".join(f"{k}:{v}" for k, v in sorted(counts.items(), key=lambda x: -x[1])))


def suggest(df, P, Y):
    hn = df.get("hard_negative", pd.Series(0, index=df.index)).fillna(0).astype(bool).values
    grid = np.round(np.arange(0.10, 0.96, 0.01), 2)
    th = {}
    for j, c in enumerate(CATS):
        y = Y[:, j].astype(bool)
        ok = [t for t in grid if y.any() and (P[y, j] >= t).mean() >= TARGET_RECALL]
        th[c] = max(ok) if ok else 0.10    # highest threshold that still reaches the recall target
    # If banter FP is too high, raise the threshold of the category causing most banter FPs.
    for _ in range(200):
        F = flags(P, th)
        if not hn.any() or F[hn].any(1).mean() <= MAX_BANTER_FP:
            break
        worst = max(CATS, key=lambda c: F[hn, CATS.index(c)].sum())
        th[worst] = min(0.95, round(th[worst] + 0.02, 2))
    return th


def main():
    df = pd.read_csv(sys.argv[1])
    P = df[[f"p_{c}" for c in CATS]].to_numpy(float)
    Y = truth(df)
    cur = {c: 0.5 for c in CATS}
    if len(sys.argv) > 2:
        cur.update(json.load(open(sys.argv[2])))
    F = summary(df, P, Y, cur, "CURRENT thresholds")
    confusion(Y, F)

    sev_pred = severity(P, F)
    sev_true = df.severity.fillna(0).astype(int).to_numpy()
    print(f"\n-- severity: exact {np.mean(sev_pred == sev_true):.3f} | within 1 {np.mean(abs(sev_pred - sev_true) <= 1):.3f}"
          f" | high-risk (3) caught as 3: {np.mean(sev_pred[sev_true == 3] == 3) if (sev_true == 3).any() else float('nan'):.3f}")

    harmful, flagged = Y.max(1) == 1, F.any(1)
    pd.set_option("display.max_colwidth", 80)
    misses = df[harmful & ~flagged].assign(max_p=P[harmful & ~flagged].max(1)).sort_values("max_p")
    fps = df[~harmful & flagged].assign(max_p=P[~harmful & flagged].max(1)).sort_values("max_p", ascending=False)
    print(f"\n-- worst misses ({len(misses)}) --\n" + misses[["text", "categories", "max_p"]].head(20).round(3).to_string(index=False))
    print(f"\n-- worst false positives ({len(fps)}) --\n" + fps[["text", "max_p"]].head(12).round(3).to_string(index=False))

    sug = suggest(df, P, Y)
    summary(df, P, Y, sug, f"SUGGESTED thresholds (recall>={TARGET_RECALL}, banter FP<={MAX_BANTER_FP:.0%}) - tuned on gold, confirm on dev")
    print("\nNot written anywhere. To use them, edit thresholds.json next to the model by hand.")


if __name__ == "__main__":
    main()
