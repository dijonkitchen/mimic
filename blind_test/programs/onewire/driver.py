"""1-Wire (standard speed) controller on Mimic SM 0, bus on GPIO 0 (uio0).

The chip does all bit timing (reset/presence, write-0/write-1/read slots, LSB-first
framing); the host only passes command words with raw data bytes and reads results.
See onewire.mim for the command word format.
"""
import os

from mimic import assemble

SM = 0
CMD_RESET = 0x100
CMD_PUSH = 0x200          # push the 8 sampled bits (byte in bits 31:24)
WINDOW = 2                # commands in flight that will push (RX FIFO holds 2)

_HERE = os.path.dirname(os.path.abspath(__file__))
_PROG_PATH = os.path.join(_HERE, "onewire.mim")


async def setup(b):
    with open(_PROG_PATH) as f:
        prog = assemble(f.read(), _PROG_PATH)
    await b.load(prog, SM, start=True)


async def reset(b) -> bool:
    """Reset pulse; True if a device pulled the bus low in the presence window."""
    await b.put(SM, CMD_RESET)
    (w,) = await b.get(SM, 1)
    return ((w >> 31) & 1) == 0


async def write_bytes(b, data: bytes):
    """Write bytes LSB first. Returns when the last slot has finished on the bus."""
    data = bytes(data)
    if not data:
        return
    for d in data[:-1]:
        await b.put(SM, d & 0xFF)
    # The last byte asks for its sampled bits back, so we know the bus is done.
    await b.put(SM, CMD_PUSH | (data[-1] & 0xFF))
    await b.get(SM, 1)


async def read_bytes(b, n: int) -> bytes:
    """Read n bytes LSB first (each is a byte of read slots, i.e. write-1 slots)."""
    out = bytearray()
    sent = 0
    while len(out) < n:
        while sent < n and sent - len(out) < WINDOW:
            await b.put(SM, CMD_PUSH | 0xFF)
            sent += 1
        (w,) = await b.get(SM, 1)
        out.append((w >> 24) & 0xFF)
    return bytes(out)


# --------------------------------------------------------------------------------------
# Self-test: a stub 1-Wire slave (e.g. a DS18B20-like device) on GPIO 0.

US = 60  # cycles per microsecond


def _crc8(data):
    crc = 0
    for byte in data:
        for i in range(8):
            mix = (crc ^ (byte >> i)) & 1
            crc >>= 1
            if mix:
                crc ^= 0x8C
    return crc


class Slave:
    """Cycle-level 1-Wire slave stub. Answers reset with presence, understands
    Read ROM (0x33) and a scratchpad read (0xCC 0xBE) and records everything written."""

    def __init__(self, rom7, scratch, present=True, pd_wait=30, pd_len=120):
        self.pd_wait, self.pd_len = pd_wait, pd_len
        self.rom = bytes(rom7) + bytes([_crc8(rom7)])
        self.scratch = bytes(scratch)
        self.present = present
        self.prev = 1
        self.fall = None
        self.driving = False
        self.drive_at = None
        self.release_at = None
        self.mode = "idle"        # idle | rx | tx
        self.rxbits = []
        self.txbits = []
        self.written = []         # bytes received from the master
        self.lows = []            # (start_cycle, length_cycles) of master low pulses
        self.cmds = []

    def _send(self, data):
        self.mode = "tx"
        self.txbits = [(byte >> i) & 1 for byte in data for i in range(8)]

    def __call__(self, b):
        now = b.cycle
        if self.drive_at is not None and now >= self.drive_at:
            self.drive_at = None
            b.drive(0, 0)
            self.driving = True
        if self.release_at is not None and now >= self.release_at:
            self.release_at = None
            b.drive(0, None)
            self.driving = False
        lvl = b.level(0)
        if self.prev == 1 and lvl == 0 and not self.driving and self.drive_at is None:
            # master started a slot or a reset
            self.fall = now
            if self.mode == "tx":
                if self.txbits:
                    bit = self.txbits.pop(0)
                    if bit == 0:  # hold the bus low for 15 us (spec minimum)
                        b.drive(0, 0)
                        self.driving = True
                        self.release_at = now + 15 * US
                if not self.txbits:
                    self.mode = "idle"
        elif self.prev == 0 and lvl == 1 and self.fall is not None:
            dur = now - self.fall
            self.fall = None
            self.lows.append(dur)
            if dur >= 400 * US:
                self.mode = "rx"
                self.rxbits = []
                self.txbits = []
                if self.present:
                    self.drive_at = now + self.pd_wait * US
                    self.release_at = now + (self.pd_wait + self.pd_len) * US
            elif self.mode == "rx":
                self.rxbits.append(1 if dur < 15 * US else 0)
                if len(self.rxbits) == 8:
                    byte = sum(bit << i for i, bit in enumerate(self.rxbits))
                    self.rxbits = []
                    self.written.append(byte)
                    self.cmds.append(byte)
                    if byte == 0x33:
                        self._send(self.rom)
                    elif byte == 0xBE and len(self.cmds) >= 2 and self.cmds[-2] == 0xCC:
                        self._send(self.scratch)
        self.prev = lvl


async def demo(b):
    rom7 = bytes([0x28, 0xA2, 0x3C, 0x5D, 0x01, 0x00, 0x80])
    scratch = bytes([0x50, 0x05, 0x4B, 0x46, 0x7F, 0xFF, 0x0C, 0x10])
    scratch += bytes([_crc8(scratch)])
    dev = Slave(rom7, scratch)
    b.monitors.append(dev)

    # Watch for the chip ever driving the bus high: in open-drain mode the output enable
    # of GPIO 0 must be on only while the output value is 0.
    bad = []

    await setup(b)
    oe = (await b.read(0x49))[0] & 1
    out = (await b.read(0x48))[0] & 1
    print(f"idle: PINOUT0={out} PINOE0={oe} level={b.level(0)}")
    if oe and out:
        bad.append("drives high at idle")

    t0 = b.cycle
    p = await reset(b)
    print(f"reset -> presence={p}  ({(b.cycle - t0) / US:.0f} us incl. host)")
    await write_bytes(b, b"\x33")
    rom = await read_bytes(b, 8)
    print("ROM:", rom.hex(), "crc ok" if _crc8(rom) == 0 else "CRC BAD",
          "match" if rom == dev.rom else "MISMATCH")

    p = await reset(b)
    await write_bytes(b, b"\xCC\xBE")
    sp = await read_bytes(b, 9)
    print("presence", p, "scratch:", sp.hex(), "match" if sp == scratch else "MISMATCH")
    print("bytes the slave received:", bytes(dev.written).hex())

    # low-pulse lengths seen by the slave, in us
    lows = sorted(set(round(d / US, 1) for d in dev.lows))
    print("master low pulse lengths (us):", lows)

    dev.pd_wait, dev.pd_len = 60, 60      # slowest device: presence 60..120 us
    p = await reset(b)
    print("reset, late short presence -> presence =", p)
    dev.pd_wait, dev.pd_len = 15, 60      # fastest device: presence 15..75 us
    p = await reset(b)
    print("reset, early short presence -> presence =", p)
    dev.present = False
    p = await reset(b)
    print("reset with no device -> presence =", p)
    oe = (await b.read(0x49))[0] & 1
    out = (await b.read(0x48))[0] & 1
    print(f"end: PINOUT0={out} PINOE0={oe}")
    print("FAIL" if bad else "no drive-high seen at sampled points")
