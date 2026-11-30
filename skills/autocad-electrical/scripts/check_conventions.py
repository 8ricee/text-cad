"""Check project conventions against SKILL.md §0 (single source of truth).

Runs on any OS without AutoCAD. Reads the ```conventions block in SKILL.md and cross-checks:
  - .wdp       : tag format ?[5], wire-number format ?[9], X-zones ?[22], LINK ?[44], LOCBOX ?[58]
  - catalog    : one ASSYCODE per row, no ';' in COILPINS, MFG upper case, MPCB IR_RANGE_A present,
                 6-terminal motors not mapped to VMO13, every catalog row has a footprint (except motors)
                 and every footprint has a catalog row (BOM gap)
  - footprints : verified_footprints_catalog.csv
  - PLC CSV    : valid tags (no ':' / spaces), CODE in catalog, no duplicate parent tags,
                 no neutral-only colours on signal wires, SPARE ratio per module
  - nameplates : valid tags
  - Gatekeeper : TITLEBLOCK_ZONE / FRAME_ZONE constants equal §0
  - Default macros: MPCB setting range in the MCP DOL_3P default contains the default motor In
  - Command names: no retired/incorrect AE* command names (references/acade-command-reference.md)

Exit 0 = no errors (warnings allowed), 1 = errors.
"""

from __future__ import annotations

import argparse
import ast
import csv
import re
import sys
from collections import defaultdict
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent.parent
TPL = SKILL_DIR / "templates"
TAG_RE = re.compile(r"^[-=+][A-Za-z0-9_.]+$")


def load_conventions(skill_md: Path) -> dict[str, str]:
    text = skill_md.read_text(encoding="utf-8")
    m = re.search(r"```conventions\n(.*?)```", text, re.S)
    if not m:
        raise SystemExit("SKILL.md has no ```conventions block (§0).")
    conv: dict[str, str] = {}
    for line in m.group(1).splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            conv[k.strip()] = v.strip()
    return conv


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        return [{k: (v or "").strip() for k, v in r.items()} for r in csv.DictReader(f)]


def parse_amps(val: str) -> float | None:
    m = re.search(r"(\d+(?:\.\d+)?)\s*A\b", val or "", re.I)
    return float(m.group(1)) if m else None


def zone(val: str) -> tuple[float, ...]:
    return tuple(float(v) for v in val.split(","))


class Report:
    def __init__(self) -> None:
        self.errors: list[str] = []
        self.warnings: list[str] = []

    def err(self, where: str, msg: str) -> None:
        self.errors.append(f"[{where}] {msg}")

    def warn(self, where: str, msg: str) -> None:
        self.warnings.append(f"[{where}] {msg}")


def check_wdp(rep: Report, conv: dict[str, str], wdp: Path) -> None:
    vals: dict[str, str] = {}
    for line in wdp.read_text(encoding="utf-8", errors="replace").splitlines():
        m = re.match(r"^\?\[(\d+)\](.*)$", line.strip())
        if m:
            vals[m.group(1)] = m.group(2).strip()
    expect = {
        "5": ("TAG_FORMAT", conv["TAG_FORMAT"]),
        "9": ("WIRE_FORMAT", conv["WIRE_FORMAT"]),
        "22": ("XZONES", conv["XZONES"]),
        "44": ("LAYER_LINK", conv["LAYER_LINK"]),
        "58": ("LAYER_LOCBOX", conv["LAYER_LOCBOX"]),
    }
    for idx, (key, want) in expect.items():
        got = vals.get(idx)
        if got != want:
            rep.err(wdp.name, f"?[{idx}] = {got!r}, but §0 {key} = {want!r}")


