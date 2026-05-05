#!/usr/bin/env python3
"""Run geometry checks that are useful when KiCad CLI DRC is unavailable."""

from __future__ import annotations

import os
from dataclasses import dataclass
import sys
from typing import Iterable, List, Tuple

import pcbnew


ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
PCB_FILE = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "Untitled.kicad_pcb")

MM = pcbnew.FromMM
TO_MM = pcbnew.ToMM

MIN_COPPER_CLEARANCE_MM = 0.10
POLY_ERROR = MM(0.005)
COPPER_LAYERS = [pcbnew.F_Cu, pcbnew.In1_Cu, pcbnew.In2_Cu, pcbnew.B_Cu]


@dataclass
class ShapeItem:
    label: str
    net: str
    layer: int
    poly: pcbnew.SHAPE_POLY_SET
    clear_poly: pcbnew.SHAPE_POLY_SET
    bbox: pcbnew.BOX2I
    clear_bbox: pcbnew.BOX2I


def bbox_mm(box: pcbnew.BOX2I) -> str:
    cx = TO_MM(box.GetLeft() + box.GetWidth() // 2)
    cy = TO_MM(box.GetTop() + box.GetHeight() // 2)
    return f"@({cx:.2f}, {cy:.2f}) mm"


def item_label(item: pcbnew.BOARD_ITEM, fallback: str) -> str:
    if isinstance(item, pcbnew.PAD):
        return f"pad {item.GetParentFootprint().GetReference()}.{item.GetNumber()}"
    if isinstance(item, pcbnew.PCB_VIA):
        pos = item.GetPosition()
        return f"via {TO_MM(pos.x):.2f},{TO_MM(pos.y):.2f}"
    if isinstance(item, pcbnew.PCB_TRACK):
        start = item.GetStart()
        end = item.GetEnd()
        return (
            f"track {TO_MM(start.x):.2f},{TO_MM(start.y):.2f}"
            f"-{TO_MM(end.x):.2f},{TO_MM(end.y):.2f}"
        )
    return fallback


def shape_for(item: pcbnew.BOARD_ITEM, layer: int, clearance_iu: int) -> pcbnew.SHAPE_POLY_SET:
    poly = pcbnew.SHAPE_POLY_SET()
    item.TransformShapeToPolygon(poly, layer, clearance_iu, POLY_ERROR, pcbnew.ERROR_INSIDE)
    return poly


def intersects(a: pcbnew.SHAPE_POLY_SET, b: pcbnew.SHAPE_POLY_SET) -> bool:
    out = pcbnew.SHAPE_POLY_SET()
    out.BooleanIntersection(a, b)
    return not out.IsEmpty()


def copper_layers_for(item: pcbnew.BOARD_ITEM) -> Iterable[int]:
    if isinstance(item, pcbnew.PCB_VIA):
        yield from COPPER_LAYERS
        return
    if isinstance(item, pcbnew.PCB_TRACK):
        yield item.GetLayer()
        return
    for layer in COPPER_LAYERS:
        if item.IsOnLayer(layer):
            yield layer


def collect_copper(board: pcbnew.BOARD) -> List[ShapeItem]:
    items: List[ShapeItem] = []
    min_clear = MM(MIN_COPPER_CLEARANCE_MM)
    raw_items: List[pcbnew.BOARD_ITEM] = []

    for fp in board.GetFootprints():
        raw_items.extend(fp.Pads())
    raw_items.extend(board.GetTracks())

    for idx, item in enumerate(raw_items):
        net = item.GetNetname()
        if not net:
            continue
        for layer in copper_layers_for(item):
            poly = shape_for(item, layer, 0)
            if poly.IsEmpty():
                continue
            clear_poly = shape_for(item, layer, min_clear)
            label = item_label(item, f"item {idx}")
            items.append(
                ShapeItem(
                    label=label,
                    net=net,
                    layer=layer,
                    poly=poly,
                    clear_poly=clear_poly,
                    bbox=poly.BBox(),
                    clear_bbox=clear_poly.BBox(),
                )
            )
    return items


def check_copper_clearance(items: List[ShapeItem]) -> Tuple[List[str], List[str]]:
    shorts: List[str] = []
    clearances: List[str] = []

    by_layer = {}
    for item in items:
        by_layer.setdefault(item.layer, []).append(item)

    for layer, layer_items in by_layer.items():
        lname = pcbnew.BOARD.GetStandardLayerName(layer)
        for i, a in enumerate(layer_items):
            for b in layer_items[i + 1 :]:
                if a.net == b.net:
                    continue
                if not a.clear_bbox.Intersects(b.bbox):
                    continue
                if intersects(a.poly, b.poly):
                    shorts.append(
                        f"{lname}: {a.label} {a.net} intersects {b.label} {b.net} {bbox_mm(a.bbox)}"
                    )
                elif intersects(a.clear_poly, b.poly):
                    clearances.append(
                        f"{lname}: {a.label} {a.net} too close to {b.label} {b.net} {bbox_mm(a.bbox)}"
                    )
    return shorts, clearances


def check_courtyards(board: pcbnew.BOARD) -> Tuple[List[str], List[str]]:
    missing: List[str] = []
    overlaps: List[str] = []
    items: List[Tuple[str, pcbnew.SHAPE_POLY_SET, pcbnew.BOX2I]] = []

    for fp in board.GetFootprints():
        ref = fp.GetReference()
        fp.BuildCourtyardCaches()
        poly = fp.GetCourtyard(pcbnew.F_CrtYd)
        if poly.IsEmpty():
            missing.append(ref)
            continue
        items.append((ref, poly, poly.BBox()))

    for i, (ra, pa, ba) in enumerate(items):
        for rb, pb, bb in items[i + 1 :]:
            if not ba.Intersects(bb):
                continue
            if intersects(pa, pb):
                overlaps.append(f"{ra} overlaps {rb} {bbox_mm(ba)}")
    return missing, overlaps


def main() -> int:
    board = pcbnew.LoadBoard(PCB_FILE)
    board.BuildConnectivity()

    copper_items = collect_copper(board)
    shorts, clearances = check_copper_clearance(copper_items)
    missing_courtyard, courtyard_overlaps = check_courtyards(board)

    print(f"Board: {PCB_FILE}")
    print(f"Copper shape items: {len(copper_items)}")
    print(f"Copper shorts/intersections: {len(shorts)}")
    for line in shorts[:80]:
        print(f"  SHORT {line}")
    if len(shorts) > 80:
        print(f"  ... {len(shorts) - 80} more")

    print(f"Copper clearance violations < {MIN_COPPER_CLEARANCE_MM:.2f} mm: {len(clearances)}")
    for line in clearances[:80]:
        print(f"  CLEARANCE {line}")
    if len(clearances) > 80:
        print(f"  ... {len(clearances) - 80} more")

    print(f"Footprints missing front courtyard: {len(missing_courtyard)}")
    if missing_courtyard:
        print("  " + ", ".join(sorted(missing_courtyard)))

    print(f"Front courtyard overlaps: {len(courtyard_overlaps)}")
    for line in courtyard_overlaps[:80]:
        print(f"  COURTYARD {line}")
    if len(courtyard_overlaps) > 80:
        print(f"  ... {len(courtyard_overlaps) - 80} more")

    return 2 if shorts or clearances or courtyard_overlaps or missing_courtyard else 0


if __name__ == "__main__":
    raise SystemExit(main())
