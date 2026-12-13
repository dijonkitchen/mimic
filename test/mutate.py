# SPDX-License-Identifier: Apache-2.0
"""Mutation testing: plant one small bug in the RTL and check the scenarios catch it.

Each mutant changes one operator or constant on one line of src/*.v (== to !=, & to |,
1'b1 to 1'b0, + 1 to + 2, ...). `list` prints a seeded sample of mutant ids as JSON (for a CI
matrix), `apply ID` writes that mutant into src/, `describe ID` says what it changes.
A mutant the scenarios still pass is a gap in the tests, or a change that makes no
difference (an equivalent mutant); the workflow lists the survivors for a person to sort.
"""

from __future__ import annotations

import json
import random
import re
import sys
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "src"
FILES = ["mimic_sm.v", "mimic_fifo.v", "mimic_host.v", "mimic_imem.v", "project.v"]

# (pattern, replacement): each match of a pattern on a code line is one mutant.
OPS = [
    (r"==", "!="),
    (r"!=", "=="),
    (r">=", ">"),
    (r" & ", " | "),
    (r" \| ", " & "),
    (r"1'b1\b", "1'b0"),
    (r"1'b0\b", "1'b1"),
    (r"\+ (\d+)'d1\b", r"+ \g<1>'d2"),
    (r"- (\d+)'d1\b", r"- \g<1>'d2"),
    (r"~(?=[a-z(])", ""),
]

SKIP = re.compile(r"^\s*(//|\*|/\*|input|output|parameter|localparam|module|`|\(\*)")


def sites() -> list[tuple[str, int, int, int, str]]:
    """Every (file, line, column, op index, original line) a mutant can change."""
    out = []
    for f in FILES:
        in_comment = False
        for n, line in enumerate((SRC / f).read_text().splitlines()):
            code = line.split("//", 1)[0]
            if "/*" in code:
                in_comment = "*/" not in code
                continue
            if in_comment:
                in_comment = "*/" not in line
                continue
            if SKIP.match(code) or not code.strip():
                continue
            for k, (pat, _) in enumerate(OPS):
                for m in re.finditer(pat, code):
                    out.append((f, n, m.start(), k, line))
    return out


def mutant(i: int) -> tuple[str, int, str, str]:
    f, n, col, k, line = sites()[i]
    pat, rep = OPS[k]
    new = line[:col] + re.sub(pat, rep, line[col:], count=1)
    return f, n, line, new


def main() -> None:
    cmd = sys.argv[1]
    if cmd == "list":
        count, seed = int(sys.argv[2]), int(sys.argv[3]) if len(sys.argv) > 3 else 1
        ids = list(range(len(sites())))
        random.Random(seed).shuffle(ids)
        print(json.dumps(sorted(ids[:count])))
    elif cmd == "count":
        print(len(sites()))
    elif cmd in ("apply", "describe"):
        f, n, old, new = mutant(int(sys.argv[2]))
        print(f"{f}:{n + 1}: {old.strip()}  ->  {new.strip()}")
        if cmd == "apply":
            lines = (SRC / f).read_text().splitlines(keepends=True)
            end = lines[n][len(lines[n].rstrip("\r\n")) :]
            lines[n] = new + end
            (SRC / f).write_text("".join(lines))
    else:
        raise SystemExit(f"unknown command {cmd}")


if __name__ == "__main__":
    main()
