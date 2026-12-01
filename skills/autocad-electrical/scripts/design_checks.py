"""Design-data checks that run before anything is drawn (no AutoCAD needed).

Shared by the MCP server (direct calls and acade_execute_plan) and check_conventions.py. Nothing here fills in a
missing value: no default part numbers, no default wire size. Missing or inconsistent data is returned as an error.

Cable ampacity: electrical-calculations.md §3.A x 0.8 is only a screen that rejects wires that are clearly too small.
Passing it does not prove the size is right, so the caller must also name the calculation (panel_wire_source).
"""

from __future__ import annotations

import csv
import math
import re
from pathlib import Path
from typing import Any

import acade_build
import acade_circuits
import acade_db
import acade_standard
import select_devices as sel

SCREEN_K_MAX = 0.8
POWER_MACROS = ("BUS_3PH_N_PE", "DOL_3P", "VFD_3P", "PSU_24VDC_PELV")
PSU_MCB_CAT = acade_circuits.load("PSU_24VDC_PELV")["fixed_parts"]["psu_mcb"]  # the 2-pole MCB this circuit draws
FAILSAFE_MODULES = ("6ES7526", "6ES7136-6")  # SIMATIC S7-1500 / ET 200SP fail-safe I/O


def _num(val: Any) -> float | None:
    """Positive finite number, else None (booleans are not numbers here)."""
    if isinstance(val, bool) or val in (None, ""):
        return None
    try:
        out = float(val)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) and out > 0 else None


def find_part(catalog: list[dict[str, str]], cat: Any) -> dict[str, str] | None:
    key = str(cat or "").strip().upper()
    return next((r for r in catalog if r["CAT"].upper() == key), None) if key else None


def _part(errors: list[str], catalog: list[dict[str, str]], name: str, cat: Any, family: str) -> dict[str, str] | None:
    if not str(cat or "").strip():
        errors.append(f"{name} is required (there is no default part)")
        return None
    row = find_part(catalog, cat)
    if row is None:
        errors.append(f"{name} '{cat}' is not in catalog_master_seed.csv")
    elif row.get("FAMILY") != family:
        errors.append(f"{name} '{cat}' has FAMILY {row.get('FAMILY')!r}, expected {family!r}")
    elif row.get("VERIFIED", "Y").upper() == "N":
        errors.append(f"{name} '{cat}' is VERIFIED=N")
    else:
        return row
    return None


def terminal_errors(catalog: list[dict[str, str]], cat: Any, name: str = "terminal_cat") -> list[str]:
    """The tools draw HT0001/VT0001 (feed-through, wire number unchanged), so the part must map to that block."""
    errors: list[str] = []
    row = _part(errors, catalog, name, cat, "X")
    if row and row.get("WDBLKNAM", "").upper() not in ("HT0001", "VT0001"):
        errors.append(
            f"{name} '{cat}' needs block {row.get('WDBLKNAM')} but the tool draws HT0001/VT0001 "
            "(fuse/disconnect terminals are not supported yet)"
        )
    return errors


def pe_terminal_errors(catalog: list[dict[str, str]], cat: Any) -> list[str]:
    """A PE conductor needs a protective earth terminal, not a feed-through terminal."""
    errors = terminal_errors(catalog, cat, "pe_terminal_cat")
    row = find_part(catalog, cat)
    if row and not acade_build.is_pe_terminal(row):
        errors.append(f"pe_terminal_cat '{cat}' is not a protective earth terminal ({row['DESCRIPTION']})")
    return errors


def cable_errors(cat: Any, size: float | None) -> list[str]:
    """A motor cable needs three numbered cores and a green-yellow core in the calculated size."""
    row = next((r for r in acade_build.load_cables() if r["CAT"].upper() == str(cat).strip().upper()), None)
    if row is None:
        return [f"cable_cat '{cat}' is not in cable_catalog.csv"]
    cores = row["CORES"].split(";")
    errors = [f"cable_cat '{cat}' is VERIFIED=N"] if row["VERIFIED"] != "Y" else []
    if len(cores) - 1 < 3 or acade_build.PE_CORE not in cores:
        errors.append(f"cable_cat '{cat}' has cores {', '.join(cores)}; a motor needs 3 cores and {acade_build.PE_CORE}")
    if size is not None and float(row["SIZE_MM2"]) != size:
        errors.append(f"cable_cat '{cat}' has {row['SIZE_MM2']} mm2 cores, but motor_cable_mm2 is {size:g}")
    return errors


