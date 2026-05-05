#!/usr/bin/env python3
"""Generate a routed production-oriented PCB from the current KiCad schematic.

This intentionally uses KiCad's pcbnew Python API instead of emitting raw board
S-expressions. The router is a deterministic grid router suitable for producing
a first-pass engineering layout that can be opened and refined in KiCad.
"""

from __future__ import annotations

import heapq
import math
import os
import re
import sys
import uuid
from collections import defaultdict
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Sequence, Set, Tuple

import pcbnew


ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
NETLIST = os.path.join(ROOT, "Untitled.net")
PCB_OUT = os.path.join(ROOT, "Untitled.kicad_pcb")
FP_BASE = "/Applications/KiCad/KiCad.app/Contents/SharedSupport/footprints"

MM = pcbnew.FromMM
TO_MM = pcbnew.ToMM

BOARD_W = 70.0
BOARD_H = 82.0
GRID = 0.25
EDGE_MARGIN = 1.0
TRACK_W = 0.12
VIA_D = 0.35
VIA_DRILL = 0.20
PAD_CLEAR = 0.05
MIN_ROUTE_CLEAR = 0.10

ROUTE_LAYERS = [pcbnew.F_Cu, pcbnew.B_Cu, pcbnew.In1_Cu, pcbnew.In2_Cu]
ROUTE_LAYER_NAMES = {
    pcbnew.F_Cu: "F.Cu",
    pcbnew.B_Cu: "B.Cu",
    pcbnew.In1_Cu: "In1.Cu",
    pcbnew.In2_Cu: "In2.Cu",
}


@dataclass
class Component:
    ref: str
    value: str
    footprint: str
    dnp: bool = False


@dataclass(frozen=True)
class PadRef:
    ref: str
    pin: str
    net: str


@dataclass
class PadInfo:
    ref: str
    pin: str
    net: str
    x: float
    y: float
    fp_x: float
    fp_y: float
    bbox: Tuple[float, float, float, float]
    layers: Set[int]


def tokenize_sexp(src: str) -> List[str]:
    tokens: List[str] = []
    i = 0
    n = len(src)
    while i < n:
        ch = src[i]
        if ch.isspace():
            i += 1
            continue
        if ch in "()":
            tokens.append(ch)
            i += 1
            continue
        if ch == '"':
            i += 1
            out = []
            while i < n:
                ch = src[i]
                if ch == "\\" and i + 1 < n:
                    out.append(src[i + 1])
                    i += 2
                    continue
                if ch == '"':
                    i += 1
                    break
                out.append(ch)
                i += 1
            tokens.append("".join(out))
            continue
        j = i
        while j < n and not src[j].isspace() and src[j] not in "()":
            j += 1
        tokens.append(src[i:j])
        i = j
    return tokens


def parse_sexp(tokens: Sequence[str]):
    stack: List[List] = []
    cur: List = []
    for tok in tokens:
        if tok == "(":
            stack.append(cur)
            cur = []
        elif tok == ")":
            if not stack:
                raise ValueError("Unbalanced S-expression")
            parent = stack.pop()
            parent.append(cur)
            cur = parent
        else:
            cur.append(tok)
    if stack:
        raise ValueError("Unbalanced S-expression")
    return cur[0]


def children(node, tag: str) -> Iterable[list]:
    for item in node:
        if isinstance(item, list) and item and item[0] == tag:
            yield item


def child(node, tag: str) -> Optional[list]:
    return next(children(node, tag), None)


def atom(node, tag: str, default: str = "") -> str:
    c = child(node, tag)
    return c[1] if c and len(c) > 1 and isinstance(c[1], str) else default


