"""I2S receiver model (Philips format): samples WS and SD on BCLK rising edges."""
CYCLE_LIMIT = 1_500_000
SAMPLES = [(0, 0), (1, -1), (0x7FFF, -0x8000), (0x1234, -0x1234), (-2, 2), (0x5555, -0x5556),
           (0x0F0F, 0x7000), (-0x4000, 0x0001), (300, -300), (0x7FFE, -0x7FFF), (12345, -12345),
           (-1, 1), (0x2AAA, 0x1555), (-0x2AAA, -0x1555), (0x0100, -0x0100), (0x4242, -0x4242)]

def s16(v):
    v &= 0xFFFF
    return v - 0x10000 if v & 0x8000 else v

async def check(b, drv, R):
    rises = []   # (cycle, ws, sd)
    falls = []
    prev = [b.level(8)]
    def mon(bb):
        c = bb.level(8)
        if c != prev[0]:
            prev[0] = c
            (rises if c else falls).append((bb.cycle, bb.level(9), bb.level(10)))
    b.monitors.append(mon)
    await drv.setup(b)
    await drv.play(b, SAMPLES)
    # run until BCLK has been idle for 4 frames (the FIFO drains) or 40 frames pass
    t0 = b.cycle
    while b.cycle - t0 < 40 * 1024:
        await b.step(256)
        last = max(rises[-1][0] if rises else 0, falls[-1][0] if falls else 0)
        if b.cycle - last > 4 * 1024:
            break
    # decode words: first index where WS differs from the previous sample starts a word one later
    words = []
    for i in range(1, len(rises) - 16 + 1):
        if rises[i][1] != rises[i - 1][1]:
            ws = rises[i][1]
            if i + 16 >= len(rises):
                break
            bits = [rises[i + 1 + k][2] for k in range(16)]
            words.append((i, ws, s16(int("".join(map(str, bits)), 2))))
    # find the sequence
    want = [w for pair in SAMPLES for w in pair]
    vals = [w[2] for w in words]
    pos = None
    for j in range(len(words) - len(want) + 1):
        if vals[j:j + len(want)] == want and words[j][1] == 0:
            pos = j
            break
    R.append(("PASS" if pos is not None else "FAIL",
              "all 16 sample pairs found in order with left on WS low" if pos is not None else
              f"sample sequence not found; first decoded words (ws, value): {[(w[1], w[2]) for w in words[:12]]}"))
    if pos is None:
        return
    i0 = words[pos][0] - 1
    i1 = words[pos + len(want) - 1][0] + 17
    per = [rises[k + 1][0] - rises[k][0] for k in range(i0, min(i1, len(rises) - 1))]
    bad = [p for p in per if abs(p - 32) > 1]
    R.append(("PASS" if not bad else "FAIL", f"BCLK period during playback: {min(per)}-{max(per)} cycles over {len(per)} periods (want 32 throughout)"))
    highs = []
    for (rc, _, _) in rises[i0:i1]:
        nf = next((f for f in falls if f[0] > rc), None)
        if nf:
            highs.append(nf[0] - rc)
    badh = [h for h in highs if abs(h - 16) > 1]
    R.append(("PASS" if not badh else "FAIL", f"BCLK high time {min(highs)}-{max(highs)} cycles (want 16)"))
    # SD and WS must only change near BCLK falling edges (stable around rising edges)
