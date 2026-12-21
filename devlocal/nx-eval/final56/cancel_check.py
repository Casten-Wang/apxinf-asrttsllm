"""Verify the real diagnostic against the fifth request's archived data and its successor."""
import hashlib,json,sys,wave
from pathlib import Path as P
sys.path.insert(0,str(P(__file__).resolve().parents[1]))
from final56 import cut as c,late
from final47 import ablate as a
from matched import identity,summarize
from paced14.run import verify
from final47.clock import Evidence,sha
from final46.breakfast.test_replay import excerpt

arm='L56';d=P('runs/cut56');ref=P('runs/late56-common');out=P('reports/cut56')
def sources():
    late.build();a.check(arm);verify(arm,'late56','fitL56','common',False)
    assert (ref/'gw.log').read_text().count(c.MARK)==2
    for r in a.rows(ref):
        if r['id'] not in (c.CASE,'p04_long_pause600'):continue
        e=[x for _,x in r['events'] if x['type']=='tts_clause'][17]
        assert e['attempts']==5 and not e['failed'] and not e['tail_cut'] and e['audio_ms']>0
    files=identity(ref,arm)[1].copy()
    for name in ('final56/cut.py','paced14/voice.py','meeting10/meeting_probe.py'):files[a.ROOT+'/'+name]=a.digest(P(name))
    return files

def start():
    files=sources();assert not d.exists() and not P('cut56.log').exists()
    a.call('ssh','nx','cd '+a.ROOT+' && test ! -e runs/cut56 && test ! -e final56/cut.py && df -h .')
    a.call('./nx.sh','put','final56/cut.py');a.call('ssh','nx','cd '+a.ROOT+' && sha256sum --quiet -c -',input=''.join(f'{v}  {k}\n' for k,v in files.items()).encode())
    a.call('./bench.sh',arm,d.name,'all','final56/cut.py')

def audit():
    files=sources();ev=Evidence();assert identity(d,arm)==identity(ref,arm)
    assert files.items()<=ev.read(d/'sha.json').items()
    assert ev.read(d/'invocation.json')['commands']==['final56/cut.py']
    h=summarize(d);assert h['exit_ok'] and not h['safety_stop'] and h['min_available_MiB']>2400 and h['peak_C']<84 and h['extra_swap_MiB']<32
    assert "reaped ['llm', 'tts', 'asr', 'gw', 'probe']" in P('cut56.log').read_text()
    for p in ['cut56.log',__file__,'final56/cut.py','final56/test_cut.py','final56/late.patch',*d.iterdir(),ref/'voice.jsonl',ref/'gw.log']:ev.add(p)
    r=ev.read(d/'cancel.json');c.validate(r);assert (d/'gw.log').read_text().count(c.MARK)==1
    b,=[x for x in a.rows(ref) if x['id']==c.CASE];f=r['follow']
    assert r['sha256']==b['sha256'] and b['asr']==[x['text'] for x in r['events'] if x['type']=='asr_final']
    def read(p):
        ev.add(p)
        with wave.open(str(p),'rb') as w:
            assert w.getparams()[:3]==(1,2,24000);return w.readframes(w.getnframes())
    actual=read(d/'sent56.wav');full=read(ref/(b['tag']+'.wav'));after=read(d/'follow56.wav')
    assert len(actual)==sum(x['size'] for x in r['packets']) and full.startswith(actual)
    assert len(after)==sum(x[2] for x in f['timeline']);offset=sum(round(x['audio_ms']*24)*2 for x in r['events'] if x['type']=='tts_clause')
    piece=excerpt(ref.name,c.CASE,17);assert 0<len(actual)-offset<len(piece)
    assert piece.startswith(actual[offset:]);ack=r['ack_ms']-r['sent_ms']
    md=f'''# 补读发声后取消\n\nNX 三模型同驻。使用早餐题，将第 18 段第五次合成首个含活动窗的包作为取消触发点。已收到本段 {(len(actual)-offset)/48:.1f} ms 音频，完整对照为 {len(piece)/48:.1f} ms，取消前收到的 {len(r['packets'])} 个包拼接后等于未取消对照的前缀。客户端发送取消到收到通知 {ack:.2f} ms。同一连接立即发送天气问题，收到 {len(f['timeline'])} 个新音频包，直至追问结束后观察窗关闭，旧轮迟到包 0 个。\n\n追问转写「{f['asr'][0]}」，回答「{f['reply']}」。最低可用 {h['min_available_MiB']:.1f} MiB，峰温 {h['peak_C']:.1f} °C，新增交换 {h['extra_swap_MiB']:.2f} MiB。每项仅一次，使用显式取消消息，未测声学打断判定、扬声器停声或已排队音频的实际撤销。\n\n[逐包记录]({(d/'cancel.json').resolve().as_uri()}) · [已收到的音频]({(d/'sent56.wav').resolve().as_uri()}) · [恢复后的回答]({(d/'follow56.wav').resolve().as_uri()})\n'''
    out.mkdir();(out/'report.md').write_text(md);ev.add(out/'report.md');(out/'checksums.json').write_text(json.dumps(ev.hashes,indent=1));print(md)
if __name__=='__main__':
    assert __debug__ and sys.argv[1:] in (['run'],['audit']) and not out.exists()
    if sys.argv[1]=='run':start()
    audit()
