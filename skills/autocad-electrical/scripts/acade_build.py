"""Checks that the schematic, terminals, cables, panel and BOM of one project agree (no AutoCAD needed).

Input: rows read by acade_db.table(). Used by the MCP server and the Gatekeeper. Nothing is filled in here: missing
data is returned as an issue.
"""

from __future__ import annotations

import csv
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

import acade_standard

TEMPLATES = Path(__file__).resolve().parent.parent / "templates"
PANEL_LOCATIONS = ("+MAIN_PNL", "+DOOR")
PE_CORE = "GNYE"
Row = dict[str, str]


def _read(path: Path) -> list[Row]:
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        return [{k: (v or "").strip() for k, v in r.items() if k} for r in csv.DictReader(f)]


def load_cables(path: Path = TEMPLATES / "cable_catalog.csv") -> list[Row]:
    return _read(path)


def load_footprints(path: Path = TEMPLATES / "verified_footprints_catalog.csv") -> dict[tuple[str, str], Row]:
    return {(r["MFG"].upper(), r["CAT"].upper()): r for r in _read(path)}


def cable_row_errors(row: Row) -> list[str]:
    """Problems in one row of cable_catalog.csv."""
    errors = [f"{k} is empty" for k in ("MFG", "CAT", "CORES", "SIZE_MM2", "SOURCE", "SOURCE_DATE", "CHECKED_ON") if not row.get(k)]
    cores = row.get("CORES", "").split(";")
    if len(set(cores)) != len(cores) or "" in cores:
        errors.append("CORES has an empty or repeated core")
    if row.get("SCREENED") not in ("Y", "N"):
        errors.append("SCREENED must be Y or N")
    if row.get("VERIFIED") not in ("Y", "N"):
        errors.append("VERIFIED must be Y or N")
    if row.get("SOURCE") and not row["SOURCE"].startswith("https://"):
        errors.append("SOURCE must be an https link to the manufacturer document")
    try:
        if float(row.get("SIZE_MM2", "")) <= 0:
            raise ValueError
    except ValueError:
        errors.append("SIZE_MM2 must be a positive number")
    return errors


def bare(tag: str) -> str:
    """Tag without the leading '-': ACADE stores K1 in some tables and -W1 in others."""
    return tag.strip().upper().lstrip("-")


# ---- Terminals

def is_pe_terminal(part: Row) -> bool:
    """The catalog has no column for this, so the description must say PE, e.g. "UT 16-PE"."""
    return re.search(r"\bPE\b", part.get("DESCRIPTION", "").upper()) is not None


