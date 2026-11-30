"""Seed AutoCAD Electrical Access Databases (.mdb) via 64-bit Windows ODBC — PROJECT-SCOPED (v1.10).

Never touches the machine-wide AeData databases or the Autodesk Libs folders. For the project in --project-dir:
1. templates/catalog_master_seed.csv -> <project>/<wdp-name>_cat.mdb (project-specific catalog, copied from
   default_cat.mdb on first run; ACADE uses it before default_cat.mdb)
2. templates/verified_footprints_catalog.csv -> <project>/<wdp-name>_footprint_lookup.mdb (copied from AeData on first
   run; Autodesk Help "About the Footprint Lookup File": first file searched, in the .wdp folder)
3. Verifies Siemens S7-1500/S7-1200 module codes in ace_plc.mdb (read-only)

Every .mdb write is transactional: the target is copied to *.seeding.mdb, the SQL runs on the copy, and only a
fully successful run replaces the target (after a timestamped *.bak.mdb). Any error leaves the target untouched.

Geometry generated with ezdxf (black-box schematic symbols, panel footprints) is a PLACEHOLDER: it is only built
with --placeholder, carries the invisible attribute PLACEHOLDER=1 (Gatekeeper metric placeholder_blocks fails
on it), and is written to <project>/Libs_Custom/{iec-60617,panel/CUSTOM}, which is prepended to the .wdp
search paths (+[1] / +[3]). Review each block in AESYMBUILDER, delete the PLACEHOLDER attribute, and save.

Uses PowerShell System.Data.Odbc (zero external Python ODBC dependencies required).
"""

from __future__ import annotations

import argparse
import csv
import json
import shutil
import os
import subprocess
import time
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent.parent


def detect_aedata_dir() -> Path:
    """Auto-detect Acade 2027 AeData\\en-US path from OneDrive, Documents, or UserDataCache."""
    candidates = [
        Path.home() / "OneDrive" / "Documents" / "Acade 2027" / "AeData" / "en-US",
        Path(r"F:\OneDrive\Documents\Acade 2027\AeData\en-US"),
        Path.home() / "Documents" / "Acade 2027" / "AeData" / "en-US",
        Path(r"C:\Program Files\Autodesk\AutoCAD 2027\Acade\UserDataCache\My Documents\Acade 2027\AeData\en-US"),
    ]
    for p in candidates:
        if (p / "Catalogs" / "default_cat.mdb").exists():
            return p
    return candidates[0]


def detect_panel_libs_dir() -> Path:
    """Auto-detect ACADE Libs\\panel folder from registry or standard paths."""
    candidates = [
        Path(r"F:\Projects\CAD\Libraries\AutoCAD-Electrical\2027\Libs\panel"),
        Path(r"C:\Users\Public\Documents\Autodesk\Acade 2027\Libs\panel"),
    ]
    for p in candidates:
        if p.exists():
            return p
    return candidates[0]


def backup_mdb(mdb_path: Path) -> Path:
    """Create a timestamped backup next to the database (never overwritten)."""
    bak = mdb_path.with_name(f"{mdb_path.stem}.{time.strftime('%Y%m%d-%H%M%S')}.bak.mdb")
    shutil.copy2(mdb_path, bak)
    return bak


def transactional_mdb(target: Path, apply):
    """Run apply(work_copy) on a copy of target; replace target only if apply succeeds (rollback = drop the copy)."""
    work = target.with_name(f"{target.stem}.seeding.mdb")
    shutil.copy2(target, work)
    try:
        result = apply(work)
    except BaseException:
        work.unlink(missing_ok=True)
        raise
    backup_mdb(target)
    os.replace(work, target)
    return result


def ensure_project_copy(src: Path, dst: Path) -> Path:
    """Create a project-local copy of an ACADE database the first time; never modify the shared source."""
    if not dst.exists():
        if not src.exists():
            raise FileNotFoundError(f"Source database not found: {src}")
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
    return dst