def load_netlist() -> Tuple[Dict[str, Component], Dict[str, List[PadRef]], Dict[Tuple[str, str], str]]:
    with open(NETLIST, "r", encoding="utf-8") as f:
        sexp = parse_sexp(tokenize_sexp(f.read()))

    comps_node = child(sexp, "components")
    nets_node = child(sexp, "nets")
    if comps_node is None or nets_node is None:
        raise RuntimeError("Netlist missing components or nets section")

    comps: Dict[str, Component] = {}
    for comp in children(comps_node, "comp"):
        ref = atom(comp, "ref")
        if not ref or ref.startswith("#"):
            continue
        footprint = atom(comp, "footprint")
        if not footprint:
            continue
        value = atom(comp, "value")
        dnp = atom(comp, "dnp", "").lower() in ("yes", "true", "1")
        comps[ref] = Component(ref=ref, value=value, footprint=footprint, dnp=dnp)

    net_to_pads: Dict[str, List[PadRef]] = defaultdict(list)
    pad_to_net: Dict[Tuple[str, str], str] = {}
    for net in children(nets_node, "net"):
        net_name = atom(net, "name")
        if not net_name:
            continue
        for nd in children(net, "node"):
            ref = atom(nd, "ref")
            pin = atom(nd, "pin")
            if ref in comps and pin:
                pr = PadRef(ref, pin, net_name)
                net_to_pads[net_name].append(pr)
                pad_to_net[(ref, pin)] = net_name
    return comps, dict(net_to_pads), pad_to_net


def footprint_path(fp: str) -> Tuple[str, str]:
    lib, name = fp.split(":", 1)
    lib_path = os.path.join(FP_BASE, f"{lib}.pretty")
    if not os.path.isdir(lib_path):
        raise FileNotFoundError(lib_path)
    if not os.path.isfile(os.path.join(lib_path, f"{name}.kicad_mod")):
        raise FileNotFoundError(os.path.join(lib_path, f"{name}.kicad_mod"))
    return lib_path, name


def vmm(x: float, y: float) -> pcbnew.VECTOR2I:
    return pcbnew.VECTOR2I(MM(x), MM(y))


def place_defaults() -> Dict[str, Tuple[float, float, float]]:
    p: Dict[str, Tuple[float, float, float]] = {}

    # Nucleo-64 style extension headers.
    p.update(
        {
            "CN7": (9.0, 18.0, 0),
            "CN10": (63.5, 18.0, 0),
            "CN6": (19.0, 41.0, 0),
            "CN8": (19.0, 63.0, 0),
            "CN5": (51.0, 34.0, 0),
            "CN9": (51.0, 63.0, 0),
            "TP1": (31.0, 76.0, 90),
            "J2": (53.5, 27.0, 0),
            "J3": (24.5, 19.0, 90),
        }
    )

    # USB and regulators at the top, MCU in the center.
    p.update(
        {
            "J1": (23.0, 6.0, 0),
            "U2": (36.0, 9.0, 0),
            "F1": (18.0, 17.0, 0),
            "C1": (24.0, 23.0, 90),
            "R1": (14.0, 12.0, 90),
            "R2": (16.0, 12.0, 90),
            "R3": (32.0, 14.5, 0),
            "R4": (32.0, 16.5, 0),
            "R5": (22.0, 22.5, 90),
            "R6": (19.0, 22.5, 90),
            "R7": (36.0, 23.0, 90),
            "R8": (13.0, 24.0, 90),
            "C2": (15.5, 24.0, 90),
            "U3": (55.0, 10.5, 0),
            "C3": (61.0, 5.5, 90),
            "C4": (63.0, 10.5, 90),
            "R9": (47.0, 22.5, 0),
            "R10": (50.5, 22.0, 0),
            "R11": (54.0, 22.0, 0),
            "U4": (37.0, 18.0, 0),
            "C5": (37.0, 12.5, 90),
            "C6": (41.0, 18.0, 90),
            "R12": (44.0, 18.0, 90),
            "D1": (47.0, 16.0, 90),
        }
    )

    p["U1"] = (35.0, 42.0, 0)

    # MCU support components.
    p.update(
        {
            "FB1": (27.0, 30.5, 90),
            "C7": (27.0, 34.0, 90),
            "C8": (29.0, 34.0, 90),
            "C9": (27.0, 47.0, 90),
            "C10": (26.0, 41.5, 90),
            "C11": (35.0, 32.5, 0),
            "C12": (44.0, 38.0, 90),
            "C13": (35.0, 51.5, 0),
            "C14": (42.0, 48.0, 90),
            "R13": (24.0, 51.5, 0),
            "C15": (24.0, 54.0, 0),
            "R14": (30.0, 51.5, 0),
            "Y1": (24.0, 35.5, 0),
            "C16": (19.5, 34.0, 90),
            "C17": (19.5, 37.0, 90),
            "R15": (23.0, 41.5, 0),
            "Y2": (24.0, 57.0, 0),
            "C18": (27.5, 55.0, 90),
            "C19": (27.5, 59.0, 90),
            "R16": (39.0, 28.0, 90),
            "C20": (39.0, 31.0, 90),
            "SW1": (45.0, 30.0, 0),
            "R17": (30.0, 22.5, 90),
            "R18": (43.0, 56.5, 90),
            "C21": (47.0, 58.0, 90),
            "SW2": (56.0, 55.0, 0),
            "R19": (45.0, 52.0, 0),
            "D2": (45.0, 49.0, 90),
            "R20": (25.0, 63.0, 0),
            "R21": (25.0, 66.0, 0),
            "R22": (31.0, 63.0, 0),
            "R23": (31.0, 66.0, 0),
        }
    )
    return p


