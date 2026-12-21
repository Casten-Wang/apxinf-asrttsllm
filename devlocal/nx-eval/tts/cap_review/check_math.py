"""Check Cap streaming, retries and Markdown with the patch in a temporary copy."""
import ast, hashlib, json, os, random, shutil, subprocess, sys, tempfile
from pathlib import Path
from unittest.mock import patch
HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
CAP=ROOT/'apps/Cap'
os.chdir(ROOT);sys.path.insert(0,str(ROOT))
import test_numeric

def digest(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def parts(text):
    yield [text];yield list(text)
    for i in range(1,len(text)):yield [text[:i],text[i:]]
    rng=random.Random(7843)
    for _ in range(6):
        k=0;chunks=[]
        while k<len(text):
            n=rng.randint(1,5);chunks.append(text[k:k+n]);k+=n
        yield chunks

def render(session,deltas):
    split=session._make_clause_splitter();clauses=[]
    for delta in deltas:clauses.extend(split.feed(delta))
    clauses.append(split.flush())
    return [(str(c),c.needs_continuation,session._tts_robust_candidates(c)) for c in clauses if c]

def saved_numbers():
    # Read the fixed development constants only. The original probe cannot run here.
    tree=ast.parse((ROOT/'tts/numerals.py').read_text())
    rows=next(ast.literal_eval(n.value) for n in tree.body if isinstance(n,ast.Assign) and n.targets[0].id=='CASES')
    assert len(rows)==10
    return [value for _,literal,spoken in rows for value in (literal,spoken)]

EXAMPLES={'3>2':'3大于2','3.14>3':'3.14大于3','5*8':'5乘以8','5 * 8':'5乘以8',
          '3 >= 2':'3大于等于2','-3.5>-5':'-3.5大于-5','5 * -2.3':'5乘以-2.3',
          '10%>9%':'10%大于9%','120*45>500':'120乘以45大于500','２>１':'２大于１',
          '1,250.50 * 2':'1,250.50乘以2','3 * 4 * 5':'3乘以4乘以5'}
MARKDOWN=['**标题**','**3**','* 3.14元。','> 5度。','1. 第一步。','2、第二步。','- 3个苹果。','- 项目。',
          '3\n* 8个橙子。','3\n> 8个样本。','- **选项一**\n- **选项二**','> 引用。','* 1\n* 2\n* 3',
          '### 总结：\n1. 春天。\n2. 夏天。','**总共5**，现在剩2。','1. **煮饭**。\n2. **关火**。']

def exercise(arm):
    old,env=test_numeric.load('CapP');new,_=test_numeric.load(arm)
    count=variants=same=0;examples={}
    with patch.dict(os.environ,env,clear=True):
        assert env['TTS_TEXT_SAFE']=='1' and env['TTS_PROTECT_NUMBERS']=='1'
        for formula,target in EXAMPLES.items():
            assert target in new._tts_sanitize_text(formula)
            assert target in new._tts_robust_clean_text(formula)
            for c in new._tts_robust_candidates(formula+'。'):assert target in c,(formula,c)
            for prefix in ('','结果是','请记录一下','比较一下这两个数，','好'*45,'* ','1. ','> '):
                raw=prefix+formula+'。'
                for deltas in parts(raw):
                    rendered=render(new,deltas);hits=[entry for entry in rendered if target in entry[0]]
                    assert len(hits)==1,(raw,deltas,rendered)
                    for c in hits[0][2]:
                        assert c.count(target)==1,(raw,deltas,rendered,c)
                        variants+=1
                    count+=1
            examples[formula]=[render(s,[formula+'。'])[0][2][0] for s in (old,new)]
        for text in [*MARKDOWN,*saved_numbers()]:
            for deltas in parts(text):
                a=render(old,deltas);b=render(new,deltas)
                assert a==b,(text,deltas,a,b);same+=1
        for text in ('1. 第一步。','- 项目。','> 引用。','* 3个苹果。'):
            assert new._tts_sanitize_text(text)==text.split(' ',1)[-1]
        with patch.dict(os.environ,{'TTS_PROTECT_NUMBERS':'0'}):
            for text in EXAMPLES:
                assert render(old,list(text))==render(new,list(text))
        dev=[]
        for run in ('fitZP04','devZ23'):
            folder=ROOT/'runs'/run
            with patch.dict(os.environ,json.loads((folder/'env.json').read_text()),clear=True):
                for line in (folder/'voice.jsonl').read_text().splitlines():
                    row=json.loads(line);events=[e for _,e in row['events']]
                    deltas=[e['delta'] for e in events if e['type']=='llm_delta']
                    clauses=[e['text'] for e in events if e['type']=='tts_clause']
                    assert ''.join(deltas).strip()==row['reply']
                    a=render(old,deltas);b=render(new,deltas)
                    assert a==b and [t[0] for t in b]==clauses,(row['id'],a,b,clauses)
                    dev.append((run,row['id'],len(a),sum(len(x[2]) for x in b)))
    assert len(dev)==16 and sum(x[2] for x in dev)==54
    return dict(streams=count,retries_checked=variants,unchanged=same,dev=dev,examples=examples)


def main():
    assert __debug__
    with tempfile.TemporaryDirectory(dir=HERE) as d:
        app=Path(d)/'Cap';cfg=json.loads((ROOT/'CapP.json').read_text());cfg['APP_VARIANT']=str(app)
        for k in ('gateway','workers'):shutil.copytree(CAP/k,app/k)
        arm=Path(d)/'candidate';arm.with_suffix('.json').write_text(json.dumps(cfg))
        patches=['math.patch']
        if '--combined' in sys.argv:patches+=['delivery.patch']
        for f in patches:
            p=subprocess.run(['patch','-F','0','-p1','-f','-i',str(HERE/f)],check=True,cwd=app,text=True,capture_output=True)
            assert 'fuzz' not in p.stdout.lower() and 'reject' not in p.stdout.lower()
            if len(patches)==1:assert 'offset' not in p.stdout.lower()
        result=exercise(str(arm));print(result)
        test_numeric.check(str(arm))
        result.update(patches={k:digest(HERE/k) for k in patches},sources={k:digest(app/'gateway'/k) for k in ('clause_splitter.py','session_orchestrator.py')})
        if '--release' in sys.argv:
            import check_release
            check_release.suite(str(arm))
        (HERE/('combined.json' if len(patches)>1 else 'math.json')).write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')

if __name__=='__main__':main()
