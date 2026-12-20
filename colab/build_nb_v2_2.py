"""Builds colab/train_v2_2.ipynb (run: python3 colab/build_nb_v2_2.py).
v2.2 = v2.1 + Civil Comments + Gen-Z slang negatives + synthetic v3 / slang, one pooled
dataset with a group-aware stratified 70/15/15 split, optional DeBERTa-v3, and three
test reports side by side: in-distribution test, gold (500), gold_slang (120)."""
import json
from pathlib import Path

HERE = Path(__file__).parent
V21 = json.loads((HERE / "train_v2_1.ipynb").read_text())
OLD_PUBLIC = next("".join(c["source"]) for c in V21["cells"] if "".join(c["source"]).startswith("# 3. Old public data"))

CELLS = []
md = lambda s: CELLS.append(("markdown", s))
code = lambda s: CELLS.append(("code", s))

md(r"""# CyberBully Guard v2.2: English multi-label model, real data + slang, clean 70/15/15 split
Runtime → Change runtime type → **T4 GPU**, then run all cells top to bottom (~35-40 min with RoBERTa).

* **Training pool**: old public datasets (relabelled by `relabel_rules.py`), **Civil Comments** (Google, news-site comments),
  **Gen-Z slang** example sentences as safe negatives, and ~10.5k written teen-chat messages (synthetic v1, v2, v3, slang).
* **Split**: exact duplicates removed, near-duplicates (5-gram Jaccard ≥ 0.7) grouped so variants of one message never
  land in different splits, then stratified by label *and* source → **70% train / 15% validation / 15% test**.
  Validation = early stopping + per-category thresholds only. Test = reported once at the end.
* `gold.csv` (500) and `gold_slang.csv` (120) are separate real-world tests: never trained on, never tuned on.
* Written teen-chat rows are oversampled **inside the train split only**, after splitting.""")

code(r"""# 1. GPU, Drive, settings
MODEL_CHOICE = 'roberta'   # 'roberta' (cardiffnlp/twitter-roberta-base) or 'deberta' (microsoft/deberta-v3-base, ~1.7x slower)
import torch, os, sys, subprocess
assert torch.cuda.is_available(), 'Runtime -> Change runtime type -> T4 GPU'
print(torch.cuda.get_device_name(0))
from google.colab import drive
drive.mount('/content/drive')
PROJECT = '/content/drive/MyDrive/CyberBullying_2.0'
DATA = f'{PROJECT}/data'
OUT  = f'{PROJECT}/models/{MODEL_CHOICE}_v2_2'
OLD_MODEL = f'{PROJECT}/models/distilbert_colab/distilbert_cyberbullying'
os.makedirs(OUT, exist_ok=True)
pk = ['transformers>=4.44', 'accelerate', 'openpyxl', 'datasets', 'datasketch']
if MODEL_CHOICE == 'deberta': pk += ['sentencepiece', 'protobuf']
subprocess.check_call([sys.executable, '-m', 'pip', 'install', '-q'] + pk)
print(sorted(os.listdir(DATA)))""")

code(r"""# 2. Test sets + written teen-chat data (from the GitHub branch)
import pandas as pd, numpy as np, re, urllib.request, types
RAW = 'https://raw.githubusercontent.com/idocohenman-del/cyberbully-api/v2-server-decides'
gold       = pd.read_csv(f'{RAW}/eval/gold.csv')
gold_slang = pd.read_csv(f'{RAW}/eval/gold_slang.csv')
SYN_FILES = {'syn_v1': 'synthetic_train.csv', 'syn_v2': 'synthetic_train_v2.csv',
             'syn_v3': 'synthetic_train_v3.csv', 'syn_slang': 'synthetic_slang.csv'}
synth = pd.concat([pd.read_csv(f'{RAW}/data_new/{f}').assign(source=s) for s, f in SYN_FILES.items()], ignore_index=True)
rr = types.ModuleType('relabel_rules')
exec(urllib.request.urlopen(f'{RAW}/data_new/relabel_rules.py').read().decode(), rr.__dict__)
CATS = ['insult', 'exclusion', 'threat', 'sexual', 'self_harm', 'identity_hate']
def to_vec(s):
    s = set(str(s).split('|')) - {'none', 'nan', '', 'safe'}
    return [1.0 if c in s else 0.0 for c in CATS]
print('gold', len(gold), 'gold_slang', len(gold_slang)); print(synth.source.value_counts().to_string())""")