def make_board(comps: Dict[str, Component], pad_to_net: Dict[Tuple[str, str], str]) -> pcbnew.BOARD:
    board = pcbnew.CreateEmptyBoard()
    board.SetCopperLayerCount(4)
    board.SetLayerName(pcbnew.In1_Cu, "In1.Cu")
    board.SetLayerName(pcbnew.In2_Cu, "In2.Cu")
    settings = board.GetDesignSettings()
    settings.m_MinClearance = MM(0.10)
    settings.m_TrackMinWidth = MM(0.10)
    settings.SetCustomTrackWidth(MM(TRACK_W))
    settings.SetCustomViaSize(MM(VIA_D))
    settings.SetCustomViaDrill(MM(VIA_DRILL))
    settings.UseCustomTrackViaSize(True)

    nets: Dict[str, pcbnew.NETINFO_ITEM] = {}
    for net_name in sorted(set(pad_to_net.values())):
        ni = pcbnew.NETINFO_ITEM(board, net_name)
        board.Add(ni)
        nets[net_name] = ni

    placements = place_defaults()
    for ref, comp in sorted(comps.items()):
        if ref not in placements:
            continue
        lib_path, fp_name = footprint_path(comp.footprint)
        fp = pcbnew.FootprintLoad(lib_path, fp_name)
        if fp is None:
            raise RuntimeError(f"Failed to load footprint {comp.footprint}")
        x, y, rot = placements[ref]
        fp.SetReference(ref)
        fp.SetValue(comp.value)
        fp.SetPosition(vmm(x, y))
        fp.SetOrientationDegrees(rot)
        fp.SetFPIDAsString(comp.footprint)
        if comp.dnp:
            fp.SetAttributes(fp.GetAttributes() | pcbnew.FP_DNP)
        for pad in fp.Pads():
            net_name = pad_to_net.get((ref, pad.GetNumber()))
            if net_name:
                pad.SetNet(nets[net_name])
        board.Add(fp)

    add_mounting_holes(board)
    add_board_outline(board)
    add_board_text(board)
    return board


def add_board_outline(board: pcbnew.BOARD) -> None:
    pts = [(0, 0), (BOARD_W, 0), (BOARD_W, BOARD_H), (0, BOARD_H), (0, 0)]
    for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
        line = pcbnew.PCB_SHAPE(board)
        line.SetShape(pcbnew.SHAPE_T_SEGMENT)
        line.SetLayer(pcbnew.Edge_Cuts)
        line.SetStart(vmm(x1, y1))
        line.SetEnd(vmm(x2, y2))
        line.SetWidth(MM(0.10))
        board.Add(line)


def add_mounting_holes(board: pcbnew.BOARD) -> None:
    lib_path, fp_name = footprint_path("MountingHole:MountingHole_3.2mm_M3")
    for idx, (x, y) in enumerate(((3.5, 3.5), (66.5, 3.5), (3.5, 78.5), (66.5, 78.5)), 1):
        fp = pcbnew.FootprintLoad(lib_path, fp_name)
        fp.SetReference(f"H{idx}")
        fp.SetValue("M3")
        fp.SetPosition(vmm(x, y))
        fp.SetFPIDAsString("MountingHole:MountingHole_3.2mm_M3")
        board.Add(fp)


def add_board_text(board: pcbnew.BOARD) -> None:
    text = pcbnew.PCB_TEXT(board)
    text.SetText("STM32F411 Nucleo-compatible, SWD only")
    text.SetLayer(pcbnew.F_SilkS)
    text.SetPosition(vmm(35, 74))
    text.SetTextHeight(MM(1.0))
    text.SetTextWidth(MM(1.0))
    text.SetTextThickness(MM(0.15))
    text.SetHorizJustify(pcbnew.GR_TEXT_H_ALIGN_CENTER)
    board.Add(text)