def protection_rating(row: dict[str, str]) -> float | None:
    rng = row.get("IR_RANGE_A", "")
    return _num(rng.split("-", 1)[1]) if "-" in rng else sel._amps(row.get("RATING2", ""))


def _check_size(errors: list[str], args: dict[str, Any], name: str) -> float | None:
    """The size from the caller's calculation, if the standard has wire layers for it."""
    size = _num(args.get(name))
    allowed = acade_standard.load()["layers"]["power_sizes_mm2"]
    if size is None:
        errors.append(f"{name} is required (calculated conductor size in mm2)")
    elif size not in allowed:
        errors.append(f"{name}={size:g} mm2 is not a power wire size of the standard ({', '.join(f'{s:g}' for s in allowed)})")
    else:
        return size
    return None


def _screen(errors: list[str], table: list[dict[str, float]], what: str, amps: float, size: float | None, args: dict[str, Any],
            i_b: float | None = None, length_m: float | None = None, cos_phi: float = 0.85) -> None:
    if size is None:  # already reported
        return
    k = min(_num(args.get("k_corr")) or SCREEN_K_MAX, SCREEN_K_MAX)
    try:
        need = sel.pick_cable(table, amps, "PVC", k, i_b or amps, length_m, 400.0, cos_phi)["mm2"]
    except ValueError as exc:
        errors.append(f"{what}: {exc}")
        return
    if need > size:
        errors.append(f"{what}: {amps:g} A protection needs at least {need:g} mm2 (PVC, k={k:g}), but {size:g} mm2 was given")


def power_circuit_errors(ctype: str, args: dict[str, Any], catalog: list[dict[str, str]] | None = None,
                         table: list[dict[str, float]] | None = None) -> list[str]:
    """Reasons why a power macro must not be drawn (empty list = no known reason)."""
    if ctype not in POWER_MACROS:
        return []
    catalog = catalog if catalog is not None else sel.load_catalog()
    table = table if table is not None else sel.load_cable_table()
    errors: list[str] = []
    panel = _check_size(errors, args, "panel_wire_mm2")
    if not str(args.get("panel_wire_source") or "").strip():
        errors.append("panel_wire_source is required (the calculation that confirms panel_wire_mm2)")

    if ctype == "BUS_3PH_N_PE":
        amps = _num(args.get("upstream_protection_a"))
        if amps is None:
            errors.append("upstream_protection_a is required (rating of the device protecting this bus)")
        else:
            _screen(errors, table, "bus conductor", amps, panel, args)
        errors += terminal_errors(catalog, args.get("terminal_cat"))
        if args.get("pe_terminal_cat"):
            errors += pe_terminal_errors(catalog, args["pe_terminal_cat"])
        return errors

    if ctype == "PSU_24VDC_PELV":
        _part(errors, catalog, "psu_cat", args.get("psu_cat"), "G")
        mcb = find_part(catalog, PSU_MCB_CAT)
        rating = protection_rating(mcb) if mcb else None
        if rating is None:
            errors.append(f"PSU breaker '{PSU_MCB_CAT}' or its rating is missing from the catalog")
        else:
            _screen(errors, table, "PSU supply", rating, panel, args)
        return errors

    # DOL_3P / VFD_3P
    motor = _part(errors, catalog, "motor_cat", args.get("motor_cat"), "M")
    if motor and motor.get("WDBLKNAM", "").upper() != "VMO13":
        errors.append(f"motor_cat '{motor['CAT']}' needs block {motor.get('WDBLKNAM')}, but this macro draws VMO13")
    i_n = sel._amps(motor.get("RATING2", "")) if motor else None
    if motor and i_n is None:
        errors.append(f"motor_cat '{motor['CAT']}' has no rated current (RATING2)")
    prot = _part(errors, catalog, "mpcb_cat", args.get("mpcb_cat"), "Q")
    if prot and prot.get("RATING3", "").upper() != "3P":
        errors.append(f"mpcb_cat '{prot['CAT']}' is {prot.get('RATING3') or 'of unknown pole count'}; this macro draws 3 poles")
        prot = None
    rating = protection_rating(prot) if prot else None
    if prot and rating is None:
        errors.append(f"mpcb_cat '{prot['CAT']}' has no current rating")

    if ctype == "DOL_3P":
        if prot and i_n is not None:
            rng = prot.get("IR_RANGE_A", "")
            if "-" not in rng:
                errors.append(f"mpcb_cat '{prot['CAT']}' has no overload setting range (IR_RANGE_A)")
            else:
                lo, hi = (float(v) for v in rng.split("-", 1))
                if not lo <= i_n <= hi:
                    errors.append(f"Overload range mismatch: MPCB '{prot['CAT']}' setting {lo:g}-{hi:g} A does not contain "
                                  f"motor '{motor['CAT']}' In={i_n:g} A.")
    else:
        vfd = _part(errors, catalog, "vfd_cat", args.get("vfd_cat"), "U")
        if vfd and motor:
            out_a, out_kw = sel._amps(vfd.get("RATING2", "")), sel._kw(vfd.get("RATING1", ""))
            motor_kw = sel._kw(motor.get("RATING1", ""))
            if out_a is None or i_n is None or out_a < i_n:
                errors.append(f"vfd_cat '{vfd['CAT']}' output {out_a} A does not cover motor In={i_n} A")
            if out_kw is None or motor_kw is None or out_kw < motor_kw:
                errors.append(f"vfd_cat '{vfd['CAT']}' {out_kw} kW does not cover motor {motor_kw} kW")
        # The catalog has no VFD input data, so it must come from the manufacturer's datasheet.
        i_in, i_max = _num(args.get("vfd_input_a")), _num(args.get("vfd_max_protection_a"))
        if i_in is None:
            errors.append("vfd_input_a is required (VFD rated input current from its datasheet)")
        if i_max is None:
            errors.append("vfd_max_protection_a is required (largest upstream protection allowed by the VFD datasheet)")
        if not str(args.get("vfd_data_source") or "").strip():
            errors.append("vfd_data_source is required (datasheet and page for the VFD input data)")
        if prot and rating is not None and i_in is not None and i_max is not None:
            rng = prot.get("IR_RANGE_A", "")
            lo = float(rng.split("-", 1)[0]) if "-" in rng else 0.0
            if not lo <= i_in <= rating:
                errors.append(f"mpcb_cat '{prot['CAT']}' ({lo:g}-{rating:g} A) does not suit the VFD input current {i_in:g} A")
            if rating > i_max:
                errors.append(f"mpcb_cat '{prot['CAT']}' rating {rating:g} A exceeds the VFD limit {i_max:g} A")

    if rating is not None:
        _screen(errors, table, "panel wiring", rating, panel, args)
    cable = _check_size(errors, args, "motor_cable_mm2")
    length = _num(args.get("motor_cable_length_m"))
    if length is None:
        errors.append("motor_cable_length_m is required (voltage-drop check)")
    elif rating is not None and i_n is not None:
        _screen(errors, table, "motor cable", rating, cable, args, i_b=i_n, length_m=length,
                cos_phi=_num(motor.get("RATING4")) or 0.85)
    errors += terminal_errors(catalog, args.get("terminal_cat"))
    if args.get("pe_terminal_cat"):  # optional: without it the circuit is drawn with a warning and no PE part number
        errors += pe_terminal_errors(catalog, args["pe_terminal_cat"])
    if args.get("cable_cat"):
        errors += cable_errors(args["cable_cat"], cable)
    return errors


