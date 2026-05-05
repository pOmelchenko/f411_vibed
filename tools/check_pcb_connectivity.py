#!/usr/bin/env python3
"""Check basic KiCad PCB connectivity for the generated board."""

from __future__ import annotations

import os
import sys

import pcbnew


ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
PCB_FILE = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "Untitled.kicad_pcb")


def main() -> int:
    board = pcbnew.LoadBoard(PCB_FILE)
    board.BuildConnectivity()
    connectivity = board.GetConnectivity()

    tracks = list(board.GetTracks())
    via_count = sum(1 for item in tracks if isinstance(item, pcbnew.PCB_VIA))
    track_count = len(tracks) - via_count
    unconnected = connectivity.GetUnconnectedCount(False)

    print(f"Board: {PCB_FILE}")
    print(f"Footprints: {len(list(board.GetFootprints()))}")
    print(f"Tracks: {track_count}")
    print(f"Vias: {via_count}")
    print(f"Nets: {connectivity.GetNetCount()}")
    print(f"Pads: {connectivity.GetPadCount()}")
    print(f"Unconnected: {unconnected}")

    return 0 if unconnected == 0 else 2


if __name__ == "__main__":
    raise SystemExit(main())
