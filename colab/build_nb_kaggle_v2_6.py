"""Builds colab/kaggle_v2_6.ipynb for Kaggle (GPU T4/P100, Internet ON).
v2.6 (prep, Dec 22): same data as v2.5, but gold_blind3 is now held out of training like gold/slang/blind/blind2.
Add run-6 data here only after its error analysis, and write gold_blind4 first (blind-set rule).
v2.5 = v2.4 + 5.8k rows aimed at v2.4's errors (synthetic_phenomena2.csv): quiet threats, indirect self-harm pushes,
organised exclusion, image abuse, plus harmless twins and friendly roasts with emojis. Scored on gold_blind2 (new).
v2.3 = v2.2 + Measuring Hate Speech (UC Berkeley, CC-BY-4.0) + 3.2k contrast pairs.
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

md(r"""# CyberBully Guard v2.4: English multi-label model, real data + slang, clean 70/15/15 split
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
MAX_TRAIN_ROWS = 160_000   # keeps a T4 run <= ~40 min; Civil Comments 'safe' rows are cut first if exceeded
import torch, os, sys, subprocess, time
T0 = time.time()
def log(*a): print(f'[{(time.time() - T0) / 60:5.1f} min]', *a, flush=True)
assert torch.cuda.is_available(), 'Runtime -> Change runtime type -> T4 GPU'
print(torch.cuda.get_device_name(0))
# Kaggle: inputs are read-only under /kaggle/input; gather the CSVs into one folder by name.
import glob
PROJECT = '/kaggle/working'
DATA = '/kaggle/working/data'
os.makedirs(DATA, exist_ok=True)
# our private dataset holds the CSVs as split parts of one tar.xz (upload limit): reassemble once
parts = sorted(glob.glob('/kaggle/input/**/cbdata.part*', recursive=True))
if parts:
    subprocess.check_call(f"cat {' '.join(parts)} | xz -d | tar -x -C {DATA}", shell=True)
    print('unpacked', len(parts), 'parts ->', sorted(os.listdir(DATA)))
for f in glob.glob('/kaggle/input/**/*.csv', recursive=True) + glob.glob('/kaggle/input/**/*.xlsx', recursive=True):
    dst = os.path.join(DATA, os.path.basename(f))
    if not os.path.exists(dst): os.symlink(f, dst)
OUT  = f'{PROJECT}/models/{MODEL_CHOICE}_v2_6'
OLD_MODEL = f'{PROJECT}/models/distilbert_colab/distilbert_cyberbullying'
PREV_MODEL = f'{PROJECT}/models/roberta_v2_6'   # not on Kaggle: v2.4 is compared on the server side
os.makedirs(OUT, exist_ok=True)
def pip(*pk):
    try:
        subprocess.check_call([sys.executable, '-m', 'pip', 'install', '-q', *pk]); return True
    except Exception as e:
        print('pip install failed for', pk, type(e).__name__); return False
pip('transformers>=4.44', 'accelerate', 'openpyxl', 'datasets')
HAVE_DSK = pip('datasketch')
if HAVE_DSK:
    try: import datasketch
    except Exception: HAVE_DSK = False
print('near-duplicate grouping:', 'MinHash LSH (datasketch)' if HAVE_DSK else 'FALLBACK: exact + normalized-text grouping')
if MODEL_CHOICE == 'deberta': assert pip('sentencepiece', 'protobuf'), 'DeBERTa needs sentencepiece'
print(sorted(os.listdir(DATA)))""")

code(r"""# 2. Test sets + written teen-chat data (from the GitHub branch)
import pandas as pd, numpy as np, re, urllib.request, types
RAW = 'https://raw.githubusercontent.com/idocohenman-del/cyberbully-api/v2-server-decides'
gold       = pd.read_csv(f'{RAW}/eval/gold.csv')
gold_slang = pd.read_csv(f'{RAW}/eval/gold_slang.csv')
blind1 = pd.read_csv(f'{RAW}/eval/gold_blind.csv'); blind2 = pd.read_csv(f'{RAW}/eval/gold_blind2.csv')
blind3 = pd.read_csv(f'{RAW}/eval/gold_blind3.csv')   # run 6: held out like the others
SYN_FILES = {'syn_v1': 'synthetic_train.csv', 'syn_v2': 'synthetic_train_v2.csv',
             'syn_v3': 'synthetic_train_v3.csv', 'syn_slang': 'synthetic_slang.csv',
             'syn_safe_teen': 'synthetic_safe_teen.csv',
             'syn_contrast': 'synthetic_contrast.csv',
             'syn_phen': 'synthetic_phenomena.csv',
             'syn_phen2': 'synthetic_phenomena2.csv'}  # friendly teen-style texts (fixes 'texting style = bullying')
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
CC_MAP = {'insult': 'insult', 'identity_attack': 'identity_hate', 'threat': 'threat', 'sexual_explicit': 'sexual'}
CAPS = {'threat': 10**9, 'sexual': 10**9, 'identity_hate': 18000, 'insult': 24000, 'safe': 30000}
def cc_label(r):
    cs = [c for k, c in CC_MAP.items() if (r[k] or 0) >= 0.5]
    return '|'.join(cs) if cs else ('safe' if (r['toxicity'] or 0) < 0.05 else '')