def prepend_wdp_search_paths(wdp: Path, iec_dir: Path, panel_dir: Path) -> bool:
    """Put <project>/Libs_Custom first in the .wdp schematic (+[1]) and panel (+[3]) library search paths."""
    lines = wdp.read_text(encoding="utf-8", errors="replace").splitlines()
    changed = False
    for i, ln in enumerate(lines):
        for key, folder in (("+[1]", iec_dir), ("+[3]", panel_dir)):
            entry = folder.as_posix().rstrip("/") + "/"
            if ln.startswith(key) and not ln[len(key):].startswith(entry):
                lines[i] = key + entry + ";" + ln[len(key):]
                changed = True
    if changed:
        wdp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return changed

FAMILY_TO_TABLE = {
    "Q": "CB",
    "CB": "CB",
    "F": "FU",
    "K": "CR",
    "M": "MO",
    "G": "PS",
    "T": "XF",
    "Y": "SV",
    "W": "W0",
    "A": "PLCIO",
    "U": "DR",
    "S": "PB",
    "H": "LT",
    "X": "TRMS",
    "PE": "TRMS",
    "RE": "RE",
    "R": "RE",
}


def detect_iec_libs_dir() -> Path:
    """Auto-detect ACADE Libs\\iec-60617 folder."""
    candidates = [
        Path(r"F:\Projects\CAD\Libraries\AutoCAD-Electrical\2027\Libs\iec-60617"),
        Path(r"C:\Users\Public\Documents\Autodesk\Acade 2027\Libs\iec-60617"),
    ]
    for p in candidates:
        if p.exists():
            return p
    return candidates[0]


def _run_ps_odbc(ps_script: str) -> str:
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps_script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    )
    if proc.returncode != 0:
        raise RuntimeError((proc.stderr or proc.stdout or "ODBC PowerShell error").strip())
    return proc.stdout.strip()


def _sql_esc(val: str) -> str:
    return (val or "").replace("'", "''").strip()


def _sql_val(val: str) -> str:
    cleaned = _sql_esc(val)
    return f"'{cleaned}'" if cleaned else "NULL"


