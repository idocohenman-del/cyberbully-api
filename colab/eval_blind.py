"""Score models on eval/gold_blind.csv: 130 fresh messages, written after the v2.3 error analysis
and never used for training, tuning or analysis. This is the fair head-to-head for v2.3 vs v2.4.

In Colab (Drive mounted):
    MODELS = ['roberta_v2_3', 'roberta_v2_4']
    exec(urllib.request.urlopen(RAW + '/colab/eval_blind.py').read().decode())
Writes models/blind_report.json and prints a table.
"""
import json, re, urllib.request
import numpy as np, pandas as pd, torch
from transformers import AutoTokenizer, AutoModelForSequenceClassification

PROJECT = globals().get('PROJECT', '/content/drive/MyDrive/CyberBullying_2.0')
RAW = 'https://raw.githubusercontent.com/idocohenman-del/cyberbully-api/v2-server-decides'
MODELS = globals().get('MODELS', ['roberta_v2_3', 'roberta_v2_4'])
PREFIX = re.compile(r'^\s*[^:\n]{1,30}?:\s+(?=\S)')


def clean(t):
    t = PREFIX.sub('', str(t), count=1)
    t = re.sub(r'https?://\S+|www\.\S+', ' http ', t); t = re.sub(r'@\w+', '@user', t)
    t = re.sub(r'(.)\1{3,}', r'\1\1\1', t)
    return re.sub(r'\s+', ' ', t).strip()


BLIND = globals().get('BLIND', 'gold_blind.csv')
blind = pd.read_csv(f'{RAW}/eval/{BLIND}')
harm = blind.categories.fillna('none').ne('none').values
hn = blind.hard_negative.fillna(False).astype(bool).values
dev = 'cuda' if torch.cuda.is_available() else 'cpu'
report = {}
for name in MODELS:
    d = f'{PROJECT}/models/{name}'
    try:
        tok = AutoTokenizer.from_pretrained(d)
        m = AutoModelForSequenceClassification.from_pretrained(d).to(dev).eval()
    except Exception as e:
        print('skip', name, type(e).__name__, e); continue
    labels = [m.config.id2label[i] for i in range(m.config.num_labels)]
    th = json.load(open(f'{d}/thresholds.json'))
    P = []
    for i in range(0, len(blind), 64):
        e = tok([clean(t) for t in blind.text[i:i + 64]], truncation=True, max_length=96, padding=True,
                return_tensors='pt').to(dev)
        with torch.no_grad():
            P.append(torch.sigmoid(m(**e).logits).cpu().numpy())
    P = np.vstack(P)
    F = P >= np.array([th[c] for c in labels])
    flag = F.any(1)
    r = {'caught': float(flag[harm].mean()), 'safe_fp': float(flag[~harm].mean()),
         'hard_negative_fp': float(flag[~harm & hn].mean()) if (~harm & hn).any() else None}
    for j, c in enumerate(labels):
        mask = blind.categories.fillna('').str.contains(c).values
        if mask.any():
            r[f'recall_{c}'] = float(F[mask, j].mean())
    r['missed'] = list(blind.text[harm & ~flag])
    r['false_alarms'] = list(blind.text[~harm & flag])
    report[name] = r
    del m; torch.cuda.empty_cache()
json.dump(report, open(f'{PROJECT}/models/blind_report_' + BLIND.replace('.csv', '') + '.json', 'w'), indent=2)
print(pd.DataFrame({k: {x: v for x, v in r.items() if not isinstance(v, list)} for k, r in report.items()}).round(3).to_string())
for k, r in report.items():
    print(f'\n{k} missed:', r['missed']); print(f'{k} false alarms:', r['false_alarms'])
print('BLIND EVAL DONE')
