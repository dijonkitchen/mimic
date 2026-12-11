# Writing a program for Mimic: the bench

You are writing a program for **Mimic**, a chip with three programmable state machines (SMs)
for bit-banging protocols. The only documentation is in `docs/`:
`isa.md` (instruction set, timing, configuration, assembler syntax), `host.md` (the SPI host
port and register map), `architecture.md` (overview). Read them closely; they are the spec.

The chip clock is **60 MHz**: one simulator cycle is 1/60 µs.

## Tools (run them, do not read their source)

- `python3 /home/claude/blind/tools/asm.py FILE.mim` assembles a file and prints the words
  and the configuration it produces, or the assembler's error.
- `python3 /home/claude/blind/tools/sim.py DRIVER.py --trace 0,1,8` runs `async def demo(b)`
  from your DRIVER.py on a cycle-accurate model of the chip and prints every level change on
  the traced GPIOs (GPIO numbering is the chip's, see isa.md). The model runs about 10,000
  cycles per second, so keep demos short.

## The bench object `b` your driver gets

It is the board around the chip, including the RP2350 host talking to it over SPI.
All methods are `async` unless noted.

- `from mimic import assemble`; `prog = assemble(text, path)` assembles `.mim` source (not async).
- `await b.load(prog, sm, origin=None, start=False)`: load a program and its configuration
  (directives) into SM `sm` (0-2), optionally at a memory address, optionally starting it.
- `await b.start(mask)`, `await b.stop(mask)`: start or stop SMs (bit n = SM n).
- `await b.put(sm, *words)`: write 32-bit words to the SM's TX FIFO, waiting for room.
- `await b.get(sm, count=1, limit=200_000) -> list[int]`: read words from its RX FIFO, waiting.
- `await b.write(addr, *words)`, `await b.read(addr, count=1) -> list[int]`: raw host-port
  register access (addresses in host.md).
- `await b.exec(sm, instr)`: force one instruction word into an SM.
- `await b.step(n=1)`: advance n chip cycles. `await b.until(fn, limit)`: step until fn() is true.
- `b.cycle` (not async): the current cycle count.
- `b.level(gpio)` (not async): the level a board device sees on a GPIO (0-23).
- `b.drive(gpio, level)` (not async): drive a `uio` (0-7) or `ui` (16-20) pin from the board;
  `level=None` releases it. `uio` pins are wired-AND with the chip and have pull-ups.
- `b.monitors.append(fn)` (not async): `fn(b)` is called every cycle after the clock edge;
  use it to write a stub of the far-end device for your own testing.

Host-port transfers take time: each SPI frame to the chip costs hundreds of chip cycles.

## Rules for this exercise

- Read only files under `/home/claude/blind/kit/` and your own work folder. Do not open any
  other file or folder on this machine (not the tools' source, not other work folders, not
  `/home/claude/ageone`, not `/home/claude/blind/grade`). Do not search the web for Mimic or
  for this chip. You may look up the protocol's own public specification.
- The chip must do the protocol work: bit timing, framing, stuffing, CRCs, parity, line
  turnaround. The host may only pass the raw data the task names and read back results.
  If you believe something cannot be done on the chip, say so in NOTES.md instead of moving
  it to the host.
- Deliverables in your work folder: `.mim` program file(s), `driver.py` with the functions the
  task names plus a `demo(b)` you used for self-testing, and `NOTES.md`: whether you believe it
  works, how many of the 64 memory words it uses, what was hard, and anything the docs left
  unclear or got wrong (quote the doc line).
- An independent tester will run your driver against its own model of the far-end device.