def seed_catalog_mdb(cat_mdb: Path, seed_csv: Path) -> dict[str, int]:
    """Upsert catalog_master_seed.csv rows into default_cat.mdb family tables and _PINLIST."""
    with seed_csv.open("r", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))

    rows_payload = []
    for row in rows:
        cat = (row.get("CAT", "") or "").strip()
        mfg = (row.get("MFG", "") or "").strip().upper()
        fam = (row.get("FAMILY", "") or "MISC_CAT").strip().upper()
        tbl = FAMILY_TO_TABLE.get(fam, "MISC_CAT")
        pinlist = (row.get("PINLIST", "") or "").strip()
        coilpins = (row.get("COILPINS", "") or "").strip()
        assy = (row.get("ASSYCODE", "") or "").strip()
        wdblknam = (row.get("WDBLKNAM", "") or "").strip()
        web = (row.get("WEB", "") or "").strip()
        desc = (row.get("DESCRIPTION", "") or "").strip()
        rating1 = (row.get("RATING1", "") or "").strip()
        rating2 = (row.get("RATING2", "") or "").strip()
        rating3 = (row.get("RATING3", "") or "").strip()
        rating4 = (row.get("RATING4", "") or "").strip()
        rating = " ".join(filter(None, [rating1, rating2, rating3])).strip()

        if not cat or not mfg:
            continue

        rows_payload.append({
            "tbl": tbl,
            "CATALOG": cat,
            "MANUFACTURER": mfg,
            "DESCRIPTION": desc,
            "RATING": rating,
            "RATING1": rating1,
            "RATING2": rating2,
            "RATING3": rating3,
            "RATING4": rating4,
            "USER1": rating1,
            "USER2": rating2,
            "USER3": rating3,
            "COILPINS": coilpins,
            "ASSEMBLYCODE": assy,
            "WDBLKNAM": wdblknam,
            "WEBLINK": web,
            "PINLIST": pinlist,
        })

    payload_json = json.dumps(rows_payload)
    ps = f"""
$ErrorActionPreference = 'Stop'
$conn = New-Object System.Data.Odbc.OdbcConnection("Driver={{Microsoft Access Driver (*.mdb, *.accdb)}};Dbq={cat_mdb};")
$conn.Open()
$colCache = @{{}}
$rows = '{payload_json.replace("'", "''")}' | ConvertFrom-Json
$count = 0
foreach ($r in $rows) {{
  $tbl = $r.tbl
  if (-not $colCache.ContainsKey($tbl)) {{
    $scCmd = $conn.CreateCommand()
    $scCmd.CommandText = "SELECT TOP 1 * FROM [$tbl]"
    $rdr = $scCmd.ExecuteReader()
    $colsFound = @()
    for ($i = 0; $i -lt $rdr.FieldCount; $i++) {{ $colsFound += $rdr.GetName($i).ToUpper() }}
    $rdr.Close()
    $colCache[$tbl] = $colsFound
  }}
  $avail = $colCache[$tbl]
  if ($avail.Count -eq 0) {{ continue }}
  $catEsc = $r.CATALOG.Replace("'", "''")
  $mfgEsc = $r.MANUFACTURER.Replace("'", "''")
  $del = $conn.CreateCommand()
  $del.CommandText = "DELETE FROM [$tbl] WHERE CATALOG='$catEsc' AND MANUFACTURER='$mfgEsc'"
  $null = $del.ExecuteNonQuery()

  $cols = @()
  $vals = @()
  foreach ($c in @('CATALOG','MANUFACTURER','DESCRIPTION','RATING','RATING1','RATING2','RATING3','RATING4','USER1','USER2','USER3','COILPINS','ASSEMBLYCODE','WDBLKNAM','WEBLINK')) {{
    if ($avail -contains $c) {{
      $cols += $c
      $v = [string]$r.$c
      if ([string]::IsNullOrEmpty($v)) {{ $vals += 'NULL' }} else {{ $vals += "'" + $v.Replace("'", "''") + "'" }}
    }}
  }}
  $ins = $conn.CreateCommand()
  $ins.CommandText = "INSERT INTO [$tbl] (" + ($cols -join ', ') + ") VALUES (" + ($vals -join ', ') + ")"
  $null = $ins.ExecuteNonQuery()
  $count++

  if (-not [string]::IsNullOrEmpty($r.PINLIST)) {{
    $delP = $conn.CreateCommand()
    $delP.CommandText = "DELETE FROM [_PINLIST] WHERE CATALOG='$catEsc' AND MANUFACTURER='$mfgEsc'"
    $null = $delP.ExecuteNonQuery()
    $assyV = if ([string]::IsNullOrEmpty($r.ASSEMBLYCODE)) {{ 'NULL' }} else {{ "'" + $r.ASSEMBLYCODE.Replace("'", "''") + "'" }}
    $coilV = if ([string]::IsNullOrEmpty($r.COILPINS)) {{ 'NULL' }} else {{ "'" + $r.COILPINS.Replace("'", "''") + "'" }}
    $pinV = "'" + $r.PINLIST.Replace("'", "''") + "'"
    $insP = $conn.CreateCommand()
    $insP.CommandText = "INSERT INTO [_PINLIST] (MANUFACTURER, CATALOG, ASSEMBLYCODE, COILPINS, PINLIST) VALUES ('$mfgEsc', '$catEsc', $assyV, $coilV, $pinV)"
    $null = $insP.ExecuteNonQuery()
    $count++
  }}
}}
$conn.Close()
Write-Output $count
"""
    applied = int(_run_ps_odbc(ps) or "0")
    return {"catalog_rows": len(rows), "sql_statements": applied}


def convert_dxf_to_dwg(dxf_path: Path, dwg_path: Path) -> Path:
    """Convert a DXF file to native AutoCAD .dwg using accoreconsole.exe."""
    accore = Path(r"C:\Program Files\Autodesk\AutoCAD 2027\accoreconsole.exe")
    if not accore.exists():
        raise FileNotFoundError(f"accoreconsole.exe not found: {accore}")
    scr = dxf_path.with_suffix(".scr")
    dwg_posix = dwg_path.as_posix()
    scr.write_text(f'(setvar "FILEDIA" 0)\n(setvar "EXPERT" 5)\n_.SAVEAS\n2018\n"{dwg_posix}"\n_QUIT _Y\n', encoding="ascii")
    proc = subprocess.run([str(accore), "/i", str(dxf_path), "/s", str(scr), "/l", "en-US"], capture_output=True, text=True, timeout=30)
    scr.unlink(missing_ok=True)
    if proc.returncode != 0 or not dwg_path.exists():
        raise RuntimeError(f"Failed converting {dxf_path.name} -> .dwg (rc={proc.returncode})")
    return dwg_path


