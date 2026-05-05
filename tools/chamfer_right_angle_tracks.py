#!/usr/bin/env python3
"""Replace simple 90-degree track joins with short 45-degree chamfers."""

from __future__ import annotations

import math
import os
from collections import defaultdict
from dataclasses import dataclass
from typing import Dict, List, Tuple

import pcbnew


ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
PCB_FILE = os.path.join(ROOT, "Untitled.kicad_pcb")

CHAMFER_MM = 0.25
MIN_SEGMENT_MM = 0.05


@dataclass
class EndpointTrack:
    track: pcbnew.PCB_TRACK
    at_start: bool


def point_tuple(p: pcbnew.VECTOR2I) -> Tuple[int, int]:
    return (p.x, p.y)


def other_point(track: pcbnew.PCB_TRACK, point: Tuple[int, int]) -> Tuple[int, int]:
    start = point_tuple(track.GetStart())
    end = point_tuple(track.GetEnd())
    return end if start == point else start


def unit_from(point: Tuple[int, int], other: Tuple[int, int]) -> Tuple[float, float, float]:
    dx = other[0] - point[0]
    dy = other[1] - point[1]
    length = math.hypot(dx, dy)
    if length == 0:
        return 0.0, 0.0, 0.0
    return dx / length, dy / length, length


def is_right_angle(a: Tuple[float, float], b: Tuple[float, float]) -> bool:
    dot = a[0] * b[0] + a[1] * b[1]
    return abs(dot) < 1e-6


def set_track_endpoint(track: pcbnew.PCB_TRACK, at_start: bool, p: pcbnew.VECTOR2I) -> None:
    if at_start:
        track.SetStart(p)
    else:
        track.SetEnd(p)


def main() -> int:
    board = pcbnew.LoadBoard(PCB_FILE)
    endpoints: Dict[Tuple[str, int, Tuple[int, int]], List[EndpointTrack]] = defaultdict(list)

    for item in board.GetTracks():
        if isinstance(item, pcbnew.PCB_VIA):
            continue
        start = point_tuple(item.GetStart())
        end = point_tuple(item.GetEnd())
        key_start = (item.GetNetname(), item.GetLayer(), start)
        key_end = (item.GetNetname(), item.GetLayer(), end)
        endpoints[key_start].append(EndpointTrack(item, True))
        endpoints[key_end].append(EndpointTrack(item, False))

    chamfer_iu = pcbnew.FromMM(CHAMFER_MM)
    min_len_iu = pcbnew.FromMM(MIN_SEGMENT_MM)
    changed = 0

    for (_net, _layer, point), connected in list(endpoints.items()):
        if len(connected) != 2:
            continue

        a_ep, b_ep = connected
        a_other = other_point(a_ep.track, point)
        b_other = other_point(b_ep.track, point)
        ax, ay, alen = unit_from(point, a_other)
        bx, by, blen = unit_from(point, b_other)
        if alen < min_len_iu or blen < min_len_iu:
            continue
        if not is_right_angle((ax, ay), (bx, by)):
            continue

        offset = min(chamfer_iu, int(alen * 0.35), int(blen * 0.35))
        if offset <= 0:
            continue

        p1 = pcbnew.VECTOR2I(round(point[0] + ax * offset), round(point[1] + ay * offset))
        p2 = pcbnew.VECTOR2I(round(point[0] + bx * offset), round(point[1] + by * offset))

        set_track_endpoint(a_ep.track, a_ep.at_start, p1)
        set_track_endpoint(b_ep.track, b_ep.at_start, p2)

        tr = pcbnew.PCB_TRACK(board)
        tr.SetLayer(a_ep.track.GetLayer())
        tr.SetWidth(min(a_ep.track.GetWidth(), b_ep.track.GetWidth()))
        tr.SetStart(p1)
        tr.SetEnd(p2)
        tr.SetNet(a_ep.track.GetNet())
        board.Add(tr)
        changed += 1

    pcbnew.SaveBoard(PCB_FILE, board)
    print(f"Chamfered right-angle joins: {changed}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