code(OLD_PUBLIC)

code(r"""# 4. Civil Comments (Google, ~1.8M news comments, crowd-rated 0-1 per attribute)
# Domain note: news-site comments, adult register - useful for real insults / identity attacks / threats,
# not teen chat. Caps keep it from dominating.
from datasets import load_dataset
cc = load_dataset('google/civil_comments', split='train').to_pandas()
cc = cc[cc.text.str.len().between(3, 300)]
CC_MAP = {'insult': 'insult', 'identity_attack': 'identity_hate', 'threat': 'threat', 'sexual_explicit': 'sexual'}
pos = np.column_stack([cc[k].values >= 0.5 for k in CC_MAP])
cc['cat'] = ['|'.join(c for c, p in zip(CC_MAP.values(), row) if p) for row in pos]
cc.loc[(cc.cat == '') & (cc.toxicity < 0.05), 'cat'] = 'safe'
cc = cc[cc.cat != '']
rng = np.random.default_rng(0)
def take(mask, n): idx = np.flatnonzero(mask.values); return cc.iloc[rng.permutation(idx)[:n] if n else idx]
has = lambda c: cc.cat.str.contains(c)
parts = [take(has('threat'), None), take(has('sexual') & ~has('threat'), None),
         take(has('identity_hate') & ~has('threat|sexual'), 18000),
         take((cc.cat == 'insult'), 24000), take(cc.cat == 'safe', 30000)]
civil = pd.concat(parts).drop_duplicates('text')[['text', 'cat']].assign(source='civil')
print('civil comments:', len(civil)); print(civil.cat.str.split('|').explode().value_counts().to_string())""")

code(r"""# 5. Gen-Z slang dictionary: its example sentences become SAFE hard negatives (slang used normally)
try:
    gz = load_dataset('MLBtrio/genz-slang-dataset', split='train').to_pandas()
except Exception as e:
    print('genz slang dataset unavailable:', type(e).__name__); gz = pd.DataFrame(columns=['Slang', 'Description', 'Example'])
print(gz.columns.tolist(), len(gz))
BAD_DESC = re.compile(r'insult|derogat|offensive|mock|kill|suicid|\bdie\b|death|sex|hate|slur|racis|stupid|ugly|threat', re.I)
def harmful_like(t):
    return bool(rr.SELF_HARM.search(t) or rr.THREAT.search(t) or rr.SEXUAL.search(t) or rr.SLUR.search(t)
                or rr.EXCLUSION.search(t) or (rr.INSULT.search(t) and rr.TARGET.search(t)) or rr.IDENTITY.search(t))
gz = gz.dropna(subset=['Example'])
keep = ~gz.Description.fillna('').str.contains(BAD_DESC) & ~gz.Example.map(harmful_like)
genz = pd.DataFrame({'text': gz.Example[keep].astype(str).str.strip('"\' '), 'cat': 'safe', 'source': 'genz_slang'})
print('genz safe examples kept', len(genz), 'dropped', int((~keep).sum()))""")