def bucket(cat):   # which cap a row counts against
    for b in ['threat', 'sexual', 'identity_hate', 'insult']:
        if b in cat: return b
    return 'safe'
civil = pd.DataFrame(columns=['text', 'cat', 'source'])
try:
    log('Civil Comments: full download ...')
    cc = load_dataset('google/civil_comments', split='train').to_pandas()
    log('loaded', len(cc), 'rows')
    cc = cc[cc.text.str.len().between(3, 300)]
    pos = np.column_stack([cc[k].fillna(0).values >= 0.5 for k in CC_MAP])
    cc['cat'] = ['|'.join(c for c, p in zip(CC_MAP.values(), row) if p) for row in pos]
    cc.loc[(cc.cat == '') & (cc.toxicity < 0.05), 'cat'] = 'safe'
    cc = cc[cc.cat != ''].sample(frac=1, random_state=0)
    cc['b'] = cc.cat.map(bucket)
    civil = pd.concat([g.head(CAPS[b]) for b, g in cc.groupby('b')])[['text', 'cat']].assign(source='civil')
    del cc
except Exception as e:
    log('full load failed (', type(e).__name__, e, ') -> streaming fallback')
    try:
        got, rows = {b: 0 for b in CAPS}, []
        stream = load_dataset('google/civil_comments', split='train', streaming=True).shuffle(seed=0, buffer_size=20000)
        for i, r in enumerate(stream):
            if i and i % 100_000 == 0: log(f'  streamed {i:,} rows, kept', got)
            if i >= 1_200_000 or all(got[b] >= CAPS[b] for b in ['identity_hate', 'insult', 'safe']) and i > 600_000: break
            t = r['text'] or ''
            if not (3 <= len(t) <= 300): continue
            c = cc_label(r)
            if not c: continue
            b = bucket(c)
            if got[b] < CAPS[b]: got[b] += 1; rows.append((t, c))
        civil = pd.DataFrame(rows, columns=['text', 'cat']).assign(source='civil')
    except Exception as e2:
        log('Civil Comments unavailable, continuing without it:', type(e2).__name__, e2)
civil = civil.drop_duplicates('text')
log('civil comments kept:', len(civil))
if len(civil): print(civil.cat.str.split('|').explode().value_counts().to_string())""")

code(r"""# 5. Gen-Z slang dictionary: its example sentences become SAFE hard negatives (slang used normally)
genz = pd.DataFrame(columns=['text', 'cat', 'source'])
try:
    gz = load_dataset('MLBtrio/genz-slang-dataset', split='train').to_pandas()
    print(gz.columns.tolist(), len(gz))
    BAD_DESC = re.compile(r'insult|derogat|offensive|mock|kill|suicid|\bdie\b|death|sex|hate|slur|racis|stupid|ugly|threat', re.I)
    def harmful_like(t):
        return bool(rr.SELF_HARM.search(t) or rr.THREAT.search(t) or rr.SEXUAL.search(t) or rr.SLUR.search(t)
                    or rr.EXCLUSION.search(t) or (rr.INSULT.search(t) and rr.TARGET.search(t)) or rr.IDENTITY.search(t))
    gz = gz.dropna(subset=['Example'])
    desc = gz['Description'].fillna('') if 'Description' in gz else pd.Series('', index=gz.index)
    keep = ~desc.str.contains(BAD_DESC) & ~gz.Example.astype(str).map(harmful_like)
    genz = pd.DataFrame({'text': gz.Example[keep].astype(str).str.strip('"\' '), 'cat': 'safe', 'source': 'genz_slang'})
    print('genz safe examples kept', len(genz), 'dropped', int((~keep).sum()))
