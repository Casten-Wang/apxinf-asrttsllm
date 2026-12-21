from corpus import load
import numpy as np,json
from ten_vad import TenVad
for c in json.load(open('catalog.json')):
 if c['group']!='interrupt' or c['id']=='echo':continue
 x=load(c['path']);x=np.r_[np.zeros(16000,dtype=np.int16),x,np.zeros(8000,dtype=np.int16)]
 v=TenVad(hop_size=256,threshold=.5);y=[v.process(x[i:i+256]) for i in range(0,len(x)-255,256)];hits=np.array([int(f) for p,f in y]);t=np.where(np.diff(np.r_[0,hits,0])!=0)[0];print(c['id'],[(a*16-1000,b-a) for a,b in t.reshape(-1,2)])
