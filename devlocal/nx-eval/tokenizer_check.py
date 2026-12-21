import os,json,resource,sys,hashlib,random,time
from pathlib import Path as P
folder=P(os.environ['ASR_TOKENIZER_DIR']); path=folder/'tokenizer.json'
t=time.monotonic()
if sys.argv[1]=='native':
    from tokenizers import Tokenizer
    dec=Tokenizer.from_file(str(path))
else:
    from transformers import AutoTokenizer
    dec=AutoTokenizer.from_pretrained(folder,local_files_only=True)
load=time.monotonic()-t
vocab=sorted(set(dec.get_vocab().values()));rng=random.Random(953);h=hashlib.sha256()
for i in vocab:
    h.update(dec.decode([i],skip_special_tokens=True).encode()+b'\x00')
for i in range(2000):
    h.update(dec.decode(rng.choices(vocab,k=32),skip_special_tokens=True).encode()+b'\x00')
r=dict(mode=sys.argv[1],vocab=len(vocab),digest=h.hexdigest(),load_s=load,maxrss_kib=resource.getrusage(0).ru_maxrss);print(r)
(P(os.environ['RUN_DIR'])/(sys.argv[1]+'.json')).write_text(json.dumps(r))