except Exception as e:
    print('WARNING: Gen-Z slang dataset skipped:', type(e).__name__, e)""")

code(r"""# 5b. Measuring Hate Speech (UC Berkeley D-Lab, CC-BY-4.0): ~40k social-media comments,
# each rated by several annotators on insult / humiliate / violence / dehumanize + an IRT hate score.
# Averaged per comment. Its counter-speech (supportive comments about groups) is a great hard negative.
mhs = pd.DataFrame(columns=['text', 'cat', 'source'])
try:
    m = load_dataset('ucberkeley-dlab/measuring-hate-speech', split='train').to_pandas()
    a = m.groupby('comment_id').agg(text=('text', 'first'), insult=('insult', 'mean'), humiliate=('humiliate', 'mean'),
                                    violence=('violence', 'mean'), hs=('hate_speech_score', 'first'))
    a = a[a.text.str.len().between(3, 300)]
    def mlab(r):
        c = []
        if r.violence >= 2.5: c.append('threat')
        if r.hs >= 1.0: c.append('identity_hate')
        if (r.insult >= 2.5 or r.humiliate >= 2.5) and r.hs < 1.0: c.append('insult')
        if c: return '|'.join(c)
        return 'safe' if (r.hs <= -1.0 and r.insult < 1.0 and r.violence < 0.5) else ''
    a['cat'] = a.apply(mlab, axis=1)
    mhs = a[a.cat != ''][['text', 'cat']].assign(source='mhs')
    print('MHS kept', len(mhs)); print(mhs.cat.str.split('|').explode().value_counts().to_string())
except Exception as e:
    print('WARNING: Measuring Hate Speech skipped:', type(e).__name__, e)""")

code(r"""# 6. Pool everything -> dedup -> group near-duplicates -> stratified 70/15/15 split
syn_rows = pd.DataFrame({'text': synth.text,
                         'cat': ['|'.join(c for c, v in zip(CATS, to_vec(x)) if v) or 'safe' for x in synth.categories],
                         'source': synth.source})
pool = pd.concat([old[['text', 'cat', 'source']], civil, genz, mhs, syn_rows], ignore_index=True)
pool['text'] = pool.text.astype(str)
key = lambda t: re.sub(r'\s+', ' ', re.sub(r'[^a-z0-9 ]', '', str(t).lower())).strip()
pool['key'] = pool.text.map(key)
pool = pool[pool.key.str.len() >= 3]
n0 = len(pool)
conflict = pool.groupby('key').cat.nunique()                 # same text, different labels -> drop all copies
pool = pool[~pool.key.isin(conflict[conflict > 1].index)].drop_duplicates('key').reset_index(drop=True)
log(f'pooled {n0} -> {len(pool)} after exact dedup / label conflicts')

if HAVE_DSK:
    from datasketch import MinHash, MinHashLSH
    def mh(t):   # same seed -> same permutations; no hand-copied permutations (datasketch >= 2 rejects that)
        g = {t[i:i+5] for i in range(max(1, len(t) - 4))}
        m = MinHash(num_perm=64, seed=1); m.update_batch([x.encode() for x in g]); return m
    parent = list(range(len(pool)))
    def find(i):
        while parent[i] != i: parent[i] = parent[parent[i]]; i = parent[i]
        return i
    lsh = MinHashLSH(threshold=0.7, num_perm=64)
    for i, t in enumerate(pool.key):
        if i and i % 20_000 == 0: log(f'  near-dup grouping {i:,}/{len(pool):,}')
        m = mh(t)
        for j in lsh.query(m): parent[find(i)] = find(j)
        lsh.insert(i, m)
    pool['group'] = [find(i) for i in range(len(pool))]
    held = [key(t) for t in pd.concat([gold.text, gold_slang.text, blind1.text, blind2.text, blind3.text])]
    leak = {pool.group[j] for t in held for j in lsh.query(mh(t))}
else:
    # fallback: group rows whose normalized text matches after dropping digits and word order
    coarse = lambda t: ' '.join(sorted(set(re.sub(r'\d+', '', key(t)).split())))
    pool['group'] = pool.key.map(coarse).factorize()[0]
    held = {coarse(t) for t in pd.concat([gold.text, gold_slang.text, blind1.text, blind2.text, blind3.text])}
    leak = set(pool.group[pool.key.map(coarse).isin(held)])
