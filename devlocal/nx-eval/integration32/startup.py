"""Audit process readiness and power over the same verified scenario mix."""
import sys,json,hashlib
from pathlib import Path as P
from statistics import median
from collections import defaultdict

def load(f):return json.loads(f.read_bytes())
def check(f,h):assert hashlib.sha256(f.read_bytes()).hexdigest()==h, f

def run(folder,out):
    assert __debug__
    manifest=load(folder/'sha256.json'); plan=folder/'plan.json';check(plan,manifest[str(plan)])
    groups=defaultdict(list);details=[];seen=set();phase=('llm','tts','asr','gw')
    for scenario in load(plan)['scenarios']:
        f=folder/scenario/'evidence.json';check(f,manifest[str(f)])
        for arm,resources in load(f)['resources'].items():
            for r in resources:
                assert r['label'] not in seen and r['exit_ok'] and not r['safety_stop'];seen.add(r['label'])
                for key,h in r['sha256'].items():check(P(key),h)
                assert set(r['ready'])==set(phase) and all(v>0 for v in r['ready'].values())
                total=sum(r['ready'].values()); probe,=[v for k,v in r['phases'].items() if '.py' in k]; power=probe['power']
                assert r['min_available_MiB']>2400 and r['peak_C']<84 and r['extra_swap_MiB']<32
                groups[arm].append(dict(scenario=scenario,ready=total,**r['ready'],memory=r['min_available_MiB'],temperature=r['peak_C'],swap=r['extra_swap_MiB']))
                details.append(f"|{arm}|{scenario}|[{r['label']}]({P(r['label']+'.log').resolve().as_uri()})|{total:.2f}|{probe['span_s']:.1f}|{power['mean_W']:.2f}|{power['peak_sample_W']:.2f}|{power['joules']/3600:.3f}|")
    md=['# 进程启动与资源余量','','每个批次重启进程。启动统计为 LLM、TTS、ASR 和网关依次达到守护脚本就绪条件的时间之和，包含模型初始化与进程内预热，不含排队、系统引导或清空文件缓存。各列独立取中位数。压测期间板级功耗包含用户输入、等候及降温，不能当作模型独占功耗。按每组实际场景汇总，版本之间需核对覆盖范围。','', '|版本|批次|LLM 秒|TTS 秒|ASR 秒|网关秒|总计中位数秒|总计范围秒|最低可用 MiB|最高 °C|最大新增交换 MiB|','|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|']
    for arm,g in groups.items():
        def vals(k):return [v[k] for v in g]
        row=[arm,str(len(g)),*[f'{median(vals(k)):.2f}' for k in (*phase,'ready')],f"{min(vals('ready')):.2f}–{max(vals('ready')):.2f}",f"{min(vals('memory')):.1f}",f"{max(vals('temperature')):.2f}",f"{max(vals('swap')):.2f}"]
        md.append('|'+'|'.join(row)+'|');print(row)
    md.extend(['','|版本|场景|原始记录|进程就绪秒|测试秒|平均 W|峰值 W|测试 Wh|','|---|---|---|---:|---:|---:|---:|---:|',*details])
    with out.open('x') as f:f.write('\n'.join(md)+'\n')
if __name__=='__main__':run(*map(P,sys.argv[1:]))
