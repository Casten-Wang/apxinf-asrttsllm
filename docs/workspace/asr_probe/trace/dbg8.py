import importlib.util
import subprocess

spec = importlib.util.spec_from_file_location("a8", "/tmp/asr_diag/attribute8.py")
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

blocks, events = m.load("live8.txt")
ranges = m.build_index(blocks)
res = m.make_resolver(ranges)
base = m.SO.rsplit("/", 1)[-1]

seen = {}
for st, size, pc, who in events:
    nm, rel = res(pc)
    seen[nm] = seen.get(nm, 0) + 1
print("modules:", sorted(seen.items(), key=lambda x: -x[1])[:6])

rels = sorted({r for nm, r in (res(pc) for _, _, pc, _ in events)
               if nm.split("/")[-1] == base})
print("rels:", len(rels), [hex(x) for x in rels[:6]])

out = subprocess.run(["addr2line", "-f", "-C", "-e", m.SO]
                     + [hex(r) for r in rels[:6]],
                     capture_output=True, text=True)
print("rc", out.returncode, "err", out.stderr[:200])
print(out.stdout[:600])
