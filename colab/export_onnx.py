"""Shrink a trained model for the 512 MB Render server: ONNX + dynamic int8 quantization.

Run in Colab after Drive is mounted:
    exec(urllib.request.urlopen(RAW + '/colab/export_onnx.py').read().decode())
It reads  MyDrive/CyberBullying_2.0/models/roberta_v2_3   (or SRC if you set it first)
and writes MyDrive/CyberBullying_2.0/models/roberta_v2_3_onnx with:
    model.onnx (int8), config.json, tokenizer files, thresholds.json, metrics.json, onnx_check.json
Then it re-scores eval/gold.csv with the int8 model and compares against the full model,
so we know compression didn't cost accuracy.
"""
import json, os, re, shutil, subprocess, sys, time

subprocess.check_call([sys.executable, '-m', 'pip', 'install', '-q', 'onnx', 'onnxruntime', 'onnxscript'])
import numpy as np, pandas as pd, torch, onnxruntime as ort
from onnxruntime.quantization import quantize_dynamic, QuantType
from transformers import AutoTokenizer, AutoModelForSequenceClassification

PROJECT = globals().get('PROJECT', '/content/drive/MyDrive/CyberBullying_2.0')
SRC = globals().get('SRC', f'{PROJECT}/models/roberta_v2_3')
DST = SRC.rstrip('/') + '_onnx'
RAW = 'https://raw.githubusercontent.com/idocohenman-del/cyberbully-api/v2-server-decides'
CATS = ['insult', 'exclusion', 'threat', 'sexual', 'self_harm', 'identity_hate']
t0 = time.time()
log = lambda *a: print(f'[{(time.time() - t0) / 60:5.1f} min]', *a, flush=True)

os.makedirs(DST, exist_ok=True)
tok = AutoTokenizer.from_pretrained(SRC)
model = AutoModelForSequenceClassification.from_pretrained(SRC).eval()
labels = [model.config.id2label[i] for i in range(model.config.num_labels)]
log('loaded', SRC, labels)

tmp = '/content/model_fp32.onnx'
dummy = tok(['hello there friend'], return_tensors='pt', padding='max_length', truncation=True, max_length=96)
with torch.no_grad():
    torch.onnx.export(model, (dummy['input_ids'], dummy['attention_mask']), tmp,
                      input_names=['input_ids', 'attention_mask'], output_names=['logits'],
                      dynamic_axes={'input_ids': {0: 'b', 1: 's'}, 'attention_mask': {0: 'b', 1: 's'}, 'logits': {0: 'b'}},
                      opset_version=17, dynamo=False)
log('fp32 onnx', round(os.path.getsize(tmp) / 1e6), 'MB')
quantize_dynamic(tmp, f'{DST}/model.onnx', weight_type=QuantType.QInt8)
log('int8 onnx', round(os.path.getsize(f'{DST}/model.onnx') / 1e6), 'MB')

tok.save_pretrained(DST)
model.config.save_pretrained(DST)
for f in ['thresholds.json', 'metrics.json', 'report.md']:
    if os.path.exists(f'{SRC}/{f}'):
        shutil.copy(f'{SRC}/{f}', DST)
TH = json.load(open(f'{SRC}/thresholds.json'))

# same cleaner as api/predictor.py
PREFIX = re.compile(r'^\s*[^:\n]{1,30}?:\s+(?=\S)')
def clean(t):
    t = PREFIX.sub('', str(t), count=1)
    t = re.sub(r'https?://\S+|www\.\S+', ' http ', t); t = re.sub(r'@\w+', '@user', t)
    t = re.sub(r'(.)\1{3,}', r'\1\1\1', t)
    return re.sub(r'\s+', ' ', t).strip()

gold = pd.read_csv(f'{RAW}/eval/gold.csv')
texts = [clean(t) for t in gold.text]
sess = ort.InferenceSession(f'{DST}/model.onnx', providers=['CPUExecutionProvider'])
P8, P32 = [], []
for i in range(0, len(texts), 64):
    e = tok(texts[i:i + 64], truncation=True, max_length=96, padding=True, return_tensors='np')
    P8.append(1 / (1 + np.exp(-sess.run(None, {'input_ids': e['input_ids'].astype(np.int64),
                                                  'attention_mask': e['attention_mask'].astype(np.int64)})[0])))
    with torch.no_grad():
        P32.append(torch.sigmoid(model(input_ids=torch.tensor(e['input_ids']),
                                       attention_mask=torch.tensor(e['attention_mask'])).logits).numpy())
P8, P32 = np.vstack(P8), np.vstack(P32)
th = np.array([TH[c] for c in labels])
f8, f32 = (P8 >= th).any(1), (P32 >= th).any(1)
harm = gold.categories.fillna('none').ne('none').values
check = {
    'max_abs_prob_diff': float(np.abs(P8 - P32).max()),
    'flag_agreement': float((f8 == f32).mean()),
    'caught_fp32': float(f32[harm].mean()), 'caught_int8': float(f8[harm].mean()),
    'safe_fp_fp32': float(f32[~harm].mean()), 'safe_fp_int8': float(f8[~harm].mean()),
    'size_mb': round(os.path.getsize(f'{DST}/model.onnx') / 1e6, 1),
}
json.dump(check, open(f'{DST}/onnx_check.json', 'w'), indent=2)
log('CHECK', check)
print('ONNX EXPORT DONE ->', DST, sorted(os.listdir(DST)))
