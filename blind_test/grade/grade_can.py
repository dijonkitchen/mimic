"""CAN 2.0A receiver model from ISO 11898-1: samples at bit centers, destuffs, checks CRC-15 and framing."""
BIT = 120
CYCLE_LIMIT = 1_500_000
FRAMES = [(0x123, b"\x11\x22"), (0x000, b""), (0x7EF, b"\xff" * 8), (0x555, b"\x00\xff\x0f\xf0\xaa")]

def crc15(bits):
    crc = 0
    for bit in bits:
        nxt = bit ^ (crc >> 14 & 1)
        crc = (crc << 1) & 0x7FFF
        if nxt:
            crc ^= 0x4599
    return crc

def decode(trans, end):
    """trans: list of (cycle, level) changes on the TX pin. Returns frames and problems."""
    frames, probs = [], []
    def level_at(t):
        lv = 1
        for c, v in trans:
            if c > t:
                break
            lv = v
        return lv
    i = 0
    idle_since = 0
    while i < len(trans):
        c, v = trans[i]
        if v != 0:
            i += 1
            continue
        sof = c
        if sof - idle_since < 3 * BIT and frames:
            probs.append(f"SOF at {sof} after only {(sof - idle_since) / BIT:.1f} recessive bits")
        raw = []
        k = 0
        # sample until we've parsed the frame
        bits, run, prev, stuffed = [], 0, None, False
        fields = {}
        need = None
        pos = 0
        while True:
            t = sof + k * BIT + BIT // 2
            if t > end:
                probs.append(f"frame at {sof} ran off the end of the capture")
                return frames, probs
            b = level_at(t)
            raw.append(b)
            k += 1
            if need is None or len(bits) < need:
                if run == 5:
                    if b == prev:
                        probs.append(f"stuff error in frame at {sof}, bit {k}")
                        break
                    run, prev = 1, b
                    continue
                run = run + 1 if b == prev else 1
                prev = b
                bits.append(b)
                if len(bits) == 19:
                    dlc = int("".join(map(str, bits[15:19])), 2)
                    need = 19 + 8 * min(dlc, 8) + 15
                continue
            # after CRC: a stuff bit if the CRC ended on five equal bits, then delimiter, ack, ack delim, eof(7)
            if run == 5 and not fields.get("tail") and not fields.get("poststuff"):
                fields["poststuff"] = True
                if b == prev:
                    probs.append(f"missing stuff bit after the CRC in frame at {sof}")
                continue
            fields.setdefault("tail", []).append(b)
            if len(fields["tail"]) == 10:
                break
        else:
            pass
        if len(bits) < 19:
            i += 1
            continue
        ident = int("".join(map(str, bits[1:12])), 2)
        rtr, ide, r0 = bits[12], bits[13], bits[14]
        dlc = int("".join(map(str, bits[15:19])), 2)
        n = min(dlc, 8)
        data = bytes(int("".join(map(str, bits[19 + 8 * j: 27 + 8 * j])), 2) for j in range(n))
        crc_rx = int("".join(map(str, bits[19 + 8 * n: 34 + 8 * n])), 2)
        crc_ok = crc_rx == crc15(bits[: 19 + 8 * n])
        tail = fields.get("tail", [])
        tail_ok = tail == [1] * 10
        frames.append(dict(ident=ident, data=data, rtr=rtr, ide=ide, r0=r0, crc_ok=crc_ok, tail_ok=tail_ok, sof=sof))
        # edge alignment check within this frame
        fend = sof + k * BIT
        for c2, _ in trans:
            if sof < c2 < fend and min((c2 - sof) % BIT, BIT - (c2 - sof) % BIT) > 1:
                probs.append(f"edge at {c2} is {(c2 - sof) % BIT} cycles into a bit (frame at {sof})")
                break
        idle_since = fend
        while i < len(trans) and trans[i][0] < fend:
            i += 1
        # the pin must stay recessive till the next SOF: handled by loop
    return frames, probs

async def check(b, drv, R):
    trans = []
    last = [1]
    def mon(bb):
        v = bb.level(8)
        if v != last[0]:
            last[0] = v
            trans.append((bb.cycle, v))
    await drv.setup(b)
    b.monitors.append(mon)
    for ident, data in FRAMES:
        await drv.send(b, ident, data)
    start = b.cycle
    def done():
        return len([1 for c, v in trans if v == 0]) > 0 and b.cycle - (trans[-1][0] if trans else 0) > 20 * BIT
    await b.until(done, limit=900_000, what="bus idle after the frames")
    frames, probs = decode(trans, b.cycle)
    got = [(f["ident"], f["data"]) for f in frames]
    R.append(("PASS" if got == FRAMES else "FAIL", f"decoded frames {[(hex(i), d.hex()) for i, d in got]} (want {[(hex(i), d.hex()) for i, d in FRAMES]})"))
    for f in frames:
        okf = f["crc_ok"] and f["tail_ok"] and f["rtr"] == 0 and f["ide"] == 0 and f["r0"] == 0
        R.append(("PASS" if okf else "FAIL", f"frame {hex(f['ident'])}: CRC {'ok' if f['crc_ok'] else 'BAD'}, RTR/IDE/r0 {f['rtr']}{f['ide']}{f['r0']}, delimiters+EOF {'ok' if f['tail_ok'] else 'BAD'}"))
    R.append(("PASS" if not probs else "FAIL", "bit timing and stuffing: " + ("ok" if not probs else "; ".join(probs[:4]))))
