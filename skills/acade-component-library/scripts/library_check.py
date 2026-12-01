"""Check the component library of the autocad-electrical skill (no AutoCAD needed).

Usage: python library_check.py [--skill-root PATH]
Errors mean that the data contradicts itself. Warnings list data that is still open, such as a part without a recorded
source. Exit 1 on errors. Nothing is changed and nothing is looked up online.
"""

from __future__ import annotations

import argparse
import csv
import re
import sys
from collections import Counter
from pathlib import Path

DEFAULT_ROOT = Path(__file__).resolve().parents[2] / "autocad-electrical"
# What a source confirms. A catalog row may only be VERIFIED=Y once ORDER, DATA and PINS are all confirmed.
CHECKED = {"ORDER", "DATA", "PINS", "DIMENSIONS"}
DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


def read(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        return [{k: (v or "").strip() for k, v in r.items() if k} for r in csv.DictReader(f)]


def check(root: Path) -> tuple[list[str], list[str]]:
    sys.path.insert(0, str(DEFAULT_ROOT / "scripts"))
    import acade_build

    templates = root / "templates"
    catalog, footprints, cables, sources = (
        read(templates / f"{name}.csv") for name in ("catalog_master_seed", "verified_footprints_catalog", "cable_catalog", "part_sources"))
    errors: list[str] = []
    warnings: list[str] = []

    for cat, count in Counter(r["CAT"].upper() for r in catalog + cables).items():
        if count > 1:
            errors.append(f"{cat} is listed more than once (one order number must mean one part)")
    for key, count in Counter((r["MFG"].upper(), r["CAT"].upper()) for r in footprints).items():
        if count > 1:
            errors.append(f"footprint {' '.join(key)} is listed more than once")
    for row in cables:
        errors += [f"cable {row['CAT']}: {text}" for text in acade_build.cable_row_errors(row)]

    known = {(r["MFG"].upper(), r["CAT"].upper()) for r in catalog + cables}
    confirmed: dict[tuple[str, str], set[str]] = {}
    for row in sources:
        key = (row["MFG"].upper(), row["CAT"].upper())
        name = f"source of {row['MFG']} {row['CAT']}"
        if key not in known:
            errors.append(f"{name}: {row['CAT']} is not in any catalog")
        if not row["SOURCE"].startswith("https://"):
            errors.append(f"{name}: SOURCE must be an https link to the manufacturer document")
        if not DATE.fullmatch(row["CHECKED_ON"]) or (row["SOURCE_DATE"] and not DATE.fullmatch(row["SOURCE_DATE"])):
            errors.append(f"{name}: dates must look like 2026-12-01")
        what = set(row["CHECKED"].split(";"))
        if not what <= CHECKED:
            errors.append(f"{name}: CHECKED must be one or more of {';'.join(sorted(CHECKED))}")
        confirmed.setdefault(key, set()).update(what & CHECKED)

    open_parts = [r["CAT"] for r in catalog if (r.get("VERIFIED") or "Y").upper() == "Y"
                  and not {"ORDER", "DATA", "PINS"} <= confirmed.get((r["MFG"].upper(), r["CAT"].upper()), set())]
    if open_parts:
        warnings.append(f"{len(open_parts)} VERIFIED=Y part(s) have no recorded source for order number, data and pins: {', '.join(open_parts)}")
    open_sizes = [r["CAT"] for r in footprints if (r.get("VERIFIED") or "Y").upper() == "Y"
                  and "DIMENSIONS" not in confirmed.get((r["MFG"].upper(), r["CAT"].upper()), set())]
    if open_sizes:
        warnings.append(f"{len(open_sizes)} VERIFIED=Y footprint(s) have no recorded source for their dimensions: {', '.join(open_sizes)}")
    not_verified = [r["CAT"] for r in catalog + cables + footprints if (r.get("VERIFIED") or "Y").upper() == "N"]
    if not_verified:
        warnings.append(f"VERIFIED=N, not allowed in a release: {', '.join(sorted(set(not_verified)))}")
    if not any(r["FAMILY"] == "X" and acade_build.is_pe_terminal(r) for r in catalog):
        warnings.append("no protective earth terminal in the catalog, so PE terminals stay without a part")
    return errors, warnings


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--skill-root", type=Path, default=DEFAULT_ROOT, help="autocad-electrical skill folder")
    errors, warnings = check(ap.parse_args().skill_root.resolve())
    for text in warnings:
        print(f"WARN  {text}")
    for text in errors:
        print(f"ERROR {text}")
    print(f"\n{len(errors)} error(s), {len(warnings)} warning(s)")
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()
