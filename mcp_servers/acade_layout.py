"""Pure-Python sheet layout helpers for the autocad-direct MCP server (no AutoCAD needed, unit-testable).

- MACRO_EXTENTS: horizontal/vertical footprint of every acade_insert_verified_circuit macro, relative to origin_x.
- parse_sheet_dump(): turn the AutoLISP dump written by acade_sheet_state into a structured sheet state.
- free_slots() / allocate_origin_x(): find free vertical columns on a ladder sheet so circuits never overlap.

Zones come from the ACADE standard (<skill>/standards/acade_standard.json). If it is missing or invalid, this module
cannot be imported, so the MCP server does not start with other values.
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

SKILL_ROOT = Path(os.environ.get("ACADE_SKILL_ROOT") or (Path(__file__).resolve().parent.parent / "skills" / "autocad-electrical"))
if str(SKILL_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(SKILL_ROOT / "scripts"))

import acade_standard  # noqa: E402

STANDARD = acade_standard.load(SKILL_ROOT / "standards" / "acade_standard.json")
SAFE_ZONE = tuple(float(v) for v in STANDARD["drawing"]["safe_zone"])  # X min, X max, Y min, Y max
TITLEBLOCK_ZONE = tuple(float(v) for v in STANDARD["drawing"]["titleblock_zone"])
TITLEBLOCK_CLEARANCE = float(STANDARD["drawing"]["titleblock_clearance"])
SLOT_MARGIN = 6.0
BUS_MIN_LENGTH = 200.0  # main L1/L2/L3/N/PE busbars span ~350 mm; shorter horizontals are rungs, not buses

# (x_lo, x_hi) relative to origin_x and (y_lo, y_hi) absolute, measured from the macro geometry in
# autocad_mcp_server.tool_acade_insert_verified_circuit (symbol bodies and arrows included).
# DOL_3P / VFD_3P x_lo also covers the visible DESC1/LOC text left of the symbols, measured in ACADE 2027 with
# default texts: -42.5 mm ("MAIN CONTACTS -K91") and -14.8 mm. A longer desc1 can still reach further left.
MACRO_EXTENTS: dict[str, dict[str, float]] = {
    "DOL_3P": {"x_lo": -43.0, "x_hi": 36.0, "y_lo": 66.0, "y_hi": 276.0},
    "VFD_3P": {"x_lo": -15.0, "x_hi": 64.0, "y_lo": 56.0, "y_hi": 276.0},
    "PSU_24VDC_PELV": {"x_lo": -6.0, "x_hi": 84.0, "y_lo": 76.0, "y_hi": 276.0},
    "SAFETY_3SK1_2CH": {"x_lo": -14.0, "x_hi": 74.0, "y_lo": 80.0, "y_hi": 256.0},
}

IGNORED_BLOCKS = {"WD_M", "TITLE_BLOCK_A3_BILINGUAL", "WD_WNH", "WD_WNV"}


@dataclass
class SheetObject:
    kind: str
    layer: str
    block: str
    tag1: str
    tag2: str
    x0: float
    y0: float
    x1: float
    y1: float


@dataclass
class SheetState:
    dwg: str = ""
    sheet: str = ""
    objects: list[SheetObject] = field(default_factory=list)
    bus_ys: list[float] = field(default_factory=list)

    @property
    def parent_tags(self) -> list[str]:
        return sorted({o.tag1 for o in self.objects if o.tag1})

    @property
    def child_tags(self) -> list[str]:
        return sorted({o.tag2 for o in self.objects if o.tag2})

    def column_band(self) -> tuple[float, float]:
        """Y band where circuits hang below the horizontal busbars (or the whole safe zone if none)."""
        top = min(self.bus_ys) - 1.0 if self.bus_ys else SAFE_ZONE[3]
        return SAFE_ZONE[2], top

    def occupied(self) -> list[tuple[float, float]]:
        """Merged X intervals occupied by anything that reaches into the circuit band (busbars excluded)."""
        band_lo, band_hi = self.column_band()
        spans = []
        for o in self.objects:
            if o.kind == "INSERT" and o.block.upper() in IGNORED_BLOCKS:
                continue
            if _is_bus(o):
                continue
            if o.y1 < band_lo or o.y0 > band_hi:
                continue
            spans.append((o.x0, o.x1))
        return merge_intervals(spans)

    def summary(self) -> dict[str, Any]:
        return {
            "dwg": self.dwg,
            "sheet": self.sheet,
            "bus_ys": sorted(self.bus_ys, reverse=True),
            "parent_tags": self.parent_tags,
            "child_tags": self.child_tags,
            "children_without_parent_on_sheet": sorted(set(self.child_tags) - set(self.parent_tags)),
            "occupied_x": [[round(a, 1), round(b, 1)] for a, b in self.occupied()],
            "free_x": [[round(a, 1), round(b, 1)] for a, b in free_slots(self.occupied())],
            "object_count": len(self.objects),
        }


def _is_bus(o: SheetObject) -> bool:
    return o.kind == "LINE" and abs(o.y1 - o.y0) <= 0.5 and (o.x1 - o.x0) >= BUS_MIN_LENGTH


def merge_intervals(spans: list[tuple[float, float]], gap: float = 0.0) -> list[tuple[float, float]]:
    out: list[tuple[float, float]] = []
    for a, b in sorted((min(s), max(s)) for s in spans):
        if out and a <= out[-1][1] + gap:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


def free_slots(occupied: list[tuple[float, float]], zone: tuple[float, float] = (SAFE_ZONE[0], SAFE_ZONE[1])) -> list[tuple[float, float]]:
    """Free X gaps inside zone, keeping SLOT_MARGIN clearance from every occupied interval."""
    lo, hi = zone
    gaps, cursor = [], lo
    for a, b in merge_intervals(occupied):
        if a - SLOT_MARGIN > cursor:
            gaps.append((cursor, min(a - SLOT_MARGIN, hi)))
        cursor = max(cursor, b + SLOT_MARGIN)
    if cursor < hi:
        gaps.append((cursor, hi))
    return [(a, b) for a, b in gaps if b > a]


def allocate_origin_x(state: SheetState, circuit_type: str) -> float:
    """First origin_x whose macro footprint fits a free gap (and stays clear of the title block)."""
    ext = MACRO_EXTENTS.get(circuit_type)
    if ext is None:
        raise ValueError(f"No layout extent defined for circuit '{circuit_type}'; pass origin_x explicitly.")
    width = ext["x_hi"] - ext["x_lo"]
    for a, b in free_slots(state.occupied()):
        if b - a < width:
            continue
        x0 = a - ext["x_lo"]
        if x0 + ext["x_hi"] > TITLEBLOCK_ZONE[0] and ext["y_lo"] < TITLEBLOCK_ZONE[3]:
            continue
        return round(x0, 1)
    raise ValueError(
        f"Sheet '{state.dwg}' has no free column of {width:.0f} mm for {circuit_type} "
        f"(free X gaps: {[[round(a), round(b)] for a, b in free_slots(state.occupied())]}). Use a new sheet."
    )


def check_explicit_origin(state: SheetState, circuit_type: str, origin_x: float) -> None:
    """Fail-closed if an explicitly requested origin_x overlaps something already on the sheet."""
    ext = MACRO_EXTENTS.get(circuit_type)
    if ext is None:
        return
    a, b = origin_x + ext["x_lo"], origin_x + ext["x_hi"]
    if a < SAFE_ZONE[0] or b > SAFE_ZONE[1]:
        raise ValueError(f"{circuit_type} at origin_x={origin_x} spans X[{a:.0f}..{b:.0f}], outside Safe Zone X[25..405].")
    for oa, ob in state.occupied():
        if a < ob + SLOT_MARGIN and b > oa - SLOT_MARGIN:
            raise ValueError(
                f"{circuit_type} at origin_x={origin_x} (X[{a:.0f}..{b:.0f}]) overlaps existing content X[{oa:.0f}..{ob:.0f}]. "
                f"Omit origin_x to auto-place, or use acade_sheet_state to pick a free slot."
            )


def parse_sheet_dump(text: str) -> SheetState:
    """Parse lines written by the acade_sheet_state AutoLISP: DWG|name, SHEET|no, OBJ|type|layer|block|tag1|tag2|x0|y0|x1|y1."""
    st = SheetState()
    for ln in text.splitlines():
        p = ln.split("|")
        if p[0] == "DWG" and len(p) >= 2:
            st.dwg = p[1].strip()
        elif p[0] == "SHEET" and len(p) >= 2:
            st.sheet = p[1].strip()
        elif p[0] == "OBJ" and len(p) >= 10:
            try:
                x0, y0, x1, y1 = (float(v) for v in p[6:10])
            except ValueError:
                continue
            o = SheetObject(p[1], p[2], p[3], p[4].strip(), p[5].strip(), min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))
            st.objects.append(o)
            if _is_bus(o):
                st.bus_ys.append(round(o.y0, 2))
    st.bus_ys = sorted(set(st.bus_ys))
    return st


def sheet_dump_lisp(out_path: str) -> str:
    """AutoLISP that writes every Model Space INSERT/LINE/LWPOLYLINE bounding box (+TAG1/TAG2) to out_path."""
    fp = out_path.replace("\\", "/")
    return (
        "(progn (vl-load-com) "
        f'(setq _sf (open "{fp}" "w")) '
        '(write-line (strcat "DWG|" (getvar "DWGNAME")) _sf) '
        '(if (setq _wm (ssget "X" \'((0 . "INSERT") (2 . "WD_M")))) '
        '(progn (setq _an (entnext (ssname _wm 0))) '
        '(while (and _an (= (cdr (assoc 0 (entget _an))) "ATTRIB")) '
        '(if (= (strcase (cdr (assoc 2 (entget _an)))) "SHEET") (write-line (strcat "SHEET|" (cdr (assoc 1 (entget _an)))) _sf)) '
        '(setq _an (entnext _an))))) '
        '(if (setq _ss (ssget "X" \'((410 . "Model") (0 . "INSERT,LINE,LWPOLYLINE")))) '
        '(progn (setq _i 0) (while (< _i (sslength _ss)) '
        '(setq _en (ssname _ss _i) _ed (entget _en) _ty (cdr (assoc 0 _ed)) _bn "" _t1 "" _t2 "") '
        '(if (= _ty "INSERT") (progn (setq _bn (cdr (assoc 2 _ed)) _an (entnext _en)) '
        '(while (and _an (= (cdr (assoc 0 (entget _an))) "ATTRIB")) '
        '(setq _ak (strcase (cdr (assoc 2 (entget _an))))) '
        '(cond ((= _ak "TAG1") (setq _t1 (cdr (assoc 1 (entget _an))))) ((= _ak "TAG2") (setq _t2 (cdr (assoc 1 (entget _an)))))) '
        '(setq _an (entnext _an))))) '
        "(if (not (vl-catch-all-error-p (vl-catch-all-apply 'vla-GetBoundingBox (list (vlax-ename->vla-object _en) '_mn '_mx)))) "
        "(progn (setq _mn (vlax-safearray->list _mn) _mx (vlax-safearray->list _mx)) "
        '(write-line (strcat "OBJ|" _ty "|" (cdr (assoc 8 _ed)) "|" _bn "|" _t1 "|" _t2 "|" '
        '(rtos (car _mn) 2 2) "|" (rtos (cadr _mn) 2 2) "|" (rtos (car _mx) 2 2) "|" (rtos (cadr _mx) 2 2)) _sf))) '
        "(setq _i (1+ _i))))) "
        '(close _sf) "SHEET_STATE_OK")'
    )
