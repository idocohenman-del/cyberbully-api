import sys,re,random;sys.path.insert(0,'.');import pandas as pd,synth
norm=lambda s: re.sub(r'[^a-z0-9 ]','',s.lower()).strip()
NAMES=["Noa","Maya","Yonatan","Itay","Tamar","Daniel","Shira","Omer","Yael","Ariel","Lior","Eden","Ido","Noam","Liam","Emma","Ethan","Sophie","Adam","Mia","Ben","Ella","Ron","Alma","Jake","Chloe","Tom","Zoe","Max","Lily"]
r=random.Random(9)
g=pd.read_csv('/home/claude/cyberbully-api/eval/gold.csv')
gn=set(g.text.str.replace(r'^[A-Z][a-z]+: ','',regex=True).map(norm))
s=pd.DataFrame(synth.build(),columns=['text','categories','severity'])
s['n']=s.text.map(norm); before=len(s); s=s[~s.n.isin(gn)].drop_duplicates('n'); print('dropped',before-len(s))
s['sender']=[r.choice(NAMES) for _ in range(len(s))]
pref=s.sample(frac=0.1,random_state=4).index; s.loc[pref,'text']=s.loc[pref,'sender']+': '+s.loc[pref,'text']
s=s.sample(frac=1,random_state=5).reset_index(drop=True); s.insert(0,'id',['s%04d'%i for i in range(len(s))]); s.insert(1,'lang','en')
s[['id','lang','text','sender','categories','severity']].to_csv('/home/claude/cyberbully-api/data_new/synthetic_train.csv',index=False)
cats=s.categories.str.split('|').explode().value_counts()
print('SYNTH rows',len(s),'safe',int((s.categories=='none').sum()),f"({(s.categories=='none').mean():.0%})");print(cats.to_string());print('sev',s.severity.value_counts().sort_index().to_dict())
print(s.sample(12,random_state=1)[['text','categories']].to_string())
