"""Paired isolated replay with real ASR, LLM, TTS. No production changes."""
import json,sys,shutil,wave
from pathlib import Path as P
sys.path.insert(0,str(P(__file__).resolve().parents[1]))
from final47 import ablate as ab
from matched import identity,summarize,validate_rows
from final49 import duplex,score_pause
from final47.clock import Evidence,Inputs,stats
from final48.join import table,line,fmt
app=P('apps/Noise52');cfg=P('N52.json');flag='EDGE_NOISY_CONTINUATION';src=P('apps/Edge28');gw=P('gateway/session_orchestrator.py')
patch=P('final51/noisy/continuation_v2.patch');ab.ARMS['N52']=(app.name,flag,'',gw.name)
cat={r['id']:r for r in json.loads(P('catalog.json').read_bytes())}
ids=['w_10s','noise_white_s00_w_10s','noise_white_s00_w00','noise_white_s05_w00','noise_white_s00_n01_short_statement','noise_white_s00_n07_open_trailing','noise_babble_s00_w03_fruits','gap_900ms_at450ms_w00_weather','gap_1000ms_at850ms_w03_fruits']+[k for k in cat if k.startswith('SSB') and k.endswith('_noise0') and k in {r['id'] for r in ab.rows(P('runs/warm14B-hard'))}]+['SSB01390365_mixed']
assert len(set(ids))==len(ids)==18 and set(ids)<=cat.keys()
labels={'F32':'noise52F','N52':'noise52N'}
cmd='paced14/voice.py '+' '.join(ids)
def prepare():
    s=json.loads(patch.with_name('summary_v2.json').read_bytes());assert s['source_sha']==ab.digest(src/gw)
    assert s['patch_sha']==ab.digest(patch)=='9d7d8acf879c4d60e7d7fc4b14c5f25004c5cae981e119bd33fe239638eeb3fe'
    assert ab.digest(patch.with_name('summary_v2.json'))=='fd73fa2b1ce1da5e209cf5773b12514075241d164a99facf15493f14151858aa'
    data=patch.with_name('results_v2.jsonl');assert ab.digest(data)==s['results_sha']
    rows=list(map(json.loads,data.read_bytes().splitlines()));assert len(rows)==355
    for tier in s['tiers'].values():
        assert not any(tier['base_v2']['lost'].values()) and not tier['base_v2']['new_multi']
    for r in rows:
        def accepted(arm):return [e['ms'] for e in r[arm]['ends'] if e['accepted']]
        if r['group'] in ('hard','extra','pause','two_turns','silence','noise'):assert accepted('base')==accepted('v2')
        if r['group']=='target' and r['tier']=='neutral':assert r['id']==ids[1] and accepted('v2')==[10216]
        if r['id'] in ('mix_0_4','mix_0_4_more'):assert accepted('v2')[-1]>=10000
    assert s['groups']['target']['v2']['single']==1
    assert not app.exists() and not cfg.exists()
    shutil.copytree(src,app,ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
    ab.call('patch','-p3','-F','0','-i',str(patch.resolve()),cwd=app)
    assert [f.relative_to(app) for f in app.rglob('*') if f.is_file() and ab.digest(f)!=ab.digest(src/f.relative_to(app))]==[gw]
    compile((app/gw).read_bytes(),str(app/gw),'exec')
    with cfg.open('x') as f:print(json.dumps(dict(json.loads(P('F32.json').read_bytes()),APP_VARIANT=app.name,**{flag:'1'}),indent=2,sort_keys=True),file=f)
    print(ids,ab.digest(app/gw),ab.digest(cfg))

def run(launch):
    if launch:
        names=['fitN52',*labels.values()];assert all(not P(n+'.log').exists() and not P('runs',n).exists() for n in names)
        ab.call('ssh','nx','cd '+ab.ROOT+' && '+' && '.join('test ! -e '+str(i) for i in [app,cfg]+['runs/'+n for n in names])+' && df -h .')
        ab.call('./nx.sh','put',str(cfg),str(app))
        paths=[cfg,*app.rglob('*.py'),app/'web/index.html',*map(P,'F32.json B.env guard.py voice.py catalog.json paced14/voice.py meeting10/meeting_probe.py'.split())]
        ab.call('ssh','nx','cd '+ab.ROOT+' && sha256sum --quiet -c -',input=''.join(f'{ab.digest(p)}  {p}\n' for p in paths).encode())
        ab.call('./bench.sh','N52','fitN52','all',ab.SMOKE)
    ab.check('N52')
    for arm,label in labels.items():
        root=P('runs',label)
        if launch:ab.call('./bench.sh',arm,label,'all',cmd)
        assert identity(root,arm)==identity(P('runs','fit'+arm),arm)
        s=summarize(root);assert s['exit_ok'] and not s['safety_stop'] and s['min_available_MiB']>2400 and s['peak_C']<84 and s['extra_swap_MiB']<32,s
        assert "reaped ['llm', 'tts', 'asr', 'gw', 'probe']" in P(label+'.log').read_text()
        assert json.loads((root/'invocation.json').read_bytes())['commands']==[cmd]
        rows=ab.rows(root);starts=list(map(json.loads,(root/'starts.jsonl').read_bytes().splitlines()))
        assert len(ids)==len(starts)==validate_rows(cmd.replace('paced14/',''),rows,cat)
        for x,y in zip(rows,starts):assert all(x[k]==y[k] for k in ['id','tag','eos']) and 10000<y['temp_mC']<=75800 and y['avail_kib']>2400*1024
        print(arm,s['min_available_MiB'],s['peak_C'],s['extra_swap_MiB'])

def report(out):
    assert not out.exists();ev=Evidence();inputs=Inputs(ev);files={P(__file__),patch,patch.with_name("summary_v2.json"),patch.with_name("results_v2.jsonl"),cfg,app/gw,src/gw,P('final49/duplex.py'),P('final49/score_pause.py'),P('final48/early.py'),P('final47/clock.py')};groups={};out.mkdir()
    md=['# 宽带噪声下的端点确认','','同序、相同波形。18 条定位样本含开发用例，分别运行两个完整栈。首声按用户参考末音起算，负值为提前，分轮播放仍计首次可听声。合格看单次完整播放。单独保留停顿失败。','']+table(['版本','无转写','多轮','提前持续出声','识别一致','播放合格','合格且 ≤1 s','再限转写一致'])
    for arm,label in labels.items():
        d=P('runs',label);f=d/'voice.jsonl';details={};files.update([f,d/'starts.jsonl',d/'invocation.json',d/'sha.json',P(label+'.log')])
        for i,v in enumerate(ab.rows(d),1):
            audio,r=duplex.evaluate(v,d,inputs,files);k=v['id'];r.update(arm=arm,source=f.resolve().as_uri()+f'#L{i}')
            if k==ids[1]:
                dest=out/(arm+'.wav');r['stereo']=dest.resolve().as_uri()
                with wave.open(str(dest),'wb') as w:w.setparams((2,2,24000,0,'NONE','NONE'));w.writeframes(audio.tobytes())
                with wave.open(str(dest),'rb') as w:assert w.readframes(w.getnframes())==audio.tobytes()
            details[arm,k]=r
        groups[arm]=score_pause.audit(arm,d,ev,inputs,out/(arm+'.csv'),details);assert list(groups[arm])==ids
        rs=list(groups[arm].values());z=stats(rs,'reference');ts=list(details.values());md.append(line(arm,sum(not v['asr'] for v in ts),sum(len(v['asr'])>1 for v in ts),sum((v['first'] or 0)<0 for v in ts),sum(v['exact'] for v in ts),z['playback'],z['joint1000'],sum(r['reference']['joint1000'] and r['details']['exact'] for r in rs)))
    md+=['','左右声道分别重建用户输入与按到包时刻排播的回答，撤销后未播的部分已排除。'+' · '.join(f"[{a}]({g[ids[1]]['details']['stereo']})" for a,g in groups.items()),'']+table(['输入','前 / 后首声 ms','错字数','前 / 后转写','答复相同','PCM 相同'])
    for k in ids:
        a,b=[g[k] for g in groups.values()];assert a['sha256']==b['sha256'] and a['eos']==b['eos'];u,v=[x['details'] for x in (a,b)]
        md.append(line(k,fmt(u['first'])+' / '+fmt(v['first']),str(u['edits'])+' / '+str(v['edits']),' → '.join('['+(' / '.join(x['asr']) or '无转写')+']('+x['source']+')' for x in (u,v)),int(u['reply']==v['reply']),int(bool(a['pcm_sha256']) and a['pcm_sha256']==b['pcm_sha256'])))
    (out/'rows.json').write_text(json.dumps(groups,ensure_ascii=False,indent=1,allow_nan=False));(out/'report.md').write_text('\n'.join(md)+'\n')
    for p in files|set(out.iterdir()):ev.add(p)
    (out/'checksums.json').write_text(json.dumps(ev.hashes,indent=1));print(*md[:12],sep='\n')
if __name__=='__main__':
    assert __debug__ and sys.argv[1] in ('prepare','run','verify','score')
    if sys.argv[1]=='prepare':prepare()
    else:
        run(sys.argv[1]=='run')
        if sys.argv[1]!='verify':report(P(sys.argv[2]))