def terminal_issues(terminals: list[Row], catalog: list[Row]) -> tuple[list[Row], list[Row]]:
    """(strips, issues). A strip is INST + LOC + TAGSTRIP."""
    parts = {r["CAT"].upper(): r for r in catalog}
    strips: dict[tuple[str, str, str], list[Row]] = defaultdict(list)
    for t in terminals:
        strips[(t["INST"], t["LOC"], t["TAGSTRIP"])].append(t)
    summary, issues = [], []
    for (inst, loc, strip), rows in sorted(strips.items()):
        name = f"{inst}{loc}-{bare(strip)}"
        numbers = Counter(r["TERM"] for r in rows if r["TERM"])
        repeated = {n for n, count in numbers.items() if count > 1}

        def add(r: Row, text: str) -> None:
            issues.append({"strip": name, "terminal": r["TERM"], "HDL": r["HDL"], "DWGIX": r["DWGIX"], "issue": text})

        for r in rows:
            if not r["TERM"]:
                add(r, "no terminal number")
            # Symbols of one multi-level terminal share its number and differ in LNUMBER.
            elif r["TERM"] in repeated and not r["LNUMBER"]:
                add(r, "terminal number is used more than once")
            part = parts.get(r["CAT"].upper())
            # HT1*/VT1*: each side has its own wire number (on its pin), so ACADE leaves WIRENO empty (tested with VT1001).
            changes_number = r["BLOCK"].upper()[1:3] == "T1"
            if not r["CAT"]:
                add(r, "no part number")
            elif part is None or part.get("FAMILY") != "X":
                add(r, f"{r['CAT']} is not a terminal in the catalog")
            else:
                if (part.get("VERIFIED") or "Y").upper() == "N":
                    add(r, f"{r['CAT']} is VERIFIED=N")
                if part["MFG"].upper() != r["MFG"].upper():
                    add(r, f"MFG is {r['MFG']!r}, the catalog says {part['MFG']!r}")
                if part.get("WDBLKNAM", "").upper()[1:] != r["BLOCK"].upper()[1:]:
                    add(r, f"drawn with {r['BLOCK']}, {r['CAT']} needs {part.get('WDBLKNAM')}")
                if not changes_number and (r["WIRENO"] == "PE") != is_pe_terminal(part):
                    add(r, f"{r['CAT']} does not suit this wire: PE needs a PE terminal, other wires a feed-through terminal")
            if not r["WIRENO"] and not changes_number:
                add(r, "no wire number (a connected terminal needs one; confirm that it is a spare)")
        summary.append({"strip": name, "terminals": str(len(rows)), "without_wire": str(sum(not r["WIRENO"] for r in rows)),
                        "jumpered": str(sum(bool(r["JUMPER_ID"]) for r in rows))})
    return summary, issues


# ---- Cables

def cable_cores(wires: list[Row]) -> dict[str, list[Row]]:
    """Wires of each cable, from the from/to list."""
    out: dict[str, list[Row]] = defaultdict(list)
    for w in wires:
        if w["CBL"]:
            out[bare(w["CBL"])].append(w)
    return dict(out)


def propose_cores(wires: list[Row], part: Row) -> dict[str, str]:
    """Core of each wire number: the green-yellow core for PE; the other cores follow the terminal numbers (U, V, W)."""
    def order(w: Row) -> tuple[str, str]:
        pins = [pin for name, pin in ((w["NAM1"], w["PIN1"]), (w["NAM2"], w["PIN2"])) if bare(name).startswith("X")]
        return (pins[0] if pins else w["PIN1"] or w["PIN2"], w["WIRENO"])

    numbers = list(dict.fromkeys(w["WIRENO"] for w in sorted(wires, key=order)))
    if len(numbers) != len(wires) or "" in numbers:
        raise ValueError("every wire of the cable needs its own wire number")
    free = [c for c in part["CORES"].split(";") if c != PE_CORE]
    others = [n for n in numbers if n != "PE"]
    if len(others) > len(free):
        raise ValueError(f"{len(others)} wires but only {len(free)} cores besides {PE_CORE}")
    out = dict(zip(others, free))
    if "PE" in numbers:
        if PE_CORE not in part["CORES"].split(";"):
            raise ValueError(f"the cable has no {PE_CORE} core for PE")
        out["PE"] = PE_CORE
    return out


