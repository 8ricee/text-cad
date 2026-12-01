"""The ACADE standard: one source (standards/acade_standard.json) for the MCP server, Gatekeeper and checks.

- load():            read and validate the standard; raises StandardError if it is missing or wrong.
- load_project():    read <project>/acade_project.json and return the standard with its approved overrides.
                     A project without that file is "legacy": differences are reported, nothing is converted.
- sheet_number():    sheet number from the file name prefix.
- render_block():    the conventions block of SKILL.md section 0, generated from the JSON.

CLI:  python acade_standard.py --check     compare SKILL.md section 0 with the JSON (exit 1 if different)
      python acade_standard.py --write     rewrite that block in SKILL.md
"""

from __future__ import annotations

import argparse
import copy
import json
import math
import os
import re
import sys
from pathlib import Path
from typing import Any

SKILL_DIR = Path(__file__).resolve().parent.parent
STANDARD_JSON = SKILL_DIR / "standards" / "acade_standard.json"
SKILL_MD = SKILL_DIR / "SKILL.md"
PROJECT_FILE = "acade_project.json"
# ACADE reads this file when a project is activated. Tested on ACADE 2027: "old,new" per line, where old is the
# TAG1 default of the library block (not FAMILY), and only a comma works as separator.
FAMILY_FILE = "wd_fam.dat"
SCHEMA_VERSION = 1
BLOCK_RE = re.compile(r"```conventions\r?\n.*?```", re.S)


class StandardError(ValueError):
    """The standard or a project configuration is missing, invalid or not compatible."""


def _fmt(val: Any) -> str:
    return f"{val:g}" if isinstance(val, (int, float)) else str(val)


