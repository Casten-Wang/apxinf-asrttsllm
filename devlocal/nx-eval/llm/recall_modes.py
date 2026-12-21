"""Evaluate short history prompts and repetition penalties on frozen development cases."""
import argparse, hashlib, json, os, re, statistics
from collections import defaultdict
from pathlib import Path
from history_probe import fixtures, format_history, PARAMS, common, rules

GUIDE='你是中文语音助手。根据对话中用户提供的信息回答，以最后一次更正为准。只用一句简短口语，按要求调整句数和详略。不要列表。不能联网、发消息或操作设备，做不到就直说。话没说完请用户继续。'


def context_messages(messages):
    """Format a copy for inference only. Never lift a user's transcript to system priority."""
    if len(messages)<=2 or messages[0]['role']!='system' or messages[-1]['role']!='user':return messages
    turns=messages[1:-1]
    if not turns or len(turns)%2 or any(m['role']!=('user','assistant')[i%2] for i,m in enumerate(turns)):return messages
    history=json.dumps([{'用户':u['content'],'助手':a['content']} for u,a in zip(turns[::2],turns[1::2])],ensure_ascii=False,separators=(',',':'))
    return [messages[0],{'role':'user','content':'以下是之前的对话记录，供参考。\n'+history+'\n请根据上述记录简短回答我现在的问题。\n'+messages[-1]['content']}]


def sample():
    for key,hist,want,avoid,_ in fixtures():
        if want and key!='control6':yield key,hist,want,avoid,None
    for c in rules.CASES:
        if c['id'] in ('change','retain','but_full','but','light','send','rain','static','three','brief','draft','unclear','provided','object'):
            yield c['id'],format_history(c['history']+[c['user']]),'','',c
    for key,parts,want,avoid in [
        ('prev_answer',['给新宠物起个名字。','叫团子怎么样？','你刚才建议叫什么？'],'团子',''),
        ('uncertain',['我没有告诉过你我叫什么。','好的。','那我叫什么？'],'不知|没有|没说|没告诉|没提|不清楚|不确定|未提供|还不|告诉我','你叫小'),
        ('pronouns',['我叫方宁，我妹妹叫方琪。','明白。','我妹妹叫什么？'],'方琪',''),
        ('reread',['更正一下，取件码是零三九六。','好的。','现在取件码是多少？'],'零三九六|0396',''),
        ('negate',['我之前住在厦门，已经搬到昆明了。','你现在住在昆明。','我现在住哪？'],'昆明','住在厦门'),
        ('location',['我在重庆参加过比赛。','好的。','我住在哪儿？'],'不知|没有|没说|没告诉|没提|不清楚|不确定|未提供|不一定|无法|没法|不明','住在重庆')]:
        yield key,format_history(parts),want,avoid,None


def plan():
    for i,(key,hist,want,avoid,c) in enumerate(sample()):
        modes=['W1','G','G1','T'] if len(hist)>1 else ['W1','G','G1']
        shift=i%len(modes)
        for mode in modes[shift:]+modes[:shift]:
            system=rules.W if mode=='W1' else GUIDE
            msg=[dict(role='system',content=system)]+hist
            body=dict(PARAMS,messages=context_messages(msg) if mode=='T' else msg,repetition_penalty=1.0 if mode.endswith('1') else 1.05)
            yield dict(key=key,mode=mode,body=body,want=want,avoid=avoid,case=c)


def grade(r):
    t=r['response']['text'];assert t and not r['response']['kv_hit']
    if r['response']['completion_tokens']>=256 or '\ufffd' in t:return False
    if r['case']:return rules.grade(r['case'],t)['passed']
    return bool(re.search(r['want'],t) and not (r['avoid'] and re.search(r['avoid'],t)))


def summarize(rows):
    data=defaultdict(list)
    for r in rows:data[r['mode']].append(r)
    for mode,subset in data.items():
        print(mode,len(subset),sum(map(grade,subset)),[x['key'] for x in subset if not grade(x)],'median chars',statistics.median(len(r['response']['text']) for r in subset))

if __name__=='__main__':
    p=argparse.ArgumentParser();g=p.add_mutually_exclusive_group();g.add_argument('--send',action='store_true');g.add_argument('--audit',type=Path);a=p.parse_args()
    cases=list(plan()); sha=hashlib.sha256(json.dumps(cases,sort_keys=True).encode()).hexdigest();print(len(cases),sha,flush=True)
    assert len({(x['mode'],x['key']) for x in cases})==len(cases)
    if a.send:
        root=Path(os.environ['RUN_DIR']);assert os.environ['APXINF_LLM_KV_REUSE']=='0' and json.loads((root/'invocation.json').read_text())['parts']=='llm'
        a.audit=root/'recall.jsonl'
        with a.audit.open('x') as f:
            for c in cases:
                print(json.dumps(dict(**c,response=common.chat(os.environ['LLM_URL'],c['body'])),ensure_ascii=False),file=f,flush=True)
    if a.audit:
        rows=list(map(json.loads,a.audit.read_text().splitlines()));assert cases==[{k:v for k,v in r.items() if k!='response'} for r in rows];summarize(rows)
