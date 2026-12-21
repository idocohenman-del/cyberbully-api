# Evaluation and training data (English)

**Scheme.** Multi-label categories: `insult`, `exclusion` (isolation, rumours, humiliation), `threat` (intimidation, blackmail, doxxing), `sexual` (harassment, sextortion), `self_harm` (encouraging self-harm or suicide), `identity_hate`. `none` = safe. Severity: 0 none, 1 low teasing, 2 clear bullying, 3 high risk (threats, self-harm, sexual) = alert parents immediately.

**gold.csv** (500 rows, test only, never train on it): none 205, insult 96, exclusion 77, threat 58, self_harm 45, identity_hate 45, sexual 42. Severity 0: 205, 1: 34, 2: 132, 3: 129. 87 hard negatives (friendly swearing, banter, "this homework is killing me"). 50 rows keep a `Name: ` notification prefix to test prefix stripping.

**data_new/synthetic_train.csv** (2999 rows, training): none 1199, exclusion 535, insult 439, threat 331, self_harm 280, identity_hate 260, sexual 258. Severity 0: 1199, 1: 131, 2: 849, 3: 820. Generated from templates and word banks with texting noise (casing, slang, emoji); deduplicated, and every row that overlaps the gold set after normalisation was removed.

**How it was built.** Every message was written by Claude in the style of English-speaking teens' phone notifications (WhatsApp, Instagram, TikTok, Discord, Snapchat, SMS). Each was labelled against the scheme above. It is not real children's data: no real people, phone numbers or addresses. Sexual rows describe harassment patterns without explicit content.

**Limits.** The gold set was written by the same author as the training templates, so scores on it are optimistic. Before quoting a final number, have 1–2 people re-label a sample (for example 100 rows) and check agreement. The synthetic set is template-based, so it is less varied than real chats; use it alongside the cleaned public datasets, not instead of them.
