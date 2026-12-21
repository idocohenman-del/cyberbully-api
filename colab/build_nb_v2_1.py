"""Builds colab/train_v2_1.ipynb (run: python3 colab/build_nb_v2_1.py).
v2.1 = v2 + rule-based relabelling of public data into the 6 categories, the hard-case
training set (synthetic_train_v2.csv), error analysis and saved gold predictions."""
import json
from pathlib import Path

CELLS = []
md = lambda s: CELLS.append(("markdown", s))
code = lambda s: CELLS.append(("code", s))

md("""# CyberBully Guard v2.1: multi-label English model, relabelled data
Runtime → Change runtime type → **T4 GPU**, then run all cells top to bottom.

* Old public datasets, cleaned: conflicting labels removed, mislabeled insults removed,
  noisy "offensive = bullying" dropped, each source capped so Wikipedia stops dominating.
* Public positives re-assigned to the right category by `data_new/relabel_rules.py`
  (threat / self-harm / sexual / exclusion / identity hate), untargeted swearing dropped.
* Plus 4.5k written teen-chat messages (v1 + hard cases v2) with categories.
* Evaluated on the 500-message gold set, against the old DistilBERT.""")

code("""# 1. GPU + Drive
import torch, os, sys, subprocess
assert torch.cuda.is_available(), 'Runtime -> Change runtime type -> T4 GPU'
print(torch.cuda.get_device_name(0))
from google.colab import drive
drive.mount('/content/drive')
PROJECT = '/content/drive/MyDrive/CyberBullying_2.0'
DATA = f'{PROJECT}/data'
OUT  = f'{PROJECT}/models/roberta_v2_1'
OLD_MODEL = f'{PROJECT}/models/distilbert_colab/distilbert_cyberbullying'
os.makedirs(OUT, exist_ok=True)
subprocess.check_call([sys.executable, '-m', 'pip', 'install', '-q', 'transformers>=4.44', 'accelerate', 'openpyxl'])
print(sorted(os.listdir(DATA)))""")

code("""# 2. Gold test set + written training data (from the GitHub branch)
import pandas as pd
RAW = 'https://raw.githubusercontent.com/idocohenman-del/cyberbully-api/v2-server-decides'
gold  = pd.read_csv(f'{RAW}/eval/gold.csv')
synth = pd.concat([pd.read_csv(f'{RAW}/data_new/synthetic_train.csv'),
                   pd.read_csv(f'{RAW}/data_new/synthetic_train_v2.csv')], ignore_index=True)
import urllib.request, types
rr = types.ModuleType('relabel_rules')
exec(urllib.request.urlopen(f'{RAW}/data_new/relabel_rules.py').read().decode(), rr.__dict__)
CATS = ['insult', 'exclusion', 'threat', 'sexual', 'self_harm', 'identity_hate']
def to_vec(s):
    s = set(str(s).split('|')) - {'none', 'nan', ''}
    return [1.0 if c in s else 0.0 for c in CATS]
print(len(gold), len(synth))""")

