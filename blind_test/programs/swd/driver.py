"""SWD controller driver for Mimic (DP reads).

The chip (swd.mim on SM 0) does all protocol work: request byte and its parity,
turnarounds, ACK, data and data-parity check. The host passes the register address
and reads back the results.
"""
import os

from mimic import assemble

SM = 0
_DEFAULT_DIR = "/home/claude/blind/work/swd"


def _mim_path():
    try:
        here = os.path.dirname(os.path.abspath(__file__))
    except NameError:
        here = _DEFAULT_DIR
    p = os.path.join(here, "swd.mim")
    if not os.path.exists(p):
        p = os.path.join(_DEFAULT_DIR, "swd.mim")
    return p


async def setup(b):
    path = _mim_path()
    with open(path) as f:
        text = f.read()
    prog = assemble(text, path)
    await b.load(prog, SM, start=True)


async def line_reset(b):
    await b.put(SM, 1)          # odd command word = line reset
    await b.get(SM, 1)          # completion word


async def read_dp(b, addr: int):
    await b.put(SM, addr & 0xC)
    ack = (await b.get(SM, 1))[0] & 7
    if ack == 1:
        data, status = await b.get(SM, 2)
        return ack, data & 0xFFFFFFFF, (status & 1) == 0
    await b.get(SM, 1)          # status word of the non-OK path
    return ack, 0, False


# ---------------------------------------------------------------------------
# Self-test: a stub SWD target driven from b.monitors.

def _parity(v):
    return bin(v & 0xFFFFFFFF).count("1") & 1


class SwdTarget:
    """Minimal ADIv5 SW-DP: samples SWDIO on SWCLK rising edges, changes its output
    right after rising edges. Needs a line reset (>= 50 ones, >= 2 zeros) first."""

    def __init__(self, regs):
        self.regs = dict(regs)
        self.ack = 1
        self.bad_parity = False
        self.prev_clk = None
        self.ones = 0
        self.zeros = 0
        self.state = "lockout"
        self.req = []
        self.resp = []
        self.c = 0
        self.rises = []
        self.requests = []
        self.errors = []
        self.max_ones = 0
        self.delay = 0          # cycles from the rising edge to the target's output change
        self.pending = []

    def _drive(self, b, level):
        if self.delay:
            self.pending.append((b.cycle + self.delay, level))
        else:
            b.drive(1, level)

    def __call__(self, b):
        while self.pending and self.pending[0][0] <= b.cycle:
            b.drive(1, self.pending.pop(0)[1])
        clk = b.level(0)
        if self.prev_clk == 0 and clk == 1:
            self._rise(b)
        self.prev_clk = clk

    def _rise(self, b):
        self.rises.append(b.cycle)
        bit = b.level(1)
        if self.state == "resp":
            # c == 0: this is the turnaround edge after Park; drive ACK bit 0 after it.
            # c >= 1: the bit driven after the previous edge must be on the wire now.
            if self.c >= 1 and bit != self.resp[self.c - 1]:
                self.errors.append(("contention", b.cycle, self.c, bit))
            if self.c < len(self.resp):
                self._drive(b, self.resp[self.c])
                self.c += 1
            else:
                self._drive(b, None)
                self.state = "trn"
            return
        if self.state == "trn":
            self.state = "idle"
            self.ones = 0
            return
        self.ones = self.ones + 1 if bit else 0
        self.max_ones = max(self.max_ones, self.ones)
        if self.ones >= 50:
            self.state = "reset"
            self.zeros = 0
            self.req = []
            return
        if self.state == "reset":
            if bit:
                self.errors.append(("start before 2 idle cycles", b.cycle))
                self.state = "lockout"
            else:
                self.zeros += 1
                if self.zeros >= 2:
                    self.state = "idle"
            return
        if self.state == "idle":
            if bit:
                self.req = [1]
                self.state = "req"
            return
        if self.state == "req":
            self.req.append(bit)
            if len(self.req) == 8:
                self._request(b)
            return
        # lockout: wait for a line reset

    def _request(self, b):
        r = self.req
        byte = sum(v << i for i, v in enumerate(r))
        self.requests.append(byte)
        start, apndp, rnw, a2, a3, par, stop, park = r
        ok = start == 1 and stop == 0 and park == 1 and par == (apndp ^ rnw ^ a2 ^ a3)
        if not ok or apndp or not rnw:
            self.errors.append(("bad request", hex(byte)))
            self.state = "lockout"
            return
        addr = a2 * 4 + a3 * 8
        bits = [(self.ack >> i) & 1 for i in range(3)]
        if self.ack == 1:
            d = self.regs.get(addr, 0)
            bits += [(d >> i) & 1 for i in range(32)]
            bits.append(_parity(d) ^ (1 if self.bad_parity else 0))
        self.resp = bits
        self.c = 0
        self.state = "resp"


async def demo(b):
    IDCODE = 0x0BC12477
    regs = {0x0: IDCODE, 0x4: 0xF0000040, 0x8: 0x000000F0, 0xC: 0x12345679}
    t = SwdTarget(regs)
    b.monitors.append(t)

    await setup(b)
    await line_reset(b)
    print("max ones in line reset:", t.max_ones, "state:", t.state)

    r = await read_dp(b, 0x0)
    print("read 0x0:", r[0], hex(r[1]), r[2])
    assert r == (1, IDCODE, True), r

    for a in (0x4, 0x8, 0xC):
        r = await read_dp(b, a)
        print("read %#x:" % a, r[0], hex(r[1]), r[2])
        assert r == (1, regs[a], True), r

    t.bad_parity = True
    r = await read_dp(b, 0x4)
    print("bad parity:", r[0], hex(r[1]), r[2])
    assert r[0] == 1 and r[1] == regs[4] and r[2] is False, r
    t.bad_parity = False

    t.ack = 2  # WAIT
    r = await read_dp(b, 0x0)
    print("wait:", r)
    assert r[0] == 2, r
    t.ack = 1
    r = await read_dp(b, 0x0)
    print("after wait:", r[0], hex(r[1]), r[2])
    assert r == (1, IDCODE, True), r

    t.delay = 10  # a slow target: output changes 10 cycles after the rising edge
    for a in (0x0, 0xC):
        r = await read_dp(b, a)
        print("slow target %#x:" % a, r[0], hex(r[1]), r[2])
        assert r == (1, regs[a], True), r
    t.delay = 0

    print("requests seen:", [hex(x) for x in t.requests])
    assert t.requests[:4] == [0xA5, 0x8D, 0x95, 0xBD], t.requests
    d = [y - x for x, y in zip(t.rises, t.rises[1:])]
    print("SWCLK rise-to-rise: min", min(d), "max within transfers",
          max(x for x in d if x < 40))
    print("errors:", t.errors)
    assert not t.errors
    print("OK")