code(r"""# 6. Pool everything -> dedup -> group near-duplicates -> stratified 70/15/15 split
from datasketch import MinHash, MinHashLSH
syn_rows = pd.DataFrame({'text': synth.text,
                         'cat': ['|'.join(c for c, v in zip(CATS, to_vec(x)) if v) or 'safe' for x in synth.categories],
                         'source': synth.source})
pool = pd.concat([old[['text', 'cat', 'source']], civil, genz, syn_rows], ignore_index=True)
pool['text'] = pool.text.astype(str)
key = lambda t: re.sub(r'\s+', ' ', re.sub(r'[^a-z0-9 ]', '', str(t).lower())).strip()
pool['key'] = pool.text.map(key)
pool = pool[pool.key.str.len() >= 3]
n0 = len(pool)
conflict = pool.groupby('key').cat.nunique()                 # same text, different labels -> drop all copies
pool = pool[~pool.key.isin(conflict[conflict > 1].index)].drop_duplicates('key').reset_index(drop=True)
print(f'pooled {n0} -> {len(pool)} after exact dedup / label conflicts')

PERMS = MinHash(num_perm=64, seed=1).permutations
def mh(t):
    g = {t[i:i+5] for i in range(max(1, len(t) - 4))}
    m = MinHash(num_perm=64, permutations=PERMS); m.update_batch([x.encode() for x in g]); return m
parent = list(range(len(pool)))
def find(i):
    while parent[i] != i: parent[i] = parent[parent[i]]; i = parent[i]
    return i
lsh = MinHashLSH(threshold=0.7, num_perm=64)
for i, t in enumerate(pool.key):
    m = mh(t)
    for j in lsh.query(m): parent[find(i)] = find(j)
    lsh.insert(i, m)
pool['group'] = [find(i) for i in range(len(pool))]
# anything that is a near-duplicate of a gold / gold_slang message leaves the pool entirely
held = [key(t) for t in pd.concat([gold.text, gold_slang.text])]
leak = {pool.group[j] for t in held for j in lsh.query(mh(t))}
print('groups:', pool.group.nunique(), '| removed for gold/gold_slang similarity:', int(pool.group.isin(leak).sum()))
pool = pool[~pool.group.isin(leak)].reset_index(drop=True)

pool['primary'] = [c.split('|')[0] if c != 'safe' else 'safe' for c in pool.cat]
pool['stratum'] = pool.primary + '/' + pool.source
grp = pool.groupby('group').agg(stratum=('stratum', 'first'), n=('text', 'size')).reset_index()
grp = grp.sample(frac=1, random_state=42)
grp['split'] = ''
for s, g in grp.groupby('stratum'):
    cum = (g.n.cumsum() - g.n / 2) / g.n.sum()      # midpoint: small strata still reach train first
    grp.loc[g.index, 'split'] = np.where(cum <= 0.70, 'train', np.where(cum <= 0.85, 'val', 'test'))
pool = pool.merge(grp[['group', 'split']], on='group')
pool['y'] = pool.cat.map(to_vec)

def table(df):
    t = {c: int(df.cat.str.split('|').map(lambda s: c in s).sum()) for c in CATS}
    t['safe'] = int((df.cat == 'safe').sum()); t['rows'] = len(df); return t
split_table = pd.DataFrame({s: table(pool[pool.split == s]) for s in ['train', 'val', 'test']})
print(split_table.to_string())
print(pool.groupby(['source', 'split']).size().unstack(fill_value=0).to_string())""")

code(r"""# 7. Train (oversample written teen-chat rows x3 inside TRAIN only)
from torch.utils.data import Dataset
from transformers import (AutoTokenizer, AutoModelForSequenceClassification, TrainingArguments, Trainer,
                          EarlyStoppingCallback)
tr = pool[pool.split == 'train']; dev = pool[pool.split == 'val'].reset_index(drop=True); test = pool[pool.split == 'test'].reset_index(drop=True)
written = tr.source.str.startswith('syn_')
train = pd.concat([tr, tr[written], tr[written]]).sample(frac=1, random_state=2).reset_index(drop=True)
EPOCHS = 2 if (len(train) > 150_000 or MODEL_CHOICE == 'deberta') else 3
print('train rows (after oversampling)', len(train), '| val', len(dev), '| test', len(test), '| epochs', EPOCHS)

BASE = {'roberta': 'cardiffnlp/twitter-roberta-base', 'deberta': 'microsoft/deberta-v3-base'}[MODEL_CHOICE]
PREFIX = re.compile(r'^\s*[^:\n]{1,30}?:\s+(?=\S)')
def clean(t):   # same as api/predictor.py
    t = PREFIX.sub('', str(t), count=1)
    t = re.sub(r'https?://\S+|www\.\S+', ' http ', t); t = re.sub(r'@\w+', '@user', t)
    t = re.sub(r'(.)\1{3,}', r'\1\1\1', t)
    return re.sub(r'\s+', ' ', t).strip()

tok = AutoTokenizer.from_pretrained(BASE)
model = AutoModelForSequenceClassification.from_pretrained(
    BASE, num_labels=len(CATS), problem_type='multi_label_classification',
    id2label=dict(enumerate(CATS)), label2id={c: i for i, c in enumerate(CATS)}, ignore_mismatched_sizes=True)

class DS(Dataset):
    def __init__(self, df): self.t = [clean(x) for x in df.text]; self.y = list(df.y)
    def __len__(self): return len(self.t)
    def __getitem__(self, i):
        e = tok(self.t[i], truncation=True, max_length=96, padding='max_length')
        e['labels'] = torch.tensor(self.y[i], dtype=torch.float); return e

steps_per_epoch = len(train) // 32
args = TrainingArguments(output_dir='/content/ckpt', num_train_epochs=EPOCHS, per_device_train_batch_size=32,
    per_device_eval_batch_size=128, learning_rate=2e-5, weight_decay=0.01, warmup_steps=200,
    fp16=True, max_grad_norm=1.0,              # fp16 is fine for both on T4; grad clipping keeps DeBERTa stable
    eval_strategy='steps', eval_steps=max(500, steps_per_epoch // 2), save_strategy='steps',
    save_steps=max(500, steps_per_epoch // 2), load_best_model_at_end=True, metric_for_best_model='eval_loss',
    save_total_limit=1, report_to='none', logging_steps=200, dataloader_num_workers=2)
trainer = Trainer(model=model, args=args, train_dataset=DS(train), eval_dataset=DS(dev),
                  callbacks=[EarlyStoppingCallback(early_stopping_patience=2)])
trainer.train()""")

