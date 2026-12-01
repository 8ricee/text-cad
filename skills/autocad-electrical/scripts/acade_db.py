"""Read-only access to an ACADE project database (.mdb) and checks on its data, shared by the MCP server and Gatekeeper.

Column names were read from an ACADE 2027 database. A failed query always raises: it must never look like "no problems".
ACADE rebuilds this file itself, so nothing here writes to it.
"""

from __future__ import annotations

import ctypes
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any

import acade_standard

# Symbols that the approved circuits draw for these catalog symbols. An engineer still has to confirm them.
REVIEW_SYMBOLS = {("VMS1NA21F", "VCB11Q13"), ("VSW12", "VPB12")}

SEARCHES: dict[str, tuple[str, tuple[str, ...]]] = {
    "components": ("COMP", ("DWGIX", "PAR1_CHLD2", "TAGNAME", "DESC1", "MFG", "CAT", "ASSYCODE", "INST", "LOC", "BLOCK",
                            "CATEGORY", "REF", "HDL")),
    "pins": ("COMPPINS", ("DWGIX", "TAGNAME", "TERM", "WIRENO", "HDL")),
    "wires": ("WFRM2ALL", ("WIRENO", "INST1", "LOC1", "NAM1", "PIN1", "INST2", "LOC2", "NAM2", "PIN2", "WLAY1", "WLAY2",
                           "CBL", "CBL_WCLR", "CBL_HDL", "CBL_DWGIX")),
    "cables": ("WFRM2ALL", ("CBL", "CBL_WCLR", "WIRENO", "NAM1", "PIN1", "NAM2", "PIN2", "WLAY1")),
    "terminals": ("TERMS", ("DWGIX", "TAGSTRIP", "TERM", "WIRENO", "INST", "LOC", "MFG", "CAT", "ASSYCODE", "BLOCK", "LNUMBER",
                            "JUMPER_ID", "REF", "HDL")),
    "plc": ("PLCIO", ("DWGIX", "TAGNAME", "ADDR", "TERM", "DESCA", "DESCB", "WIRENO", "MFG", "CAT", "INST", "LOC", "HDL")),
    "panel": ("PNLCOMP", ("DWGIX", "TAGNAME", "MFG", "CAT", "INST", "LOC", "BLOCK", "HDL")),
    "panel_terminals": ("PNLTERM", ("DWGIX", "TAGSTRIP", "TERM", "MFG", "CAT", "INST", "LOC", "HDL")),
    "signals": ("SIG", ("DWGIX", "SIGCODE", "TYP", "WIRENO", "REF", "HDL")),
    "wire_types": ("WIRETYPE", ("DWGIX", "LAYNAME", "WIRECOLOR", "WIRESIZE")),
    "drawings": ("FILETIME", ("DWGIX", "DWGNAME", "SH", "STAMP", "WSTAMP")),
    "drawing_properties": ("WD_M", ("DWGIX", "ATTR_NAME", "ATTR_VAL")),
}
STALE_WIRES = "the from/to list is older than the sheet"
# WD_M attributes fixed by the standard, besides SHEET: attribute -> value.
WD_M_TEXT = {"TAGFMT": "formats.tag", "WIREFMT": "formats.wire_number", "LINK_LAY": "layers.link", "LOCBOX_LAY": "layers.locbox"}


class DatabaseError(RuntimeError):
    """The database cannot be opened or queried."""