def _build_panel_footprint_dwg_if_missing(panel_dir: Path, mfg: str, blknam: str, row: dict[str, str]) -> Path:
    """PLACEHOLDER footprint (outline + mounting from verified W/H/holes; terminal circles are schematic only).

    Carries PLACEHOLDER=1 so the Gatekeeper refuses release until the block is replaced by the manufacturer
    footprint (FLATSHOT/AESYMBUILDER). panel_dir must be the project's Libs_Custom/panel folder.
    """
    import ezdxf

    w_mm = float(row.get("W_MM", "0") or 0)
    h_mm = float(row.get("H_MM", "0") or 0)
    cat = _sql_esc(row.get("CAT", "").upper())
    mnt = (row.get("MOUNT_TYPE", "") or "DIN_TS35").strip().upper()
    hole_dx = float(row.get("HOLE_DX_MM", "0") or 0)
    hole_dy = float(row.get("HOLE_DY_MM", "0") or 0)
    hole_dia = float(row.get("HOLE_DIA_MM", "0") or 0)
    esc_w = float(row.get("ESCUTCHEON_W_MM", "0") or 0)
    esc_h = float(row.get("ESCUTCHEON_H_MM", "0") or 0)

    out_dir = panel_dir / "CUSTOM" / mfg
    out_dir.mkdir(parents=True, exist_ok=True)
    out_dwg = out_dir / f"{blknam}.dwg"
    old_dxf = out_dir / f"{blknam}.dxf"
    if old_dxf.exists():
        old_dxf.unlink()
    if out_dwg.exists():
        return out_dwg

    tmp_dxf = out_dir / f"{blknam}_tmp.dxf"
    doc = ezdxf.new("R2018", setup=True)
    doc.header["$INSUNITS"] = 4
    doc.header["$MEASUREMENT"] = 1
    msp = doc.modelspace()

    # 1. Outer body outline
    msp.add_lwpolyline([(0, 0), (w_mm, 0), (w_mm, h_mm), (0, h_mm), (0, 0)])
    # 2. Inner bezel / escutcheon collar
    bw = esc_w if esc_w > 0 else max(6.0, w_mm - 6.0)
    bh = esc_h if esc_h > 0 else max(10.0, h_mm * 0.56)
    bx0, by0 = (w_mm - bw) / 2.0, (h_mm - bh) / 2.0
    msp.add_lwpolyline([(bx0, by0), (bx0 + bw, by0), (bx0 + bw, by0 + bh), (bx0, by0 + bh), (bx0, by0)])
    # 3. Top & bottom terminal cavities + screw circles
    n_poles = max(2, min(6, int(round(w_mm / 18.0))))
    step_x = (w_mm - 8.0) / n_poles
    for i in range(n_poles):
        tx = 4.0 + (i + 0.5) * step_x
        msp.add_circle((tx, h_mm - 6.0), radius=2.4)
        msp.add_circle((tx, 6.0), radius=2.4)
    # 4. Mounting screw holes (Base-mounted) or 5. DIN rail latch tabs
    if mnt in ("BASE", "DOOR") and hole_dx > 0 and hole_dy > 0:
        r_h = max(1.5, hole_dia / 2.0)
        cx, cy = w_mm / 2.0, h_mm / 2.0
        for hx in (cx - hole_dx / 2.0, cx + hole_dx / 2.0):
            for hy in (cy - hole_dy / 2.0, cy + hole_dy / 2.0):
                msp.add_circle((hx, hy), radius=r_h)
    else:
        msp.add_lwpolyline([(w_mm / 2 - 6, h_mm), (w_mm / 2 + 6, h_mm), (w_mm / 2 + 6, h_mm + 4), (w_mm / 2 - 6, h_mm + 4), (w_mm / 2 - 6, h_mm)])
        msp.add_lwpolyline([(w_mm / 2 - 6, 0), (w_mm / 2 + 6, 0), (w_mm / 2 + 6, -4), (w_mm / 2 - 6, -4), (w_mm / 2 - 6, 0)])

    msp.add_attdef("P_TAG1", insert=(2.0, h_mm - 5.0), text="", height=3.0)
    msp.add_attdef("MFG", insert=(2.0, 2.0), text=mfg, height=2.0, dxfattribs={"flags": 1})
    msp.add_attdef("CAT", insert=(2.0, 5.0), text=cat, height=2.0, dxfattribs={"flags": 1})
    msp.add_attdef("LOC", insert=(2.0, 8.0), text="+MAIN_PNL", height=2.0, dxfattribs={"flags": 1})
    msp.add_attdef("ASSYCODE", insert=(2.0, 11.0), text="", height=2.0, dxfattribs={"flags": 1})
    msp.add_attdef("PLACEHOLDER", insert=(2.0, 14.0), text="1", height=2.0, dxfattribs={"flags": 1})
    doc.saveas(tmp_dxf)
    convert_dxf_to_dwg(tmp_dxf, out_dwg)
    tmp_dxf.unlink(missing_ok=True)
    return out_dwg