code(r"""# 8. Per-category thresholds on VALIDATION only
from sklearn.metrics import f1_score, precision_score, recall_score
def probs_for(texts, bs=256):
    model.eval(); out = []
    for i in range(0, len(texts), bs):
        e = tok([clean(t) for t in texts[i:i+bs]], truncation=True, max_length=96, padding=True, return_tensors='pt').to(model.device)
        with torch.no_grad(), torch.autocast('cuda', dtype=torch.float16): out.append(torch.sigmoid(model(**e).logits.float()).cpu().numpy())
    return np.vstack(out)
P = probs_for(list(dev.text)); Y = np.array(list(dev.y))
TH = {}
for j, c in enumerate(CATS):
    best = max(np.arange(0.2, 0.9, 0.02), key=lambda t: f1_score(Y[:, j], P[:, j] >= t, zero_division=0))
    TH[c] = round(float(best), 2)
print(TH)""")

code(r"""# 9. Final report: test (in-distribution) vs gold vs gold_slang, plus the old DistilBERT
def evaluate(df, labels_col):
    Yt = np.array([to_vec(x) for x in df[labels_col]]); harmful = Yt.max(1) == 1
    Pt = probs_for(list(df.text)); pred = np.column_stack([Pt[:, j] >= TH[c] for j, c in enumerate(CATS)])
    flag = pred.any(1)
    hn = df['hard_negative'].fillna(0).astype(bool).values if 'hard_negative' in df else np.zeros(len(df), bool)
    r = {'rows': len(df), 'Harmful messages caught': flag[harmful].mean(), 'Safe messages wrongly flagged': flag[~harmful].mean(),
         'Friendly banter wrongly flagged': flag[hn].mean() if hn.any() else np.nan,
         'macro F1 (6 categories)': np.mean([f1_score(Yt[:, j], pred[:, j], zero_division=0) for j in range(len(CATS))])}
    for j, c in enumerate(CATS):
        m = Yt[:, j] == 1
        r[f'  caught: {c}'] = pred[m, j].mean() if m.any() else np.nan
    return r, Pt, pred, flag

test['labels'] = test.cat
res_test, _, _, _ = evaluate(test, 'labels')
res_gold, PG, predG, flagG = evaluate(gold, 'categories')
res_slang, PS, predS, flagS = evaluate(gold_slang, 'categories')

old_res = {}
if os.path.exists(OLD_MODEL):
    old_tok = AutoTokenizer.from_pretrained(OLD_MODEL); old_m = AutoModelForSequenceClassification.from_pretrained(OLD_MODEL).cuda().eval()
    def old_clean(t):  # the old cleaner, deletes everything that isn't a-z0-9
        t = str(t).lower(); t = re.sub(r'https?://\S+|www\.\S+|@\w+', ' ', t); t = re.sub(r'[^a-z0-9\s]', ' ', t)
        return re.sub(r'\s+', ' ', t).strip()
    def old_flags(texts):
        op = []
        for i in range(0, len(texts), 128):
            e = old_tok([old_clean(t) for t in texts[i:i+128]], truncation=True, max_length=128, padding=True, return_tensors='pt').to('cuda')
            with torch.no_grad(): op.append(torch.softmax(old_m(**e).logits, -1)[:, 1].cpu().numpy())
        return np.concatenate(op) >= 0.85
    for name, df in [('old DistilBERT: gold', gold), ('old DistilBERT: gold_slang', gold_slang)]:
        of = old_flags(list(df.text)); Yo = np.array([to_vec(x) for x in df.categories]); h = Yo.max(1) == 1
        hn = df.hard_negative.fillna(0).astype(bool).values
        old_res[name] = {'rows': len(df), 'Harmful messages caught': of[h].mean(), 'Safe messages wrongly flagged': of[~h].mean(),
                         'Friendly banter wrongly flagged': of[hn].mean() if hn.any() else np.nan,
                         **{f'  caught: {c}': of[Yo[:, j] == 1].mean() if (Yo[:, j] == 1).any() else np.nan for j, c in enumerate(CATS)}}
else:
    print('old model not found at', OLD_MODEL)

report = pd.DataFrame({'test (70/15/15)': res_test, 'gold (500)': res_gold, 'gold_slang (120)': res_slang, **old_res}).round(3)
print(report.to_string())
print(f"\nSlang: caught {res_slang['Harmful messages caught']:.1%} / wrongly flagged {res_slang['Safe messages wrongly flagged']:.1%}")

def preds_frame(df, Pt, pred):
    o = df.copy()
    o['pred'] = ['|'.join(c for j, c in enumerate(CATS) if pred[i, j]) or 'none' for i in range(len(df))]
    o['max_prob'] = Pt.max(1).round(3)
    for j, c in enumerate(CATS): o[f'p_{c}'] = Pt[:, j].round(3)
    return o
gold_out, slang_out = preds_frame(gold, PG, predG), preds_frame(gold_slang, PS, predS)
pd.set_option('display.max_colwidth', 90)
for name, o, fl in [('gold', gold_out, flagG), ('gold_slang', slang_out, flagS)]:
    h = np.array([max(to_vec(x)) for x in o.categories]) == 1
    print(f'\n=== {name}: {int((h & ~fl).sum())} harmful MISSED (lowest scores) ===')
    print(o[h & ~fl].sort_values('max_prob')[['text', 'categories', 'max_prob']].head(20).to_string())
    print(f'=== {name}: {int((~h & fl).sum())} safe FLAGGED (highest) ===')
    print(o[~h & fl].sort_values('max_prob', ascending=False)[['text', 'pred', 'max_prob']].head(12).to_string())""")

