"""Reproduce C11 -> N26v paired outcomes. Run from nx-eval."""
import argparse, hashlib, json, sys, subprocess
from pathlib import Path as P
sys.path.insert(0,str(P(__file__).resolve().parents[1]))
from integration32.startup import check,load
from integration32.pairs33 import q,show
import matched

files={P(__file__),P('asr/noise22/test_varied.py'),P('matched.py'),P('integration32/pairs33.py')}

def digest(data):return hashlib.sha256(data).hexdigest()

def attest(root,arm):
    env, hashes=matched.identity(root,arm)
    files.update(root/f for f in ('invocation.json','env.json','sha.json'))
    return env,{k.replace('/apps/'+env['APP_VARIANT']+'/', '/apps/'):v for k,v in hashes.items() if not k.endswith('/'+arm+'.json')}

def background(label,arm,ref):
    d=P('runs',label); s=matched.summarize(d); meta=load(d/'invocation.json')
    assert meta['arm']==arm and meta['commands']==['noise27/probe.py'] and meta['parts']=='all'
    assert s['exit_ok'] and not s['safety_stop'] and s['min_available_MiB']>2400 and s['extra_swap_MiB']<32 and s['peak_C']<84
    assert "reaped ['llm', 'tts', 'asr', 'gw', 'probe']" in P(label+'.log').read_text()
    assert attest(d,arm)==ref
    files.update(map(P,s['sha256']))
    index=P('noise27/inputs.json');source=d/'background.jsonl';files.update([source,index,P('noise27/sentinel.pcm')])
    remote=P(meta['app']).parents[1]
    for f in ('noise27/probe.py','wire.py','paced14/voice.py','meeting10/meeting_probe.py'):
        check(P(f),load(d/'sha.json')[str(remote/f)]);files.add(P(f))
    rows=list(map(json.loads,source.read_text().splitlines())); plan=load(index)
    assert len(rows)==28 and len(plan)==len(set(x['sha'] for x in plan))==26
    for r in rows:assert 10000<r['temp_mC']<=75800 and r['available_kib']>2400*1024
    for i,tag in [(0,'sentinel_pre'),(-1,'sentinel_post')]:
        r=rows[i];assert r['passed'] and r['case']==tag and r['asr'] and r['finals'] and r['audio_bytes']>0
        check(P('noise27/sentinel.pcm'),r['input_sha256'])
    issues=[]; responses=[]
    for x,r in zip(plan,rows[1:-1]):
        f=P('noise27',x['name']+'.pcm');files.add(f);pcm=f.read_bytes()
        assert r['case']=='silence' and r['source']==x['name'] and digest(pcm)==r['input_sha256']==x['sha']
        tx=pcm+bytes(512*150)
        if r['errors'] or r['sent_pcm_sha256']!=digest(tx) or r['sent_bytes']!=len(tx):issues.append(x['name'])
        if r['asr'] or r['finals'] or r['audio_bytes']:responses.append(x['name'])
        if not r['passed'] and x['name'] not in issues+responses:issues.append(x['name'])
    return f"|[{arm}]({source.resolve().as_uri()})|26|{len(responses)}|{len(issues)}|{', '.join(responses+issues) or '—'}|{s['min_available_MiB']:.0f}|{s['peak_C']:.2f}|"

