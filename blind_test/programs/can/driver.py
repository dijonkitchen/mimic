"""CAN 2.0A transmitter on Mimic: SM0 frames and computes the CRC, SM1 stuffs and drives uo0."""
import os
from mimic import assemble

HERE = os.path.dirname(os.path.abspath(__file__))
FRAMER_SM, LINE_SM = 0, 1
FRAMER_ORIGIN, LINE_ORIGIN = 0, 42


def _prog(name):
    path = os.path.join(HERE, name)
    with open(path) as f:
        return assemble(f.read(), path)


async def setup(b):
    await b.stop(0b111)
    # uo0 comes out of reset low (dominant): make it recessive before the slower full load.
    await b.write(0x80 + 0x10 * LINE_SM + 0x5, (8 << 11) | (1 << 16))   # PINCTRL: SET_BASE=8, SET_COUNT=1
    await b.exec(LINE_SM, 0x70000001)                                    # set pins, 1
    await b.load(_prog("can_line.mim"), LINE_SM, origin=LINE_ORIGIN)
    await b.load(_prog("can_framer.mim"), FRAMER_SM, origin=FRAMER_ORIGIN)
    await b.start((1 << FRAMER_SM) | (1 << LINE_SM))


async def send(b, ident: int, data: bytes):
    data = bytes(data)
    if not 0 <= len(data) <= 8:
        raise ValueError("CAN 2.0A carries 0-8 data bytes")
    if not 0 <= ident < 0x800:
        raise ValueError("standard identifier is 11 bits")
    words = [(ident << 21) | (len(data) << 17)]
    padded = data + bytes(-len(data) % 4)
    for i in range(0, len(padded), 4):
        words.append(int.from_bytes(padded[i:i + 4], "big"))
    await b.put(FRAMER_SM, *words)


# ---------------------------------------------------------------- self-test

def _crc15(bits):
    crc = 0
    for bit in bits:
        f = bit ^ ((crc >> 14) & 1)
        crc = (crc << 1) & 0x7FFF
        if f:
            crc ^= 0x4599
    return crc


def expected_bits(ident, data):
    """Reference frame as sent on the wire (stuffed), SOF through EOF."""
    raw = [0] + [(ident >> (10 - i)) & 1 for i in range(11)] + [0, 0, 0]
    raw += [(len(data) >> (3 - i)) & 1 for i in range(4)]
    for byte in data:
        raw += [(byte >> (7 - i)) & 1 for i in range(8)]
    crc = _crc15(raw)
    raw += [(crc >> (14 - i)) & 1 for i in range(15)]
    out, last, run = [], None, 0
    for bit in raw:
        out.append(bit)
        run = run + 1 if bit == last else 1
        last = bit
        if run == 5:
            out.append(1 - bit)
            last, run = 1 - bit, 1
    return out + [1] * 10   # CRC delim, ACK, ACK delim, EOF


def decode(samples, start, bit=120):
    """Decode frames from per-cycle samples of the line. Returns list of dicts."""
    frames = []
    i = start
    n = len(samples)
    while True:
        # find SOF falling edge
        while i < n and samples[i] == 1:
            i += 1
        if i >= n:
            break
        sof = i
        idle_before = None
        j = sof - 1
        while j >= 0 and samples[j] == 1:
            j -= 1
        idle_before = (sof - 1 - j)
        def at(k):
            p = sof + k * bit + bit // 2
            return samples[p] if p < n else None
        # check edges land on bit boundaries
        k = 0
        raw, last, run, stuff_err = [], None, 0, False
        wire = []
        # destuff until CRC end: need DLC to know length
        need = None
        while True:
            v = at(k)
            if v is None:
                return frames
            wire.append(v)
            k += 1
            if run == 5:
                if v == last:
                    stuff_err = True
                last, run = v, 1
                continue
            raw.append(v)
            run = run + 1 if v == last else 1
            last = v
            if len(raw) == 19:
                dlc = int("".join(map(str, raw[15:19])), 2)
                need = 19 + 8 * min(dlc, 8) + 15
            if need is not None and len(raw) == need:
                # a trailing stuff bit after the CRC
                if run == 5:
                    v = at(k)
                    wire.append(v)
                    k += 1
                    if v == last:
                        stuff_err = True
                break
        tail = [at(k + t) for t in range(13)]
        ident = int("".join(map(str, raw[1:12])), 2)
        dlc = int("".join(map(str, raw[15:19])), 2)
        data = bytes(int("".join(map(str, raw[19 + 8 * q:27 + 8 * q])), 2) for q in range(min(dlc, 8)))
        crc = int("".join(map(str, raw[need - 15:need])), 2)
        # edge alignment: every level change in the frame at sof + m*bit
        end = sof + (k + 10) * bit
        misaligned = [p for p in range(sof + 1, min(end, n)) if samples[p] != samples[p - 1] and (p - sof) % bit]
        frames.append(dict(sof=sof, idle_before=idle_before, ident=ident, rtr_ide_r0=raw[12:15], dlc=dlc,
                           data=data, crc_ok=(crc == _crc15(raw[:need - 15])), stuff_err=stuff_err,
                           tail=tail, wire=wire + tail[:10], misaligned=misaligned))
        i = sof + (k + 10) * bit
    return frames


async def demo(b):
    samples = []
    b.monitors.append(lambda bb: samples.append(bb.level(8)))
    await setup(b)
    t0 = len(samples)
    tests = [
        (0x123, bytes([0x11, 0x22])),
        (0x000, bytes([0x00] * 8)),     # long dominant runs: heavy stuffing
        (0x7FF, bytes([0xFF] * 8)),     # long recessive runs
        (0x555, b""),
        (0x0F0, bytes([0x0F, 0xF0, 0x83, 0xE0, 0x7C])),
        (0x7E0, bytes([0x00])),
        (0x009, b""),                   # CRC ends in five dominant bits: stuff bit after the CRC
    ]
    for ident, data in tests:
        await send(b, ident, data)
    # wait for the line to finish: max frame ~ 160 bits
    await b.step(120 * 140)
    while True:
        lvl = await b.read(0x42)
        if (lvl[0] & 0xFF) == 0:
            break
        await b.step(2000)
    await b.step(120 * 180)
    frames = decode(samples, t0)
    ok = len(frames) == len(tests)
    for (ident, data), fr in zip(tests, frames):
        exp = expected_bits(ident, data)
        good = (fr["ident"] == ident and fr["data"] == data and fr["crc_ok"] and not fr["stuff_err"]
                and fr["rtr_ide_r0"] == [0, 0, 0] and fr["wire"] == exp and not fr["misaligned"]
                and all(t == 1 for t in fr["tail"]))
        ok &= good
        print(f"id={fr['ident']:03x} dlc={fr['dlc']} data={fr['data'].hex()} crc_ok={fr['crc_ok']} "
              f"stuff_err={fr['stuff_err']} wire_match={fr['wire'] == exp} misaligned={fr['misaligned'][:3]} "
              f"idle_before={fr['idle_before']} bits={len(fr['wire'])} {'OK' if good else 'FAIL'}")
    print("ALL OK" if ok else f"FAIL ({len(frames)} frames decoded of {len(tests)})")
