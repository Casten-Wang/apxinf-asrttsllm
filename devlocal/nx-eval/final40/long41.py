"""Alternate two independently restarted trace variants, using unchanged clinical inputs."""
from pathlib import Path as P
import sys,subprocess,json,statistics
sys.path.insert(0,str(P(__file__).resolve().parents[1]))
from integration32 import trace36 as t
from matched import identity

def run(execute):
    assert __debug__
    files={P(__file__),P(t.__file__),P(t.tr.__file__),P(t.make_gate.__file__),t.CAT,t.TAIL,P('assess.py'),P('matched.py'),P('playout.py')}
    out=P('reports/long41');assert not out.exists()
    base={'Tr31':'trace31','P36':'pace36'};results=[]
    for i in range(3):
        groups={}
        for arm in (list(base)[::-1] if i%2 else base):
            label=base[arm] if i==0 else f'long41{arm}-{i+1}'
            root=P('runs',label);cmd='paced14/voice.py '+' '.join(t.IDS)
            if not root.exists():
                assert i and execute and not P(label+'.log').exists()
                subprocess.run(['./bench.sh',arm,label,'all',cmd],check=True)
            assert identity(root,arm)==identity(P('runs',base[arm]),arm)
            groups[arm]=t.verify(arm,label,files)['rows']
        results.append(groups)
        if sys.argv[1:]==['pilot']:return
    md=['# 长句识别请求调度复测','','每版三次独立启动，按 Tr31 先、P36 先、Tr31 先交替。逐次使用相同八条输入。保留首轮诊断记录。首声从用户末音起算，差值为 P36 减 Tr31。每项为三次配对的中位数，单位 ms，范围给出三次最小和最大差值。长 PCM 调度只影响至少四秒的请求，短句提供波动参照。','','|输入|同文次数|Tr31 首声|P36 首声|首声差和范围|定稿差|最长断流差|','|---|---|---|---|---|---|---|']
    med=lambda vs:round(statistics.median(vs),2)
    for j,tag in enumerate(t.IDS):
        a,b=[[g[k][j] for g in results] for k in base];assert all(r['id']==tag and r['ref']==a[0]['ref'] for r in a+b)
        def delta(key):return [round(v[key]-u[key],2) for u,v in zip(a,b)]
        d=delta('sustained');m,n=[med([r['sustained'] for r in rows]) for rows in [a,b]]
        md.append(f"|{tag}|{sum(u['asr']==v['asr'] for u,v in zip(a,b))}/3|{m}|{n}|{med(d)} ({min(d)} 至 {max(d)})|{med(delta('final'))}|{med(delta('maxgap'))}|")
    print(*md,sep='\n');out.mkdir();(out/'report.md').write_text('\n'.join(md)+'\n');(out/'items.json').write_text(json.dumps(results,indent=1,allow_nan=False));files.update(out.iterdir());(out/'checksums.json').write_text(json.dumps({str(f):t.sha(f) for f in sorted(files)},indent=1))
if __name__=='__main__':run(sys.argv[1:]==['run'])