code(r"""# 10. Save to Drive (and Hugging Face if an HF_TOKEN secret exists)
import json
trainer.save_model(OUT); tok.save_pretrained(OUT)
json.dump(TH, open(f'{OUT}/thresholds.json', 'w'), indent=2)
json.dump({'report': report.reset_index().to_dict('records'), 'split_table': split_table.to_dict(), 'thresholds': TH,
           'base_model': BASE, 'train_rows': len(train), 'epochs': EPOCHS}, open(f'{OUT}/metrics.json', 'w'), indent=2, default=float)
gold_out.to_csv(f'{OUT}/gold_predictions.csv', index=False)
slang_out.to_csv(f'{OUT}/gold_slang_predictions.csv', index=False)
pool[['text', 'cat', 'source', 'split']].to_csv(f'{OUT}/split_manifest.csv', index=False)
print('saved to', OUT, os.listdir(OUT))
try:
    from google.colab import userdata
    token = userdata.get('HF_TOKEN')
    from huggingface_hub import HfApi
    api = HfApi(token=token); repo = api.whoami()['name'] + f'/cyberbully-{MODEL_CHOICE}-v2-2'
    api.create_repo(repo, exist_ok=True, private=False); api.upload_folder(folder_path=OUT, repo_id=repo, ignore_patterns=['split_manifest.csv'])
    print('uploaded to https://huggingface.co/' + repo)
except Exception as e:
    print('Hugging Face upload skipped:', type(e).__name__)""")

nb = {"nbformat": 4, "nbformat_minor": 5,
      "metadata": {"accelerator": "GPU", "colab": {"gpuType": "T4"},
                   "kernelspec": {"name": "python3", "display_name": "Python 3"}},
      "cells": [{"cell_type": t, "metadata": {}, "source": s.splitlines(True),
                 **({"outputs": [], "execution_count": None} if t == "code" else {})} for t, s in CELLS]}
(HERE / "train_v2_2.ipynb").write_text(json.dumps(nb, indent=1))
print("wrote", len(CELLS), "cells")