def main(out,paired):
    assert __debug__ and not out.exists()
    root=P('reports/hard36'); reco=P('reports/asrHard36'); arms=('C11','N26v')
    for f in [root/'proof.json',reco/'checksums.json']:
        for k,h in load(f).items():check(P(k),h)
        files.add(f)
    subprocess.run([sys.executable,'-B','-W','error','asr/noise22/test_varied.py'],check=True)
    refs=[attest(P('runs',load(root/'plan.json')['scenarios']['hard'][a]+'-hard'),a) for a in arms]
    (a,b),(c,d)=refs
    assert {k for k in a.keys()|c.keys() if a.get(k)!=c.get(k)}=={'APP_VARIANT','QWEN3_ASR_PY_ROOT','EDGE_MODULATED_VOICE'}
    assert 'EDGE_MODULATED_VOICE' not in a and c['EDGE_MODULATED_VOICE']=='1'
    assert b.keys()==d.keys() and [P(k).name for k in b if b[k]!=d[k]]==['session_orchestrator.py']
    def index(rows,arm):
        sel=[x for x in rows if x['arm']==arm and x.get('scenario','hard')=='hard']
        res={(x['id'],x['sha256'],x['eos']):x for x in sel};assert len(res)==len(sel)==44
        return res
    x,y=[index(load(reco/'rows.json'),arm) for arm in arms]
    s,t=[index(load(root/'hard/listening.json'),arm) for arm in arms]
    assert x.keys()==y.keys()==s.keys()==t.keys()
    lines=['# 噪声复判与误响应','','C11、N26v 按音频摘要、编号和结束方式配对。已核验两批归档的三模型二进制及应用文件。除应用路径外，配置只增加打开复判的开关，网关源码移除复判后语法树一致。分开运行，每条一次。相同底音的不同退化相关，未当作独立说话人。','','[识别与播放条件]('+(reco/'report.md').resolve().as_uri()+')。一秒从末音计至重建的网页持续声。分母保留失败。','','|条件|指标|两者有|仅 C11|仅 N26v|两者无|','|---|---|---:|---:|---:|---:|']
    for condition in ['全部',*sorted({r['condition'] for r in x.values()})]:
        ks=[k for k in x if condition=='全部' or x[k]['condition']==condition]
        for name,key in [('有转写','absent'),('完全一致','exact'),('播放通过','play'),('转写一致且播放通过','both'),('两者通过且 ≤1 秒','fast')]:
            cells=[0]*4
            for k in ks:
                assert x[k]['condition']==y[k]['condition'] and x[k]['ref']==y[k]['ref']
                i,j=[int(r[k][key]!=(key=='absent')) for r in (x,y)];cells[2*i+j]+=1
            lines.append('|'+condition+'|'+name+'|'+'|'.join(map(str,reversed(cells)))+'|')
    saved=[k for k in x if x[k]['absent'] and not y[k]['absent']]
    assert all(x[k]['asr']==y[k]['asr'] for k in x if k not in saved)
    same=[k for k in x if s[k]['strict'] and t[k]['strict'] and s[k]['reply']==t[k]['reply'] and s[k]['path']==t[k]['path']=='model' and s[k]['asr']==t[k]['asr'] and all((z[k]['speech_to_sustained_ms'] or 0)>0 for z in (s,t))]
    diff=[t[k]['speech_to_sustained_ms']-s[k]['speech_to_sustained_ms'] for k in same]
    lines+=['','## 由无转写变为有转写的输入','',f"共 {len(saved)} 条，其余转写逐字相同。新增中 {sum(y[k]['exact'] for k in saved)} 条与参考完全一致，{sum(y[k]['fast'] for k in saved)} 条同时通过一秒交集。另有 {len(same)} 对技术有效、转写和模型回复相同且双方计时为正，持续出声逐对差 N26v 减 C11 的中位数 / P95 为 {show(q(diff))} ms。",'', '|参考|新增转写|回复开头|持续声 ms|最大断流 ms|播放通过|','|---|---|---|---:|---:|---|']
    for k in saved:
        r=y[k];u=t[k];lines.append(f"|[{r['ref']}]({r['source']})|{' / '.join(r['asr'])}|{u['reply'][:32]}|{u['speech_to_sustained_ms']:.0f}|{u['web_max_stall_ms']:.0f}|{'是' if r['play'] else '否'}|")
    lines+=['','负数表示用户尚未说完就出声，按失败处理。转写中的同音字可能改变回答事实，例如新生被听成猩猩。','','## 无人声输入','','13 类各两段，逐条另送 2.4 秒静音。前后各有一次真人声指令检查。转写、终答或音频任一出现都记为响应。异常列单列传输和用例失败。未覆盖长时间环境录音或旁人说话。','','|版本|计划|误响应|异常|涉及录音|最低可用 MiB|峰温 °C|','|---|---:|---:|---:|---|---:|---:|']
    for i,lab in enumerate(['bg27C','bg27N'][:2 if paired else 1]):lines.append(background(lab,arms[i],refs[i]))
    if not paired:lines.extend(['','N26v 负例待归档，暂不判断误响应风险。'])
    out.mkdir();report=out/'report.md'; report.write_text('\n'.join(lines)+'\n');files.add(report)
    (out/'checksums.json').write_text(json.dumps({str(k):digest(k.read_bytes()) for k in sorted(files)},indent=1));print(*lines[-8:],sep='\n')

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('out',type=P);p.add_argument('--paired',action='store_true');args=p.parse_args();main(args.out,args.paired)
