"""Black-box assembler check: python3 asm.py FILE.mim"""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "sw"))
from mimic import assemble  # noqa: E402

path = sys.argv[1]
try:
    prog = assemble(open(path).read(), path)
except Exception as e:
    print(f"ERROR: {type(e).__name__}: {e}")
    sys.exit(1)
print(f"OK: {len(prog.instrs)} words (the shared memory holds 64 for all state machines)")
for i, w in enumerate(prog.instrs):
    print(f"  {i:2d}: {int(w):08x}")
print("config:", prog.config)
