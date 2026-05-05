#!/usr/bin/env python3
"""Export a placement-only Specctra DSN for an external autorouter."""

from __future__ import annotations

import os
import sys

import pcbnew

import generate_nucleo_pcb


ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
PLACEMENT_PCB = os.path.join(ROOT, "Untitled-placement-only.kicad_pcb")
DSN_OUT = os.path.join(ROOT, "Untitled-placement-only.dsn")


def main() -> int:
    comps, _net_to_pads, pad_to_net = generate_nucleo_pcb.load_netlist()
    board = generate_nucleo_pcb.make_board(comps, pad_to_net)
    pcbnew.SaveBoard(PLACEMENT_PCB, board)
    ok = pcbnew.ExportSpecctraDSN(board, DSN_OUT)
    print(f"Saved {PLACEMENT_PCB}")
    print(f"Exported {DSN_OUT}: {ok}")
    return 0 if ok else 2


if __name__ == "__main__":
    raise SystemExit(main())