def seed_footprint_mdb(fp_mdb: Path, fp_csv: Path, panel_dir: Path, placeholder: bool = False) -> dict[str, object]:
    """Upsert verified_footprints_catalog.csv rows into footprint_lookup.mdb.

    A footprint .dwg must already exist in panel_dir/CUSTOM/<MFG>/; otherwise it is reported as missing
    (fail-closed) unless placeholder=True, which builds a PLACEHOLDER block there.
    """
    with fp_csv.open("r", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))

    statements: list[str] = []
    missing_dwg: list[str] = []
    placeholders: list[str] = []
    for row in rows:
        mfg = _sql_esc(row.get("MFG", "").upper())
        cat = _sql_esc(row.get("CAT", "").upper())
        w = float(row.get("W_MM", "0") or 0)
        h = float(row.get("H_MM", "0") or 0)
        mnt = row.get("MOUNT_TYPE", "").strip()
        if not mfg or not cat:
            continue
        blknam = _sql_esc(f"PNL_{mfg.replace(' ', '_')}_{cat}".replace("-", "_"))
        if not (panel_dir / "CUSTOM" / mfg / f"{blknam}.dwg").exists():
            if not placeholder:
                missing_dwg.append(f"CUSTOM/{mfg}/{blknam}.dwg")
                continue
            _build_panel_footprint_dwg_if_missing(panel_dir, mfg, blknam, row)
            placeholders.append(f"CUSTOM/{mfg}/{blknam}.dwg")
        rel_blk = _sql_esc(f"CUSTOM/{mfg}/{blknam}")
        desc = _sql_esc(f"{w}x{h}mm {mnt}")
        statements.append(f"DELETE FROM [{mfg}] WHERE CATALOG='{cat}'")
        statements.append(
            f"INSERT INTO [{mfg}] (CATALOG, ASSEMBLYCODE, BLKNAM, DESCRIPTION) "
            f"VALUES ({_sql_val(cat)}, NULL, {_sql_val(rel_blk)}, {_sql_val(desc)})"
        )

    payload_json = json.dumps(statements)
    ps = f"""
$ErrorActionPreference = 'Stop'
$conn = New-Object System.Data.Odbc.OdbcConnection("Driver={{Microsoft Access Driver (*.mdb, *.accdb)}};Dbq={fp_mdb};")
$conn.Open()
$stmts = ConvertFrom-Json '{payload_json.replace("'", "''")}'
$applied = 0
foreach ($sql in $stmts) {{
    $cmd = $conn.CreateCommand()
    $cmd.CommandText = $sql
    $null = $cmd.ExecuteNonQuery()
    $applied++
}}
$conn.Close()
Write-Output $applied
"""
    applied = int(_run_ps_odbc(ps) or "0") if statements else 0
    return {"footprint_rows": len(rows), "sql_statements": applied, "missing_dwg": missing_dwg, "placeholders": placeholders}