code("""# 3. Old public data, cleaned and mapped to categories
import re, numpy as np
rng = np.random.default_rng(0)
INSULT_WORDS = r'\\b(stupid|idiot|ugly|suck|fat|dumb|loser|disgusting|pathetic|worthless|moron|retard|trash)\\b'

def load(name, file, text, label, mapping, **kw):
    path = f'{DATA}/{file}'
    if not os.path.exists(path):
        print('missing', file); return None
    df = pd.read_excel(path, **kw) if file.endswith('xlsx') else pd.read_csv(path, **kw)
    df = df[[text, label]].dropna()
    df.columns = ['text', 'raw']
    df['raw'] = df['raw'].astype(str).str.strip().str.lower()
    df['cat'] = df['raw'].map({str(k).lower(): v for k, v in mapping.items()})
    df = df.dropna(subset=['cat'])
    df['source'] = name
    return df[['text', 'cat', 'source']]

S = []  # cat: 'safe' or a category name
S.append(load('cb_tweets', 'cyberbullying_tweets.csv', 'tweet_text', 'cyberbullying_type',
              {'not_cyberbullying': 'safe', 'age': 'insult', 'ethnicity': 'identity_hate',
               'gender': 'identity_hate', 'religion': 'identity_hate', 'other_cyberbullying': 'insult'}))
# Davidson: only clear hate and clearly neutral. "offensive" (casual swearing) is dropped:
# it taught the old model that "holy shit that goal" is bullying.
S.append(load('davidson', 'labeled_data.csv', 'tweet', 'class', {0: 'identity_hate', 2: 'safe'}))
S.append(load('attack', '../config/attack_parsed_dataset.csv' if not os.path.exists(f'{DATA}/attack_parsed_dataset.csv') else 'attack_parsed_dataset.csv',
              'Text', 'oh_label', {0: 'safe', 1: 'insult'}))
S.append(load('jigsaw', 'train.csv', 'comment_text', 'malignant', {0: 'safe', 1: 'insult'}))
S.append(load('racism', 'twitter_racism_parsed_dataset.csv', 'Text', 'oh_label', {0: 'safe', 1: 'identity_hate'}))
S.append(load('sexism', 'twitter_sexism_parsed_dataset.csv', 'Text', 'oh_label', {0: 'safe', 1: 'identity_hate'}))
S.append(load('hatexplain', 'final_hateXplain.csv', 'comment', 'label', {'normal': 'safe', 'hatespeech': 'identity_hate', 'offensive': 'insult'}))
# cb_types dropped: 8k rows but only ~20 templated sentences
S.append(load('insult', 'dataset (2).csv', 'Comment', 'Insult', {0: 'safe', 1: 'insult'}))
dyn = load('dyn_hate', '../config/2020-12-31-DynamicallyGeneratedHateDataset-entries-v0.1.csv'
           if not os.path.exists(f'{DATA}/2020-12-31-DynamicallyGeneratedHateDataset-entries-v0.1.csv')
           else '2020-12-31-DynamicallyGeneratedHateDataset-entries-v0.1.csv',
           'text', 'label', {'hate': 'identity_hate', 'nothate': 'safe'})
if dyn is not None:
    # 'nothate' there means "not hate against a group" and includes plain insults
    # like "blonde people suck" - those must not be taught as safe.
    bad = (dyn.cat == 'safe') & dyn.text.str.contains(INSULT_WORDS, case=False, regex=True)
    print('dyn_hate: dropped', bad.sum(), 'insults labelled safe')
    S.append(dyn[~bad])
old = pd.concat([s for s in S if s is not None], ignore_index=True)
# Re-assign public positives to the right categories (multi-label); [] = drop (untargeted swearing)
old['cats'] = [() if c == 'safe' else tuple(rr.relabel(t, c)) for t, c in zip(old.text, old.cat)]
dropped = (old.cat != 'safe') & (old.cats.map(len) == 0)
print('relabel: dropped', int(dropped.sum()), 'untargeted-swearing rows')
old = old[~dropped]
old['cat'] = [ 'safe' if not cs else '|'.join(cs) for cs in old.cats]
print(old[old.cat != 'safe'].cat.str.split('|').explode().value_counts().to_string())

def norm(t): return re.sub(r'\\s+', ' ', str(t).lower()).strip()
old['key'] = old.text.map(norm)
old = old[old.text.str.len().between(3, 600)]
# Same text with different labels across sources → drop it entirely.
conflict = old.groupby('key').cat.nunique()
old = old[~old.key.isin(conflict[conflict > 1].index)].drop_duplicates('key')
# Cap each source so 100k Wikipedia comments don't drown teen chat: 6k safe + 6k harmful max.
parts = []
for (src, is_safe), g in old.groupby(['source', old.cat == 'safe']):
    parts.append(g.sample(min(len(g), 6000), random_state=0))
old = pd.concat(parts)
print(old.groupby(['source', 'cat']).size().unstack(fill_value=0))""")