EDITABLE = {"TAG1", "TAG2", "INST", "LOC", "MFG", "CAT", "ASSYCODE", "DESC1", "DESC2", "DESC3", *(f"RATING{i}" for i in range(1, 13))}


def component_change_issues(std: dict[str, Any], catalog: list[dict[str, str]], comp: dict[str, Any], changes: dict[str, str],
                            related: int, parents: set[str]) -> tuple[list[str], list[str]]:
    """(reasons not to change this component, warnings).

    related: other symbols with the same tag. parents: tags of every parent in the project, without the leading "-".
    """
    attrs, child = comp["attributes"], comp["kind"] == "2"
    errors: list[str] = []
    warnings: list[str] = []
    if comp["kind"] not in ("1", "2"):
        errors.append("this is not a parent or child component")
    if not changes:
        errors.append("no attributes were given")
    for key, value in changes.items():
        if key not in EDITABLE:
            errors.append(f"{key} cannot be changed here (allowed: {', '.join(sorted(EDITABLE))})")
        elif key not in attrs:
            errors.append(f"the symbol has no attribute {key}")
        if any(ch in value for ch in "\\\r\n"):
            errors.append(f"{key} contains a backslash or a line break")
    changed = {k for k, v in changes.items() if attrs.get(k) != v}
    if related and changed & {"TAG1", "TAG2", "INST", "LOC"}:
        errors.append(f"{related} other symbol(s) have this tag. Change TAG, INST or LOC in ACADE (Edit Component), which updates all of them")
    elif related and changed & {"DESC1", "DESC2", "DESC3"}:
        warnings.append(f"{related} other symbol(s) have this tag and keep their description.")
    for key in changed & {"TAG1", "TAG2"}:
        tag = changes[key].strip().upper()
        if not re.fullmatch(r"-[A-Z]+[A-Z0-9_]*\d[A-Z0-9_]*", tag) or acade_standard.tag_error(std, tag):
            errors.append(f"tag {changes[key]!r} does not follow the standard ({std['formats']['tag']})")
        elif key == "TAG1" and tag.lstrip("-") in parents:
            errors.append(f"tag {tag} is already used by another parent")
        elif key == "TAG2" and tag.lstrip("-") not in parents:
            errors.append(f"tag {tag} has no parent in the project")
    if "LOC" in changed and changes["LOC"] not in std["locations"]:
        errors.append(f"LOC {changes['LOC']!r} is not one of {', '.join(std['locations'])}")
    if changed & {"MFG", "CAT"}:
        new = {**attrs, **changes}
        if child:
            errors.append("a child has no part number (its parent has it)")
        elif not new.get("CAT") or not new.get("MFG"):
            errors.append("MFG and CAT must both be filled in")
        else:
            row = find_part(catalog, new["CAT"])
            tag = str(new.get("TAG1") or comp["tag"])
            part_errors, review = acade_db.part_issues(catalog, [
                {"PAR1_CHLD2": "1", "TAGNAME": tag, "MFG": new["MFG"], "CAT": new["CAT"], "BLOCK": comp["block"]}])
            errors += part_errors
            warnings += [f"An engineer must confirm: {msg}" for msg in review]
            if row and not tag.rsplit("-", 1)[-1].upper().startswith(row.get("FAMILY") or "?"):
                errors.append(f"{new['CAT']} is family {row.get('FAMILY')!r}, which does not match {tag}")
            warnings.append("The part changed: check its ratings, protection and wire size again.")
    return errors, warnings


