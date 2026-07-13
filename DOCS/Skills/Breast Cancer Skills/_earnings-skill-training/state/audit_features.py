import json, re, os, sys
SCRATCH=sys.argv[1]
full=json.load(open(os.path.join(SCRATCH,'inventory_full.json'),encoding='utf-8'))
feat={}
tot=0
for fn,r in full.items():
    if 'error' in r: continue
    t=r.get('text',''); tl=r.get('text_len',0)
    if tl<300: continue  # skip near-empty calendar stubs
    tot+=1
    low=t.lower()
    f={
      'background': bool(re.search(r'\bbackground\b', low)),
      'qa': bool(re.search(r'q&a|\bq1:|\bq1 :|question[- ]and[- ]answer', low)),
      'q_numbered': bool(re.search(r'\bq[1-6]\s*:', t)),
      'trial_details': bool(re.search(r'trial details', low)),
      'source': bool(re.search(r'\bsource', low)),
      'cis': bool(re.search(r'cis commentary|cis summary', low)),
      'key_financial': bool(re.search(r'key financial|financial results|financial highlights', low)),
      'pipeline': bool(re.search(r'pipeline update', low)),
      'pcd': bool(re.search(r'\bpcd\b|primary completion', low)),
      'back_to_top': bool(re.search(r'back to top', low)),
      'webcast': bool(re.search(r'webcast', low)),
      'presentation_src': bool(re.search(r'presentation', low)),
      'net_loss': bool(re.search(r'net loss', low)),
      'per_share': bool(re.search(r'per share|per-share|eps', low)),
    }
    feat[fn]=f
# aggregate
keys=list(next(iter(feat.values())).keys())
agg={k:sum(1 for f in feat.values() if f[k]) for k in keys}
print('alerts audited (text_len>=300):', tot)
print('='*50)
for k in keys:
    print('%-16s %3d / %3d   (%2d%%)'%(k, agg[k], tot, round(100*agg[k]/tot)))
# how many have Q&A among the larger alerts (>4000 chars = full alerts)
big=[fn for fn,r in full.items() if r.get('text_len',0)>=4000]
bigqa=sum(1 for fn in big if feat.get(fn,{}).get('qa') or feat.get(fn,{}).get('q_numbered'))
bigbg=sum(1 for fn in big if feat.get(fn,{}).get('background'))
print('='*50)
print('Among %d "full" alerts (>=4000 chars): Q&A present in %d (%d%%); Background in %d (%d%%)'%(
    len(big), bigqa, round(100*bigqa/len(big)), bigbg, round(100*bigbg/len(big))))
