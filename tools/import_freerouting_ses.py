#!/usr/bin/env python3
"""Import a Freerouting Specctra SES into the placement-only KiCad PCB."""

from __future__ import annotations

import os
import sys

import pcbnew


ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
PLACEMENT_PCB = os.path.join(ROOT, "Untitled-placement-only.kicad_pcb")
SES_FILE = os.path.join(ROOT, "Untitled-routed.ses")
PCB_OUT = os.path.join(ROOT, "Untitled.kicad_pcb")


def main() -> int:
    board = pcbnew.LoadBoard(PLACEMENT_PCB)
    ok = pcbnew.ImportSpecctraSES(board, SES_FILE)
    if not ok:
        print(f"Failed to import {SES_FILE}", file=sys.stderr)
        return 2
    pcbnew.SaveBoard(PCB_OUT, board)
    print(f"Imported {SES_FILE}")
    print(f"Saved {PCB_OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