def footprint(ref: str, board: pcbnew.BOARD) -> Optional[pcbnew.FOOTPRINT]:
    return board.FindFootprintByReference(ref)


def collect_pads(board: pcbnew.BOARD) -> List[PadInfo]:
    pads: List[PadInfo] = []
    for fp in board.GetFootprints():
        ref = fp.GetReference()
        if ref.startswith("H"):
            continue
        fp_pos = fp.GetPosition()
        for pad in fp.Pads():
            net = pad.GetNetname()
            if not net:
                continue
            pos = pad.GetPosition()
            bbox = pad.GetBoundingBox()
            layers: Set[int] = set()
            for layer in ROUTE_LAYERS:
                if pad.IsOnLayer(layer):
                    layers.add(layer)
            # Through-hole pads in KiCad can report a compact layer set; allow all
            # route layers when the pad is not an SMD-only front pad.
            if not layers and pad.IsOnLayer(pcbnew.F_Cu):
                layers.add(pcbnew.F_Cu)
            if len(layers) > 1 or pad.IsOnLayer(pcbnew.B_Cu):
                layers.update(ROUTE_LAYERS)
            elif not layers:
                layers.add(pcbnew.F_Cu)
            pads.append(
                PadInfo(
                    ref=ref,
                    pin=pad.GetNumber(),
                    net=net,
                    x=TO_MM(pos.x),
                    y=TO_MM(pos.y),
                    fp_x=TO_MM(fp_pos.x),
                    fp_y=TO_MM(fp_pos.y),
                    bbox=(
                        TO_MM(bbox.GetLeft()) - PAD_CLEAR,
                        TO_MM(bbox.GetTop()) - PAD_CLEAR,
                        TO_MM(bbox.GetRight()) + PAD_CLEAR,
                        TO_MM(bbox.GetBottom()) + PAD_CLEAR,
                    ),
                    layers=layers,
                )
            )
    return pads


def cell(x: float, y: float) -> Tuple[int, int]:
    return (round(x / GRID), round(y / GRID))


def pt(c: Tuple[int, int]) -> Tuple[float, float]:
    return (c[0] * GRID, c[1] * GRID)


def cell_rect(rect: Tuple[float, float, float, float]) -> Iterable[Tuple[int, int]]:
    x1, y1, x2, y2 = rect
    eps = 1e-6
    ix1, iy1 = math.floor(x1 / GRID), math.floor(y1 / GRID)
    ix2, iy2 = math.floor((x2 - eps) / GRID), math.floor((y2 - eps) / GRID)
    for ix in range(ix1, ix2 + 1):
        for iy in range(iy1, iy2 + 1):
            yield ix, iy


def bresenham(a: Tuple[int, int], b: Tuple[int, int]) -> Iterable[Tuple[int, int]]:
    x0, y0 = a
    x1, y1 = b
    dx = abs(x1 - x0)
    dy = -abs(y1 - y0)
    sx = 1 if x0 < x1 else -1
    sy = 1 if y0 < y1 else -1
    err = dx + dy
    while True:
        yield x0, y0
        if x0 == x1 and y0 == y1:
            break
        e2 = 2 * err
        if e2 >= dy:
            err += dy
            x0 += sx
        if e2 <= dx:
            err += dx
            y0 += sy