def query(mdb_path: Path, sql: str) -> list[list[str]]:
    """Run a SELECT on an Access .mdb opened read-only through odbc32.dll. Every value is returned as text."""
    odbc = ctypes.WinDLL("odbc32")
    handle, short = ctypes.c_void_p, ctypes.c_short
    odbc.SQLAllocHandle.argtypes = [short, handle, ctypes.POINTER(handle)]
    odbc.SQLSetEnvAttr.argtypes = [handle, ctypes.c_int, handle, ctypes.c_int]
    odbc.SQLDriverConnectW.argtypes = [handle, handle, ctypes.c_wchar_p, short, ctypes.c_wchar_p, short,
                                       ctypes.POINTER(short), ctypes.c_ushort]
    odbc.SQLExecDirectW.argtypes = [handle, ctypes.c_wchar_p, ctypes.c_int]
    odbc.SQLNumResultCols.argtypes = [handle, ctypes.POINTER(short)]
    odbc.SQLFetch.argtypes = [handle]
    odbc.SQLGetData.argtypes = [handle, ctypes.c_ushort, short, handle, ctypes.c_int64, ctypes.POINTER(ctypes.c_int64)]
    odbc.SQLDisconnect.argtypes = [handle]
    odbc.SQLFreeHandle.argtypes = [short, handle]
    for name in ("SQLAllocHandle", "SQLSetEnvAttr", "SQLDriverConnectW", "SQLExecDirectW", "SQLNumResultCols",
                 "SQLFetch", "SQLGetData", "SQLDisconnect", "SQLFreeHandle"):
        getattr(odbc, name).restype = short
    sql_env, sql_dbc, sql_stmt, sql_wchar, sql_no_data, sql_null, sql_nts = 1, 2, 3, -8, 100, -1, -3

    def ok(rc: int) -> bool:
        return rc in (0, 1)

    henv, hdbc, hstmt = handle(), handle(), handle()
    if not ok(odbc.SQLAllocHandle(sql_env, None, ctypes.byref(henv))):
        raise DatabaseError("ODBC is not available")
    try:
        odbc.SQLSetEnvAttr(henv, 200, handle(3), 0)  # ODBC 3
        if not ok(odbc.SQLAllocHandle(sql_dbc, henv, ctypes.byref(hdbc))):
            raise DatabaseError("ODBC connection handle failed")
        try:
            conn = f"Driver={{Microsoft Access Driver (*.mdb, *.accdb)}};Dbq={mdb_path};ReadOnly=1;"
            if not ok(odbc.SQLDriverConnectW(hdbc, None, conn, sql_nts, None, 0, ctypes.byref(short(0)), 0)):
                raise DatabaseError(f"cannot open {mdb_path}")
            try:
                if not ok(odbc.SQLAllocHandle(sql_stmt, hdbc, ctypes.byref(hstmt))):
                    raise DatabaseError("ODBC statement handle failed")
                try:
                    if not ok(odbc.SQLExecDirectW(hstmt, sql, sql_nts)):
                        raise DatabaseError(f"query failed (unknown table or column?): {sql}")
                    ncols = short(0)
                    odbc.SQLNumResultCols(hstmt, ctypes.byref(ncols))
                    buf, ind = ctypes.create_unicode_buffer(4096), ctypes.c_int64(0)
                    rows: list[list[str]] = []
                    while (rc := odbc.SQLFetch(hstmt)) != sql_no_data:
                        if not ok(rc):
                            raise DatabaseError(f"reading the result failed: {sql}")
                        row = []
                        for col in range(1, ncols.value + 1):
                            ind.value = 0
                            got = odbc.SQLGetData(hstmt, col, sql_wchar, buf, ctypes.sizeof(buf), ctypes.byref(ind))
                            row.append(buf.value if ok(got) and ind.value != sql_null else "")
                        rows.append(row)
                    return rows
                finally:
                    odbc.SQLFreeHandle(sql_stmt, hstmt)
            finally:
                odbc.SQLDisconnect(hdbc)
        finally:
            odbc.SQLFreeHandle(sql_dbc, hdbc)
    finally:
        odbc.SQLFreeHandle(sql_env, henv)


def table(mdb_path: Path, what: str) -> list[dict[str, str]]:
    name, cols = SEARCHES[what]
    rows = query(mdb_path, f"SELECT {', '.join(f'[{c}]' for c in cols)} FROM [{name}]")
    return [dict(zip(cols, (v.strip() for v in row))) for row in rows]


def stale_drawings(drawings: list[dict[str, str]], sheets: list[Path], wires: bool = True) -> list[str]:
    """Differences between the database and the saved drawings (tested on ACADE 2027).

    STAMP is the local save time to the second; ACADE updates it with the components on every save. The from/to list
    (WFRM2ALL) is NOT updated then: ACADE sets WSTAMP to "???" until c:ace_update_WFRM2ALL rebuilds it. AEREBUILDDB
    alone does not fill that list. Pass wires=False only when no wire data is used.
    """
    wire_stamps = {d["DWGNAME"]: d.get("WSTAMP", "") for d in drawings} if wires else {}
    def key(p: Any) -> str:
        return str(p).replace("\\", "/").upper()

    known = {key(d["DWGNAME"]): d["STAMP"] for d in drawings}
    issues: list[str] = []
    for sheet in sheets:
        stamp = known.pop(key(sheet), None)
        if not Path(sheet).exists():
            issues.append(f"{Path(sheet).name}: file is missing")
        elif stamp is None:
            issues.append(f"{Path(sheet).name}: not in the database")
        else:
            saved = datetime.fromtimestamp(int(Path(sheet).stat().st_mtime)).strftime("%Y%m%d.%H%M%S")
            if saved != stamp:
                issues.append(f"{Path(sheet).name}: saved {saved}, database has {stamp or 'no time'}")
    stamps = {d["DWGNAME"]: d["STAMP"] for d in drawings}
    issues += [f"{Path(name).name}: {STALE_WIRES}" for name, stamp in wire_stamps.items() if stamp != stamps[name]]
    return issues + [f"{Path(name).name}: in the database but not in the project" for name in known]