def load_plc_rows(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        return [{k: (v or "").strip() for k, v in r.items() if k} for r in csv.DictReader(f)]


def is_child_block(blk: str) -> bool:
    return len(blk) >= 4 and blk[0] in "HV" and blk[3] == "2"


def plc_row_issues(rows: list[dict[str, str]], catalog: list[dict[str, str]] | None = None) -> list[tuple[int, str, str]]:
    """Issues as (row index, kind, message). kind: 'missing' (data not filled in), 'safety' or 'invalid'."""
    catalog = catalog if catalog is not None else sel.load_catalog()
    out: list[tuple[int, str, str]] = []
    for i, r in enumerate(rows):
        blk, tag = r.get("BLOCK", "").upper(), r.get("TAG", "")
        module = find_part(catalog, r.get("CODE"))
        if module is None or module.get("FAMILY") != "A":
            out.append((i, "invalid", f"CODE {r.get('CODE')!r} is not a family A part in the catalog"))
        if not blk:
            continue
        if not tag or tag.upper() == "SPARE":
            out.append((i, "invalid", f"BLOCK {blk} needs a device TAG (a SPARE channel leaves BLOCK empty)"))
            continue
        if (r.get("CODE", "").upper().startswith(FAILSAFE_MODULES) or r.get("WIRETYPE", "").upper().startswith("SAFE_")
                or re.search(r"\bVS\d", r.get("TERMDESC", "").upper())):
            out.append((i, "safety", f"{tag}: safety input. This tool would feed it from the common +24VDC rail instead of "
                                     "its VS0/VS1 test pulse. Draw it from the approved safety design and leave this slot out with slot_filter."))
        mfg, cat = r.get("MFG", ""), r.get("CAT", "")
        if is_child_block(blk):
            if cat:
                out.append((i, "invalid", f"{tag}: child block {blk} must not have CAT (the parent carries it; the BOM would count it twice)"))
            continue
        if not cat or not mfg:
            out.append((i, "missing", f"{tag}: MFG and CAT are required for parent block {blk}"))
            continue
        row = find_part(catalog, cat)
        if row is None:
            out.append((i, "invalid", f"{tag}: CAT {cat!r} is not in catalog_master_seed.csv"))
            continue
        if row["MFG"].upper() != mfg.upper():
            out.append((i, "invalid", f"{tag}: MFG {mfg!r} does not match {row['MFG']!r} for {cat}"))
        if row.get("VERIFIED", "Y").upper() == "N":
            out.append((i, "invalid", f"{tag}: CAT {cat!r} is VERIFIED=N"))
        letters = tag.rsplit("-", 1)[-1].upper()
        if not letters.startswith(row.get("FAMILY", "?")):
            out.append((i, "invalid", f"{tag}: CAT {cat!r} is family {row.get('FAMILY')!r}, which does not match the tag"))
    return out
