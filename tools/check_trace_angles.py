#!/usr/bin/env python3
"""Report non-45-degree and right-angle trace joins."""

from __future__ import annotations

import math
import os
import sys
from collections import defaultdict
from dataclasses import dataclass
from typing import Dict, List, Tuple

import pcbnew


ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
PCB_FILE = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "Untitled.kicad_pcb")


@dataclass(frozen=True)
class Segment:
    net: str
    layer: int
    start: Tuple[int, int]
    end: Tuple[int, int]


MIN_ANGLE_CHECK_MM = 0.05
ANGLE_TOLERANCE_DEG = 2.0


def norm_dir(seg: Segment, at: Tuple[int, int]) -> Tuple[int, int]:
    other = seg.end if seg.start == at else seg.start
    dx = other[0] - at[0]
    dy = other[1] - at[1]
    g = math.gcd(abs(dx), abs(dy))
    if g == 0:
        return (0, 0)
    return (dx // g, dy // g)


def allowed_45(direction: Tuple[int, int]) -> bool:
    dx, dy = direction
    return dx == 0 or dy == 0 or abs(dx) == abs(dy)


def segment_len_mm(seg: Segment) -> float:
    dx = seg.end[0] - seg.start[0]
    dy = seg.end[1] - seg.start[1]
    return pcbnew.ToMM(int(math.hypot(dx, dy)))


def angle_deg(direction: Tuple[int, int]) -> float:
    return math.degrees(math.atan2(direction[1], direction[0]))


def is_45_multiple(direction: Tuple[int, int]) -> bool:
    if direction == (0, 0):
        return True
    angle = angle_deg(direction) % 45.0
    return min(angle, 45.0 - angle) <= ANGLE_TOLERANCE_DEG


def is_right_angle_dirs(a: Tuple[int, int], b: Tuple[int, int]) -> bool:
    da = angle_deg(a)
    db = angle_deg(b)
    diff = abs((da - db + 180.0) % 360.0 - 180.0)
    return abs(diff - 90.0) <= ANGLE_TOLERANCE_DEG


def main() -> int:
    board = pcbnew.LoadBoard(PCB_FILE)
    segments: List[Segment] = []
    endpoints: Dict[Tuple[str, int, Tuple[int, int]], List[Segment]] = defaultdict(list)

    for item in board.GetTracks():
        if isinstance(item, pcbnew.PCB_VIA):
            continue
        start = item.GetStart()
        end = item.GetEnd()
        seg = Segment(item.GetNetname(), item.GetLayer(), (start.x, start.y), (end.x, end.y))
        segments.append(seg)
        endpoints[(seg.net, seg.layer, seg.start)].append(seg)
        endpoints[(seg.net, seg.layer, seg.end)].append(seg)

    non_45 = []
    for seg in segments:
        if segment_len_mm(seg) < MIN_ANGLE_CHECK_MM:
            continue
        d = norm_dir(seg, seg.start)
        if not is_45_multiple(d):
            non_45.append(seg)

    right_angle_bends = []
    right_angle_junctions = []
    for (_net, _layer, point), connected in endpoints.items():
        dirs = []
        for seg in connected:
            if segment_len_mm(seg) < MIN_ANGLE_CHECK_MM:
                continue
            d = norm_dir(seg, point)
            if d != (0, 0):
                dirs.append(d)
        if len(dirs) == 2:
            a, b = dirs
            if is_right_angle_dirs(a, b):
                right_angle_bends.append((point, a, b))
        else:
            for i, a in enumerate(dirs):
                for b in dirs[i + 1 :]:
                    if is_right_angle_dirs(a, b):
                        right_angle_junctions.append((point, a, b))

    print(f"Board: {PCB_FILE}")
    print(f"Trace segments: {len(segments)}")
    print(f"Angle tolerance: +/-{ANGLE_TOLERANCE_DEG:.1f} deg, ignoring segments < {MIN_ANGLE_CHECK_MM:.2f} mm")
    print(f"Non-45-degree segments: {len(non_45)}")
    for seg in non_45[:40]:
        print(
            "  NON45 "
            f"{pcbnew.ToMM(seg.start[0]):.2f},{pcbnew.ToMM(seg.start[1]):.2f}-"
            f"{pcbnew.ToMM(seg.end[0]):.2f},{pcbnew.ToMM(seg.end[1]):.2f}"
        )
    if len(non_45) > 40:
        print(f"  ... {len(non_45) - 40} more")
    print(f"Right-angle bends: {len(right_angle_bends)}")
    for point, a, b in right_angle_bends[:40]:
        print(
            "  90deg "
            f"@({pcbnew.ToMM(point[0]):.2f}, {pcbnew.ToMM(point[1]):.2f}) mm "
            f"{a} -> {b}"
        )
    if len(right_angle_bends) > 40:
        print(f"  ... {len(right_angle_bends) - 40} more")
    print(f"Right-angle T/junction cases ignored: {len(right_angle_junctions)}")

    return 2 if non_45 or right_angle_bends else 0


if __name__ == "__main__":
    raise SystemExit(main())
