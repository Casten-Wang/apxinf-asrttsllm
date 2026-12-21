import numpy as np,json
from corpus import load,clean
from ten_vad import TenVad

def features(a):
    a=a.astype(float);a=a-np.mean(a);n=len(a);e=np.mean(a*a);z=np.correlate(a,a,'full')[n-1:];
    f=np.fft.rfft(a*np.hanning(n));p=np.abs(f)**2;freq=np.fft.rfftfreq(n,1/16000)
    return [round(10*np.log10(e/(32768**2)+1e-10),1),round(np.max(z[36:225])/(z[0]+1e-9),2),round(np.sum(p[freq>=4000])/(sum(p)+1e-5),3)]
for c in json.load(open('catalog.json')):
 if c['group']!='interrupt' or c['id']=='echo':continue
 context=np.r_[np.zeros(3200,dtype='<i2'),load(clean/'w04_story.wav'),np.zeros(16000,dtype='<i2')]; x=load(c['path']);x=np.r_[context,x,np.zeros(8000,dtype='<i2')];v=TenVad(hop_size=256,threshold=.5);y=[v.process(x[i:i+256]) for i in range(0,len(x)-255,256)];start=len(context)//256;print(c['id']);print(' '.join(str([round(np.mean([p for p,h in y[i:i+4]]),2),*features(x[256*i:256*(i+4)])]) for i in range(start,start+48,4)).replace('np.float64(','').replace(')',''))