def check_catalog(rep: Report, cat_rows: list[dict[str, str]], fp_rows: list[dict[str, str]]) -> None:
    fp_keys = {(r["MFG"].upper(), r["CAT"].upper()) for r in fp_rows}
    cat_keys = set()
    for r in cat_rows:
        where = f"catalog {r['CAT']}"
        cat_keys.add((r["MFG"].upper(), r["CAT"].upper()))
        if r["MFG"] != r["MFG"].upper() or not r["MFG"]:
            rep.err(where, f"MFG must be non-empty UPPER CASE (got {r['MFG']!r})")
        if ";" in r.get("ASSYCODE", ""):
            rep.err(where, "ASSYCODE holds several codes; keep one and move accessories to catalog_accessories.csv")
        if ";" in r.get("COILPINS", ""):
            rep.err(where, "COILPINS uses ';' groups (that is PINLIST syntax)")
        if r.get("WDBLKNAM", "").upper().startswith("VMS") and "-" not in r.get("IR_RANGE_A", ""):
            rep.err(where, "MPCB without IR_RANGE_A (thermal setting range, e.g. 7-10)")
        pins = {p.strip().upper() for p in r.get("COILPINS", "").split(",")}
        if r.get("FAMILY") == "M" and {"U2", "V2", "W2"} & pins and r.get("WDBLKNAM", "").upper() == "VMO13":
            rep.err(where, "6-terminal motor mapped to VMO13 (no U2/V2/W2 pins)")
        if r.get("VERIFIED", "Y").upper() == "N":
            rep.warn(where, "VERIFIED=N: confirm catalog number/description against the manufacturer datasheet")
        if r.get("FAMILY") != "M" and (r["MFG"].upper(), r["CAT"].upper()) not in fp_keys:
            rep.err(where, "no row in verified_footprints_catalog.csv (panel footprint sync will fail closed)")
    for r in fp_rows:
        if r.get("VERIFIED", "Y").upper() == "N":
            rep.warn(f"footprint {r['CAT']}", "VERIFIED=N: dimensions not confirmed against the manufacturer dimension drawing")
    for mfg, cat in sorted(fp_keys - cat_keys):
        rep.err(f"footprint {cat}", f"{mfg} {cat} has a footprint but no catalog_master_seed.csv row (missing from BOM)")


def check_plc(rep: Report, conv: dict[str, str], plc_rows: list[dict[str, str]], cat_rows: list[dict[str, str]], name: str) -> None:
    cats = {r["CAT"].upper() for r in cat_rows}
    neutral = {c.strip().upper() for c in conv["NEUTRAL_ONLY_COLORS"].split(",")}
    min_ratio = float(conv["SPARE_MIN_RATIO"])
    parents: dict[str, int] = defaultdict(int)
    modules: dict[tuple[str, str], list[dict[str, str]]] = defaultdict(list)
    for i, r in enumerate(plc_rows, start=2):
        where = f"{name}:{i}"
        tag, blk = r.get("TAG", ""), r.get("BLOCK", "").upper()
        modules[(r.get("RACK", "0"), r.get("SLOT", ""))].append(r)
        if r.get("CODE", "").upper() not in cats:
            rep.err(where, f"CODE {r.get('CODE')!r} not in catalog_master_seed.csv")
        if tag.upper() == "SPARE":
            if blk:
                rep.err(where, "SPARE channel must leave BLOCK empty")
        elif not TAG_RE.match(tag):
            rep.err(where, f"invalid TAG {tag!r} (':' and spaces not allowed; channel info goes in DESC3)")
        if blk and len(blk) >= 4 and blk[0] in "HV" and blk[3] == "1":
            parents[tag.upper()] += 1
        colour_parts = r.get("WIRETYPE", "").upper().split("_")
        if not r.get("WIRETYPE", "").upper().startswith("PWR_N") and neutral & set(colour_parts):
            rep.err(where, f"WIRETYPE {r.get('WIRETYPE')!r} uses a neutral-only colour {sorted(neutral)} (use DBU)")
    for tag, n in parents.items():
        if n > 1:
            rep.err(name, f"parent tag {tag} appears {n} times (second contact must be a child block, 4th char '2')")
    for (rack, slot), rows in modules.items():
        spare = sum(1 for r in rows if r.get("TAG", "").upper() == "SPARE")
        ratio = spare / len(rows)
        if ratio + 1e-9 < min_ratio:
            rep.err(name, f"rack {rack} slot {slot}: SPARE {spare}/{len(rows)} = {ratio:.0%} < {min_ratio:.0%}")
        if len(rows) > 10:
            rep.err(name, f"rack {rack} slot {slot}: {len(rows)} rows > 10 per A3 column (acade_build_plc_from_csv limit)")


def check_nameplates(rep: Report, rows: list[dict[str, str]]) -> None:
    for r in rows:
        tag = r.get("TAG", "")
        if tag.startswith(("-", "=", "+")) and not TAG_RE.match(tag):
            rep.err(f"nameplate {r.get('NP_NO')}", f"invalid TAG {tag!r}")


def _module_constant(path: Path, name: str) -> object | None:
    for node in ast.parse(path.read_text(encoding="utf-8")).body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == name for t in node.targets):
            return ast.literal_eval(node.value)
    return None


