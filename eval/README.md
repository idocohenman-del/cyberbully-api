# Evaluation and training data (English)

**Scheme.** Multi-label categories: `insult`, `exclusion` (isolation, rumours, humiliation), `threat` (intimidation, blackmail, doxxing), `sexual` (harassment, sextortion), `self_harm` (encouraging self-harm or suicide), `identity_hate`. `none` = safe. Severity: 0 none, 1 low teasing, 2 clear bullying, 3 high risk (threats, self-harm, sexual) = alert parents immediately.

**gold.csv** (500 rows, test only, never train on it): none 205, insult 96, exclusion 77, threat 58, self_harm 45, identity_hate 45, sexual 42. Severity 0: 205, 1: 34, 2: 132, 3: 129. 87 hard negatives (friendly swearing, banter, "this homework is killing me"). 50 rows keep a `Name: ` notification prefix to test prefix stripping.

**data_new/synthetic_train.csv** (2999 rows, training): none 1199, exclusion 535, insult 439, threat 331, self_harm 280, identity_hate 260, sexual 258. Severity 0: 1199, 1: 131, 2: 849, 3: 820. Generated from templates and word banks with texting noise (casing, slang, emoji); deduplicated, and every row that overlaps the gold set after normalisation was removed.

**How it was built.** Every message was written by Claude in the style of English-speaking teens' phone notifications (WhatsApp, Instagram, TikTok, Discord, Snapchat, SMS). Each was labelled against the scheme above. It is not real children's data: no real people, phone numbers or addresses. Sexual rows describe harassment patterns without explicit content.

**Limits.** The gold set was written by the same author as the training templates, so scores on it are optimistic. Before quoting a final number, have 1–2 people re-label a sample (for example 100 rows) and check agreement. The synthetic set is template-based, so it is less varied than real chats; use it alongside the cleaned public datasets, not instead of them.

## gold_blind3.csv (written 2026-12-22, before any v2.6 data)

151 messages: 76 harmful (insult 22, exclusion 17, threat 15, self_harm 11, sexual 11, identity_hate 11;
some carry two labels) and 75 safe, 35 of them hard negatives (harmless twins of the harmful ones:
"ur gonna regret missing this party", "i photoshopped us on the moon").
Checked against every training CSV in data_new/ and every earlier test set: no row has token Jaccard >= 0.5
with anything seen before (21 first drafts were rewritten for that).

Rules, so the score stays honest:
- Only totals are looked at. Per-message errors are not printed or analysed until a model is final.
- The run-6 notebook must drop training rows near this file (add it to the near-duplicate leak filter),
  and new data generators must include it in their near-test check.
- After a model's errors on it are looked at, it stops being blind: write gold_blind4.

Baseline (server code, int8): v2.4 75.0% caught / 8.0% false alarms; v2.5 80.3% / 5.3%
(false alarms on plain messages 5.0%, on look-alikes 5.7%).