def _read_json(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        raise StandardError(f"{path} not found") from None
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise StandardError(f"{path} cannot be read: {exc}") from exc
    if not isinstance(data, dict):
        raise StandardError(f"{path} must contain a JSON object")
    return data


def _is_text(val: Any) -> bool:
    return isinstance(val, str) and bool(val.strip())


def _is_number(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(val)


def _is_text_list(val: Any) -> bool:
    return isinstance(val, list) and bool(val) and all(_is_text(v) for v in val) and len(set(val)) == len(val)


def _is_zone(val: Any) -> bool:
    return isinstance(val, list) and len(val) == 4 and all(_is_number(v) for v in val) and val[0] < val[1] and val[2] < val[3]


def _is_sheet_pattern(val: Any) -> bool:
    if not _is_text(val):
        return False
    try:
        return {"sheet", "project"} <= set(re.compile(val).groupindex)
    except re.error:
        return False


RULES: dict[str, Any] = {
    "standard_id": _is_text,
    "version": lambda v: _is_text(v) and re.fullmatch(r"\d+\.\d+\.\d+", v) is not None,
    "formats.tag": lambda v: _is_text(v) and "%F" in v and "%N" in v,
    "formats.wire_number": lambda v: _is_text(v) and "%N" in v,
    "drawing.xzones": _is_text,
    "drawing.wd_m": lambda v: isinstance(v, dict) and bool(v) and all(_is_number(x) for x in v.values()),
    "drawing.frame_zone": _is_zone,
    "drawing.safe_zone": _is_zone,
    "drawing.titleblock_zone": _is_zone,
    "drawing.titleblock_clearance": lambda v: _is_number(v) and v >= 0,
    "layers.color_profile": lambda v: v in ("A", "B"),
    "layers.wire_patterns": _is_text_list,
    "layers.wires": _is_text_list,
    "layers.phases": lambda v: _is_text_list(v) and len(v) == 5,
    # Up to 16 mm2 the PE conductor has the size of the phase conductor, so one size per layer set is enough.
    "layers.power_sizes_mm2": lambda v: isinstance(v, list) and bool(v) and len(set(map(str, v))) == len(v)
    and all(_is_number(x) and 0 < x <= 16 for x in v),
    "layers.link": _is_text,
    "layers.locbox": _is_text,
    "layers.neutral_only_colors": _is_text_list,
    "families": lambda v: _is_text_list(v) and all(re.fullmatch(r"[A-Z]", x) for x in v),
    "family_map": lambda v: isinstance(v, dict) and bool(v) and all(
        re.fullmatch(r"[A-Z0-9_-]+", k) and isinstance(x, str) for k, x in v.items()),
    "locations": lambda v: _is_text_list(v) and all(x.startswith("+") for x in v),
    "plc.spare_min_ratio": lambda v: _is_number(v) and 0 <= v < 1,
    "sheets.number_source": lambda v: v == "file_prefix",
    "sheets.file_pattern": _is_sheet_pattern,
    "folders.acade_root": _is_text,
    "folders.autocad_root": _is_text,
    "overridable": lambda v: isinstance(v, list) and all(_is_text(x) for x in v),
}


def get(std: dict[str, Any], key: str) -> Any:
    """Value of a dotted key, e.g. 'formats.tag'. Raises StandardError if it does not exist."""
    cur: Any = std
    for part in key.split("."):
        if not isinstance(cur, dict) or part not in cur:
            raise StandardError(f"standard key '{key}' is missing")
        cur = cur[part]
    return cur


def validate(std: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    if std.get("schema_version") != SCHEMA_VERSION or isinstance(std.get("schema_version"), bool):
        errors.append(f"schema_version must be {SCHEMA_VERSION} (got {std.get('schema_version')!r})")
    for key, rule in RULES.items():
        try:
            if not rule(get(std, key)):
                errors.append(f"'{key}' has an invalid value: {get(std, key)!r}")
        except StandardError as exc:
            errors.append(str(exc))
    if errors:
        return errors
    wires = get(std, "layers.wires")
    errors += [f"phase layer {p} is not in layers.wires" for p in get(std, "layers.phases") if p not in wires]
    prefixes = tuple(p.rstrip("*") for p in get(std, "layers.wire_patterns"))
    errors += [f"layer {w} must end with _COLOUR_SIZE" for w in wires if wire_type(w) is None]
    errors += [f"layer {w} does not match layers.wire_patterns" for w in wires if not w.startswith(prefixes)]
    errors += [f"family_map {k} -> {v}: {v} is not in families" for k, v in std["family_map"].items() if v not in std["families"]]
    errors += [f"overridable key '{k}' is not a known key" for k in std["overridable"] if k not in RULES]
    f, s = get(std, "drawing.frame_zone"), get(std, "drawing.safe_zone")
    if not (f[0] <= s[0] and s[1] <= f[1] and f[2] <= s[2] and s[3] <= f[3]):
        errors.append("drawing.safe_zone must lie inside drawing.frame_zone")
    return errors


POWER_ROLES = ("L1", "L2", "L3", "N", "PE")


def wire_type(layer: str) -> tuple[str, str] | None:
    """(colour, size) written in a wire layer name: PWR_L1_BN_2.5 -> ("BN", "2.5"). None if the name has no such end."""
    m = re.fullmatch(r"[A-Z]+_[A-Z0-9_]+_([A-Z]+)_(\d+(?:\.\d+)?)", layer)
    return (m.group(1), m.group(2)) if m else None


def power_layer(std: dict[str, Any], role: str, size: float) -> str:
    """Wire layer of a phase, N or PE conductor for an allowed size, e.g. ("L1", 4) -> PWR_L1_BN_4."""
    if role not in POWER_ROLES:
        raise StandardError(f"unknown conductor {role!r} (use {', '.join(POWER_ROLES)})")
    if size not in get(std, "layers.power_sizes_mm2"):
        raise StandardError(f"{size:g} mm2 is not in layers.power_sizes_mm2")
    return f"{get(std, 'layers.phases')[POWER_ROLES.index(role)].rsplit('_', 1)[0]}_{size:g}"


def wire_layers(std: dict[str, Any]) -> list[str]:
    """Every wire layer the standard allows: the listed ones plus the power layers in every allowed size."""
    sized = [power_layer(std, role, size) for size in get(std, "layers.power_sizes_mm2") for role in POWER_ROLES]
    return list(dict.fromkeys(get(std, "layers.wires") + sized))


def load(path: Path | None = None) -> dict[str, Any]:
    path = path or STANDARD_JSON
    std = _read_json(path)
    errors = validate(std)
    if errors:
        raise StandardError(f"{path.name} is invalid: " + "; ".join(errors))
    return std


def project_config(std: dict[str, Any], project_code: str) -> dict[str, Any]:
    """New acade_project.json content, pinned to this version of the standard."""
    return {
        "schema_version": SCHEMA_VERSION,
        "standard_id": std["standard_id"],
        "standard_version": std["version"],
        "project_code": project_code,
        "overrides": [],
    }


def load_project(folder: Path, std: dict[str, Any] | None = None) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """Return (standard for this project, project config). The config is None for a legacy project."""
    std = std or load()
    path = Path(folder) / PROJECT_FILE
    if not path.exists():
        return std, None
    cfg = _read_json(path)
    errors: list[str] = []
    if cfg.get("schema_version") != SCHEMA_VERSION or isinstance(cfg.get("schema_version"), bool):
        errors.append(f"schema_version must be {SCHEMA_VERSION}")
    pinned = (cfg.get("standard_id"), cfg.get("standard_version"))
    if pinned != (std["standard_id"], std["version"]):
        errors.append(f"project uses standard {pinned[0]} {pinned[1]}, installed is {std['standard_id']} {std['version']} "
                      "(preview and lock the new version with acade_project_standard)")
    if not re.fullmatch(r"[A-Z0-9]{2,12}", str(cfg.get("project_code") or "")):
        errors.append("project_code must be 2-12 characters A-Z or 0-9")
    merged, seen = copy.deepcopy(std), set()
    overrides = cfg.get("overrides")
    if not isinstance(overrides, list):
        errors.append("overrides must be a list")
        overrides = []
    for ov in overrides:
        key = ov.get("key") if isinstance(ov, dict) else None
        if not isinstance(key, str) or key not in std["overridable"]:
            errors.append(f"'{key}' cannot be overridden (allowed: {', '.join(std['overridable'])})")
            continue
        if key in seen:
            errors.append(f"'{key}' is overridden twice")
        seen.add(key)
        errors += [f"override '{key}' needs {f}" for f in ("reason", "approved_by") if not _is_text(ov.get(f))]
        if not RULES[key](ov.get("value")):
            errors.append(f"override '{key}' has an invalid value: {ov.get('value')!r}")
            continue
        parent, _, leaf = key.rpartition(".")
        (get(merged, parent) if parent else merged)[leaf] = ov["value"]
    if errors:
        raise StandardError(f"{path} is invalid: " + "; ".join(errors))
    return merged, cfg


def sheet_number(std: dict[str, Any], file_name: str) -> str | None:
    """Sheet number from the file name, or None if the name does not follow the standard."""
    m = re.match(get(std, "sheets.file_pattern"), Path(file_name).name)
    return m.group("sheet") if m else None


def sheet_errors(std: dict[str, Any], files: list[str], project_code: str | None = None) -> list[str]:
    """Names that break the pattern, repeated sheet numbers and other project codes."""
    errors: list[str] = []
    owner: dict[str, str] = {}
    for name in files:
        base = Path(name).name
        m = re.match(get(std, "sheets.file_pattern"), base)
        if not m:
            errors.append(f"'{base}' does not follow [Sheet]_[Project]-EL-[Type]-[Description].dwg (for example 04_BW500-EL-SCH-PowerDistribution.dwg)")
            continue
        if project_code and m.group("project") != project_code:
            errors.append(f"'{base}' uses project code {m.group('project')}, expected {project_code}")
        num = m.group("sheet")
        if num in owner:
            errors.append(f"sheet number {num} is used by both '{owner[num]}' and '{base}'")
        owner.setdefault(num, base)
    return errors


def family_file_text(std: dict[str, Any]) -> str:
    return "".join(f"{old},{new}\r\n" for old, new in std["family_map"].items())


def family_file_errors(std: dict[str, Any], project_dir: Path, appdata: str | None = None) -> list[str]:
    """Problems with wd_fam.dat next to the .wdp. A file in the ACADE user folder is found first, so it must match too."""
    want = family_file_text(std).split()
    paths = [Path(project_dir) / FAMILY_FILE]
    root = appdata if appdata is not None else os.environ.get("APPDATA", "")
    if root:
        paths += sorted(Path(root).glob(f"Autodesk/AutoCAD Electrical */*/*/Support/User/{FAMILY_FILE}"))
    errors: list[str] = []
    for i, path in enumerate(paths):
        if not path.exists():
            if i == 0:
                errors.append(f"{FAMILY_FILE} is missing next to the .wdp (ACADE would use library codes such as KF or QA)")
        elif path.read_text(encoding="ascii", errors="replace").split() != want:
            errors.append(f"{path} differs from the standard family_map")
    return errors


def tag_error(std: dict[str, Any], tag: str) -> str | None:
    """Why a component tag does not follow the standard, e.g. -KF1 (unknown family) or --U11."""
    tag = tag.strip().upper()
    if not tag:
        return None
    if "--" in tag:
        return "contains '--'"
    m = re.match(r"[A-Z]+", tag.rsplit("-", 1)[-1])
    family = m.group(0) if m else ""
    return None if family in std["families"] else f"family code {family!r} is not in the standard"


def wdp_settings(std: dict[str, Any]) -> dict[str, tuple[str, str]]:
    """.wdp ?[n] settings fixed by the standard: n -> (standard key, value)."""
    return {
        "5": ("formats.tag", get(std, "formats.tag")),
        "9": ("formats.wire_number", get(std, "formats.wire_number")),
        "22": ("drawing.xzones", get(std, "drawing.xzones")),
        "26": ("layers.wire_patterns", ",".join(get(std, "layers.wire_patterns"))),
        "44": ("layers.link", get(std, "layers.link")),
        "58": ("layers.locbox", get(std, "layers.locbox")),
    }


def wdp_errors(std: dict[str, Any], lines: list[str]) -> list[str]:
    vals: dict[str, list[str]] = {}
    for line in lines:
        m = re.match(r"^\?\[(\d+)\](.*)$", line.strip())
        if m:
            vals.setdefault(m.group(1), []).append(m.group(2).strip())
    return [
        f"?[{idx}] = {vals.get(idx)}, but the standard {key} = {want!r}"
        for idx, (key, want) in wdp_settings(std).items()
        if vals.get(idx) != [want]
    ]


def conventions(std: dict[str, Any]) -> dict[str, str]:
    """Flat view used by SKILL.md section 0 and check_conventions.py."""
    d, ly = std["drawing"], std["layers"]

    def csv_(values: list[Any]) -> str:
        return ",".join(_fmt(v) for v in values)

    return {
        "STANDARD": f"{std['standard_id']} {std['version']}",
        "TAG_FORMAT": std["formats"]["tag"],
        "WIRE_FORMAT": std["formats"]["wire_number"],
        "SHEET_NUMBER": std["sheets"]["number_source"],
        "XZONES": d["xzones"],
        "WD_M": " ".join(f"{k}={_fmt(v)}" for k, v in d["wd_m"].items()),
        "FRAME_ZONE": csv_(d["frame_zone"]),
        "SAFE_ZONE": csv_(d["safe_zone"]),
        "TITLEBLOCK_ZONE": csv_(d["titleblock_zone"]),
        "COLOR_PROFILE": ly["color_profile"],
        "WIRE_LAYERS": csv_(ly["wires"]),
        "PHASE_LAYERS": csv_(ly["phases"]),
        "POWER_SIZES_MM2": csv_(ly["power_sizes_mm2"]),
        "LAYER_LINK": ly["link"],
        "LAYER_LOCBOX": ly["locbox"],
        "NEUTRAL_ONLY_COLORS": csv_(ly["neutral_only_colors"]),
        "FAMILIES": csv_(std["families"]),
        "FAMILY_MAP": csv_([f"{k}>{v}" for k, v in std["family_map"].items()]),
        "LOCATIONS": csv_(std["locations"]),
        "SPARE_MIN_RATIO": _fmt(std["plc"]["spare_min_ratio"]),
    }


def render_block(std: dict[str, Any]) -> str:
    return "```conventions\n" + "".join(f"{k:<20}= {v}\n" for k, v in conventions(std).items()) + "```"


def skill_block_ok(std: dict[str, Any], skill_md: Path | None = None) -> bool:
    found = BLOCK_RE.findall((skill_md or SKILL_MD).read_text(encoding="utf-8"))
    return len(found) == 1 and found[0].replace("\r\n", "\n") == render_block(std)


def write_skill_block(std: dict[str, Any], skill_md: Path | None = None) -> None:
    path = skill_md or SKILL_MD
    raw = path.read_bytes().decode("utf-8")
    nl = "\r\n" if "\r\n" in raw else "\n"
    new, count = BLOCK_RE.subn(lambda _m: render_block(std).replace("\n", nl), raw)
    if count != 1:
        raise StandardError(f"{path.name} must contain exactly one conventions block (found {count})")
    path.write_bytes(new.encode("utf-8"))


def main() -> None:
    ap = argparse.ArgumentParser(description="Check or write the conventions block of SKILL.md")
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--write", action="store_true")
    args = ap.parse_args()
    try:
        std = load()
        if args.write:
            write_skill_block(std)
    except StandardError as exc:
        sys.exit(f"ERROR {exc}")
    if not skill_block_ok(std):
        sys.exit("ERROR SKILL.md section 0 differs from standards/acade_standard.json (run acade_standard.py --write)")
    print(f"OK {std['standard_id']} {std['version']}")


if __name__ == "__main__":
    main()