class GridRouter:
    def __init__(self, board: pcbnew.BOARD, pads: List[PadInfo]):
        self.board = board
        self.pads = pads
        self.pad_cells: Dict[Tuple[int, int, int], Set[str]] = defaultdict(set)
        self.track_cells: Dict[Tuple[int, int, int], str] = {}
        self.netinfo = {name: board.FindNet(name) for name in sorted({p.net for p in pads})}
        self.xmax = round(BOARD_W / GRID)
        self.ymax = round(BOARD_H / GRID)
        for p in pads:
            for layer in p.layers:
                for ix, iy in cell_rect(p.bbox):
                    if 0 <= ix <= self.xmax and 0 <= iy <= self.ymax:
                        self.pad_cells[(layer, ix, iy)].add(p.net)

    def inside(self, ix: int, iy: int) -> bool:
        x, y = pt((ix, iy))
        return EDGE_MARGIN <= x <= BOARD_W - EDGE_MARGIN and EDGE_MARGIN <= y <= BOARD_H - EDGE_MARGIN

    def blocked(self, state: Tuple[int, int, int], net: str) -> bool:
        layer, ix, iy = state
        if not self.inside(ix, iy):
            return True
        pad_nets = self.pad_cells.get(state)
        if pad_nets and any(n != net for n in pad_nets):
            return True
        occ = self.track_cells.get(state)
        return occ is not None and occ != net

    def _preferred_dirs(self, pad: PadInfo) -> List[Tuple[int, int]]:
        if pad.ref == "J1":
            primary = (0, -1 if pad.y <= pad.fp_y else 1)
        elif pad.ref in {"CN6", "CN8"}:
            primary = (1, 0)
        elif pad.ref in {"CN5", "CN9"}:
            primary = (-1, 0)
        elif pad.ref in {"CN7", "CN10", "J2"}:
            primary = (-1 if pad.x < pad.fp_x else 1, 0)
        elif abs(pad.x - pad.fp_x) < 0.25 and abs(pad.y - pad.fp_y) > 0.25:
            primary = (1 if pad.x < BOARD_W / 2 else -1, 0)
        else:
            dx = pad.x - pad.fp_x
            dy = pad.y - pad.fp_y
            if abs(dx) >= abs(dy):
                primary = (1 if dx >= 0 else -1, 0)
            else:
                primary = (0, 1 if dy >= 0 else -1)

        ordered = [primary, (-primary[0], -primary[1])]
        if primary[0]:
            ordered.extend([(0, 1), (0, -1)])
        else:
            ordered.extend([(1, 0), (-1, 0)])
        deduped: List[Tuple[int, int]] = []
        for d in ordered:
            if d not in deduped:
                deduped.append(d)
        return deduped

    def _state_for_dir(self, pad: PadInfo, layer: int, direction: Tuple[int, int], extra: float) -> Tuple[int, int, int]:
        x1, y1, x2, y2 = pad.bbox
        dx, dy = direction
        x, y = pad.x, pad.y
        if dx > 0:
            x = x2 + extra
        elif dx < 0:
            x = x1 - extra
        elif dy > 0:
            y = y2 + extra
        elif dy < 0:
            y = y1 - extra
        ix, iy = cell(x, y)
        return layer, ix, iy

    def _line_clear(self, pad: PadInfo, st: Tuple[int, int, int]) -> bool:
        layer, ix, iy = st
        for cix, ciy in bresenham(cell(pad.x, pad.y), (ix, iy)):
            if self.blocked((layer, cix, ciy), pad.net):
                return False
        return True

    def nearest_state(self, pad: PadInfo) -> Tuple[int, int, int]:
        layer_order = [pcbnew.F_Cu, pcbnew.In1_Cu, pcbnew.In2_Cu, pcbnew.B_Cu]
        layers = [layer for layer in layer_order if layer in pad.layers]
        if not layers:
            layers = [pcbnew.F_Cu]

        for r in range(1, 12):
            extra = GRID * r
            for direction in self._preferred_dirs(pad):
                for layer in layers:
                    st = self._state_for_dir(pad, layer, direction, extra)
                    if not self.blocked(st, pad.net) and self._line_clear(pad, st):
                        return st
        raise RuntimeError(f"No routable state near {pad.ref}.{pad.pin} {pad.net}")

    def neighbors(self, st: Tuple[int, int, int], net: str) -> Iterable[Tuple[Tuple[int, int, int], float]]:
        layer, ix, iy = st
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            nxt = (layer, ix + dx, iy + dy)
            if not self.blocked(nxt, net):
                yield nxt, 1.0
        for other in ROUTE_LAYERS:
            if other != layer:
                nxt = (other, ix, iy)
                if not self.blocked(nxt, net):
                    yield nxt, 6.0

    def add_pad_stub(self, pad: PadInfo, st: Tuple[int, int, int]) -> None:
        layer, ix, iy = st
        sx, sy = pt((ix, iy))
        if abs(sx - pad.x) < 0.025 and abs(sy - pad.y) < 0.025:
            return
        ni = self.netinfo[pad.net]
        tr = pcbnew.PCB_TRACK(self.board)
        tr.SetLayer(layer)
        tr.SetWidth(MM(0.12))
        tr.SetStart(vmm(pad.x, pad.y))
        tr.SetEnd(vmm(sx, sy))
        tr.SetNet(ni)
        self.board.Add(tr)
        for cix, ciy in bresenham(cell(pad.x, pad.y), (ix, iy)):
            self.track_cells[(layer, cix, ciy)] = pad.net

    def route(self, net: str, sources: Set[Tuple[int, int, int]], dest: Tuple[int, int, int]) -> Optional[List[Tuple[int, int, int]]]:
        if dest in sources:
            return [dest]
        pq: List[Tuple[float, int, Tuple[int, int, int]]] = []
        came: Dict[Tuple[int, int, int], Optional[Tuple[int, int, int]]] = {}
        cost: Dict[Tuple[int, int, int], float] = {}
        dx_dest, dy_dest = dest[1], dest[2]
        serial = 0
        for s in sources:
            if self.blocked(s, net):
                continue
            came[s] = None
            cost[s] = 0.0
            h = abs(s[1] - dx_dest) + abs(s[2] - dy_dest) + (0 if s[0] == dest[0] else 4)
            heapq.heappush(pq, (h, serial, s))
            serial += 1
        best = None
        while pq:
            _, _, cur = heapq.heappop(pq)
            if cur == dest:
                best = cur
                break
            for nxt, step_cost in self.neighbors(cur, net):
                nc = cost[cur] + step_cost
                if nxt in cost and nc >= cost[nxt]:
                    continue
                cost[nxt] = nc
                came[nxt] = cur
                h = abs(nxt[1] - dx_dest) + abs(nxt[2] - dy_dest) + (0 if nxt[0] == dest[0] else 4)
                heapq.heappush(pq, (nc + h, serial, nxt))
                serial += 1
        if best is None:
            return None
        path = []
        cur = best
        while cur is not None:
            path.append(cur)
            cur = came[cur]
        path.reverse()
        return path

    def add_path(self, net: str, path: List[Tuple[int, int, int]]) -> None:
        if len(path) < 2:
            return
        ni = self.netinfo[net]
        # Mark occupancy first so later nets avoid this route.
        for st in path:
            self.track_cells[st] = net

        segment_start = path[0]
        prev = path[0]
        prev_dir = None
        for cur in path[1:]:
            if cur[0] != prev[0]:
                self._add_track(net, ni, segment_start, prev)
                self._add_via(net, ni, (prev[1], prev[2]))
                segment_start = cur
                prev_dir = None
            else:
                cur_dir = (cur[1] - prev[1], cur[2] - prev[2], cur[0])
                if prev_dir is not None and cur_dir != prev_dir:
                    self._add_track(net, ni, segment_start, prev)
                    segment_start = prev
                prev_dir = cur_dir
            prev = cur
        self._add_track(net, ni, segment_start, prev)

    def _add_track(self, net: str, ni: pcbnew.NETINFO_ITEM, a, b) -> None:
        if a == b:
            return
        layer = a[0]
        x1, y1 = pt((a[1], a[2]))
        x2, y2 = pt((b[1], b[2]))
        tr = pcbnew.PCB_TRACK(self.board)
        tr.SetLayer(layer)
        tr.SetWidth(MM(TRACK_W))
        tr.SetStart(vmm(x1, y1))
        tr.SetEnd(vmm(x2, y2))
        tr.SetNet(ni)
        self.board.Add(tr)

    def _add_via(self, net: str, ni: pcbnew.NETINFO_ITEM, c: Tuple[int, int]) -> None:
        x, y = pt(c)
        via = pcbnew.PCB_VIA(self.board)
        via.SetPosition(vmm(x, y))
        via.SetWidth(MM(VIA_D))
        via.SetDrill(MM(VIA_DRILL))
        via.SetLayerPair(pcbnew.F_Cu, pcbnew.B_Cu)
        via.SetNet(ni)
        self.board.Add(via)
        keepout_cells = math.ceil((VIA_D / 2 + MIN_ROUTE_CLEAR + TRACK_W / 2) / GRID)
        for layer in ROUTE_LAYERS:
            for dx in range(-keepout_cells, keepout_cells + 1):
                for dy in range(-keepout_cells, keepout_cells + 1):
                    dist = math.hypot(dx * GRID, dy * GRID)
                    if dist <= VIA_D / 2 + MIN_ROUTE_CLEAR + TRACK_W / 2:
                        self.track_cells[(layer, c[0] + dx, c[1] + dy)] = net


