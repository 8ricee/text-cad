"""Revision comparison and release packages of an ACADE project (no AutoCAD window needed).

A package is prepared as a draft first. Its release id is the SHA-256 of manifest.json, which lists the SHA-256 of every
file, so an approval covers exactly the files that were reviewed. The hashes detect changes; they are not an electronic
signature and do not prove who approved the package.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import tempfile
import zipfile
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Callable
from xml.sax.saxutils import escape

import acade_build
import acade_db
import acade_standard

SCHEMA_VERSION = 1
SKILL_ROOT = Path(__file__).resolve().parent.parent
RELEASE_FOLDER = "03_Issued_PDF"
MANIFEST, APPROVAL = "manifest.json", "approval.json"
REVISION = re.compile(r"R[0-9]{2}")
LAYOUT, PAPER_POINTS = "ISO_A3", (1191, 842)  # A3 landscape in PDF points
REQUIRED_FIELDS = ("PROJECT_NAME", "CLIENT_NAME", "PANEL_NAME", "VOLTAGE_RATING", "DESIGNED_BY", "CHECKED_BY", "APPROVED_BY", "REVISION")
# No tool checks these, so a person must confirm each one (or say why it does not apply).
MANUAL_CHECKS = {
    "drawings": "every PDF page was reviewed: text, fonts, overlaps and positions",
    "tables": "every table on a sheet (BOM, wires, cables, terminals) matches the reports: tables are not updated automatically",
    "calculations": "loads, conductor sizes, voltage drop, protection settings and short-circuit rating",
    "thermal": "heat in the cabinet and its cooling",
    "panel": "clearances, depth, wire ducts, rails, terminals, busbars and PE bonding",
    "safety": "safety functions and their required PL/SIL, checked by a qualified person",
    "emc": "EMC: frequency converters, screened cables and screen bonding",
    "cable_lengths": "cable lengths, which are not in the BOM",
}
DATA_TABLES = ("components", "pins", "wires", "terminals", "plc", "panel", "panel_terminals", "signals", "wire_types")
NOT_STABLE = ("DWGIX", "CBL_DWGIX", "CBL_HDL")  # drawing numbers change when the database is rebuilt
Row = dict[str, str]


class ReleaseError(RuntimeError):
    """The package or snapshot cannot be trusted or created."""


def canonical(data: Any) -> bytes:
    return (json.dumps(data, ensure_ascii=False, indent=1, sort_keys=True) + "\n").encode("utf-8")


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# ---- Snapshot

def read_data(mdb: Path) -> tuple[dict[str, list[Row]], list[Row]]:
    """({table: rows with the sheet name instead of the drawing number}, drawings)."""
    drawings = acade_db.table(mdb, "drawings")
    names = {d["DWGIX"]: Path(d["DWGNAME"]).name.upper() for d in drawings}
    data: dict[str, list[Row]] = {}
    for what in DATA_TABLES:
        rows = []
        for r in acade_db.table(mdb, what):
            row = {k: v for k, v in r.items() if k not in NOT_STABLE}
            if "DWGIX" in r:
                row["SHEET"] = names.get(r["DWGIX"], "?")
            rows.append(row)
        data[what] = sorted(rows, key=lambda r: sorted(r.items()))
    return data, drawings


def project_files(wdp: Path, sheets: list[Path]) -> list[Path]:
    extra = [wdp.parent / acade_standard.PROJECT_FILE, wdp.parent / acade_standard.FAMILY_FILE, wdp.with_suffix(".wdt"),
             wdp.parent / "DEFAULT.WDT"]
    found = {os.path.normcase(str(p)): p for p in [wdp, *sheets, *(p for p in extra if p.exists())]}
    return list(found.values())


def rule_hashes() -> dict[str, str]:
    """Hashes of the rules and part data that decide whether a project passes."""
    paths = [*sorted((SKILL_ROOT / "scripts").glob("acade_*.py")), SKILL_ROOT / "scripts" / "select_devices.py",
             SKILL_ROOT / "standards" / "acade_standard.json",
             *(SKILL_ROOT / "templates" / f"{n}.csv" for n in
               ("catalog_master_seed", "verified_footprints_catalog", "cable_catalog", "part_sources"))]
    return {p.relative_to(SKILL_ROOT).as_posix(): sha256(p.read_bytes()) for p in paths}


def snapshot(wdp: Path, sheets: list[Path], mdb: Path, fields: dict[str, str], project_code: str, parts: list[Row]) -> dict[str, Any]:
    """Everything that is compared between revisions. Old data is refused."""
    data, drawings = read_data(mdb)
    stale = acade_db.stale_drawings(drawings, sheets)
    if stale:
        raise ReleaseError("The database is out of date (run acade_run_reports_and_retag): " + "; ".join(stale))
    return {
        "schema_version": SCHEMA_VERSION,
        "project_code": project_code,
        "standard": f"{acade_standard.load()['standard_id']} {acade_standard.load()['version']}",
        "fields": dict(fields),
        "files": {p.name: sha256(p.read_bytes()) for p in project_files(wdp, sheets)},
        "data": data,
        # Saved with the snapshot because catalog descriptions can change later.
        "bom": acade_build.bom_rows(data["components"], data["terminals"], data["plc"], parts),
    }


def load_snapshot(path: Path) -> dict[str, Any]:
    """Snapshot from a package folder (all its hashes are checked) or from a saved .json file."""
    if path.is_dir():
        verify_package(path, issued=True)
        snap = json.loads((path / "data.json").read_text(encoding="utf-8"))
    else:
        saved = json.loads(path.read_text(encoding="utf-8"))
        snap = saved.get("snapshot") if isinstance(saved, dict) else None
        if not snap or saved.get("sha256") != sha256(canonical(snap)):
            raise ReleaseError(f"{path} is not a snapshot or was changed")
    if snap.get("schema_version") != SCHEMA_VERSION:
        raise ReleaseError(f"{path}: unknown snapshot version {snap.get('schema_version')}")
    return snap


def save_snapshot(snap: dict[str, Any], path: Path) -> None:
    if path.suffix.lower() != ".json" or not path.parent.is_dir():
        raise ValueError("save_to must be a new .json file in an existing folder")
    with path.open("xb") as f:  # never replaces a file
        f.write(canonical({"sha256": sha256(canonical(snap)), "snapshot": snap}))


# ---- Comparison

Item = tuple[tuple[str, ...], Row, tuple[str, ...] | None]  # key, compared values, identity (sheet and handle)


def _items(snap: dict[str, Any]) -> dict[str, list[Item]]:
    data, tag = snap["data"], acade_build.bare

    def pick(row: Row, *names: str) -> Row:
        return {n: row[n] for n in names}

    def ident(row: Row, *more: str) -> tuple[str, ...] | None:
        return (row["SHEET"], row["HDL"], *more) if row["HDL"] else None

    out: dict[str, list[Item]] = {"project": [((k,), {"value": v}, None) for k, v in
                                              [*snap["fields"].items(), ("STANDARD", snap["standard"])]]}
    out["components"] = [((c["INST"], c["LOC"], tag(c["TAGNAME"])), pick(c, "DESC1", "MFG", "CAT", "ASSYCODE", "BLOCK", "SHEET"), ident(c))
                         for c in data["components"] if c["PAR1_CHLD2"] == "1"]
    out["child_symbols"] = [((tag(c["TAGNAME"]), c["BLOCK"], c["SHEET"]), pick(c, "INST", "LOC", "DESC1"), ident(c))
                            for c in data["components"] if c["PAR1_CHLD2"] != "1"]
    out["pins"] = [((tag(p["TAGNAME"]), p["TERM"]), pick(p, "WIRENO", "SHEET"), ident(p, p["TERM"])) for p in data["pins"]]
    wires: list[Item] = []
    for w in data["wires"]:
        ends = sorted((w[f"INST{n}"], w[f"LOC{n}"], tag(w[f"NAM{n}"]), w[f"PIN{n}"], w[f"WLAY{n}"]) for n in "12")
        key = tuple(v for end in ends for v in end[:4])
        wires.append((key, {**pick(w, "WIRENO", "CBL", "CBL_WCLR"), "LAYER1": ends[0][4], "LAYER2": ends[1][4]}, None))
    out["wires"] = wires
    out["terminals"] = [((t["INST"], t["LOC"], tag(t["TAGSTRIP"]), t["TERM"], t["LNUMBER"]),
                         pick(t, "WIRENO", "MFG", "CAT", "ASSYCODE", "BLOCK", "JUMPER_ID", "SHEET"), ident(t)) for t in data["terminals"]]
    out["plc"] = [((p["INST"], p["LOC"], tag(p["TAGNAME"]), p["TERM"]),
                   pick(p, "ADDR", "DESCA", "DESCB", "WIRENO", "MFG", "CAT", "SHEET"), None) for p in data["plc"]]
    out["panel"] = [((p["INST"], p["LOC"], tag(p["TAGNAME"])), pick(p, "MFG", "CAT", "BLOCK", "SHEET"), ident(p)) for p in data["panel"]]
    out["panel_terminals"] = [((p["INST"], p["LOC"], tag(p["TAGSTRIP"]), p["TERM"]), pick(p, "MFG", "CAT", "SHEET"), ident(p))
                              for p in data["panel_terminals"]]
    out["signals"] = [((s["SIGCODE"], s["TYP"], s["SHEET"]), pick(s, "WIRENO"), ident(s)) for s in data["signals"]]
    used = {w[k] for w in data["wires"] for k in ("WLAY1", "WLAY2")}
    types = {(t["LAYNAME"], t["WIRECOLOR"], t["WIRESIZE"]) for t in data["wire_types"] if t["LAYNAME"] in used}
    out["wire_types"] = [((name,), {"color": color, "size": size}, None) for name, color, size in sorted(types)]
    out["bom"] = [((b[0], b[1], b[2] if b[2].startswith("ACCESSORY FOR ") else ""),
                   {"description": b[2], "quantity": str(b[3]), "locations": b[4]}, None) for b in snap["bom"]]
    return out


def _diff(old: list[Item], new: list[Item]) -> dict[str, list[dict[str, Any]]]:
    sides: tuple[dict[tuple[str, ...], list[Item]], ...] = (defaultdict(list), defaultdict(list))
    for side, rows in zip(sides, (old, new)):
        for item in rows:
            side[item[0]].append(item)
    removed: list[Item] = []
    added: list[Item] = []
    changed: list[dict[str, Any]] = []

    def changes(a: Item, b: Item) -> dict[str, list[str]]:
        return {k: [a[1].get(k, ""), b[1].get(k, "")] for k in sorted({*a[1], *b[1]}) if a[1].get(k, "") != b[1].get(k, "")}

    for key in sorted({*sides[0], *sides[1]}):
        before, after = list(sides[0].get(key, [])), list(sides[1].get(key, []))
        for item in list(before):  # equal rows cancel out one by one, so a different number of equal rows is still found
            match = next((x for x in after if x[1] == item[1]), None)
            if match:
                before.remove(item)
                after.remove(match)
        if len(before) == len(after) == 1:
            changed.append({"item": list(key), "changes": changes(before[0], after[0])})
        else:
            removed += before
            added += after
    # The same object (sheet and handle) under another key, for example a new tag or location.
    count_old, count_new = Counter(x[2] for x in removed if x[2]), Counter(x[2] for x in added if x[2])
    renamed: list[dict[str, Any]] = []
    for item in list(removed):
        if item[2] and count_old[item[2]] == count_new[item[2]] == 1:
            match = next(x for x in added if x[2] == item[2])
            renamed.append({"from": list(item[0]), "to": list(match[0]), "changes": changes(item, match)})
            removed.remove(item)
            added.remove(match)
    return {"added": [{"item": list(k), **v} for k, v, _ in added], "removed": [{"item": list(k), **v} for k, v, _ in removed],
            "changed": changed, "renamed": renamed}


def compare(old: dict[str, Any], new: dict[str, Any]) -> dict[str, Any]:
    if old["project_code"] != new["project_code"]:
        raise ReleaseError(f"Different projects: {old['project_code']} and {new['project_code']}")
    a, b = _items(old), _items(new)
    result = {kind: _diff(a[kind], b[kind]) for kind in b}
    files = {
        "added": sorted(set(new["files"]) - set(old["files"])),
        "removed": sorted(set(old["files"]) - set(new["files"])),
        "changed": sorted(n for n in set(new["files"]) & set(old["files"]) if new["files"][n] != old["files"][n]),
    }
    return {
        "project_code": new["project_code"],
        "revisions": [old["fields"].get("REVISION", ""), new["fields"].get("REVISION", "")],
        "data_changed": any(rows for kind in result.values() for rows in kind.values()),
        "files_changed": any(files.values()),
        "counts": {kind: {k: len(v) for k, v in rows.items() if v} for kind, rows in result.items() if any(rows.values())},
        "changes": {kind: {k: v for k, v in rows.items() if v} for kind, rows in result.items() if any(rows.values())},
        "files": files,
        # Positions, notes, dimensions and other graphics are not in the database.
        "compare_by_eye": sorted(n for n in files["added"] + files["changed"] if n.lower().endswith(".dwg")),
    }


# ---- Conditions for a release

def gatekeeper_errors(audit: dict[str, Any], sheet_count: int, check_keys: tuple[str, ...]) -> list[str]:
    """Why this Gatekeeper result does not allow a release. A missing or unclear value also blocks."""
    if audit.get("error"):
        return [f"Gatekeeper: {audit['error']}"]
    counts = audit.get("counts") or {}
    errors = []
    for key in check_keys:
        value = counts.get(key)
        if type(value) is not int:
            errors.append(f"Gatekeeper: no result for {key}")
        elif value != 0:
            errors.append(f"Gatekeeper: {key} = {value}")
    if not counts.get("dwgs_inspected") == counts.get("dwgs_expected") == sheet_count or sheet_count < 1:
        errors.append(f"Gatekeeper: inspected {counts.get('dwgs_inspected')} of {counts.get('dwgs_expected')} sheets, the project has {sheet_count}")
    if audit.get("project_standard") != "configured":
        errors.append("Gatekeeper: the project is not locked to the standard")
    if audit.get("passed") is not True:
        errors.append("Gatekeeper: passed is not true")
    if not isinstance(audit.get("engineer_review"), list):
        errors.append("Gatekeeper: no engineer_review list")
    return errors


def project_errors(wdp: Path, sheets: list[Path], fields: dict[str, str]) -> list[str]:
    errors = [f"{name} is missing in the .wdp" for name in REQUIRED_FIELDS if not fields.get(name)]
    errors += [f"{name} in the .wdp has unreadable characters" for name, value in fields.items() if "�" in value]
    if fields.get("REVISION") and not REVISION.fullmatch(fields["REVISION"]):
        errors.append(f"REVISION is {fields['REVISION']!r}: use R00, R01, ...")
    if len(list(wdp.parent.glob("*.wdp"))) != 1:
        errors.append("the project folder must contain exactly one .wdp")
    if (wdp.parent / "01_Drawings").exists() or any(p.parent != wdp.parent for p in sheets):
        errors.append("every sheet must be next to the .wdp: otherwise the Gatekeeper could check other files")
    names = Counter(p.name.upper() for p in sheets)
    errors += [f"{name} is listed more than once" for name, count in names.items() if count > 1]
    if not sheets:
        errors.append("the project lists no sheets")
    for p in sheets:
        if not p.exists():
            errors.append(f"{p.name} is missing")
        if any(p.with_suffix(s).exists() for s in (".dwl", ".dwl2")):
            errors.append(f"{p.name} is open or has a lock file: save and close it (do not delete the .dwl)")
    return errors


def load_sources(path: Path = acade_build.TEMPLATES / "part_sources.csv") -> list[Row]:
    return acade_build._read(path)


def unsourced_parts(snap: dict[str, Any], sources: list[Row]) -> list[str]:
    """Parts in the BOM without a recorded manufacturer source for order number, data and pins."""
    checked: dict[tuple[str, str], set[str]] = defaultdict(set)
    for s in sources:
        if s["SOURCE"].startswith("https://") and s["CHECKED_ON"]:
            checked[(s["MFG"].upper(), s["CAT"].upper())] |= set(s["CHECKED"].split(";"))
    cables = {(c["MFG"].upper(), c["CAT"].upper()) for c in acade_build.load_cables() if not acade_build.cable_row_errors(c)}
    parts = sorted({(b[0], b[1]) for b in snap["bom"]})
    return [f"{mfg} {cat}" for mfg, cat in parts if (mfg.upper(), cat.upper()) not in cables
            and not {"ORDER", "DATA", "PINS"} <= checked[(mfg.upper(), cat.upper())]]


def confirmations_needed(audit: dict[str, Any], snap: dict[str, Any], sources: list[Row]) -> dict[str, str]:
    """{key: what a person must confirm}."""
    out = {f"manual:{k}": v for k, v in MANUAL_CHECKS.items()}
    out.update({f"review:{text}": text for text in audit["engineer_review"]})
    no_pin = {f"{w[f'INST{n}']}{w[f'LOC{n}']}-{acade_build.bare(w[f'NAM{n}'])}" for w in snap["data"]["wires"] for n in "12"
              if acade_build.bare(w[f"NAM{n}"]) and not w[f"PIN{n}"]}
    out.update({f"pin:{tag}": f"{tag}: a wire ends here without a pin number" for tag in sorted(no_pin)})
    out.update({f"source:{part}": f"{part}: no manufacturer source is recorded in part_sources.csv" for part in unsourced_parts(snap, sources)})
    return out


def approval_errors(approval: Any, needed: dict[str, str], fields: dict[str, str]) -> list[str]:
    if not isinstance(approval, dict):
        return ["approval is missing"]
    errors = []
    name = str(approval.get("approved_by") or "").strip()
    if not name or name.casefold() != fields["APPROVED_BY"].casefold():
        errors.append(f"approved_by must be the APPROVED_BY of the title block ({fields['APPROVED_BY']})")
    given = approval.get("confirmations")
    given = given if isinstance(given, dict) else {}
    for key in needed:
        if not isinstance(given.get(key), str) or len(given[key].strip()) < 5:
            errors.append(f"not confirmed: {key} (who confirmed it and how, or why it does not apply)")
    return errors + [f"unknown confirmation: {key}" for key in given if key not in needed]


# ---- Packages

def verify_package(folder: Path, issued: bool) -> tuple[dict[str, Any], str]:
    """(manifest, release id) after checking that exactly the listed files exist, unchanged."""
    try:
        raw = (folder / MANIFEST).read_bytes()
        manifest = json.loads(raw)
        listed = dict(manifest["files"])
        if manifest["schema_version"] != SCHEMA_VERSION:
            raise ReleaseError(f"{folder.name}: unknown package version")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise ReleaseError(f"{folder.name}: the manifest cannot be read ({exc})") from exc
    release_id = sha256(raw)
    present = {p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()}
    expected = {*listed, MANIFEST, *([APPROVAL] if issued else [])}
    problems = [f"missing {n}" for n in sorted(expected - present)] + [f"extra file {n}" for n in sorted(present - expected)]
    problems += [f"changed {n}" for n in sorted(set(listed) & present) if sha256((folder / n).read_bytes()) != listed[n]]
    if issued and not problems:
        try:
            approval = json.loads((folder / APPROVAL).read_text(encoding="utf-8"))
        except ValueError:
            approval = {}
        if not isinstance(approval, dict) or approval.get("release_id") != release_id:
            problems.append("the approval is for other files")
    if problems:
        raise ReleaseError(f"{folder.name} was changed: " + "; ".join(problems))
    return manifest, release_id


def issued_packages(root: Path, project_code: str) -> list[tuple[str, Path]]:
    """[(revision, folder)] in order. Each one is verified: a changed package blocks the next release."""
    out = []
    for folder in sorted(root.glob(f"{project_code}_R[0-9][0-9]")) if root.exists() else []:
        manifest, _ = verify_package(folder, issued=True)
        revision = folder.name[-3:]
        if (manifest.get("project_code"), manifest.get("revision")) != (project_code, revision):
            raise ReleaseError(f"{folder.name}: the manifest is for {manifest.get('project_code')} {manifest.get('revision')}")
        out.append((revision, folder))
    return out


def revision_errors(revision: str, issued: list[tuple[str, Path]], change_note: str) -> list[str]:
    """Revisions are issued in order and never replaced. Without earlier packages, R00 is expected."""
    if not REVISION.fullmatch(revision):
        return []  # reported by project_errors
    if not issued:
        if revision != "R00" and not change_note:
            return [f"there is no earlier package: give a change_note that explains why the first one is {revision}"]
        return []
    expected = f"R{int(issued[-1][0][1:]) + 1:02d}"
    errors = [] if revision == expected else [f"REVISION is {revision}, but the last issued one is {issued[-1][0]}: use {expected}"]
    return errors if change_note else [*errors, "change_note is missing: say why this revision is made"]


def write_xlsx(path: Path, sheets: dict[str, list[list[Any]]]) -> None:
    """Small .xlsx writer. Text cells stay text, so tags such as -K1, +DOOR or =PLC1 never become formulas (as in a CSV)."""
    def column(n: int) -> str:
        text = ""
        while n:
            n, rest = divmod(n - 1, 26)
            text = chr(65 + rest) + text
        return text

    def cell(ref: str, value: Any) -> str:
        if type(value) is int:
            return f'<c r="{ref}"><v>{value}</v></c>'
        text = escape(re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f￾￿]", "", str(value)))
        return f'<c r="{ref}" t="inlineStr"><is><t xml:space="preserve">{text}</t></is></c>'

    main = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    package = "http://schemas.openxmlformats.org/package/2006"
    head = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
    numbers = range(1, len(sheets) + 1)
    parts = {
        "[Content_Types].xml": f'<Types xmlns="{package}/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
        + "".join(f'<Override PartName="/xl/worksheets/sheet{n}.xml" ContentType='
                  '"application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>' for n in numbers) + "</Types>",
        "_rels/.rels": f'<Relationships xmlns="{package}/relationships"><Relationship Id="rId1" Type="{rel}/officeDocument" '
        'Target="xl/workbook.xml"/></Relationships>',
        "xl/workbook.xml": f'<workbook xmlns="{main}" xmlns:r="{rel}"><sheets>'
        + "".join(f'<sheet name="{escape(name)}" sheetId="{n}" r:id="rId{n}"/>' for n, name in zip(numbers, sheets)) + "</sheets></workbook>",
        # Microsoft's Excel driver refuses a workbook without styles.
        "xl/styles.xml": f'<styleSheet xmlns="{main}"><fonts count="1"><font><sz val="11"/><name val="Arial"/></font></fonts>'
        '<fills count="2"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill></fills>'
        '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
        '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
        '<cellXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/></cellXfs>'
        '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>',
        "xl/_rels/workbook.xml.rels": f'<Relationships xmlns="{package}/relationships">'
        f'<Relationship Id="rIdStyles" Type="{rel}/styles" Target="styles.xml"/>'
        + "".join(f'<Relationship Id="rId{n}" Type="{rel}/worksheet" Target="worksheets/sheet{n}.xml"/>' for n in numbers) + "</Relationships>",
    }
    for n, rows in zip(numbers, sheets.values()):
        body = "".join(f'<row r="{r}">' + "".join(cell(f"{column(c)}{r}", v) for c, v in enumerate(row, 1)) + "</row>"
                       for r, row in enumerate(rows, 1))
        parts[f"xl/worksheets/sheet{n}.xml"] = f'<worksheet xmlns="{main}"><sheetData>{body}</sheetData></worksheet>'
    with zipfile.ZipFile(path, "x", zipfile.ZIP_DEFLATED) as z:
        for name, text in parts.items():
            z.writestr(name, head + text)


def report_sheets(snap: dict[str, Any]) -> dict[str, list[list[Any]]]:
    data = snap["data"]

    def rows(table: list[Row], *names: str) -> list[list[Any]]:
        return [list(names), *([r[n] for n in names] for r in table)]

    ends = [f"{n}{i}" for i in "12" for n in ("INST", "LOC", "NAM", "PIN")]
    return {
        "BOM": [["MFG", "CAT", "DESCRIPTION", "QTY", "LOCATIONS"], *([b[0], b[1], b[2], int(b[3]), b[4]] for b in snap["bom"])],
        "Components": rows([c for c in data["components"] if c["PAR1_CHLD2"] == "1"], "INST", "LOC", "TAGNAME", "DESC1", "MFG", "CAT", "ASSYCODE", "SHEET"),
        "Wires": rows(data["wires"], "WIRENO", *ends, "WLAY1", "WLAY2", "CBL", "CBL_WCLR"),
        "Cables": rows(sorted((w for w in data["wires"] if w["CBL"]), key=lambda w: (w["CBL"], w["CBL_WCLR"])), "CBL", "CBL_WCLR", "WIRENO", *ends),
        "Terminals": rows(data["terminals"], "INST", "LOC", "TAGSTRIP", "TERM", "WIRENO", "MFG", "CAT", "JUMPER_ID", "SHEET"),
        "PLC IO": rows(data["plc"], "INST", "LOC", "TAGNAME", "ADDR", "TERM", "DESCA", "DESCB", "WIRENO", "SHEET"),
    }


def fat_checklist(name: str, reference: Path | None = None) -> str:
    """The FAT checklist of the skill with nothing ticked: tests are only recorded by the people who do them."""
    text = (reference or SKILL_ROOT / "references" / "deliverables-and-fat.md").read_text(encoding="utf-8")
    start = text.find("## 2. ")
    body = text[start:] if start >= 0 else ""
    if "- [ ]" not in body or re.search(r"- \[[^ ]\]", body):
        raise ReleaseError("the FAT checklist in deliverables-and-fat.md is missing or has ticked boxes")
    return (f"# FAT {name}\n\nNo test has been done yet. Write the result, instrument, name and date for every item.\n"
            "Chưa thực hiện phép thử nào. Ghi kết quả, thiết bị đo, người thử và ngày cho từng mục.\n\n" + body)


PLOT_LISP = r"""(setq _f (open "{info}" "w" "utf8"))
(write-line (strcat "CTAB|" (getvar "CTAB")) _f)
(foreach _x (dictsearch (namedobjdict) "ACAD_LAYOUT") (if (= (car _x) 3) (write-line (strcat "LAYOUT|" (cdr _x)) _f)))
(setq _b (tblnext "BLOCK" T))
(while _b (if (= 4 (logand 4 (cdr (assoc 70 _b)))) (write-line (strcat "XREF|" (cdr (assoc 2 _b))) _f)) (setq _b (tblnext "BLOCK")))
(setq _s (ssget "_X" '((0 . "INSERT") (2 . "TITLE_BLOCK_A3_BILINGUAL"))) _i 0)
(if _s (while (< _i (sslength _s)) (setq _e (ssname _s _i) _i (1+ _i)) (write-line (strcat "TB|" (cdr (assoc 410 (entget _e)))) _f) (setq _a (entnext _e)) (while (and _a (= (cdr (assoc 0 (entget _a))) "ATTRIB")) (write-line (strcat "ATT|" (cdr (assoc 2 (entget _a))) "|" (cdr (assoc 1 (entget _a)))) _f) (setq _a (entnext _a)))))
(write-line "END" _f)
(close _f)
(command "_.-PLOT" "_Y" "{layout}" "DWG To PDF.pc3" "ISO full bleed A3 (420.00 x 297.00 MM)" "_M" "_L" "_N" "_L" "1=1" "0,0" "_Y" "monochrome.ctb" "_Y" "_N" "_N" "_N" "{pdf}" "_N" "_Y")
_QUIT _Y
"""


def plot_sheet(accore: Path, drawing: Path, pdf: Path, work: Path) -> dict[str, Any]:
    """Plot a COPY of a sheet (A3, 1:1, black) and return its layouts, xrefs and title block values."""
    info, script = work / "info.txt", work / "plot.scr"
    info.unlink(missing_ok=True)
    text = PLOT_LISP
    for key, value in {"info": info.as_posix(), "pdf": pdf.as_posix(), "layout": LAYOUT}.items():
        if not value.isascii() or '"' in value:
            raise ReleaseError(f"AutoCAD's console needs an ASCII path: {value}")
        text = text.replace("{" + key + "}", value)
    script.write_text(text, encoding="ascii")
    before = sha256(drawing.read_bytes())
    try:
        subprocess.run([str(accore), "/i", str(drawing), "/s", str(script), "/l", "en-US"], capture_output=True, timeout=180)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ReleaseError(f"{drawing.name}: accoreconsole failed: {exc}") from exc
    if sha256(drawing.read_bytes()) != before:
        raise ReleaseError(f"{drawing.name}: plotting changed the copy")
    lines = info.read_text(encoding="utf-8-sig").splitlines() if info.exists() else []
    if not lines or lines[-1] != "END":
        raise ReleaseError(f"{drawing.name}: the title block could not be read")
    result: dict[str, Any] = {"layouts": [], "xrefs": [], "title_blocks": []}
    for line in lines[:-1]:
        kind, _, value = line.partition("|")
        if kind == "CTAB":
            result["current"] = value
        elif kind == "LAYOUT":
            result["layouts"].append(value)
        elif kind == "XREF":
            result["xrefs"].append(value)
        elif kind == "TB":
            result["title_blocks"].append({"space": value, "values": {}})
        elif kind == "ATT":
            name, _, text_value = value.partition("|")
            result["title_blocks"][-1]["values"][name.upper()] = text_value.strip()
    result["pdf_error"] = pdf_error(pdf)
    return result


def pdf_error(pdf: Path) -> str:
    """'' if this is one complete A3 landscape page."""
    if not pdf.exists():
        return "no PDF was made"
    raw = pdf.read_bytes()
    boxes = [tuple(round(float(v)) for v in m.split()) for m in re.findall(rb"/MediaBox\s*\[([^\]]*)\]", raw)]
    if not raw.startswith(b"%PDF-") or b"%%EOF" not in raw[-32:]:
        return "the PDF is incomplete"
    if len(re.findall(rb"/Type\s*/Page(?![A-Za-z])", raw)) != 1 or boxes != [(0, 0, *PAPER_POINTS)]:
        return f"the PDF is not one A3 page ({boxes})"
    return ""


def sheet_errors(std: dict[str, Any], name: str, info: dict[str, Any], fields: dict[str, str]) -> list[str]:
    """Problems of one plotted sheet: layouts, external references, title block and PDF."""
    errors = []
    if info.get("current") != LAYOUT or sorted(info["layouts"]) != sorted(["Model", LAYOUT]):
        errors.append(f"only the layout {LAYOUT} is plotted, but the sheet has {', '.join(info['layouts'])} (open: {info.get('current')})")
    if info["xrefs"]:
        errors.append(f"external references are not in the package: {', '.join(info['xrefs'])}")
    if len(info["title_blocks"]) != 1 or info["title_blocks"][0]["space"] != LAYOUT:
        errors.append("there must be exactly one title block, in the layout")
    else:
        have = info["title_blocks"][0]["values"]
        want = {**fields, "DWG_NO": Path(name).stem, "SHEET": acade_standard.sheet_number(std, name) or ""}
        errors += [f"title block {key} is {have.get(key)!r}, expected {value!r}" for key, value in want.items() if have.get(key) != value]
    if info["pdf_error"]:
        errors.append(info["pdf_error"])
    return [f"{name}: {e}" for e in errors]


def prepare_package(root: Path, wdp: Path, sheets: list[Path], snap: dict[str, Any], audit: dict[str, Any], meta: dict[str, Any],
                    changes: dict[str, Any] | None, current: Callable[[], dict[str, Any]], std: dict[str, Any],
                    plot: Callable[[Path, Path, Path], dict[str, Any]]) -> tuple[Path, str]:
    """Build and verify a draft. On any problem nothing is left behind. current() reads the project again at the end."""
    code, revision = snap["project_code"], snap["fields"]["REVISION"]
    name = f"{code}_{revision}"
    existed = root.exists()
    root.mkdir(exist_ok=True)
    try:
        with tempfile.TemporaryDirectory(prefix="_BUILD_", dir=root) as tmp:
            build, work = Path(tmp) / "package", Path(tmp) / "work"
            (build / "pdf").mkdir(parents=True)
            work.mkdir()
            errors: list[str] = []
            with zipfile.ZipFile(build / f"{name}_source.zip", "x", zipfile.ZIP_DEFLATED) as archive:
                for path in project_files(wdp, sheets):
                    raw = path.read_bytes()
                    if sha256(raw) != snap["files"].get(path.name):
                        raise ReleaseError(f"{path.name} was changed while the package was made")
                    archive.writestr(path.name, raw)
                    if path in sheets:
                        copy = work / path.name
                        copy.write_bytes(raw)
                        info = plot(copy, build / "pdf" / f"{path.stem}_{revision}.pdf", work)
                        errors += sheet_errors(std, path.name, info, snap["fields"])
            if errors:
                raise ReleaseError("The sheets cannot be released: " + "; ".join(errors))
            write_xlsx(build / f"{name}_reports.xlsx", report_sheets(snap))
            (build / f"{name}_FAT.md").write_text(fat_checklist(name), encoding="utf-8")
            for file, content in (("data.json", snap), ("gatekeeper.json", audit), ("changes.json", changes or {"first_package": True})):
                (build / file).write_bytes(canonical(content))
            if canonical(current()) != canonical(snap):
                raise ReleaseError("The project was changed while the package was made")
            files = {p.relative_to(build).as_posix(): sha256(p.read_bytes()) for p in sorted(build.rglob("*")) if p.is_file()}
            (build / MANIFEST).write_bytes(canonical({**meta, "schema_version": SCHEMA_VERSION, "project_code": code,
                                                      "revision": revision, "rules": rule_hashes(), "files": files}))
            _, release_id = verify_package(build, issued=False)
            draft = root / f"_DRAFT_{name}_{release_id[:12]}"
            if draft.exists():
                raise ReleaseError(f"{draft.name} already exists with the same content: review that draft or ask the user to remove it")
            os.rename(build, draft)
            return draft, release_id
    except Exception:
        if not existed:
            try:
                root.rmdir()  # only succeeds if it is empty
            except OSError:
                pass
        raise


def find_draft(root: Path, name: str, release_id: str) -> tuple[Path, dict[str, Any]]:
    if not re.fullmatch(r"[0-9a-f]{64}", release_id):
        raise ValueError("release_id must be the full id that prepare returned")
    draft = root / f"_DRAFT_{name}_{release_id[:12]}"
    if not draft.is_dir():
        raise ReleaseError(f"There is no draft {draft.name}: run prepare and review it first")
    manifest, found = verify_package(draft, issued=False)
    if found != release_id:
        raise ReleaseError("The draft is not the one that was approved")
    return draft, manifest


def issue_draft(draft: Path, name: str, approval: dict[str, Any]) -> Path:
    """Add the approval and rename the draft. An existing package is never replaced."""
    final = draft.parent / name
    if final.exists():
        raise ReleaseError(f"{name} is already issued and is never replaced: use the next revision")
    path = draft / APPROVAL
    with path.open("xb") as f:
        f.write(canonical(approval))
    try:
        verify_package(draft, issued=True)
        os.rename(draft, final)
    except Exception:
        path.unlink(missing_ok=True)
        raise
    verify_package(final, issued=True)
    return final