def cable_issues(components: list[Row], wires: list[Row], cables: list[Row]) -> tuple[list[Row], list[str]]:
    """(issues, points an engineer must confirm) for every cable: part, cores, sizes and both ends."""
    parts = {(r["MFG"].upper(), r["CAT"].upper()): r for r in cables}
    used = cable_cores(wires)
    parents: dict[str, list[Row]] = defaultdict(list)
    for c in components:
        if c["CATEGORY"] == "C" and c["PAR1_CHLD2"] == "1":
            parents[bare(c["TAGNAME"])].append(c)
    drives = {bare(c["TAGNAME"]) for c in components if bare(c["TAGNAME"]).startswith("U")}
    drive_wires = {w["WIRENO"] for w in wires if {bare(w["NAM1"]), bare(w["NAM2"])} & drives} - {"", "PE"}
    issues: list[Row] = []
    review: list[str] = []
    for tag in sorted(set(parents) | set(used)):
        rows, found = used.get(tag, []), parents.get(tag, [])

        def add(text: str) -> None:
            issues.append({"cable": f"-{tag}", "issue": text})

        if len(found) != 1:
            add(f"{len(found)} parent markers (there must be one)")
        if not rows:
            add("no wires in the from/to list")
        for w in rows:
            if not bare(w["NAM1"]) or not bare(w["NAM2"]):
                add(f"wire {w['WIRENO'] or '?'}: one end is not connected")
            if w["CBL_WCLR"] and (w["CBL_WCLR"] == PE_CORE) != (w["WIRENO"] == "PE"):
                add(f"wire {w['WIRENO']}: core {w['CBL_WCLR']} ({PE_CORE} is only for PE)")
        cores = [w["CBL_WCLR"] for w in rows]
        if "" in cores:
            add(f"{cores.count('')} wire(s) without a core")
        add_repeated = sorted({c for c in cores if c and cores.count(c) > 1})
        if add_repeated:
            add(f"core used more than once: {', '.join(add_repeated)}")
        if len(found) != 1:
            continue
        if not found[0]["CAT"]:
            add("no part number")
            continue
        part = parts.get((found[0]["MFG"].upper(), found[0]["CAT"].upper()))
        if part is None:
            add(f"{found[0]['MFG']} {found[0]['CAT']} is not in cable_catalog.csv")
            continue
        if part["VERIFIED"] != "Y":
            add(f"{part['CAT']} is VERIFIED=N")
        unknown = sorted({c for c in cores if c} - set(part["CORES"].split(";")))
        if unknown:
            add(f"{part['CAT']} has no core {', '.join(unknown)}")
        if len(rows) > len(part["CORES"].split(";")):
            add(f"{len(rows)} wires but {part['CAT']} has {len(part['CORES'].split(';'))} cores")
        for layer in sorted({w["WLAY1"] for w in rows}):
            named = acade_standard.wire_type(layer)
            if named is None or float(named[1]) != float(part["SIZE_MM2"]):
                add(f"drawn on {layer}, but {part['CAT']} has {part['SIZE_MM2']} mm2 cores")
        if part["SCREENED"] == "N" and {w["WIRENO"] for w in rows} & drive_wires:
            review.append(f"-{tag}: {part['CAT']} has no screen and is connected to a frequency converter (check EMC in its manual)")
    return issues, review


# ---- Panel and BOM

def plc_modules(plc: list[Row]) -> list[Row]:
    """One row per PLC module (PLCIO has one row per channel)."""
    out: dict[str, Row] = {}
    for r in plc:
        out.setdefault(r["TAGNAME"], {k: r[k] for k in ("TAGNAME", "MFG", "CAT", "INST", "LOC")})
    return list(out.values())


def panel_items(components: list[Row], plc: list[Row]) -> list[Row]:
    """Every component that must be on the panel layout."""
    items = [{k: c[k] for k in ("TAGNAME", "MFG", "CAT", "INST", "LOC")} for c in components
             if c["PAR1_CHLD2"] == "1" and c["CATEGORY"] != "C" and c["LOC"] in PANEL_LOCATIONS]
    return sorted(items + [m for m in plc_modules(plc) if m["LOC"] in PANEL_LOCATIONS], key=lambda r: (r["LOC"], r["TAGNAME"]))


def _key(row: Row) -> tuple[str, str, str]:
    return (row["INST"], row["LOC"], bare(row["TAGNAME"]))


