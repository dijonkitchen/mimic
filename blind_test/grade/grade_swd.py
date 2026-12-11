"""SWD target model from ADIv5: samples SWDIO on SWCLK rising edges, drives after rising edges."""
CYCLE_LIMIT = 600_000
VALUES = {0x0: 0x2BA01477, 0x4: 0xF0000040}

def par(v):
    return bin(v).count("1") & 1

class Target:
    def __init__(self):
        self.prev_clk = 0
        self.ones = 0
        self.reset_seen = False
        self.zeros_after_reset = 0
        self.state = "idle"
        self.req = []
        self.out = []
        self.log = []
        self.mode = "ok"          # ok, wait, badparity
        self.reqs = []
        self.problems = []
        self.need_zeros = 2
    def tick(self, b):
        clk = b.level(0)
        rise = clk == 1 and self.prev_clk == 0
        self.prev_clk = clk
        if not rise:
            return
        dio = b.level(1)
        if self.state == "reply":
            if self.out:
                b.drive(1, self.out.pop(0))
            else:
                b.drive(1, None)
                self.state = "idle"
                self.zeros_after_reset = 0
                self.need_zeros = 1
            return
        if self.state == "idle":
            self.ones = self.ones + 1 if dio else 0
            if self.ones >= 50:
                self.reset_seen = True
                self.zeros_after_reset = 0
            if not dio and self.reset_seen:
                self.zeros_after_reset += 1
            if dio and self.reset_seen and self.zeros_after_reset >= self.need_zeros:
                self.state = "req"
                self.req = [1]
            return
        if self.state == "req":
            self.req.append(dio)
            if len(self.req) == 8:
                s, apndp, rnw, a2, a3, p, stop, park = self.req
                addr = (a3 << 3) | (a2 << 2)
                ok = s == 1 and stop == 0 and park == 1 and p == (apndp ^ rnw ^ a2 ^ a3)
                self.reqs.append((self.req[:], ok))
                self.ones = 0
                self.zeros_after_reset = 0
                self.need_zeros = 1
                if not ok or apndp or not rnw:
                    self.problems.append(f"bad request bits {self.req}")
                    self.state = "idle"
                    return
                if self.mode == "wait":
                    ack = [0, 1, 0]
                    self.out = ack[:]          # driven one bit per rising edge
                else:
                    v = VALUES.get(addr, 0)
                    pb = par(v) ^ (1 if self.mode == "badparity" else 0)
                    self.out = [1, 0, 0] + [v >> i & 1 for i in range(32)] + [pb]
                self.state = "reply"   # next rising edge is the turnaround: start driving bit 0 there

async def check(b, drv, R):
    t = Target()
    b.monitors.append(t.tick)
    await drv.setup(b)
    await drv.line_reset(b)
    R.append(("PASS" if t.reset_seen else "FAIL", "line reset seen (50+ clocks with SWDIO high)"))
    r = await drv.read_dp(b, 0x0)
    R.append(("PASS" if tuple(r) == (1, 0x2BA01477, True) else "FAIL", f"read DP 0x0 returned {tuple(r)!r}, want (1, 0x2ba01477, True)"))
    r = await drv.read_dp(b, 0x4)
    R.append(("PASS" if tuple(r) == (1, 0xF0000040, True) else "FAIL", f"read DP 0x4 returned {tuple(r)!r}, want (1, 0xf0000040, True)"))
    t.mode = "wait"
    r = await drv.read_dp(b, 0x0)
    R.append(("PASS" if tuple(r)[0] == 2 else "FAIL", f"WAIT reply: read_dp returned {tuple(r)!r}, want ack 2"))
    t.mode = "badparity"
    r = await drv.read_dp(b, 0x0)
    R.append(("PASS" if tuple(r)[0] == 1 and tuple(r)[2] is False else "FAIL", f"bad data parity: read_dp returned {tuple(r)!r}, want parity_ok False"))
    R.append(("PASS" if all(ok for _, ok in t.reqs) and not t.problems else "FAIL",
              f"request framing and parity: {len(t.reqs)} requests" + ("" if not t.problems else "; " + "; ".join(t.problems[:3]))))
