"""Select motor-feeder devices from the skill's own data (catalog_master_seed.csv + electrical-calculations.md).

Used by the MCP tool `acade_select_devices` and runnable as a CLI. It never invents a part: if nothing in the
catalog fits, it says so and the agent must add a verified catalog row (Guardrail 8).

Rules (references/electrical-calculations.md §3, §5):
- DOL: MPCB thermal setting range must contain motor In (Ir_min <= In <= Ir_max); contactor AC-3 rating >= In and >= P.
- VFD: VFD rated output current >= motor In (and kW >= P); upstream protection rated >= 1.25 x VFD rated current
  (catalog has no VFD input current, so the VFD rated current is used as a stated proxy).
- Cable: Iz = Iz0(table) x k_corr >= protective device setting (Ir_max of the MPCB, or the upstream rating), then
  bump one size at a time until the 3-phase voltage drop <= 5 % (when length_m is given).

CLI:  python select_devices.py --motor-cat 1LE1001-1BB22 --starter DOL --length-m 40
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import re
from pathlib import Path
from typing import Any

SKILL_DIR = Path(__file__).resolve().parent.parent
CATALOG_CSV = SKILL_DIR / "templates" / "catalog_master_seed.csv"
CALC_MD = SKILL_DIR / "references" / "electrical-calculations.md"
VDROP_LIMIT_PCT = 5.0


def _amps(val: str) -> float | None:
    m = re.search(r"(\d+(?:\.\d+)?)\s*A\b", val or "", re.I)
    return float(m.group(1)) if m else None


def _kw(val: str) -> float | None:
    m = re.search(r"(\d+(?:\.\d+)?)\s*kW\b", val or "", re.I)
    return float(m.group(1)) if m else None


def load_catalog(path: Path = CATALOG_CSV) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        return [{k: (v or "").strip() for k, v in r.items()} for r in csv.DictReader(f)]


def load_cable_table(path: Path = CALC_MD) -> list[dict[str, float]]:
    """Parse the copper cable ampacity table (§3.A) from electrical-calculations.md: section, Iz0 PVC, Iz0 XLPE."""
    rows = []
    pat = re.compile(r"^\|\s*`(\d+(?:\.\d+)?)`\s*\|\s*~\s*(\d+)\s*A\s*\|\s*~\s*(\d+)\s*A\s*\|")
    for line in path.read_text(encoding="utf-8").splitlines():
        m = pat.match(line)
        if m:
            rows.append({"mm2": float(m.group(1)), "PVC": float(m.group(2)), "XLPE": float(m.group(3))})
    if not rows:
        raise ValueError(f"Cable ampacity table not found in {path}")
    return sorted(rows, key=lambda r: r["mm2"])


def _part(r: dict[str, str]) -> dict[str, Any]:
    return {"mfg": r["MFG"], "cat": r["CAT"], "description": r["DESCRIPTION"], "verified": r.get("VERIFIED", "Y") != "N"}


def estimate_in(power_kw: float, voltage: float, cos_phi: float, efficiency: float) -> float:
    return power_kw * 1000.0 / (math.sqrt(3) * voltage * cos_phi * efficiency)


def pick_mpcb(catalog: list[dict[str, str]], i_n: float) -> tuple[dict[str, str] | None, list[dict[str, str]]]:
    hits = []
    for r in catalog:
        rng = r.get("IR_RANGE_A", "")
        if r.get("WDBLKNAM", "").upper().startswith("VMS") and "-" in rng:
            lo, hi = (float(v) for v in rng.split("-", 1))
            if lo <= i_n <= hi:
                hits.append((hi - lo, r))
    hits.sort(key=lambda t: t[0])
    return (hits[0][1] if hits else None), [r for _, r in hits[1:]]


def pick_contactor(catalog: list[dict[str, str]], i_n: float, power_kw: float | None) -> dict[str, str] | None:
    best = None
    for r in catalog:
        if r.get("FAMILY") != "K" or r.get("WDBLKNAM", "").upper() != "VCR1":
            continue
        amps, kw = _amps(r.get("RATING2", "")), _kw(r.get("RATING1", ""))
        if amps is None or amps < i_n or (power_kw and kw is not None and kw < power_kw):
            continue
        if best is None or amps < (_amps(best["RATING2"]) or 1e9):
            best = r
    return best


def pick_vfd(catalog: list[dict[str, str]], i_n: float, power_kw: float | None) -> dict[str, str] | None:
    best = None
    for r in catalog:
        if r.get("FAMILY") != "U":
            continue
        amps, kw = _amps(r.get("RATING2", "")), _kw(r.get("RATING1", ""))
        if amps is None or amps < i_n or (power_kw and kw is not None and kw < power_kw):
            continue
        if best is None or amps < (_amps(best["RATING2"]) or 1e9):
            best = r
    return best


def pick_protection_at_least(catalog: list[dict[str, str]], amps_min: float) -> dict[str, str] | None:
    """Smallest 3- or 4-pole MPCB (by Ir_max) or MCB/MCCB (by RATING2) whose rating is >= amps_min."""
    best, best_a = None, 1e9
    for r in catalog:
        if r.get("FAMILY") != "Q" or r.get("RATING3", "").upper() not in ("3P", "4P"):
            continue
        rng = r.get("IR_RANGE_A", "")
        a = float(rng.split("-", 1)[1]) if "-" in rng else _amps(r.get("RATING2", ""))
        if a is not None and amps_min <= a < best_a:
            best, best_a = r, a
    return best


def voltage_drop_pct(i_b: float, length_m: float, mm2: float, voltage: float, cos_phi: float) -> float:
    r_ohm_km, x_ohm_km = 22.5 / mm2, 0.08
    sin_phi = math.sqrt(max(0.0, 1 - cos_phi**2))
    return math.sqrt(3) * i_b * (length_m / 1000.0) * (r_ohm_km * cos_phi + x_ohm_km * sin_phi) / voltage * 100.0


def pick_cable(table: list[dict[str, float]], i_required: float, insulation: str, k_corr: float,
               i_b: float, length_m: float | None, voltage: float, cos_phi: float) -> dict[str, Any]:
    for row in table:
        iz = row[insulation] * k_corr
        if iz < i_required:
            continue
        vd = voltage_drop_pct(i_b, length_m, row["mm2"], voltage, cos_phi) if length_m else None
        if vd is not None and vd > VDROP_LIMIT_PCT:
            continue
        return {"mm2": row["mm2"], "insulation": insulation, "Iz_A": round(iz, 1), "voltage_drop_pct": round(vd, 2) if vd is not None else None}
    raise ValueError(f"No cable in the table carries {i_required:.1f} A (k={k_corr}) within {VDROP_LIMIT_PCT}% drop; use parallel cables or busway.")


def select_motor_feeder(motor_cat: str | None = None, power_kw: float | None = None, in_a: float | None = None,
                        starter: str = "DOL", insulation: str = "PVC", k_corr: float = 0.8, length_m: float | None = None,
                        voltage: float = 400.0, cos_phi: float = 0.85, efficiency: float = 0.88,
                        catalog: list[dict[str, str]] | None = None, cable_table: list[dict[str, float]] | None = None) -> dict[str, Any]:
    catalog = catalog if catalog is not None else load_catalog()
    cable_table = cable_table if cable_table is not None else load_cable_table()
    starter, insulation = starter.upper(), insulation.upper()
    notes: list[str] = []
    errors: list[str] = []
    motor = None
    if motor_cat:
        motor = next((r for r in catalog if r["CAT"].upper() == motor_cat.upper()), None)
        if motor is None:
            raise ValueError(f"Motor '{motor_cat}' not in catalog_master_seed.csv")
        in_a = in_a or _amps(motor.get("RATING2", ""))
        power_kw = power_kw or _kw(motor.get("RATING1", ""))
        cos_phi = float(motor.get("RATING4") or cos_phi)
    if in_a is None:
        if power_kw is None:
            raise ValueError("Give motor_cat, in_a or power_kw.")
        in_a = estimate_in(power_kw, voltage, cos_phi, efficiency)
        notes.append(f"In estimated from {power_kw} kW at {voltage:g} V, cos phi {cos_phi}, eff {efficiency}: replace with nameplate value.")
    res: dict[str, Any] = {"starter": starter, "motor": _part(motor) if motor else None, "In_A": round(in_a, 2), "power_kW": power_kw}

    if starter == "DOL":
        mpcb, alts = pick_mpcb(catalog, in_a)
        cont = pick_contactor(catalog, in_a, power_kw)
        res["mpcb"] = _part(mpcb) | {"setting_range_A": mpcb["IR_RANGE_A"], "set_Ir_A": round(in_a, 2)} if mpcb else None
        res["mpcb_alternatives"] = [_part(r) | {"setting_range_A": r["IR_RANGE_A"]} for r in alts]
        res["contactor"] = _part(cont) if cont else None
        if not mpcb:
            errors.append(f"No catalog MPCB has a setting range containing {in_a:.2f} A: add a verified row with IR_RANGE_A.")
        if not cont:
            errors.append(f"No catalog contactor (VCR1, AC-3) rated >= {in_a:.2f} A / {power_kw} kW.")
        i_protect = float(mpcb["IR_RANGE_A"].split("-")[1]) if mpcb else in_a
    elif starter == "VFD":
        vfd = pick_vfd(catalog, in_a, power_kw)
        res["vfd"] = _part(vfd) if vfd else None
        if not vfd:
            errors.append(f"No catalog VFD rated >= {in_a:.2f} A / {power_kw} kW.")
            i_protect = in_a
        else:
            i_vfd = _amps(vfd["RATING2"]) or in_a
            need = 1.25 * i_vfd
            prot = pick_protection_at_least(catalog, need)
            res["input_protection"] = _part(prot) if prot else None
            notes.append(f"Input protection sized >= 1.25 x VFD rated current ({need:.1f} A); confirm against the VFD datasheet input current.")
            if not prot:
                errors.append(f"No catalog 3-phase protective device rated >= {need:.1f} A.")
                i_protect = need
            else:
                # The cable must suit the device actually chosen, not the smaller calculated minimum.
                rng = prot.get("IR_RANGE_A", "")
                i_protect = float(rng.split("-", 1)[1]) if "-" in rng else (_amps(prot.get("RATING2", "")) or need)
    else:
        raise ValueError("starter must be DOL or VFD")

    try:
        res["motor_cable"] = pick_cable(cable_table, i_protect, insulation, k_corr, in_a, length_m, voltage, cos_phi)
        res["motor_cable"]["sized_for_A"] = round(i_protect, 2)
    except ValueError as exc:
        res["motor_cable"] = None
        errors.append(str(exc))
    if starter == "VFD" and length_m and length_m >= 30:
        notes.append("Motor cable >= 30 m: add output reactor / dV/dt filter (electrical-calculations.md).")
    unverified = [p["cat"] for p in (res.get("mpcb"), res.get("contactor"), res.get("vfd"), res.get("input_protection")) if p and not p["verified"]]
    if unverified:
        notes.append(f"Unverified catalog rows used: {unverified}")
    res["notes"] = notes
    res["errors"] = errors
    res["ok"] = not errors
    return res


def main() -> None:
    ap = argparse.ArgumentParser(description="Select motor feeder devices from the skill catalog")
    ap.add_argument("--motor-cat")
    ap.add_argument("--power-kw", type=float)
    ap.add_argument("--in-a", type=float)
    ap.add_argument("--starter", default="DOL", choices=["DOL", "VFD"])
    ap.add_argument("--insulation", default="PVC", choices=["PVC", "XLPE"])
    ap.add_argument("--k-corr", type=float, default=0.8)
    ap.add_argument("--length-m", type=float)
    a = ap.parse_args()
    res = select_motor_feeder(a.motor_cat, a.power_kw, a.in_a, a.starter, a.insulation, a.k_corr, a.length_m)
    print(json.dumps(res, indent=2, ensure_ascii=False))
    raise SystemExit(0 if res["ok"] else 1)


if __name__ == "__main__":
    main()