def panel_issues(items: list[Row], panel: list[Row]) -> list[str]:
    """Differences between the schematic and the footprints on the panel layout."""
    want = {_key(r): r for r in items}
    placed: dict[tuple[str, str, str], list[Row]] = defaultdict(list)
    for p in panel:
        placed[_key(p)].append(p)
    issues = []
    for key, row in sorted(want.items()):
        name, found = "".join(key[:2]) + f"-{key[2]}", placed.get(key, [])
        if len(found) != 1:
            issues.append(f"{name}: {'not on the panel layout' if not found else f'{len(found)} footprints'}")
        for p in found:
            if (p["MFG"].upper(), p["CAT"].upper()) != (row["MFG"].upper(), row["CAT"].upper()):
                issues.append(f"{name}: panel has {p['MFG']} {p['CAT']}, schematic has {row['MFG']} {row['CAT']}")
    return issues + [f"{''.join(key[:2])}-{key[2]}: on the panel layout but not in the schematic" for key in sorted(set(placed) - set(want))]


def placement_errors(boxes: list[dict[str, Any]], areas: dict[str, tuple[float, float, float, float]]) -> list[str]:
    """Footprints outside their area or too close. A box has tag, loc, x, y, w, h and the top/bottom clearance."""
    errors = []
    for b in boxes:
        x0, x1, y0, y1 = areas[b["loc"]]
        if b["x"] < x0 or b["x"] + b["w"] > x1 or b["y"] - b["bottom"] < y0 or b["y"] + b["h"] + b["top"] > y1:
            errors.append(f"{b['tag']} does not fit in {b['loc']} (with its clearance)")
    for i, a in enumerate(boxes):
        for b in boxes[i + 1:]:
            if a["loc"] != b["loc"] or a["x"] >= b["x"] + b["w"] or b["x"] >= a["x"] + a["w"]:
                continue
            low, high = (a, b) if a["y"] <= b["y"] else (b, a)
            if high["y"] - (low["y"] + low["h"]) < max(low["top"], high["bottom"]):
                errors.append(f"{a['tag']} and {b['tag']} overlap or are closer than their clearance")
    return errors


def bom_rows(components: list[Row], terminals: list[Row], plc: list[Row], parts: list[Row]) -> list[list[str]]:
    """BOM lines (MFG, CAT, description, quantity, locations) from components, cables, PLC modules and terminals.

    parts: catalog and cable rows. A line can cover several devices, so it gets the catalog description, not one device's.
    """
    described = {(p["MFG"].upper(), p["CAT"].upper()): p.get("DESCRIPTION", "") for p in parts}
    lines: dict[tuple[str, str, str], dict[str, Any]] = {}

    def add(row: Row, description: str, unit: str = "") -> None:
        if not row["CAT"]:
            return
        line = lines.setdefault((row["MFG"], row["CAT"], row.get("ASSYCODE", "")), {"text": "", "items": set(), "locs": set(), "unit": unit})
        line["text"] = line["text"] or described.get((row["MFG"].upper(), row["CAT"].upper())) or description
        line["items"].add((row["INST"], row["LOC"], row.get("TAGNAME") or row.get("TAGSTRIP"), row.get("TERM", "")))
        line["locs"].add(row["LOC"])

    for c in components:
        if c["PAR1_CHLD2"] == "1":
            # The database has no cable length, so a cable counts as one piece and its length must be added by hand.
            add(c, c["DESC1"] or c["TAGNAME"], "cable (length not known)" if c["CATEGORY"] == "C" else "")
    for m in plc_modules(plc):
        add(m, f"PLC MODULE {m['TAGNAME']}")
    for t in terminals:
        add(t, "TERMINAL BLOCK")
    out: list[list[str]] = []
    for (mfg, cat, assy), line in sorted(lines.items()):
        qty, locs = str(len(line["items"])), ", ".join(sorted(loc for loc in line["locs"] if loc))
        out.append([mfg, cat, line["text"] + (f" - {line['unit']}" if line["unit"] else ""), qty, locs])
        out += [[mfg, sub.strip(), f"ACCESSORY FOR {cat} (ASSYCODE)", qty, locs] for sub in assy.split(";") if sub.strip()]
    return out