def check_gatekeeper(rep: Report, conv: dict[str, str]) -> None:
    audit = SKILL_DIR / "scripts" / "acade_electrical_audit.py"
    for key in ("TITLEBLOCK_ZONE", "FRAME_ZONE"):
        got = _module_constant(audit, key)
        if got is None or tuple(float(v) for v in got) != zone(conv[key]):
            rep.err("acade_electrical_audit.py", f"{key} = {got}, but §0 {key} = {conv[key]}")


def check_default_macros(rep: Report, cat_rows: list[dict[str, str]]) -> None:
    mcp = SKILL_DIR.parent.parent / "mcp_servers" / "autocad_mcp_server.py"
    if not mcp.exists():
        rep.warn("mcp", f"{mcp} not found; default macro check skipped")
        return
    src = mcp.read_text(encoding="utf-8")
    m = re.search(r'elif ctype == "DOL_3P":\n(?:[^\n]*\n){0,4}?\s*_check_overload_range\(str\(args\.get\("mpcb_cat", "([^"]+)"\)\), str\(args\.get\("motor_cat", "([^"]+)"\)\)\)', src)
    if not m:
        rep.err("mcp DOL_3P", "DOL_3P does not call _check_overload_range with default MPCB/motor")
        return
    by_cat = {r["CAT"].upper(): r for r in cat_rows}
    mp, mo = by_cat.get(m.group(1).upper()), by_cat.get(m.group(2).upper())
    if not mp or not mo:
        rep.err("mcp DOL_3P", f"default {m.group(1)} / {m.group(2)} missing from catalog")
        return
    lo, hi = (float(v) for v in mp["IR_RANGE_A"].split("-"))
    i_n = parse_amps(mo["RATING2"])
    if i_n is None or not (lo <= i_n <= hi):
        rep.err("mcp DOL_3P", f"default MPCB {mp['CAT']} {lo:g}-{hi:g} A does not cover motor {mo['CAT']} In={i_n} A")


RETIRED_COMMANDS = (
    "AEINSERTCOMPONENT", "AESRCARROW", "AEDESTARROW", "AEPLCIO", "AEEMLINK", "AECIRCUITBUILDER",
    "AEMARKER", "AEREPORT", "AEREPORTGROUP", "AEREPORTFORMAT", "AETSP", "AERETAG", "AECATALOG",
    "AEDWGAUDIT", "AECROSSREF", "AEMULTIWIRE", "AEFANOUT", "AEEXPORT", "AEIMPORT", "AEMARK",
    "AEVERIFY", "AECREATEWIRETYPE", "AEPUBLISHPDF", "AEPLOTPROJECT",
)


def check_command_names(rep: Report) -> None:
    pat = re.compile(r"\b(" + "|".join(RETIRED_COMMANDS) + r")\b")
    mcp = SKILL_DIR.parent.parent / "mcp_servers" / "autocad_mcp_server.py"
    targets = [p for p in SKILL_DIR.rglob("*") if p.suffix in (".md", ".py") and "__pycache__" not in p.parts]
    targets = [p for p in targets if p.name not in ("CHANGELOG.md", "acade-command-reference.md", "check_conventions.py")]
    if mcp.exists():
        targets.append(mcp)
    for path in targets:
        for no, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), start=1):
            for m in pat.finditer(line):
                rep.err(f"{path.name}:{no}", f"retired/incorrect command {m.group(1)} (see references/acade-command-reference.md)")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--wdp", type=Path, default=TPL / "TEMPLATE_PROJECT.wdp")
    ap.add_argument("--catalog", type=Path, default=TPL / "catalog_master_seed.csv")
    ap.add_argument("--footprints", type=Path, default=TPL / "verified_footprints_catalog.csv")
    ap.add_argument("--plc-csv", type=Path, default=TPL / "plc_io_import_template.csv")
    ap.add_argument("--nameplates", type=Path, default=TPL / "nameplate_schedule.csv")
    args = ap.parse_args()

    conv = load_conventions(SKILL_DIR / "SKILL.md")
    rep = Report()
    cat_rows = read_csv(args.catalog)
    check_wdp(rep, conv, args.wdp)
    check_catalog(rep, cat_rows, read_csv(args.footprints))
    check_plc(rep, conv, read_csv(args.plc_csv), cat_rows, args.plc_csv.name)
    check_nameplates(rep, read_csv(args.nameplates))
    check_gatekeeper(rep, conv)
    check_default_macros(rep, cat_rows)
    check_command_names(rep)

    for w in rep.warnings:
        print(f"WARN  {w}")
    for e in rep.errors:
        print(f"ERROR {e}")
    print(f"\n{len(rep.errors)} error(s), {len(rep.warnings)} warning(s)")
    sys.exit(1 if rep.errors else 0)


if __name__ == "__main__":
    main()