def database_path(wdp: Path, appdata: str) -> Path | None:
    """ACADE's database of a project, named after the .wdp. Raises if several ACADE versions have one."""
    found = sorted(Path(appdata).glob(f"Autodesk/AutoCAD Electrical */*/*/Support/User/{wdp.stem}.mdb")) if appdata else []
    if len(found) > 1:
        raise DatabaseError(f"several databases for {wdp.name}, pass mdb_path: {', '.join(map(str, found))}")
    return found[0] if found else None


def drawing_property_issues(std: dict[str, Any], drawings: list[dict[str, str]],
                            properties: list[dict[str, str]]) -> list[dict[str, str]]:
    """Differences between every sheet's WD_M block and the standard."""
    values: dict[str, dict[str, str]] = defaultdict(dict)
    for p in properties:
        values[p["DWGIX"]][p["ATTR_NAME"].upper()] = p["ATTR_VAL"]
    out: list[dict[str, str]] = []
    for d in drawings:
        name, have = Path(d["DWGNAME"]).name, values.get(d["DWGIX"], {})
        if not have:
            out.append({"sheet": name, "property": "WD_M", "value": "missing", "expected": "one WD_M block"})
            continue
        want: dict[str, Any] = {k: acade_standard.get(std, key) for k, key in WD_M_TEXT.items()}
        want["WIRELAYS"] = ",".join(acade_standard.get(std, "layers.wire_patterns"))
        want.update(acade_standard.get(std, "drawing.wd_m"))
        want["SHEET"] = acade_standard.sheet_number(std, name) or have.get("SHEET", "")  # other names are reported elsewhere
        for key, expected in want.items():
            value = have.get(key, "")
            try:
                same = float(value) == float(expected) if isinstance(expected, (int, float)) else value == expected
            except ValueError:
                same = False
            if not same:
                out.append({"sheet": name, "property": key, "value": value, "expected": str(expected)})
    return out


def wire_type_issues(std: dict[str, Any], wire_types: list[dict[str, str]], wires: list[dict[str, str]]) -> list[str]:
    """Wire layers in use whose stored colour and size do not match their name, or that are outside the standard."""
    stored: dict[str, set[tuple[str, str]]] = defaultdict(set)
    for w in wire_types:
        stored[w["LAYNAME"].upper()].add((w["WIRECOLOR"], w["WIRESIZE"]))
    allowed = set(acade_standard.wire_layers(std))
    issues: list[str] = []
    for layer in sorted({w[k] for w in wires for k in ("WLAY1", "WLAY2") if w.get(k)}):
        named, have = acade_standard.wire_type(layer), stored.get(layer.upper(), set()) - {("", "")}
        if layer not in allowed:
            issues.append(f"{layer}: not a wire layer of the standard")
        elif not have:
            issues.append(f"{layer}: ACADE has no colour and size for this wire type")
        elif have != {named}:
            issues.append(f"{layer}: ACADE has {sorted(have)}, the layer name says {named}")
    return issues


def _symbol(block: str) -> str:
    """Block name without its orientation: HCR1 and VCR1 are the same symbol."""
    name = block.upper().removesuffix(".DWG")
    return "V" + name[1:] if name[:1] == "H" else name


