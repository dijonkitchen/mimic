"""Wiegand card-reader receiver on Mimic SM 0.

The chip counts the bits and detects the end of the frame; the host only reads
two words per frame from the RX FIFO: the value, then the bit count.
"""
import os

from mimic import assemble

SM = 0
HERE = os.path.dirname(os.path.abspath(__file__))
MIM = os.path.join(HERE, "wiegand.mim")

D0, D1 = 16, 17          # ui0, ui1
PULSE_CYCLES = 20 * 60   # 20 us at 60 MHz
PERIOD_CYCLES = 200 * 60  # 200 us


async def setup(b):
    with open(MIM) as f:
        prog = assemble(f.read(), MIM)
    await b.load(prog, SM, start=True)


async def read_card(b, limit=20_000_000):
    """Wait for the next frame; return (bit_count, value)."""
    value, count = await b.get(SM, 2, limit=limit)
    count &= 0x3F
    mask = (1 << count) - 1 if count < 32 else 0xFFFFFFFF
    return count, value & mask


# ---------------------------------------------------------------- self-test

class ReaderStub:
    """A Wiegand card reader: sends queued frames on D0/D1 from a monitor."""

    def __init__(self, b):
        self.events = []   # (cycle, gpio, level) sorted
        b.drive(D0, 1)     # idle high (a released ui pin reads 0)
        b.drive(D1, 1)

    def send(self, start_cycle, nbits, value, pulse=PULSE_CYCLES, period=PERIOD_CYCLES):
        for i in range(nbits):
            bit = (value >> (nbits - 1 - i)) & 1
            pin = D1 if bit else D0
            t = start_cycle + i * period
            self.events.append((t, pin, 0))
            self.events.append((t + pulse, pin, 1))   # ui pins have no pull-up: drive high
        self.events.sort(key=lambda e: e[0])
        return start_cycle + (nbits - 1) * period + pulse  # end of last pulse

    def __call__(self, b):
        while self.events and self.events[0][0] <= b.cycle:
            _, pin, level = self.events.pop(0)
            b.drive(pin, level)


async def demo(b):
    stub = ReaderStub(b)
    b.monitors.append(stub)
    await setup(b)

    tests = [(1, 1), (1, 0), (3, 0b101), (4, 0b0110)]
    if os.environ.get("WIEGAND_LONG"):
        tests += [(26, 0x2ABCDEF & 0x3FFFFFF), (32, 0xDEADBEEF)]
    else:
        tests += [(5, 0b10011)]
    # send two frames back to back (with an inter-frame gap) before reading,
    # to check the RX FIFO holds both
    t = b.cycle + 1000
    for n, v in tests:
        end = stub.send(t, n, v)
        t = end + 2000 * 60  # 2 ms between frames
    for n, v in tests:
        got = await read_card(b)
        print("sent", (n, hex(v)), "got", (got[0], hex(got[1])), "at cycle", b.cycle,
              "OK" if got == (n, v) else "MISMATCH")
