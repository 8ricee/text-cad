"""Check everything that uses the ACADE standard (standards/acade_standard.json, the single source).

Runs on any OS without AutoCAD and cross-checks:
  - SKILL.md   : section 0 is generated from the standard
  - .wdp       : ?[5] tag, ?[9] wire number, ?[22] X-zones, ?[26] wire layers, ?[44] LINK, ?[58] LOCBOX;
                 with acade_project.json next to it, also its sheet names and numbers
  - documents  : wire layers (cad-layers-and-colors.md), folders and sheet names (cad-project-naming)
  - circuits   : circuits/*.json: structure, wire layers, fixed parts and their symbols
  - code       : no repeated zones or wire layer filter, no wire layer outside the standard
  - cables     : cable_catalog.csv: cores, size, screen, source and dates
  - families   : catalog FAMILY, PLC LOC and WIRETYPE are codes of the standard
  (The .dwt templates cannot be read here; the Gatekeeper checks WD_M in the drawings.)
  - catalog    : one ASSYCODE per row, no ';' in COILPINS, MFG upper case, MPCB IR_RANGE_A present,
                 6-terminal motors not mapped to VMO13, every catalog row has a footprint (except motors)
                 and every footprint has a catalog row (BOM gap)
  - footprints : verified_footprints_catalog.csv
  - PLC CSV    : valid tags (no ':' / spaces), CODE in catalog, no duplicate parent tags,
                 no neutral-only colours on signal wires, SPARE ratio per module
  - nameplates : valid tags
  - PLC parts  : MFG/CAT, child blocks and safety inputs (same checks as acade_build_plc_from_csv)
  - MCP server : no hard-coded catalog part numbers (except the two parts of the safety macro)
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

import acade_build
import acade_circuits
import acade_db
import acade_standard
import design_checks

SKILL_DIR = Path(__file__).resolve().parent.parent
TPL = SKILL_DIR / "templates"
TAG_RE = re.compile(r"^[-=+][A-Za-z0-9_.]+$")


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        return [{k: (v or "").strip() for k, v in r.items()} for r in csv.DictReader(f)]


class Report:
    def __init__(self) -> None:
        self.errors: list[str] = []
        self.warnings: list[str] = []

    def err(self, where: str, msg: str) -> None:
        self.errors.append(f"[{where}] {msg}")

    def warn(self, where: str, msg: str) -> None:
        self.warnings.append(f"[{where}] {msg}")


def check_wdp(rep: Report, std: dict, wdp: Path) -> None:
    for msg in acade_standard.wdp_errors(std, wdp.read_text(encoding="utf-8", errors="replace").splitlines()):
        rep.err(wdp.name, msg)


def check_skill_block(rep: Report, std: dict, skill_md: Path) -> None:
    if not acade_standard.skill_block_ok(std, skill_md):
        rep.err(skill_md.name, "section 0 differs from standards/acade_standard.json (run scripts/acade_standard.py --write)")


def check_layers_and_names(rep: Report, std: dict, layers_md: Path, naming_md: Path) -> None:
    """Documents that repeat parts of the standard must contain the same values."""
    text = layers_md.read_text(encoding="utf-8")
    for layer in std["layers"]["wires"]:
        if f"`{layer}`" not in text:
            rep.err(layers_md.name, f"wire layer {layer} is missing")
    if not naming_md.exists():
        rep.warn("cad-project-naming", f"{naming_md} not found; folder and file name rules not checked")
        return
    text = naming_md.read_text(encoding="utf-8")
    for key, root in std["folders"].items():
        if f"`{root.replace('/', chr(92))}`" not in text:
            rep.err(f"cad-project-naming/{naming_md.name}", f"{key} {root} is missing")
    examples = re.findall(r"\b\d{2}[A-Z]?_[A-Z0-9]+-EL-[A-Za-z0-9-]+\.dwg\b", text)
    if not examples:
        rep.err(f"cad-project-naming/{naming_md.name}", "no example of an ACADE sheet name")
    for msg in (m for name in examples for m in acade_standard.sheet_errors(std, [name])):
        rep.err(f"cad-project-naming/{naming_md.name}", msg)


def check_sources(rep: Report, std: dict, server: Path, layout: Path, audit: Path) -> None:
    """Code must read the standard, not repeat its zones, layer filter or unknown wire layers."""
    wire_filter = ",".join(std["layers"]["wire_patterns"])
    prefixes = tuple(p.rstrip("*") for p in std["layers"]["wire_patterns"])
    layer_re = re.compile(r"(?:" + "|".join(map(re.escape, prefixes)) + r")[A-Z0-9]+_[A-Z]+_\d+(?:\.\d+)?")
    for path in (server, layout, audit):
        if not path.exists():
            rep.warn("sources", f"{path} not found; not checked")
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign) and isinstance(node.value, ast.Tuple):
                names = [t.id for t in node.targets if isinstance(t, ast.Name) and t.id.endswith("_ZONE")]
                if names:
                    rep.err(f"{path.name}:{node.lineno}", f"{names[0]} repeats the standard; read it from acade_standard")
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                if wire_filter in node.value:
                    rep.err(f"{path.name}:{node.lineno}", "wire layer filter is hard-coded; read it from acade_standard")
                for layer in layer_re.findall(node.value):
                    if layer not in acade_standard.wire_layers(std):
                        rep.err(f"{path.name}:{node.lineno}", f"wire layer {layer} is not in the standard")


def check_circuits(rep: Report, std: dict, cat_rows: list[dict[str, str]], folder: Path) -> None:
    """Circuit files: structure, wire layers, and fixed parts that are in the catalog and drawn with a known symbol."""
    names = acade_circuits.available(folder)
    if not names:
        rep.err(str(folder), "no circuit files")
    for name in names:
        where = f"circuits/{name}.json"
        try:
            data = acade_circuits.load(name, folder)
        except (acade_circuits.CircuitError, acade_standard.StandardError) as exc:
            rep.err(where, str(exc))
            continue
        for layer in {w["layer"] for w in data["wires"] if "layer" in w}:
            if layer not in acade_standard.wire_layers(std):
                rep.err(where, f"wire layer {layer} is not in the standard")
        fixed = data.get("fixed_parts") or {}
        symbols = [{"PAR1_CHLD2": "1", "TAGNAME": key, "MFG": "", "CAT": cat, "BLOCK": s["block"]}
                   for key, cat in fixed.items() for s in data["symbols"] if s["attributes"].get("CAT") == f"{{{key}}}"]
        rows = {r["CAT"].upper(): r for r in cat_rows}
        for s in symbols:
            s["MFG"] = rows.get(s["CAT"].upper(), {}).get("MFG", "")
        errors, review = acade_db.part_issues(cat_rows, symbols)
        for msg in errors:
            rep.err(where, msg)
        for msg in review:
            rep.warn(where, f"{msg} (an engineer must confirm)")
        if len(symbols) < len(fixed):
            rep.err(where, "a fixed part is not used by any symbol")


def check_families(rep: Report, std: dict, cat_rows: list[dict[str, str]]) -> None:
    for r in cat_rows:
        if r.get("FAMILY") not in std["families"]:
            msg = f"FAMILY {r.get('FAMILY')!r} is not a family code of the standard"
            # An unverified part cannot be released anyway, so it is only a warning.
            (rep.warn if r.get("VERIFIED", "Y").upper() == "N" else rep.err)(f"catalog {r['CAT']}", msg)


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


def check_plc(rep: Report, std: dict, plc_rows: list[dict[str, str]], cat_rows: list[dict[str, str]], name: str) -> None:
    cats = {r["CAT"].upper() for r in cat_rows}
    neutral = {c.upper() for c in std["layers"]["neutral_only_colors"]}
    min_ratio = float(std["plc"]["spare_min_ratio"])
    parents: dict[str, int] = defaultdict(int)
    modules: dict[tuple[str, str], list[dict[str, str]]] = defaultdict(list)
    for i, r in enumerate(plc_rows, start=2):
        where = f"{name}:{i}"
        tag, blk = r.get("TAG", ""), r.get("BLOCK", "").upper()
        modules[(r.get("RACK", "0"), r.get("SLOT", ""))].append(r)
        if r.get("LOC") not in std["locations"]:
            rep.err(where, f"LOC {r.get('LOC')!r} is not a location code of the standard")
        if r.get("WIRETYPE") not in acade_standard.wire_layers(std):
            rep.err(where, f"WIRETYPE {r.get('WIRETYPE')!r} is not a wire layer of the standard")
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


# The safety macro is built for exactly these two parts; every other part must come from the caller or the CSV.
FIXED_MACRO_PARTS = {"3SU1150-1HB20-1CG0", "3SK1111-1AB30"}


def check_no_default_parts(rep: Report, cat_rows: list[dict[str, str]]) -> None:
    """The MCP server must not contain part numbers that a circuit could silently fall back to."""
    mcp = SKILL_DIR.parent.parent / "mcp_servers" / "autocad_mcp_server.py"
    if not mcp.exists():
        rep.warn("mcp", f"{mcp} not found; default part check skipped")
        return
    known = {r["CAT"].upper() for r in cat_rows} - FIXED_MACRO_PARTS
    for node in ast.walk(ast.parse(mcp.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value.strip().upper() in known:
            rep.err(f"{mcp.name}:{node.lineno}", f"hard-coded part number {node.value} (parts must come from the caller, the CSV or device selection)")


def check_plc_parts(rep: Report, plc_rows: list[dict[str, str]], cat_rows: list[dict[str, str]], name: str) -> None:
    """Same checks as acade_build_plc_from_csv. Open data and safety inputs are warnings here; the tool refuses to draw them."""
    for idx, kind, msg in design_checks.plc_row_issues(plc_rows, cat_rows):
        where = f"{name}:{idx + 2}"
        if kind == "invalid":
            rep.err(where, msg)
        else:
            rep.warn(where, f"{msg} (acade_build_plc_from_csv will refuse this slot)")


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

    try:
        std = acade_standard.load()
        project_std, cfg = acade_standard.load_project(args.wdp.resolve().parent, std)
    except acade_standard.StandardError as exc:
        print(f"ERROR {exc}")
        sys.exit(1)
    rep = Report()
    cat_rows = read_csv(args.catalog)
    check_wdp(rep, project_std, args.wdp)
    if cfg:
        lines = args.wdp.read_text(encoding="utf-8", errors="replace").splitlines()
        names = [ln.strip() for ln in lines if ln.strip().lower().endswith(".dwg") and not ln.startswith(("*", "+", "?", "="))]
        for msg in acade_standard.sheet_errors(project_std, names, cfg["project_code"]):
            rep.err(args.wdp.name, msg)
    mcp_dir = SKILL_DIR.parent.parent / "mcp_servers"
    check_skill_block(rep, std, SKILL_DIR / "SKILL.md")
    check_layers_and_names(rep, std, SKILL_DIR / "references" / "cad-layers-and-colors.md",
                           SKILL_DIR.parent / "cad-project-naming" / "SKILL.md")
    check_sources(rep, std, mcp_dir / "autocad_mcp_server.py", mcp_dir / "acade_layout.py",
                  SKILL_DIR / "scripts" / "acade_electrical_audit.py")
    check_circuits(rep, std, cat_rows, SKILL_DIR / "circuits")
    for row in acade_build.load_cables():
        for msg in acade_build.cable_row_errors(row):
            rep.err(f"cable {row.get('CAT')}", msg)
    check_families(rep, std, cat_rows)
    check_catalog(rep, cat_rows, read_csv(args.footprints))
    plc_rows = read_csv(args.plc_csv)
    check_plc(rep, project_std, plc_rows, cat_rows, args.plc_csv.name)
    check_plc_parts(rep, plc_rows, cat_rows, args.plc_csv.name)
    check_nameplates(rep, read_csv(args.nameplates))
    check_no_default_parts(rep, cat_rows)
    check_command_names(rep)

    for w in rep.warnings:
        print(f"WARN  {w}")
    for e in rep.errors:
        print(f"ERROR {e}")
    print(f"\n{len(rep.errors)} error(s), {len(rep.warnings)} warning(s)")
    sys.exit(1 if rep.errors else 0)


if __name__ == "__main__":
    main()