code("""# 4. Assemble train / dev
def vec_from_cat(c): s = set(c.split('|')); return [1.0 if k in s else 0.0 for k in CATS]
old_rows = pd.DataFrame({'text': old.text, 'y': old.cat.map(vec_from_cat)})
syn_rows = pd.DataFrame({'text': synth.text, 'y': synth.categories.map(to_vec)})
syn_tr = syn_rows.sample(frac=0.85, random_state=1); syn_dev = syn_rows.drop(syn_tr.index)
old_tr = old_rows.sample(frac=0.95, random_state=1); old_dev = old_rows.drop(old_tr.index)
# Written teen-chat rows are the target domain: show them 4x per epoch.
train = pd.concat([old_tr] + [syn_tr] * 4).sample(frac=1, random_state=2).reset_index(drop=True)
dev = pd.concat([old_dev, syn_dev]).reset_index(drop=True)
gold_keys = set(gold.text.map(norm))
train = train[~train.text.map(norm).isin(gold_keys)]
print('train', len(train), 'dev', len(dev))""")

code("""# 5. Train twitter-roberta (multi-label)
import re
from torch.utils.data import Dataset
from transformers import (AutoTokenizer, AutoModelForSequenceClassification, TrainingArguments, Trainer)
BASE = 'cardiffnlp/twitter-roberta-base'
PREFIX = re.compile(r'^\\s*[^:\\n]{1,30}?:\\s+(?=\\S)')
def clean(t):   # same as api/predictor.py
    t = PREFIX.sub('', str(t), count=1)
    t = re.sub(r'https?://\\S+|www\\.\\S+', ' http ', t); t = re.sub(r'@\\w+', '@user', t)
    t = re.sub(r'(.)\\1{3,}', r'\\1\\1\\1', t)
    return re.sub(r'\\s+', ' ', t).strip()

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

args = TrainingArguments(output_dir='/content/ckpt', num_train_epochs=3, per_device_train_batch_size=32,
    per_device_eval_batch_size=64, learning_rate=2e-5, weight_decay=0.01, warmup_steps=200, fp16=True,
    eval_strategy='epoch', save_strategy='epoch', load_best_model_at_end=True,
    metric_for_best_model='eval_loss', save_total_limit=1, report_to='none', logging_steps=200)
trainer = Trainer(model=model, args=args, train_dataset=DS(train), eval_dataset=DS(dev))
trainer.train()""")

code("""# 6. Calibrate one threshold per category on DEV (never on gold)
from sklearn.metrics import f1_score
def probs_for(texts, bs=128):
    model.eval(); out = []
    for i in range(0, len(texts), bs):
        e = tok([clean(t) for t in texts[i:i+bs]], truncation=True, max_length=96, padding=True, return_tensors='pt').to(model.device)
        with torch.no_grad(): out.append(torch.sigmoid(model(**e).logits).cpu().numpy())
    return np.vstack(out)
P = probs_for(list(dev.text)); Y = np.array(list(dev.y))
TH = {}
for j, c in enumerate(CATS):
    best = max(np.arange(0.2, 0.9, 0.02), key=lambda t: f1_score(Y[:, j], P[:, j] >= t, zero_division=0))
    TH[c] = round(float(best), 2)
print(TH)""")