def route_board(board: pcbnew.BOARD, net_to_pads: Dict[str, List[PadRef]]) -> Tuple[int, List[str]]:
    pads = collect_pads(board)
    pads_by_net: Dict[str, List[PadInfo]] = defaultdict(list)
    for p in pads:
        pads_by_net[p.net].append(p)

    router = GridRouter(board, pads)
    pad_states: Dict[Tuple[str, str, str], Tuple[int, int, int]] = {}

    def get_state(p: PadInfo) -> Tuple[int, int, int]:
        key = (p.ref, p.pin, p.net)
        return pad_states[key]
    failures: List[str] = []
    routed_connections = 0

    by_key = {(p.ref, p.pin, p.net): p for p in pads}
    for p in pads:
        key = (p.ref, p.pin, p.net)
        pad_states[key] = router.nearest_state(p)

    # Reserve pad escape cells before routing so later nets cannot block a
    # fine-pitch pad after another connection has already been routed.
    for key, st in pad_states.items():
        p = by_key[key]
        layer, ix, iy = st
        for cix, ciy in bresenham(cell(p.x, p.y), (ix, iy)):
            router.track_cells[(layer, cix, ciy)] = p.net

    # Route dense MCU/header signals first, then power/ground.
    def net_priority(item):
        net, plist = item
        has_u1 = any(p.ref == "U1" for p in plist)
        power = net in {"/GND", "/AGND", "/+3V3", "/AVDD", "/+5V", "/VIN", "/VBAT"}
        return (1 if power else 0, 0 if has_u1 else 1, len(plist))

    for net, plist in sorted(pads_by_net.items(), key=net_priority):
        if len(plist) < 2:
            continue
        roots = [p for p in plist if p.ref == "U1"]
        if not roots:
            roots = [p for p in plist if p.ref in ("U2", "U3", "U4", "J1")]
        root = roots[0] if roots else plist[0]
        sources: Set[Tuple[int, int, int]] = {get_state(root)}
        remaining = [p for p in plist if p is not root]
        while remaining:
            remaining.sort(key=lambda p: min(abs(cell(p.x, p.y)[0] - s[1]) + abs(cell(p.x, p.y)[1] - s[2]) for s in sources))
            pad = remaining.pop(0)
            dest = get_state(pad)
            path = router.route(net, sources, dest)
            if path is None:
                failures.append(f"{net}: {pad.ref}.{pad.pin}")
                continue
            router.add_path(net, path)
            sources.update(path)
            routed_connections += 1
    for key, st in pad_states.items():
        router.add_pad_stub(by_key[key], st)
    return routed_connections, failures