def verify_plc_codes(plc_mdb: Path, plc_csv: Path) -> dict[str, list[str]]:
    """Verify all CODE values in plc_io_import_template.csv exist in ace_plc.mdb."""
    with plc_csv.open("r", encoding="utf-8-sig", newline="") as f:
        codes = sorted({(r.get("CODE") or "").strip() for r in csv.DictReader(f) if (r.get("CODE") or "").strip()})

    codes_json = json.dumps(codes)
    ps = f"""
$ErrorActionPreference = 'Stop'
$conn = New-Object System.Data.Odbc.OdbcConnection("Driver={{Microsoft Access Driver (*.mdb, *.accdb)}};Dbq={plc_mdb};ReadOnly=1;")
$conn.Open()
$tbls = $conn.GetSchema("Tables") | Where-Object {{ $_.TABLE_TYPE -eq "TABLE" -and $_.TABLE_NAME -like "Siemens_SIMATIC_S7-*" -and $_.TABLE_NAME -notlike "*_Data" }} | Select-Object -ExpandProperty TABLE_NAME
$codes = ConvertFrom-Json '{codes_json}'
$missing = @()
$found = @()
foreach ($c in $codes) {{
    $ok = $false
    foreach ($t in $tbls) {{
        $cmd = $conn.CreateCommand()
        $cmd.CommandText = "SELECT TOP 1 CODE FROM [$t] WHERE CODE='$c'"
        $r = $cmd.ExecuteReader()
        if ($r.Read()) {{ $ok = $true }}
        $r.Close()
        if ($ok) {{ break }}
    }}
    if ($ok) {{ $found += $c }} else {{ $missing += $c }}
}}
$conn.Close()
@{{ found = $found; missing = $missing }} | ConvertTo-Json -Compress
"""
    res = json.loads(_run_ps_odbc(ps))
    return {"found": res.get("found", []), "missing": res.get("missing", [])}