code("""# 7. Gold set: new model vs old DistilBERT
from sklearn.metrics import precision_score, recall_score
G = np.array(list(gold.categories.map(to_vec))); harmful = G.max(1) == 1
PG = probs_for(list(gold.text)); pred = np.column_stack([PG[:, j] >= TH[c] for j, c in enumerate(CATS)])
new_flag = pred.any(1)

old_tok = AutoTokenizer.from_pretrained(OLD_MODEL); old_m = AutoModelForSequenceClassification.from_pretrained(OLD_MODEL).cuda().eval()
def old_clean(t):  # the old cleaner, deletes everything that isn't a-z0-9
    t = str(t).lower(); t = re.sub(r'https?://\\S+|www\\.\\S+|@\\w+', ' ', t); t = re.sub(r'[^a-z0-9\\s]', ' ', t)
    return re.sub(r'\\s+', ' ', t).strip()
op = []
for i in range(0, len(gold), 128):
    e = old_tok([old_clean(t) for t in gold.text[i:i+128]], truncation=True, max_length=128, padding=True, return_tensors='pt').to('cuda')
    with torch.no_grad(): op.append(torch.softmax(old_m(**e).logits, -1)[:, 1].cpu().numpy())
old_flag = np.concatenate(op) >= 0.85

hn = gold.get('hard_negative', pd.Series([0]*len(gold))).fillna(0).astype(bool).values
rows = [('Harmful messages caught', old_flag[harmful].mean(), new_flag[harmful].mean()),
        ('Safe messages wrongly flagged', old_flag[~harmful].mean(), new_flag[~harmful].mean()),
        ('Friendly banter wrongly flagged', old_flag[hn].mean() if hn.any() else np.nan, new_flag[hn].mean() if hn.any() else np.nan)]
for j, c in enumerate(CATS):
    m = G[:, j] == 1
    rows.append((f'  caught: {c}', old_flag[m].mean(), new_flag[m].mean()))
report = pd.DataFrame(rows, columns=['metric', 'old model', 'new model']).set_index('metric').round(3)
per_cat = pd.DataFrame({c: {'precision': precision_score(G[:, j], pred[:, j], zero_division=0),
                            'recall': recall_score(G[:, j], pred[:, j], zero_division=0)} for j, c in enumerate(CATS)}).T.round(3)
print(report.to_string()); print(); print(per_cat.to_string())

# Error analysis: what does it still get wrong?
gold_out = gold.copy()
gold_out['pred'] = ['|'.join(c for j, c in enumerate(CATS) if pred[i, j]) or 'none' for i in range(len(gold))]
gold_out['max_prob'] = PG.max(1).round(3)
gold_out['old_flag'] = old_flag
for j, c in enumerate(CATS): gold_out[f'p_{c}'] = PG[:, j].round(3)
misses = gold_out[harmful & ~new_flag].sort_values('max_prob')
fps = gold_out[~harmful & new_flag].sort_values('max_prob', ascending=False)
pd.set_option('display.max_colwidth', 90)
print(f'\\n=== {len(misses)} harmful messages MISSED (25 lowest scores) ===')
print(misses[['text', 'categories', 'max_prob']].head(25).to_string())
print(f'\\n=== {len(fps)} safe messages FLAGGED (15 highest) ===')
print(fps[['text', 'pred', 'max_prob']].head(15).to_string())""")

code("""# 8. Save to Drive (and to Hugging Face if an HF_TOKEN secret exists)
import json
trainer.save_model(OUT); tok.save_pretrained(OUT)
json.dump(TH, open(f'{OUT}/thresholds.json', 'w'), indent=2)
json.dump({'gold_vs_old': report.reset_index().to_dict('records'), 'per_category': per_cat.reset_index().to_dict('records'),
           'thresholds': TH, 'base_model': BASE, 'train_rows': len(train)}, open(f'{OUT}/metrics.json', 'w'), indent=2, default=float)
gold_out.to_csv(f'{OUT}/gold_predictions.csv', index=False)
print('saved to', OUT, os.listdir(OUT))
try:
    from google.colab import userdata
    token = userdata.get('HF_TOKEN')
    from huggingface_hub import HfApi
    api = HfApi(token=token); repo = api.whoami()['name'] + '/cyberbully-roberta-v2-1'
    api.create_repo(repo, exist_ok=True, private=False); api.upload_folder(folder_path=OUT, repo_id=repo)
    print('uploaded to https://huggingface.co/' + repo)
except Exception as e:
    print('Hugging Face upload skipped:', type(e).__name__)""")

nb = {"nbformat": 4, "nbformat_minor": 5,
      "metadata": {"accelerator": "GPU", "colab": {"gpuType": "T4"},
                   "kernelspec": {"name": "python3", "display_name": "Python 3"}},
      "cells": [{"cell_type": t, "metadata": {}, "source": s.splitlines(True),
                 **({"outputs": [], "execution_count": None} if t == "code" else {})} for t, s in CELLS]}
Path(__file__).with_name("train_v2_1.ipynb").write_text(json.dumps(nb, indent=1))
print("wrote", len(CELLS), "cells")