def add_duplicate_pad_bridges(board: pcbnew.BOARD) -> None:
    for fp in board.GetFootprints():
        groups: Dict[Tuple[str, str], List[pcbnew.PAD]] = defaultdict(list)
        for pad in fp.Pads():
            net = pad.GetNetname()
            if net and pad.GetNumber():
                groups[(pad.GetNumber(), net)].append(pad)
        for (_number, net), pads in groups.items():
            if len(pads) < 2:
                continue
            ni = board.FindNet(net)
            pads = sorted(pads, key=lambda p: (p.GetPosition().x, p.GetPosition().y))
            anchor = pads[0].GetPosition()
            for pad in pads[1:]:
                tr = pcbnew.PCB_TRACK(board)
                tr.SetLayer(pcbnew.F_Cu)
                tr.SetWidth(MM(0.20))
                tr.SetStart(anchor)
                tr.SetEnd(pad.GetPosition())
                tr.SetNet(ni)
                board.Add(tr)


def main() -> int:
    comps, net_to_pads, pad_to_net = load_netlist()
    board = make_board(comps, pad_to_net)
    routed, failures = route_board(board, net_to_pads)
    pcbnew.SaveBoard(PCB_OUT, board)
    print(f"Placed {len(list(board.GetFootprints()))} footprints")
    print(f"Routed {routed} pad-to-net connections")
    if failures:
        print("Unrouted endpoints:")
        for f in failures:
            print(f"  {f}")
    return 0 if not failures else 2


if __name__ == "__main__":
    raise SystemExit(main())
