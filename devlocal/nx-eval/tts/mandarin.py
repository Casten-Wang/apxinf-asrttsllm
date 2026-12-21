"""Direct TTS, no gateway retries. Retain every failed item in the denominator."""
from tts_probe import *
import os
texts={
 'ack':'知道了。','name':'林晓雨。','confirm':'我听清楚了，你说的是苏州，对吗？',
 'pause':'小明。记得你住在北京，','joined':'小明，记得你住在北京。','retry':'苹果可以当零食。',
 'retry_alt':'苹果可以当零食！','story':'安静地享受时光。','fruit':'猕猴桃和柚子都含有维生素。',
 'correction':'刚才说错了，集合地点改在北门。','negative':'请不要关灯，也别调高空调温度。',
 'date':'会议定在十二月二十三号下午两点半。','currency':'这次一共花了一百零三元五角。',
 'polyphone':'银行门口停着一辆自行车。','list':'第一，洗净蔬菜，第二，切成小块，第三，放入锅中。',
 'numbers':'今天气温为零下三度到五度。','digits':'请在 9:35 乘坐 G102 次列车。',
 'english':'请打开 Wi-Fi，然后检查 USB 连接。','decimal':'把音量调到百分之三十五，速度设为一点二五倍。',
 'longform':'先沿着河边的小路往前走，看到一座木桥时右转，过了桥再沿着石阶往上走，就到图书馆的南门了。',
 'rhetorical':'真的可以吗？我有点担心。','quotation':'他说：“不用等我，你们先走吧。”',
 'repeat':'等等，让我再想一想。','end':'欢迎下次再来。'}
if __name__=='__main__':
 root=Path(os.environ['RUN_DIR']);(root/'pcm').mkdir(); rows=[];issues=[]
 for k,text in texts.items():
    try:
        packets,arrival,total=request(18404,text);r=measure(packets,arrival,total)
        (root/'pcm'/(k+'_0.pcm')).write_bytes(b''.join(packets))
        rows.append(dict(key=k,round=0,**r))
        if r['active_ms']<100 or (r['lead_ms'] or 0)>=900 or r['clip_fraction']>.001:issues.append([k,'audio'])
        print(k,r['active_ms'],r['lead_ms'],r['total_ms'],flush=True)
    except (ValueError,OSError,EOFError) as e:issues.append([k,repr(e)])
    (root/'results.json').write_text(json.dumps(dict(texts=texts,rounds=1,rows=rows,issues=issues),ensure_ascii=False,allow_nan=False))
 print(len(rows),issues)
 if len(rows)!=len(texts):raise SystemExit(2)
