"""I2S (Philips) 16-bit stereo transmitter on Mimic SM 0.

BCLK = GPIO 8 (uo0), WS = GPIO 9 (uo1), SD = GPIO 10 (uo2).
The chip generates BCLK, WS and the serial data; the host only queues one 32-bit word per
stereo frame: (left << 16) | (right & 0xFFFF).
"""
import os
from mimic import assemble

SM = 0
_HERE = os.path.dirname(os.path.abspath(__file__))
_MIM = os.path.join(_HERE, "i2s_tx.mim")


def _pack(left, right):
    return ((left & 0xFFFF) << 16) | (right & 0xFFFF)


async def setup(b):
    with open(_MIM) as f:
        prog = assemble(f.read(), _MIM)
    # Program waits (BCLK low, WS high) in its prologue until the first word arrives.
    await b.load(prog, SM, start=True)


async def play(b, samples):
    words = [_pack(l, r) for (l, r) in samples]
    # put() waits for FIFO room; the joined TX FIFO holds 4 frames plus one in the OSR.
    # One put of many words lets the bench batch several words per SPI frame, which is
    # much cheaper than one put (FLEVEL read + write frame) per word.
    await b.put(SM, *words)


# ---------------------------------------------------------------- self-test
BCLK, WS, SD = 8, 9, 10


def _s16(v):
    v &= 0xFFFF
    return v - 0x10000 if v & 0x8000 else v


async def demo(b):
    import random
    rnd = random.Random(1)
    samples = [(0x7FFF, -0x8000), (0x1234, -2), (-1, 0x5A5A)]
    samples += [(rnd.randint(-32768, 32767), rnd.randint(-32768, 32767)) for _ in range(15)]

    # Far-end receiver stub: sample WS and SD on BCLK rising edges.
    rises = []       # (cycle, ws, sd) per rising edge
    falls = []       # cycles of falling edges
    changes = []     # (cycle, gpio) for SD/WS changes
    st = {"bclk": b.level(BCLK), "ws": b.level(WS), "sd": b.level(SD)}

    def mon(bb):
        c, w, d = bb.level(BCLK), bb.level(WS), bb.level(SD)
        if c != st["bclk"]:
            if c:
                rises.append((bb.cycle, w, d))
            else:
                falls.append(bb.cycle)
        else:
            if w != st["ws"]:
                changes.append((bb.cycle, "ws", c))
            if d != st["sd"]:
                changes.append((bb.cycle, "sd", c))
        st["bclk"], st["ws"], st["sd"] = c, w, d

    b.monitors.append(mon)
    await setup(b)
    t0 = b.cycle
    await play(b, samples)
    t1 = b.cycle
    print(f"play() returned after {t1 - t0} cycles for {len(samples)} frames "
          f"({(t1 - t0) / len(samples):.0f} cycles/frame queued; a frame lasts 1024)")
    await b.until(lambda: len(rises) >= 32 * len(samples) + 1, 60_000)
    await b.step(200)

    # WS/SD must only change while BCLK is low (i.e. at the falling edge, never while high)
    bad = [c for c in changes if c[2] == 1]
    print("WS/SD changes while BCLK high:", len(bad))

    # BCLK evenness: all periods 32, high 16
    periods = {rises[i + 1][0] - rises[i][0] for i in range(len(rises) - 1)}
    print("BCLK periods seen:", sorted(periods))
    highs = set()
    for r, *_ in rises:
        nxt = [f for f in falls if f > r]
        if nxt:
            highs.add(nxt[0] - r)
    print("BCLK high times:", sorted(highs))

    # Decode: find WS falling transitions between rising-edge samples.
    ws = [w for _, w, _ in rises]
    sd = [d for _, _, d in rises]
    out = []
    i = 1
    while i < len(rises):
        if ws[i - 1] == 1 and ws[i] == 0:
            # rising edge i is the first with WS low -> MSB of left at edge i+1
            if i + 32 < len(rises) + 0:
                bits = sd[i + 1: i + 33]
                wsb = ws[i + 1: i + 33]
                if len(bits) == 32:
                    l = int("".join(map(str, bits[:16])), 2)
                    r = int("".join(map(str, bits[16:])), 2)
                    okws = wsb == [0] * 15 + [1] * 16 + [0]
                    out.append((_s16(l), _s16(r), okws))
        i += 1
    got = [(l, r) for l, r, _ in out]
    print("frames decoded:", len(out), "WS pattern ok:", all(o[2] for o in out[:-1]))
    print("match:", got[:len(samples)] == samples)
    if got[:len(samples)] != samples:
        for k, (a, e) in enumerate(zip(got, samples)):
            print(k, a, e, "" if a == e else "<-- mismatch")
