"""Black-box simulator: python3 sim.py DRIVER.py [--trace g1,g2,...] [--max-lines N]

Runs `async def demo(b)` from DRIVER.py on the cycle-accurate model of the chip
(one cycle = 1/60 us), then prints every level change on the traced GPIOs.
"""
import asyncio, importlib.util, sys, os
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "sw"))
from mimic.bench import Bench, ModelDevice  # noqa: E402

path = sys.argv[1]
trace = []
max_lines = 400
a = sys.argv[2:]
for i, x in enumerate(a):
    if x == "--trace":
        trace = [int(g) for g in a[i + 1].split(",")]
    if x == "--max-lines":
        max_lines = int(a[i + 1])
sys.path.insert(0, os.path.dirname(os.path.abspath(path)))
spec = importlib.util.spec_from_file_location("driver", path)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
b = Bench(ModelDevice())
last = {}
lines = []
def mon(bench):
    for g in trace:
        v = bench.level(g)
        if last.get(g) != v:
            last[g] = v
            lines.append(f"cycle {bench.cycle:8d}  gpio{g:2d} -> {v}")
b.monitors.append(mon)
try:
    asyncio.run(mod.demo(b))
    print("demo finished at cycle", b.cycle)
except Exception as e:
    print(f"demo raised {type(e).__name__}: {e} (cycle {b.cycle})")
if b.contention:
    print("CONTENTION (chip and board drove a uio pin differently):", b.contention[:10])
print(f"{len(lines)} transitions" + (f", showing first {max_lines}" if len(lines) > max_lines else ""))
print("\n".join(lines[:max_lines]))
