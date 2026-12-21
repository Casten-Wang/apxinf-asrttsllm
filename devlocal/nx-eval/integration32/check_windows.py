"""Check isolated counterfactual ASR against recorded VAD alignment."""
import ast, sys, json, hashlib, re, math
from pathlib import Path as P
sys.path.insert(0,str(P(__file__).resolve().parents[1]))
from matrix17 import FIT,matched,sha

def loadrows(p):return list(map(json.loads,p.read_text().splitlines()))

def intent():
    mod=ast.parse(P('apps/Interrupt/gateway/session_orchestrator.py').read_text())
    fn,=[x for x in ast.walk(mod) if isinstance(x,ast.FunctionDef) and x.name=='_confirmed_barge']
    pattern,=[x.args[0].value for x in ast.walk(fn) if isinstance(x,ast.Call) and isinstance(x.func,ast.Attribute) and x.func.attr=='match']
    return re.compile(pattern)

def run():
    assert __debug__;root=P('runs/window33');script=P('integration32/windows.py');log=P('window33.log')
    inv=json.loads((root/'invocation.json').read_bytes());assert (inv['arm'],inv['parts'],inv['commands'])==('C11','asr',[str(script)])
    assert matched.identity(root,'C11')==matched.identity(P('runs',FIT['C11']),'C11')
    assert json.loads((root/'sha.json').read_bytes())[str(P(inv['app']).parents[1]/script)]==sha(script)
    s=matched.summarize(root);assert s['exit_ok'] and not s['safety_stop'] and s['peak_C']<84 and s['min_available_MiB']>7500 and s['extra_swap_MiB']<32 and "reaped ['asr', 'probe']" in log.read_text()
    files={P(__file__),script,log,*[p for p in root.iterdir() if p.is_file()]};entries=loadrows(root/'windows.jsonl');assert len(entries)==14
    seen={};audit=[];regex=intent();keys=set()
    for label,limit in [('matchC13-recovery',29),('short19-recovery',24)]:
        f=P('runs',label,'recovery.jsonl');files.add(f)
        for line,r in enumerate(loadrows(f),1):
            if r['id']=='echo':continue
            row,=[z for z in entries if z['label']==label and z['id']==r['id']];assert row['sha256']==sha(f) and row['silence']==r['stages']['onset']['silence_frames']
            assert (label,r['id']) not in keys;keys.add((label,r['id']))
            for span in row['spans'] or [dict(start=None,n=0,probe={})]:
                vals=[];n=span['n'];assert set(map(int,span['probe']))=={i for i in (11,16,20,24,29) if i<=n}
                for step in (11,16,20,24,29):
                    if n<step:vals.append('—');continue
                    p=span['probe'][str(step)];h=p['sha256'];assert re.fullmatch('[0-9a-f]{64}',h) and seen.setdefault(h,p)==p and 0<p['ms']<10000
                    # This assumes an available recognition worker. Deadline is the earlier of silence and unconditional cut.
                    spare=(min(limit,n)-step)*16-p['ms'];txt=p['text'].strip().replace('|','／').replace('\n',' ') or '空'
                    vals.append(f"{txt} {'✓' if regex.match(txt) else '·'} {spare:+.0f}")
                cut='—' if r['cut_ms'] is None else f"{r['cut_ms']:.0f}"
                audit.append(f"|{limit}|[{r['id']}]({f.resolve().as_uri()}#L{line})|{row['silence']}|{cut}|{span['start'] if n else '—'}|{n}|"+'|'.join(vals)+'|')
    assert len(keys)==14
    md=['# 插话短窗离线重建','',f'两次恢复测试各 7 个非回声输入，按原故事、静音帧数与注入重建，独立识别 {len(seen)} 段不同 PCM。相同音频共用一次结果。通知为原实测，时间单位 ms。每连续语音段单列，少于四帧省略。','', '各窗口显示离线文本、现有意图规则命中情况和估计余量。✓ 表示匹配。余量为距连续段结束或强制打断阈值较早者的时间，扣除隔离请求的耗时。负值意味着按本次耗时来不及在该帧之前返回。正值也不能保证在线完成。实际网关只在第 11 帧尝试，另有回声、噪声和概率筛查。离线没有并发合成或解码，独立窗口的识别结果无法还原当时的在线文本。','', '|阈值|输入|前静音帧|通知|段首|连续帧|11|16|20|24|29|','|---|---|---|---|---|---|---|---|---|---|---|',*audit]
    out=P('reports/windows33');out.mkdir();f=out/'report.md';f.write_text('\n'.join(md)+'\n');files.add(f);(out/'checksums.json').write_text(json.dumps({str(f):sha(f) for f in sorted(files)},indent=1));print('\n'.join(md))
if __name__=='__main__':run()
