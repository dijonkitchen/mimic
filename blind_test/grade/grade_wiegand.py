"""Wiegand reader model: 20 us low pulses on D0 (0) or D1 (1), 200 us apart, MSB first."""
US = 60
CYCLE_LIMIT = 1_200_000
CARDS = [(26, 0x2F62469), (13, 0x1A5B)]

class Reader:
    def __init__(self):
        self.sched = []   # (cycle, gpio, level)
    def send(self, start, n, value):
        for i in range(n):
            bit = value >> (n - 1 - i) & 1
            g = 17 if bit else 16
            t = start + i * 200 * US
            self.sched += [(t, g, 0), (t + 20 * US, g, 1)]
        self.sched.sort(key=lambda x: x[0])
        return start + (n - 1) * 200 * US + 20 * US
    def tick(self, b):
        while self.sched and self.sched[0][0] <= b.cycle:
            _, g, lv = self.sched.pop(0)
            b.drive(g, lv)

async def check(b, drv, R):
    r = Reader()
    b.drive(16, 1)
    b.drive(17, 1)  # idle high: a released ui pin reads 0 on this bench
    b.monitors.append(r.tick)
    await drv.setup(b)
    for n, v in CARDS:
        r.send(b.cycle + 2000, n, v)
        got = await drv.read_card(b)
        R.append(("PASS" if tuple(got) == (n, v) else "FAIL", f"card of {n} bits {v:#x}: read_card returned ({got[0]}, {got[1]:#x}), want ({n}, {v:#x})"))