def part_issues(catalog: list[dict[str, str]], components: list[dict[str, str]]) -> tuple[list[str], list[str]]:
    """(errors, points an engineer must confirm) for the part number of every parent component."""
    parts = {r["CAT"].upper(): r for r in catalog}
    errors: list[str] = []
    review: list[str] = []
    for c in components:
        # Missing part numbers and cables (cable_catalog.csv, see acade_build.cable_issues) have their own checks.
        if c["PAR1_CHLD2"] != "1" or not c["CAT"] or c.get("CATEGORY") == "C":
            continue
        row, where = parts.get(c["CAT"].upper()), f"{c['TAGNAME']} ({c['CAT']})"
        if row is None:
            errors.append(f"{where}: not in catalog_master_seed.csv")
            continue
        if row["MFG"].upper() != c["MFG"].upper():
            errors.append(f"{where}: MFG is {c['MFG']!r}, the catalog says {row['MFG']!r}")
        if (row.get("VERIFIED") or "Y").upper() == "N":
            errors.append(f"{where}: VERIFIED=N in the catalog")
        want, have = _symbol(row.get("WDBLKNAM") or ""), _symbol(c["BLOCK"])
        if want and have != want:
            text = f"{where}: drawn with {c['BLOCK']}, the catalog symbol is {row['WDBLKNAM']}"
            (review if (want, have) in REVIEW_SYMBOLS else errors).append(text)
    return errors, review


def duplicate_pins(pins: list[dict[str, str]]) -> list[dict[str, str]]:
    """Two symbols with the same tag and exactly the same pins, e.g. contact 13-14 of -K1 drawn twice."""
    symbols: dict[tuple[str, str], tuple[str, list[str]]] = {}
    for p in pins:
        if p["TAGNAME"] and p["TERM"]:
            symbols.setdefault((p["DWGIX"], p["HDL"]), (p["TAGNAME"], []))[1].append(p["TERM"])
    seen: set[tuple[str, ...]] = set()
    out: list[dict[str, str]] = []
    for tag, terms in symbols.values():
        key = (tag, *sorted(terms))
        if key in seen:
            out.append({"TAGNAME": tag, "PINS": ",".join(sorted(terms)), "REASON": "DUPLICATE_CONTACT_PINS"})
        seen.add(key)
    return out


def signal_pairs(here: list[dict[str, str]], others: list[dict[str, str]]) -> tuple[dict[str, str], list[dict[str, Any]]]:
    """({clear signal code on this sheet: wire number of its source}, issues of the codes on this sheet).

    A code is clear when the project has exactly one source with a wire number and at least one destination.
    A destination may still have an old number: the update replaces it.
    """
    codes = {a["SIGCODE"] for a in here}
    found = [s for s in [*here, *others] if s["SIGCODE"] in codes]
    sources = [s for s in found if s["TYP"].upper() == "S"]
    issues = [i for i in signal_issues(found) if i["ISSUE"] != "different wire numbers"]
    bad = {i["SIGCODE"] for i in issues}
    clear: dict[str, str] = {}
    for s in sources:
        if s["SIGCODE"] in bad:
            continue
        if s["WIRENO"]:
            clear[s["SIGCODE"]] = s["WIRENO"]
        else:
            issues.append({"SIGCODE": s["SIGCODE"], "ISSUE": "the source has no wire number (number the wires first)"})
    return clear, issues


def contact_counts(components: list[dict[str, str]]) -> dict[str, int]:
    """Child contacts per tag. Poles of breakers, fuses and switches are not auxiliary contacts, so they do not count."""
    counts: dict[str, int] = defaultdict(int)
    for c in components:
        if c["PAR1_CHLD2"] == "2" and c["TAGNAME"] and not _symbol(c["BLOCK"]).startswith(("VCB2", "VFU2", "VDS2", "VMS2")):
            counts[c["TAGNAME"]] += 1
    return dict(counts)


def signal_issues(signals: list[dict[str, str]]) -> list[dict[str, Any]]:
    """Signal codes without exactly one source, without a destination, or with different wire numbers."""
    groups: dict[str, dict[str, Any]] = {}
    for s in signals:
        g = groups.setdefault(s["SIGCODE"], {"S": 0, "D": 0, "wires": set()})
        if s["TYP"].upper() in ("S", "D"):
            g[s["TYP"].upper()] += 1
        if s["WIRENO"]:
            g["wires"].add(s["WIRENO"])
    out = []
    for code, g in sorted(groups.items()):
        problems = []
        if not code:
            problems.append("arrow without SIGCODE")
        if g["S"] != 1:
            problems.append("no source" if g["S"] == 0 else f"{g['S']} sources")
        if g["D"] == 0:
            problems.append("no destination")
        if len(g["wires"]) > 1:
            problems.append("different wire numbers")
        if problems:
            out.append({"SIGCODE": code, "SRC": g["S"], "DST": g["D"], "WIRENOS": ",".join(sorted(g["wires"])),
                        "ISSUE": "; ".join(problems)})
    return out
