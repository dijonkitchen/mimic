"""Grader: python3 run.py PROTO  -> runs grade_PROTO.check(driver) on the golden model."""
import asyncio, importlib.util, os, sys, traceback
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "sw"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from mimic.bench import Bench, ModelDevice  # noqa: E402

class Watchdog(Exception):
    pass

def load(path, name):
    sys.path.insert(0, os.path.dirname(path))
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m

def main():
    proto = sys.argv[1]
    work = sys.argv[2] if len(sys.argv) > 2 else os.path.join(HERE, "..", "programs", proto)
    drv = load(os.path.join(work, "driver.py"), "driver")
    g = importlib.import_module(f"grade_{proto}")
    b = Bench(ModelDevice())
    limit = getattr(g, "CYCLE_LIMIT", 2_000_000)
    def dog(bench):
        if bench.cycle > limit:
            raise Watchdog(f"watchdog: test ran past {limit} cycles")
    b.monitors.append(dog)
    results = []
    try:
        asyncio.run(g.check(b, drv, results))
    except Exception as e:
        results.append(("FAIL", f"aborted: {type(e).__name__}: {e}"))
        traceback.print_exc(limit=3)
    if b.contention:
        results.append(("FAIL", f"pin contention at (cycle, gpio): {b.contention[:5]}"))
    ok = all(r[0] == "PASS" for r in results) and results
    for r in results:
        print(f"{r[0]}: {r[1]}")
    print(f"RESULT {proto}: {'PASS' if ok else 'FAIL'} ({sum(r[0]=='PASS' for r in results)}/{len(results)} checks) at cycle {b.cycle}")

if __name__ == "__main__":
    main()
