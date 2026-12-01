"""Circuit definitions (circuits/*.json): load, validate and expand them into exactly what will be drawn.

No AutoCAD is needed. The MCP server draws the output of expand(); dry_run returns the same output.

A coordinate is a number, or "name", "name+N" or "name-N". Names are x0, y_L1..y_PE and the entries of "coordinates"
and "numbers" (positions the caller may change). Text can contain {argument}. Nothing else is evaluated.
Part numbers come from the caller, except those in "fixed_parts" (the circuit is built for exactly those parts).
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Callable

import acade_standard

CIRCUIT_DIR = Path(__file__).resolve().parent.parent / "circuits"
SCHEMA_VERSION = 1
KEYS = {
    "schema_version", "circuit_type", "version", "description", "extents", "defaults", "choices", "fixed_parts",
    "coordinates", "numbers", "wires", "dots", "arrows", "symbols", "field_interface", "child_tags", "warnings",
}
REQUIRED = ("schema_version", "circuit_type", "version", "wires", "symbols")
SIZE_ARGS = {"panel": "panel_wire_mm2", "motor_cable": "motor_cable_mm2"}
BUS_NAMES = tuple(f"y_{role}" for role in acade_standard.POWER_ROLES)
_COORD = re.compile(r"([A-Za-z_]\w*)(?:([+-])(\d+(?:\.\d+)?))?")
_ARG = re.compile(r"\{(\w+)(\??)\}")  # {name?} is empty when the caller does not give it


class CircuitError(ValueError):
    """A circuit file is missing or invalid, or a value it needs is missing."""


def _text(val: str, args: dict[str, Any]) -> str:
    def value(m: re.Match[str]) -> str:
        if args.get(m.group(1)) in (None, ""):
            if m.group(2):
                return ""
            raise CircuitError(f"{m.group(1)} is required")
        return str(args[m.group(1)])

    return _ARG.sub(value, val)


def _number(val: Any, names: dict[str, float], args: dict[str, Any]) -> float:
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        return float(val)
    if isinstance(val, dict) and set(val) == {"min"}:
        return min(_number(v, names, args) for v in val["min"])
    m = _COORD.fullmatch(_text(val, args)) if isinstance(val, str) else None
    if not m or m.group(1) not in names:
        raise CircuitError(f"invalid coordinate {val!r}")
    offset = float(m.group(3) or 0)
    return names[m.group(1)] + (-offset if m.group(2) == "-" else offset)


def available(folder: Path | None = None) -> list[str]:
    return sorted(p.stem for p in (folder or CIRCUIT_DIR).glob("*.json"))


def load(circuit_type: str, folder: Path | None = None) -> dict[str, Any]:
    path = (folder or CIRCUIT_DIR) / f"{circuit_type}.json"
    if not re.fullmatch(r"[A-Z0-9_]+", circuit_type) or not path.exists():
        raise CircuitError(f"Unsupported circuit_type '{circuit_type}'. Choose from: {', '.join(available(folder))}")
    data = acade_standard._read_json(path)
    errors = [f"unknown key '{k}'" for k in sorted(set(data) - KEYS)]
    errors += [f"missing key '{k}'" for k in REQUIRED if k not in data]
    if data.get("schema_version") != SCHEMA_VERSION:
        errors.append(f"schema_version must be {SCHEMA_VERSION}")
    if data.get("circuit_type") != circuit_type:
        errors.append("circuit_type must equal the file name")
    if not re.fullmatch(r"\d+\.\d+\.\d+", str(data.get("version"))):
        errors.append("version must look like 1.0.0")
    for i, wire in enumerate(data.get("wires") or []):
        if ("layer" in wire) == ("role" in wire):
            errors.append(f"wire {i} needs either a layer or a role")
        if "role" in wire and wire.get("size") not in SIZE_ARGS:
            errors.append(f"wire {i} needs size: {' or '.join(SIZE_ARGS)}")
    for i, sym in enumerate(data.get("symbols") or []):
        if "MFG" in (sym.get("attributes") or {}):
            errors.append(f"symbol {i}: MFG always comes from the catalog, remove it")
    if errors:
        raise CircuitError(f"{path.name} is invalid: " + "; ".join(errors))
    return data


def extents(folder: Path | None = None) -> dict[str, dict[str, float]]:
    """Space each circuit needs: x relative to origin_x, y absolute."""
    found = {name: load(name, folder).get("extents") for name in available(folder)}
    return {name: ext for name, ext in found.items() if ext}


def _attributes(attrs: dict[str, str], args: dict[str, Any], mfg: Callable[[str], str]) -> dict[str, str]:
    out = {k: _text(v, args) for k, v in attrs.items()}
    if out.get("CAT"):
        out["MFG"] = mfg(out["CAT"])
    return out


def _field_interface(spec: dict[str, Any], names: dict[str, float], args: dict[str, Any],
                     mfg: Callable[[str], str]) -> tuple[list[dict[str, Any]], list[str]]:
    """Terminals (-X) and cable markers (-W) on the drops to a +FIELD motor (SKILL sections 3 and 4)."""
    motor = str(args["motor_tag"])
    base = motor.lstrip("-+=")
    cable = str(args.get("cable_tag") or ("-W" + base.lstrip("M") if base.startswith("M") else "-W1"))
    pe_cat, cable_cat = str(args.get("pe_terminal_cat") or ""), str(args.get("cable_cat") or "")
    y_terminal, y_cable = (_number(spec[k], names, args) for k in ("y_terminal", "y_cable"))
    symbols: list[dict[str, Any]] = []
    for i, (x_expr, conductor) in enumerate(spec["drops"]):
        x = _number(x_expr, names, args)
        cat = pe_cat if conductor == "PE" else _text("{terminal_cat}", args)
        symbols.append({
            "block": "vt0001",
            "point": [x, y_terminal],
            "attributes": {"TAGSTRIP": str(args.get("terminal_strip") or "-X1"), "TERM01": f"{base}.{conductor}",
                           # ACADE reuses the INST of the previous insertion if it is not written (tested).
                           "LOC": "+MAIN_PNL", "INST": str(args["inst"]), "MFG": mfg(cat) if cat else "", "CAT": cat},
            "hide": ["LOC", "INST"],
        })
        parent = {"TAG1": cable, "CAT": cable_cat, "MFG": mfg(cable_cat) if cable_cat else "",
                  "DESC1": str(args.get("cable_desc") or f"MOTOR CABLE {motor}")}
        symbols.append({"block": "VW01" if i == 0 else "VW02", "point": [x, y_cable],
                        "attributes": parent if i == 0 else {"TAG2": cable}})
    warnings = []
    if not pe_cat:
        warnings.append(f"PE terminal for {motor} has no catalog number (pass pe_terminal_cat with a verified PE terminal block).")
    if not cable_cat:
        warnings.append(f"Cable {cable} has no catalog number (pass cable_cat); size it with acade_select_devices.")
    return symbols, warnings


def expand(circuit: dict[str, Any], args: dict[str, Any], std: dict[str, Any], mfg: Callable[[str], str],
           x0: float, bus_ys: list[float]) -> dict[str, Any]:
    """Everything that will be drawn: wires with their layers, dots, arrows and symbols with their attributes.

    mfg(cat) returns the catalog manufacturer and raises if the part is unknown.
    """
    if len(bus_ys) != len(BUS_NAMES):
        raise CircuitError("bus_ys must be [y_L1, y_L2, y_L3, y_N, y_PE]")
    fixed = circuit.get("fixed_parts") or {}
    given = {k: v for k, v in args.items() if v not in (None, "")}
    vals: dict[str, Any] = {**(circuit.get("defaults") or {}), **given, **fixed}
    for key, allowed in (circuit.get("choices") or {}).items():
        if vals.get(key) not in allowed:
            raise CircuitError(f"{key}={vals.get(key)!r} is not one of {allowed}")
    names: dict[str, float] = {"x0": float(x0), **dict(zip(BUS_NAMES, map(float, bus_ys)))}
    for key, expr in (circuit.get("coordinates") or {}).items():
        names[key] = _number(expr, names, vals)
    for key, expr in (circuit.get("numbers") or {}).items():
        names[key] = float(given[key]) if key in given else _number(expr, names, vals)

    def point(p: list[Any]) -> list[float]:
        return [_number(p[0], names, vals), _number(p[1], names, vals)]

    allowed_layers = acade_standard.wire_layers(std)
    wires = []
    for w in circuit["wires"]:
        if "role" in w:
            size = vals.get(SIZE_ARGS[w["size"]])
            if isinstance(size, bool) or not isinstance(size, (int, float)):
                raise CircuitError(f"{SIZE_ARGS[w['size']]} is required")
            layer = acade_standard.power_layer(std, _text(w["role"], vals), size)
        else:
            layer = w["layer"]
        if layer not in allowed_layers:
            raise CircuitError(f"{circuit['circuit_type']}: wire layer {layer} is not in the standard")
        wires.append({"p1": point(w["p1"]), "p2": point(w["p2"]), "layer": layer})
    symbols = [
        {"block": s["block"], "point": point(s["point"]), "attributes": _attributes(s["attributes"], vals, mfg),
         **{k: s[k] for k in ("poles", "pole_spacing", "hide") if k in s}}
        for s in circuit["symbols"]
    ]
    warnings = [_text(w, vals) for w in circuit.get("warnings") or []]
    if circuit.get("field_interface"):
        extra, notes = _field_interface(circuit["field_interface"], names, vals, mfg)
        symbols += extra
        warnings += notes
    return {
        "circuit": f"{circuit['circuit_type']} {circuit['version']}",
        "wires": wires,
        "dots": [point(d) for d in circuit.get("dots") or []],
        "arrows": [{"kind": a["kind"], "point": point(a["point"]), "sigcode": _text(a["sigcode"], vals),
                    **({"wireno": _text(a["wireno"], vals)} if "wireno" in a else {})} for a in circuit.get("arrows") or []],
        "symbols": symbols,
        "child_tags": [_text(t, vals) for t in circuit.get("child_tags") or []],
        "warnings": warnings,
    }