def build_custom_iec_schematic_symbols(iec_dir: Path) -> list[str]:
    """PLACEHOLDER black-box symbols (VG1_PSU_24V, VU1_VFD_3P, VA4_NET_BOX, VK1_SAFE) into <project>/Libs_Custom/iec-60617.

    Existing blocks are never overwritten (a reviewed AESYMBUILDER version wins). New ones carry PLACEHOLDER=1.
    """
    import ezdxf

    iec_dir.mkdir(parents=True, exist_ok=True)

    specs = [
        {
            "name": "VG1_PSU_24V",
            "w": 42.0,
            "h": 46.0,
            "family": "G",
            "tag_def": "-G1",
            "desc1": "POWER SUPPLY 24VDC",
            "mfg": "SIEMENS",
            "cat": "6EP1334-2BA20",
            "top": [("01", "L1", 8.0), ("02", "N", 21.0), ("03", "PE", 34.0)],
            "bot": [("04", "+24V", 12.0), ("05", "0V", 30.0)],
            "right": [],
        },
        {
            "name": "VU1_VFD_3P",
            "w": 52.0,
            "h": 64.0,
            "family": "U",
            "tag_def": "-U1",
            "desc1": "VFD INVERTER 3AC",
            "mfg": "SIEMENS",
            "cat": "6SL3210-1KE18-8UF2",
            "top": [("01", "L1", 11.0), ("02", "L2", 26.0), ("03", "L3", 41.0)],
            "bot": [("04", "U", 8.0), ("05", "V", 20.0), ("06", "W", 32.0), ("07", "PE", 44.0)],
            "right": [("08", "DI0", 46.0), ("09", "STO+", 32.0), ("10", "STO-", 18.0)],
        },
        {
            "name": "VA4_NET_BOX",
            "w": 44.0,
            "h": 46.0,
            "family": "A",
            "tag_def": "-A3",
            "desc1": "PROFINET / HMI MODULE",
            "mfg": "SIEMENS",
            "cat": "6GK5008-0BA10-1AB2",
            "top": [("01", "+24V", 14.0), ("02", "0V", 30.0)],
            "bot": [("03", "PE", 22.0)],
            "right": [("04", "PN_P1", 30.0), ("05", "PN_P2", 16.0)],
        },
        {
            "name": "VK1_SAFE",
            "w": 56.0,
            "h": 50.0,
            "family": "K",
            "tag_def": "-K_SAF1",
            "desc1": "SIRIUS 3SK1 SAFETY RELAY",
            "mfg": "SIEMENS",
            "cat": "3SK1111-1AB30",
            "top": [("01", "A1", 8.0), ("02", "S12", 20.0), ("03", "S22", 34.0), ("04", "13", 48.0)],
            "bot": [("05", "A2", 8.0), ("06", "S11", 20.0), ("07", "S21", 34.0), ("08", "14", 48.0)],
            "right": [("09", "Y1", 34.0), ("10", "Y2", 18.0)],
        },
    ]

    built: list[str] = []
    for sp in specs:
        out_dwg = iec_dir / f"{sp['name']}.dwg"
        if out_dwg.exists():
            continue
        tmp_dxf = iec_dir / f"{sp['name']}_tmp.dxf"
        doc = ezdxf.new("R2018", setup=True)
        doc.header["$INSUNITS"] = 4
        doc.header["$MEASUREMENT"] = 1
        if "VN_ARIAL" not in doc.styles:
            doc.styles.add("VN_ARIAL", font="arial.ttf", dxfattribs={"width": 0.82})
        for lname, col in (("SYMS", 7), ("TAGS", 3), ("DESC", 7), ("TERMS", 7)):
            if lname not in doc.layers:
                doc.layers.add(lname, color=col)
        msp = doc.modelspace()
        w, h = sp["w"], sp["h"]
        msp.add_lwpolyline([(0, 0), (w, 0), (w, h), (0, h), (0, 0)], dxfattribs={"layer": "SYMS"})
        msp.add_lwpolyline([(2, 2), (w - 2, 2), (w - 2, h - 2), (2, h - 2), (2, 2)], dxfattribs={"layer": "SYMS"})

        core = [
            ("TAG1", (4.0, h + 3.0), sp["tag_def"], 2.8, 0),
            ("DESC1", (4.0, h / 2.0 + 4.0), sp["desc1"], 1.9, 0),
            ("DESC2", (4.0, h / 2.0), "", 1.8, 0),
            ("DESC3", (4.0, h / 2.0 - 4.0), "", 1.8, 0),
            ("MFG", (4.0, 4.0), sp["mfg"], 1.6, 1),
            ("CAT", (4.0, 7.0), sp["cat"], 1.6, 1),
            ("ASSYCODE", (4.0, 10.0), "", 1.5, 1),
            ("LOC", (w - 18.0, h + 3.0), "+MAIN_PNL", 1.8, 0),
            ("INST", (w - 18.0, h + 6.5), "=PLC1", 1.8, 0),
            ("FAMILY", (4.0, 13.0), sp["family"], 1.5, 1),
            ("XREF", (4.0, -5.0), "", 1.7, 0),
            ("RATING1", (4.0, h / 2.0 - 8.0), "", 1.6, 0),
            ("PLACEHOLDER", (4.0, 16.0), "1", 1.5, 1),
        ]
        for tag, pos, val, ht, flg in core:
            msp.add_attdef(tag, insert=pos, text=val, height=ht, dxfattribs={"layer": "TAGS", "style": "VN_ARIAL", "flags": flg})

        for idx, tlbl, x in sp["top"]:
            msp.add_line((x, h), (x, h + 5.0), dxfattribs={"layer": "SYMS"})
            msp.add_attdef(f"X2TERM{idx}", insert=(x, h + 5.0), text="", height=1.0, dxfattribs={"layer": "SYMS", "flags": 1})
            msp.add_attdef(f"TERM{idx}", insert=(x - 2.5, h - 5.0), text=tlbl, height=1.7, dxfattribs={"layer": "TERMS", "style": "VN_ARIAL"})

        for idx, tlbl, x in sp["bot"]:
            msp.add_line((x, 0.0), (x, -5.0), dxfattribs={"layer": "SYMS"})
            msp.add_attdef(f"X8TERM{idx}", insert=(x, -5.0), text="", height=1.0, dxfattribs={"layer": "SYMS", "flags": 1})
            msp.add_attdef(f"TERM{idx}", insert=(x - 2.5, 3.2), text=tlbl, height=1.7, dxfattribs={"layer": "TERMS", "style": "VN_ARIAL"})

        for idx, tlbl, y in sp["right"]:
            msp.add_line((w, y), (w + 5.0, y), dxfattribs={"layer": "SYMS"})
            msp.add_attdef(f"X1TERM{idx}", insert=(w + 5.0, y), text="", height=1.0, dxfattribs={"layer": "SYMS", "flags": 1})
            msp.add_attdef(f"TERM{idx}", insert=(w - 13.0, y - 1.0), text=tlbl, height=1.7, dxfattribs={"layer": "TERMS", "style": "VN_ARIAL"})

        doc.saveas(tmp_dxf)
        convert_dxf_to_dwg(tmp_dxf, out_dwg)
        tmp_dxf.unlink(missing_ok=True)
        built.append(out_dwg.name)
    return built


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed project-scoped ACADE databases (.mdb) from skill templates")
    parser.add_argument("--project-dir", type=Path, required=True, help="Project folder containing the .wdp")
    parser.add_argument("--aedata", type=Path, default=detect_aedata_dir(), help="AeData\\en-US folder (read-only source)")
    parser.add_argument("--placeholder", action="store_true", help="Build PLACEHOLDER symbols/footprints for missing blocks")
    args = parser.parse_args()

    pdir = args.project_dir.resolve()
    wdps = sorted(pdir.glob("*.wdp"))
    if len(wdps) != 1:
        raise SystemExit(f"FAIL-CLOSED: expected exactly one .wdp in {pdir}, found {len(wdps)}")
    wdp = wdps[0]
    libs_custom = pdir / "Libs_Custom"
    iec_dir, panel_dir = libs_custom / "iec-60617", libs_custom / "panel"
    panel_dir.joinpath("CUSTOM").mkdir(parents=True, exist_ok=True)
    iec_dir.mkdir(parents=True, exist_ok=True)

    cat_mdb = ensure_project_copy(args.aedata / "Catalogs" / "default_cat.mdb", pdir / f"{wdp.stem}_cat.mdb")
    fp_mdb = ensure_project_copy(args.aedata / "Catalogs" / "footprint_lookup.mdb", pdir / f"{wdp.stem}_footprint_lookup.mdb")
    plc_mdb = args.aedata / "Plc" / "ace_plc.mdb"

    cat_res = transactional_mdb(cat_mdb, lambda work: seed_catalog_mdb(work, SKILL_DIR / "templates" / "catalog_master_seed.csv"))
    fp_res = transactional_mdb(
        fp_mdb,
        lambda work: seed_footprint_mdb(work, SKILL_DIR / "templates" / "verified_footprints_catalog.csv", panel_dir, args.placeholder),
    )
    sym_res = build_custom_iec_schematic_symbols(iec_dir) if args.placeholder else []
    wdp_changed = prepend_wdp_search_paths(wdp, iec_dir, panel_dir)
    plc_res = verify_plc_codes(plc_mdb, SKILL_DIR / "templates" / "plc_io_import_template.csv")

    print(json.dumps({
        "project_catalog": str(cat_mdb), "catalog": cat_res,
        "project_footprint_lookup": str(fp_mdb), "footprint": fp_res,
        "placeholder_symbols": sym_res, "wdp_search_paths_updated": wdp_changed, "plc": plc_res,
    }, indent=2))
    errors = []
    if plc_res["missing"]:
        errors.append(f"Missing PLC codes in ace_plc.mdb: {plc_res['missing']}")
    if fp_res["missing_dwg"]:
        errors.append(f"Footprint .dwg missing in {panel_dir} (place the manufacturer block or rerun with --placeholder): {fp_res['missing_dwg']}")
    if errors:
        raise SystemExit("FAIL-CLOSED: " + " | ".join(errors))


if __name__ == "__main__":
    main()
