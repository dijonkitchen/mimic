"""1-Wire target model from the Maxim/ADI standard-speed timing, plus timing checks on the controller."""
US = 60
CYCLE_LIMIT = 3_000_000
ROM = bytes([0x28, 0xA2, 0x5C, 0x0F, 0x00, 0xF0, 0x81, 0x3E])

class Target:
    def __init__(self, b, present=True):
        self.b, self.present = b, present
        self.mdrive = False      # controller driving low
        self.mstart = 0
        self.last_fall = None
        self.violations = []
        self.mode = "idle"        # idle, cmd, tx
        self.rx_bits, self.tx_bits = [], []
        self.release_at = None   # cycle to stop our own drive
        self.presence = None     # (start, end) scheduled
        self.sample_at = None
        self.cmds = []
        self.slots = 0
    def tick(self, b):
        c = b.cycle
        if b.uio_oe & 1 and b.uio_out & 1:
            self.violations.append(f"controller drove the bus high at cycle {c}")
        drv = bool(b.uio_oe & 1) and not (b.uio_out & 1)
        if drv and not self.mdrive:
            self.mdrive, self.mstart = True, c
            self.slot_mode = self.mode
            if self.last_fall is not None and self.mode != "reset" and c - self.last_fall < 60 * US:
                self.violations.append(f"slot shorter than 60 us ({(c - self.last_fall) / US:.1f} us) at cycle {c}")
            self.last_fall = c
            if self.mode == "cmd":
                self.sample_at = c + 30 * US
            elif self.mode == "tx":
                bit = self.tx_bits.pop(0) if self.tx_bits else 1
                if bit == 0:
                    b.drive(0, 0)
                    self.release_at = c + 30 * US
                self.slots += 1
        elif not drv and self.mdrive:
            self.mdrive = False
            dur = c - self.mstart
            if dur >= 470 * US:
                self.mode = "reset"
                self.rx_bits, self.tx_bits = [], []
                if dur > 960 * US:
                    self.violations.append(f"reset low {dur / US:.0f} us, longer than 960 us")
                if self.present:
                    self.presence = (c + 30 * US, c + 150 * US)
                self.reset_end = c + 480 * US
                self.last_fall = None
            elif self.mode == "reset":
                self.violations.append(f"controller pulled low {dur / US:.1f} us during reset recovery")
            else:
                if not (1 * US <= dur <= 15 * US or 60 * US <= dur <= 120 * US):
                    self.violations.append(f"low pulse of {dur / US:.1f} us at cycle {self.mstart} (allowed 1-15 or 60-120)")
                if getattr(self, "slot_mode", None) == "tx" and dur > 15 * US:
                    self.violations.append(f"read slot low {dur / US:.1f} us (must be under 15)")
        if self.presence and c == self.presence[0]:
            b.drive(0, 0)
        if self.presence and c == self.presence[1]:
            b.drive(0, None)
            self.presence = None
        if self.mode == "reset" and c >= getattr(self, "reset_end", 0) and self.presence is None:
            self.mode = "cmd"
        if self.release_at is not None and c >= self.release_at:
            b.drive(0, None)
            self.release_at = None
        if self.sample_at is not None and c == self.sample_at:
            self.sample_at = None
            self.rx_bits.append(b.level(0))
            if len(self.rx_bits) == 8:
                cmd = sum(v << i for i, v in enumerate(self.rx_bits))
                self.cmds.append(cmd)
                self.rx_bits = []
                if cmd == 0x33:
                    self.mode = "tx"
                    self.tx_bits = [x >> i & 1 for x in ROM for i in range(8)]

async def check(b, drv, R):
    t = Target(b, present=True)
    b.monitors.append(t.tick)
    await drv.setup(b)
    p = await drv.reset(b)
    R.append(("PASS" if p is True else "FAIL", f"reset with a device present returned {p!r} (want True)"))
    await drv.write_bytes(b, b"\x33")
    rom = await drv.read_bytes(b, 8)
    R.append(("PASS" if t.cmds[:1] == [0x33] else "FAIL", f"target received command bytes {[hex(x) for x in t.cmds]} (want ['0x33'])"))
    R.append(("PASS" if bytes(rom) == ROM else "FAIL", f"Read ROM returned {bytes(rom).hex()} (want {ROM.hex()})"))
    t.present = False
    p2 = await drv.reset(b)
    R.append(("PASS" if p2 is False else "FAIL", f"reset with no device returned {p2!r} (want False)"))
    R.append(("PASS" if not t.violations else "FAIL", "timing: " + ("all slots within spec" if not t.violations else "; ".join(t.violations[:5]))))