log('groups:', pool.group.nunique(), '| removed for gold/gold_slang similarity:', int(pool.group.isin(leak).sum()))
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
over = len(tr) + 2 * int(written.sum()) - MAX_TRAIN_ROWS
if over > 0:   # cut Civil Comments 'safe' rows from TRAIN first (val/test untouched)
    cs = tr.index[(tr.source == 'civil') & (tr.cat == 'safe')]
    cut = min(over, max(0, len(cs) - 5000))
    tr = tr.drop(pd.Series(cs).sample(cut, random_state=3)); written = tr.source.str.startswith('syn_')
    log(f'train over {MAX_TRAIN_ROWS:,}: removed {cut:,} Civil Comments safe rows from train')
copies = 2 if len(tr) + 2 * int(written.sum()) <= MAX_TRAIN_ROWS else 1   # still too big -> oversample x2 instead of x3
train = pd.concat([tr] + [tr[written]] * copies).sample(frac=1, random_state=2).reset_index(drop=True)
EPOCHS = 2 if (len(train) > 150_000 or MODEL_CHOICE == 'deberta') else 3
log('train rows (after oversampling)', len(train), '| val', len(dev), '| test', len(test), '| epochs', EPOCHS)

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
args = TrainingArguments(output_dir='/tmp/ckpt', num_train_epochs=EPOCHS, per_device_train_batch_size=32,
    per_device_eval_batch_size=128, learning_rate=2e-5, weight_decay=0.01, warmup_steps=200,
    fp16=True, max_grad_norm=1.0,              # fp16 is fine for both on T4; grad clipping keeps DeBERTa stable
    eval_strategy='steps', eval_steps=max(500, steps_per_epoch // 2), save_strategy='steps',
    save_steps=max(500, steps_per_epoch // 2), load_best_model_at_end=True, metric_for_best_model='eval_loss',
    save_total_limit=1, report_to='none', logging_steps=200, dataloader_num_workers=2)
trainer = Trainer(model=model, args=args, train_dataset=DS(train), eval_dataset=DS(dev),
                  callbacks=[EarlyStoppingCallback(early_stopping_patience=2)])
log('training ...'); trainer.train(); log('training done')""")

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
DETAIL = {}
def per_cat_detail(Yt, pred, flag, harmful, hn):
    d = {c: {'P': precision_score(Yt[:, j], pred[:, j], zero_division=0), 'R': recall_score(Yt[:, j], pred[:, j], zero_division=0),
             'F1': f1_score(Yt[:, j], pred[:, j], zero_division=0), 'n': int(Yt[:, j].sum())} for j, c in enumerate(CATS)}
    d['_summary'] = {'macro_F1': np.mean([d[c]['F1'] for c in CATS]), 'harmful_recall': flag[harmful].mean(),
                     'FP_safe': flag[~harmful].mean(), 'FP_hard_negative': flag[hn].mean() if hn.any() else np.nan}
    return d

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
    DETAIL[id(df)] = per_cat_detail(Yt, pred, flag, harmful, hn)
    return r, Pt, pred, flag

test['labels'] = test.cat
res_test, _, _, _ = evaluate(test, 'labels')
res_gold, PG, predG, flagG = evaluate(gold, 'categories')
res_slang, PS, predS, flagS = evaluate(gold_slang, 'categories')
DET = {'test': DETAIL[id(test)], 'gold': DETAIL[id(gold)], 'gold_slang': DETAIL[id(gold_slang)]}
log('evaluated test / gold / gold_slang')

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


code(r"""# 11. report.md: new model vs old DistilBERT vs roberta_v2_3 (if present)
def md_table(df):
    try: return df.to_markdown()
    except Exception: return '```\n' + df.to_string() + '\n```'
def fmt(x): return '—' if x is None or (isinstance(x, float) and np.isnan(x)) else f'{x:.3f}'
models = {f'{MODEL_CHOICE}_v2_6': DET}
# roberta_v2_1: same cleaner, its own thresholds. NOTE: its training data overlaps parts of the v2.2 test split.
if os.path.exists(f'{PREV_MODEL}/config.json'):
    log('scoring roberta_v2_3 for comparison ...')
    ptok = AutoTokenizer.from_pretrained(PREV_MODEL); pm = AutoModelForSequenceClassification.from_pretrained(PREV_MODEL).cuda().eval()
    pth = json.load(open(f'{PREV_MODEL}/thresholds.json'))
    def prev_detail(df, col):
        Yt = np.array([to_vec(x) for x in df[col]]); h = Yt.max(1) == 1
        hn = df['hard_negative'].fillna(0).astype(bool).values if 'hard_negative' in df else np.zeros(len(df), bool)
        out = []
        for i in range(0, len(df), 256):
            e = ptok([clean(t) for t in df.text[i:i+256]], truncation=True, max_length=96, padding=True, return_tensors='pt').to('cuda')
            with torch.no_grad(): out.append(torch.sigmoid(pm(**e).logits).cpu().numpy())
        Pp = np.vstack(out); pred = np.column_stack([Pp[:, j] >= pth.get(c, 0.5) for j, c in enumerate(CATS)])
        return per_cat_detail(Yt, pred, pred.any(1), h, hn)
    models['roberta_v2_3'] = {'test': prev_detail(test, 'labels'), 'gold': prev_detail(gold, 'categories'),
                              'gold_slang': prev_detail(gold_slang, 'categories')}
    del pm; torch.cuda.empty_cache()
else:
    print('roberta_v2_3 not found at', PREV_MODEL, '- skipped in report')

L = [f'# CyberBully Guard {MODEL_CHOICE}_v2_2 report', '', f'Base model `{BASE}` · train rows {len(train):,} · epochs {EPOCHS} · thresholds (from validation) `{TH}`', '',
     '## Rows per split', '', md_table(split_table), '']
L += ['## Summary', '', '| model | set | macro F1 | harmful caught | FP on safe | FP on hard negatives |', '|---|---|---|---|---|---|']
for mname, det in models.items():
    for sname, d in det.items():
        x = d['_summary']; L.append(f"| {mname} | {sname} | {fmt(x['macro_F1'])} | {fmt(x['harmful_recall'])} | {fmt(x['FP_safe'])} | {fmt(x['FP_hard_negative'])} |")
for name, r in old_res.items():   # old model is binary: no per-category precision
    L.append(f"| old DistilBERT | {name.split(': ')[1]} | — | {fmt(r['Harmful messages caught'])} | {fmt(r['Safe messages wrongly flagged'])} | {fmt(r['Friendly banter wrongly flagged'])} |")
for sname in ['test', 'gold', 'gold_slang']:
    L += ['', f'## Per category: {sname}', '', '| category | n | ' + ' | '.join(f'{m} P / R / F1' for m in models) + ' |',
          '|---|---|' + '---|' * len(models)]
    for c in CATS:
        L.append(f"| {c} | {DET[sname][c]['n']} | " + ' | '.join(
            f"{fmt(models[m][sname][c]['P'])} / {fmt(models[m][sname][c]['R'])} / {fmt(models[m][sname][c]['F1'])}" for m in models) + ' |')
L += ['', 'Notes: test = in-distribution 15% split (same sources as training). gold / gold_slang = held-out written teen chat, '
      'never used for training or tuning. Civil Comments are news-site comments (adult register). '
      'roberta_v2_3 saw some of the v2.2 test-split sources during its own training, so its test column is optimistic.']
os.makedirs(f'{PROJECT}/models/roberta_v2_6', exist_ok=True)
for path in {f'{OUT}/report.md', f'{PROJECT}/models/roberta_v2_6/report.md'}:
    open(path, 'w').write('\n'.join(L))
print('\n'.join(L)); log('report written to', OUT)""")


code(r"""# 9. Blind test set (never used for training, tuning or analysis) + int8 ONNX export for the server
import urllib.request
RAWC = RAW
MODELS = ['roberta_v2_6']
BLIND = 'gold_blind2.csv'
exec(urllib.request.urlopen(f'{RAWC}/colab/eval_blind.py').read().decode())
SRC = f'{PROJECT}/models/roberta_v2_6'
exec(urllib.request.urlopen(f'{RAWC}/colab/export_onnx.py').read().decode())
print('KAGGLE RUN 5 DONE')""")

nb = {"nbformat": 4, "nbformat_minor": 5,
      "metadata": {"accelerator": "GPU", "colab": {"gpuType": "T4"},
                   "kernelspec": {"name": "python3", "display_name": "Python 3"}},
      "cells": [{"cell_type": t, "metadata": {}, "source": s.splitlines(True),
                 **({"outputs": [], "execution_count": None} if t == "code" else {})} for t, s in CELLS]}
(HERE / "kaggle_v2_6.ipynb").write_text(json.dumps(nb, indent=1))
print("wrote", len(CELLS), "cells")
