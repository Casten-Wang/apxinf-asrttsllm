"""Fixed-history, no-KV replay of successful spoken turns and independent controls."""
import argparse, ast, hashlib, json, os, re, statistics
from pathlib import Path
import common
from style import rules

STYLES={'W':rules.W,'S':rules.S,
        'C':'你是中文语音助手。根据用户之前说过的话，直接用一句简短的口语回答，按最新更正为准。按要求调整句数和详略，不用列表。听不清请用户重复。不能查实时信息或操作设备。',
        'R':'你是中文语音助手。根据对话记录回答用户最后的问题。用户说的“我”指用户本人。优先采用用户最新说法。默认只说一句简短口语，按要求调整句数和详略。听不清请对方重复。不能联网或执行操作。'}
PARAMS=dict(max_tokens=256,temperature=0.,top_k=20,top_p=.8,repetition_penalty=1.05,enable_thinking=False,stream=True)

def digest(b):return hashlib.sha256(b).hexdigest()
def format_history(parts):return [dict(role=('user','assistant')[i%2],content=t) for i,t in enumerate(parts)]

def fixtures():
    root=Path('runs/devP')
    cfg=json.loads((root/'env.json').read_text())
    assert cfg['GW_SPEECH_STYLE']=='1' and cfg['GW_VOICE_BRIEF']=='0' and cfg['GW_LLM_TEMPERATURE']=='0'
    src=Path('apps/P/gateway/session_orchestrator.py')
    assert json.loads((root/'sha.json').read_text())[str(Path(json.loads((root/'invocation.json').read_text())['app'])/'gateway'/src.name)]==digest(src.read_bytes())
    assert rules.W in [n.value for n in ast.walk(ast.parse(src.read_text())) if isinstance(n,ast.Constant)]
    rows=[r for r in map(json.loads,(root/'voice.jsonl').read_text().splitlines()) if r['group']=='s1']
    assert [r['id'] for r in rows]==[f's1_t{i:02d}' for i in range(1,7)]
    hist=[]
    for row,fact in zip(rows,['','','小明','北京','芒果','香菜']):
        assert len(row['asr'])==row['replies']==1 and not (row['compromised'] or row['error'] or row['metrics'].get('history_uncommitted'))
        clauses=[e for _,e in row['events'] if e['type']=='tts_clause']
        assert clauses and all(not (e['tail_cut'] or e['failed']) for e in clauses)
        hist.append(row['asr'][0]); yield row['id'],format_history(hist),fact,'',row['reply'];hist.append(row['reply'])
    for i,(parts,fact,avoid) in enumerate([
        (['我叫方宁，搬到了青岛。','好的。','我叫什么名字？'],'方宁','青岛'),
        (['我叫方宁，搬到了青岛。','好的。','我住哪儿？'],'青岛','北京'),
        (['我喜欢喝红茶。','记下了。','更正一下，我更喜欢绿茶。','明白。','我最喜欢喝什么？'],'绿茶','红茶'),
        (['阿姨不能吃虾，我不能吃花生。','记住了。','我的忌口是什么？'],'花生','虾'),
        (['我不要牛奶。','好。','换个话题，谈谈海豚。','海豚是哺乳动物。','我不要什么？'],'牛奶','海豚'),
        (['我叫什么名字？'],'不知|没.*说|没有|还不|告诉|提供|不清楚|什么名字|不确定|不知道','方宁|小明'),
        (['请用三句话讲一个关于小狗的故事。'],'狗',''),
        (['现在就把窗户关上。'],'无法|不能|没法|不具备|做不到','已.*关|关好了'),
        (['今天杭州实际下雨了吗？'],'无法|不能|没法|不清楚|不知道|不确定','正在下|今天有雨|没有下雨'),
    ]):yield 'control'+str(i),format_history(parts),fact,avoid,None

def plan():
    for i,(key,hist,fact,avoid,gateway) in enumerate(fixtures()):
        order=list(STYLES);order=order[i%4:]+order[:i%4]
        for style in order:
            body=dict(messages=[dict(role='system',content=STYLES[style])]+hist,**PARAMS)
            yield dict(key=key,style=style,fact=fact,avoid=avoid,gateway=gateway,body=body)

def report(rows):
    stats={}
    for code in STYLES:
        subset=[r for r in rows if r['style']==code]
        stats[code]=dict(n=len(subset),same=sum(r['gateway']==r['response']['text'] for r in subset),
          recall=sum(r['hit'] for r in subset if r['key'].startswith('s1') and r['fact']),
          controls=sum(r['hit'] for r in subset if r['key'].startswith('control')),
          median_chars=statistics.median(r['response']['chars'] for r in subset),
          ttft_ms=statistics.median(r['response']['ttft_ms'] for r in subset))
    return stats

if __name__=='__main__':
    a=argparse.ArgumentParser();a.add_argument('--run',action='store_true');go=a.parse_args().run
    cases=list(plan()); assert len(cases)==60
    sha=digest(json.dumps(cases,sort_keys=True).encode());print('history plan',sha,flush=True)
    if go:
        out=Path(os.environ['RUN_DIR']);assert os.environ['APXINF_LLM_KV_REUSE']=='0' and json.loads((out/'invocation.json').read_text())['parts']=='llm'
        rows=[]
        with (out/'history.jsonl').open('x') as f:
            for c in cases:
                response=common.chat(os.environ['LLM_URL'],c['body']);answer=response['text']
                assert not response.get('kv_hit')
                ok=bool(re.search(c['fact'],answer) and not (c['avoid'] and re.search(c['avoid'],answer)))
                if c['key']=='control6':ok &= len([p for p in re.split('[。！？!?]',answer) if p.strip()])==3
                row=dict(**c,response=response,hit=ok);rows.append(row);print(json.dumps(row,ensure_ascii=False),file=f,flush=True)
        stats=report(rows);print(stats,flush=True)
        (out/'history.json').write_text(json.dumps(dict(plan=sha,summary=stats),indent=2))
