"""Global Zero-Dependency Stdio MCP Server for Direct Autodesk AutoCAD .NET Add-in Automation via Named Pipe.

Runs in the user's Windows Desktop session when spawned by Antigravity Language Server via mcp_config.json.
Communicates exclusively over Named Pipe (\\\\.\\pipe\\agy-autocad-direct) with Agy.AutoCadBridge (.NET 10 in-process Add-in):
- autocad_status: Inspect running AutoCAD, open documents, active layout, DBMOD, and $INSUNITS.
- autocad_open_or_new: Open a .dwg/.dxf or create a new 1:1 mm drawing with VN_ARIAL inside a Transaction.
- autocad_draw_entities: Draw line, circle, arc, lwpolyline, text, mtext, hatch, insert_block (with Attributes),
  table, dim_aligned, dim_linear, dim_diameter directly into ModelSpace or PaperSpace inside an atomic .NET Transaction.
- autocad_run_command: Send AutoCAD commands or AutoLISP directly in-process + auto-save.
- autocad_reload_file: Reload a .dwg/.dxf tab safely (protects unsaved manual edits when DBMOD != 0).
- autocad_audit_and_inspect: Audit active document in-process for hardcoded Dim TextOverride, bounding-box overlaps,
  out-of-frame Paper Space entities, CMDACTIVE, and LASTPROMPT.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

from pipe_client import launch_on_desktop, pipe_available, pipe_call
import acade_layout
import acade_circuits
import acade_db

SERVER_INFO = {"name": "autocad-direct", "version": "3.1.0"}
PROTOCOL_VERSION = "2024-11-05"
PIPE_NAME = "agy-autocad-direct"

# <config>/mcp_servers/autocad_mcp_server.py -> <config>/skills/autocad-electrical (override with ACADE_SKILL_ROOT)
SKILL_ROOT = acade_layout.SKILL_ROOT
acade_standard = acade_layout.acade_standard
STANDARD = acade_layout.STANDARD
WIRE_LAYER_FILTER = ",".join(STANDARD["layers"]["wire_patterns"])
_odbc_query_mdb = acade_db.query
TEMPLATE_DWT = SKILL_ROOT / "templates" / "TEMPLATE_IEC_A3.dwt"
TEMPLATE_PANEL_DWT = SKILL_ROOT / "templates" / "TEMPLATE_PANEL_LAYOUT_A3.dwt"
TEMPLATE_WDP = SKILL_ROOT / "templates" / "TEMPLATE_PROJECT.wdp"
DEFAULT_WDI = SKILL_ROOT / "templates" / "default_plc_io.wdi"
DEFAULT_RGF = SKILL_ROOT / "templates" / "project_master_reports.rgf"
AUDIT_SCRIPT = SKILL_ROOT / "scripts" / "acade_electrical_audit.py"
SEED_SCRIPT = SKILL_ROOT / "scripts" / "seed_acade_databases.py"

MFG_ALIASES = {
    "PHOENIX": "PHOENIX CONTACT",
    "PHOENIX_CONTACT": "PHOENIX CONTACT",
    "SCHNEIDER": "SCHNEIDER ELECTRIC",
    "TELEMECANIQUE": "SCHNEIDER ELECTRIC",
    "ALLEN-BRADLEY": "AB",
    "ALLEN BRADLEY": "AB",
}


def _normalize_mfg(mfg: str) -> str:
    m = (mfg or "SIEMENS").strip().upper()
    return MFG_ALIASES.get(m, m)


def _parse_wdp_metadata(wdp_path: Path) -> tuple[dict[str, str], list[str]]:
    """Parse *[1]..*[10] descriptions and ordered .dwg sheet basenames from a .wdp file."""
    descs: dict[str, str] = {}
    sheets: list[str] = []
    if not wdp_path.exists():
        return descs, sheets
    for raw in wdp_path.read_text(encoding="utf-8", errors="replace").splitlines():
        ln = raw.strip()
        if not ln:
            continue
        if ln.startswith("*[") and "]" in ln:
            idx_s, val = ln[2:].split("]", 1)
            if idx_s.isdigit():
                descs[f"LINE{idx_s}"] = val.strip()
        elif not ln.startswith(("*", "+", "?", "=")) and ln.lower().endswith(".dwg"):
            sheets.append(Path(ln).name)
    return descs, sheets


# .wdp project description lines *[1]..*[10], in order
TITLEBLOCK_FIELDS = (
    "PROJECT_NAME", "CLIENT_NAME", "PANEL_NAME", "VOLTAGE_RATING", "DESIGNED_BY",
    "CHECKED_BY", "APPROVED_BY", "REVISION", "MATERIAL_FINISH", "GENERAL_TOLERANCE",
)


def _titleblock_value(descs: dict[str, str], idx: int) -> str:
    """Project value, or '' if it is missing or still the template placeholder. People and ratings are never made up."""
    val = str(descs.get(f"LINE{idx}") or "").strip()
    return "" if val.upper() == TITLEBLOCK_FIELDS[idx - 1] else val


def _titleblock_warnings(descs: dict[str, str]) -> list[str]:
    missing = [f for idx, f in enumerate(TITLEBLOCK_FIELDS, start=1) if not _titleblock_value(descs, idx)]
    return [f"Title block fields missing from the .wdp (nothing was made up): {', '.join(missing)}."] if missing else []


def _build_titleblock_attr_map(
    descs: dict[str, str],
    dwg_path: Path,
    sheet_no: str,
    sheet_total: int,
    sub: str = "SCH",
) -> dict[str, str]:
    import datetime as _dt

    sh_str = sheet_no
    tot_str = f"{max(1, sheet_total):02d}"
    now = _dt.datetime.now()
    project = {field: _titleblock_value(descs, idx) for idx, field in enumerate(TITLEBLOCK_FIELDS, start=1)}
    return {
        **project,
        "PROJECT_NAME": project["PROJECT_NAME"] or dwg_path.parent.name,
        "DWG_NO": dwg_path.stem,
        "SHEET": sh_str,
        "SHEET_NO": sh_str,
        "SHEET_TOTAL": tot_str,
        "SUBSECTION_NO": sub[:8],
        "DATE": now.strftime("%Y-%m-%d"),
        "TIME": now.strftime("%H:%M"),
        "FILE_PATH": dwg_path.name,
    }


def _lisp_sync_wdm_and_titleblock(sh_str: str, tb_attrs: dict[str, str]) -> str:
    """Deterministic AutoLISP updater for WD_M.SHEET and TITLE_BLOCK_A3_BILINGUAL (in ModelSpace or PaperSpace)."""
    pairs = " ".join(f'(cons {_lisp_str(k.upper())} {_lisp_str(v)})' for k, v in tb_attrs.items())
    return (
        f'(setq _tbmap (list {pairs})) '
        f'(if (setq _wmss (ssget "X" \'((0 . "INSERT") (2 . "WD_M")))) '
        f'(progn (setq _wi 0) (while (< _wi (sslength _wmss)) '
        f'(setq _we (ssname _wmss _wi) _wn (entnext _we)) '
        f'(while (and _wn (= (cdr (assoc 0 (entget _wn))) "ATTRIB")) '
        f'(setq _wd (entget _wn)) '
        f'(if (= (strcase (cdr (assoc 2 _wd))) "SHEET") '
        f'(entmod (subst (cons 1 {_lisp_str(sh_str)}) (assoc 1 _wd) _wd))) '
        f'(setq _wn (entnext _wn))) (entupd _we) (setq _wi (1+ _wi))))) '
        f'(if (setq _tbss (ssget "X" \'((0 . "INSERT") (2 . "TITLE_BLOCK_A3_BILINGUAL")))) '
        f'(progn (setq _ti 0) (while (< _ti (sslength _tbss)) '
        f'(setq _te (ssname _tbss _ti) _tn (entnext _te)) '
        f'(while (and _tn (= (cdr (assoc 0 (entget _tn))) "ATTRIB")) '
        f'(setq _td (entget _tn) _tk (strcase (cdr (assoc 2 _td))) _tv (cdr (assoc _tk _tbmap))) '
        f'(if _tv (entmod (subst (cons 1 _tv) (assoc 1 _td) _td))) '
        f'(setq _tn (entnext _tn))) (entupd _te) (setq _ti (1+ _ti)))))'
    )


def _lisp_acade_load() -> str:
    return (
        '(if (not c:wd_insym2) '
        '(progn (if (not c:wd_load) (if (setq _wdx (findfile "wdload.lsp")) (load _wdx))) '
        '(if c:wd_load (c:wd_load)))) '
    )


def _lisp_fail_loud_guard(req_fns: list[str], err_file: str) -> str:
    """Emit AutoLISP guard that writes an error file if any required ACADE function is unbound."""
    checks = " ".join(f'(if (not (boundp \'{fn})) (setq _missing (cons "{fn}" _missing)))' for fn in req_fns)
    return (
        f'(setq _missing nil) {checks} '
        f'(if _missing (progn (setq _f (open {_lisp_str(err_file)} "w")) '
        f'(write-line (strcat "Missing ACADE APIs: " (vl-princ-to-string _missing)) _f) '
        f'(close _f))) '
    )


def _ensure_acad_pipe(initial_dwg: Path | None = None, launch_timeout: float = 65.0) -> None:
    """Return once Agy.AutoCadBridge Named Pipe is ready, launching ACADE 2027 on WinSta0\\Default if closed."""
    if pipe_available(PIPE_NAME, wait_ms=200):
        return

    acad_exe = Path(r"C:\Program Files\Autodesk\AutoCAD 2027\acad.exe")
    if not acad_exe.exists():
        raise FileNotFoundError(f"AutoCAD 2027 executable not found: {acad_exe}")

    cmd_str = f'"{acad_exe}" /product ACADE /language "en-US" /nologo'
    if initial_dwg and initial_dwg.exists():
        cmd_str += f' "{initial_dwg}"'
    elif TEMPLATE_DWT.exists():
        cmd_str += f' /t "{TEMPLATE_DWT}"'

    cwd_dir = str(initial_dwg.parent) if (initial_dwg and initial_dwg.exists()) else str(acad_exe.parent)
    launch_on_desktop(cmd_str, cwd_dir)

    deadline = time.monotonic() + launch_timeout
    while time.monotonic() < deadline:
        if pipe_available(PIPE_NAME, wait_ms=500):
            return
        time.sleep(0.5)
    raise TimeoutError(f"AutoCAD 2027 Named Pipe '{PIPE_NAME}' not ready after {launch_timeout}s.")


def _eval_in_acad_lisp(lisp_expr: str, timeout_sec: float = 35.0, initial_dwg: Path | None = None) -> str:
    """Execute an AutoLISP expression in-process inside AutoCAD via Agy.AutoCadBridge Named Pipe."""
    _ensure_acad_pipe(initial_dwg=initial_dwg)
    res = pipe_call(
        PIPE_NAME,
        "eval_lisp",
        {"expr": lisp_expr, "timeout_ms": int(timeout_sec * 1000)},
        timeout_s=timeout_sec + 5.0,
    )
    return str((res or {}).get("value", ""))


LISP_HELPERS = (
    '(vl-load-com) '
    '(defun _agy_fail (msg) (setq _agy_msg msg) (exit)) '
    '(defun _agy_ins (b p s x / e) (setq e (c:wd_insym2 b p s x)) '
    '(if e e (_agy_fail (strcat "ACADE could not insert block " b " at " (rtos (car p) 2 2) "," (rtos (cadr p) 2 2))))) '
    '(defun _agy_hide (e tags / a) (setq a (entnext e)) '
    '(while (and a (= (cdr (assoc 0 (entget a))) "ATTRIB")) '
    '(if (member (strcase (cdr (assoc 2 (entget a)))) tags) '
    '(vla-put-Invisible (vlax-ename->vla-object a) :vlax-true)) '
    '(setq a (entnext a))) (entupd e)) '
    # Wire type of a layer as ACADE stores it: (colour size), or nil. Verified on ACADE 2027; layer XDATA is not used.
    '(defun _agy_wtget (l / d r) (if (and (setq d (tblobjname "LAYER" l)) (setq d (cdr (assoc 360 (entget d)))) '
    '(setq r (dictsearch d "ACADE_WIRETYPE"))) (list (cdr (assoc 1 r)) (cdr (assoc 2 r))))) '
    # Create or complete a wire type. ace_new_wiretype ignores an existing layer and ace_mod_wiretype needs one.
    '(defun _agy_wt (l c s / v) (setq v (_agy_wtget l)) '
    '(cond ((equal v (list c s)) T) '
    '((not (tblobjname "LAYER" l)) (c:ace_new_wiretype l (list "COLOR" c "SIZE" s) nil)) '
    '((or (null v) (and (member (car v) (list nil "")) (member (cadr v) (list nil "")))) '
    '(c:ace_mod_wiretype l (list "COLOR" c "SIZE" s) nil)) '
    '(T (_agy_fail (strcat "wire type " l " already has other data: " (vl-prin1-to-string v) '
    '" (check it with acade_manage_wire_types)")))) '
    '(if (equal (_agy_wtget l) (list c s)) T (_agy_fail (strcat "ACADE did not store colour and size of wire type " l)))) '
)
WIRE_FUNCTIONS = ["c:wd_insym2", "c:wd_modattrval", "c:wd_wire_quik", "c:ace_new_wiretype", "c:ace_mod_wiretype"]


def _lisp_undo_to(marks_expr: str) -> str:
    """AutoLISP: repeat UNDO Back until UNDOMARKS == marks_expr, never below it (ACADE adds marks of its own).

    A cancelled ACADE command can leave an UNDO group open (UNDOCTL bit 8); Back cannot pass it, so close it first.
    """
    return (
        '(setq _agy_n 0) (while (and (= 8 (logand 8 (getvar "UNDOCTL"))) (< _agy_n 10)) '
        '(vl-cmdf "_.UNDO" "_End") (setq _agy_n (1+ _agy_n))) '
        f'(setq _agy_prev -1) (while (and (> (getvar "UNDOMARKS") {marks_expr}) (/= (getvar "UNDOMARKS") _agy_prev)) '
        '(setq _agy_prev (getvar "UNDOMARKS")) (vl-cmdf "_.UNDO" "_Back"))'
    )


def _run_acade_lisp_checked(lisp_body: str, req_fns: list[str], auto_save: bool = True, timeout_sec: float = 35.0) -> dict[str, Any]:
    """Execute ACADE AutoLISP in-process; on any error undo everything it drew and raise with the reason."""
    tmp_dir = Path(tempfile.gettempdir())
    err_path = tmp_dir / "acade_mcp_err.txt"
    err_path.unlink(missing_ok=True)

    guard = _lisp_fail_loud_guard(req_fns, str(err_path))
    pre_ms = '(setq _had_iso (member "ISO_A3" (layoutlist))) (if (= (getvar "TILEMODE") 0) (setvar "TILEMODE" 1)) '
    post_ps = ' (if _had_iso (progn (setvar "TILEMODE" 0) (setvar "CTAB" "ISO_A3"))) '
    save_s = _lisp_autosave_snippet().strip() if auto_save else ""
    undo_wrapped = (
        '(setq _agy_msg nil _agy_out nil _agy_m0 (getvar "UNDOMARKS")) (vl-cmdf "_.UNDO" "_Mark") '
        '(if (<= (getvar "UNDOMARKS") _agy_m0) (exit)) '
        f'(setq _agy_inner (vl-catch-all-apply (function (lambda () {pre_ms} {lisp_body} {post_ps})))) '
        '(if (vl-catch-all-error-p _agy_inner) '
        '(progn (repeat 3 (if (> (getvar "CMDACTIVE") 0) (command))) '
        f'{_lisp_undo_to("_agy_m0")} {post_ps} '
        f'(setq _f (open {_lisp_str(str(err_path))} "w")) '
        '(write-line (strcat (if _agy_msg _agy_msg (vl-catch-all-error-message _agy_inner)) '
        '(if (= (getvar "UNDOMARKS") _agy_m0) " [rolled back]" " [ROLLBACK INCOMPLETE: do not save this drawing]")) _f) '
        '(close _f)) '
        f'(progn {save_s}))'
    )
    full_expr = f'(progn {LISP_HELPERS} {_lisp_acade_load()} {guard} (if (not _missing) (progn {undo_wrapped})) (strcat (getvar "DWGNAME") "|" (if _agy_out _agy_out "")))'
    # A tool can report text back by setting _agy_out. File names cannot contain "|".
    dwg_name, _, out = _eval_in_acad_lisp(full_expr, timeout_sec=timeout_sec).partition("|")

    if err_path.exists():
        msg = err_path.read_text(encoding="utf-8", errors="replace").strip()
        err_path.unlink(missing_ok=True)
        raise RuntimeError(f"ACADE Fail-Loud: {msg}")
    return {"sent": True, "auto_save": auto_save, "document": dwg_name, "atomic": True, **({"output": out} if out else {})}


def _lisp_str(val: str) -> str:
    return '"' + str(val).replace("\\", "/").replace('"', '\\"') + '"'


def _set_layer_lisp(layer: str) -> str:
    """AutoLISP that makes sure the wire type exists with its colour and size, then makes its layer current."""
    data = acade_standard.wire_type(layer)
    if data is None:
        raise ValueError(f"Wire layer '{layer}' must end with _COLOUR_SIZE (for example PWR_L1_BN_2.5).")
    return f'(_agy_wt {_lisp_str(layer)} {_lisp_str(data[0])} {_lisp_str(data[1])}) (setvar "CLAYER" {_lisp_str(layer)}) '


def tool_autocad_status(_args: dict[str, Any]) -> dict[str, Any]:
    if not pipe_available(PIPE_NAME, wait_ms=200):
        return {"running": False, "transport": "named-pipe-inproc-dotnet10", "docCount": 0, "activeDocument": None, "documents": []}
    return pipe_call(PIPE_NAME, "status", {}, timeout_s=15.0)


def tool_autocad_open_or_new(args: dict[str, Any]) -> dict[str, Any]:
    path = (args.get("path") or "").strip()
    target = Path(path).resolve() if path else None
    _ensure_acad_pipe(initial_dwg=target if (target and target.exists()) else None)
    return pipe_call(
        PIPE_NAME,
        "open_or_new",
        {"path": str(target) if target else "", "template_dwt": str(TEMPLATE_DWT.resolve())},
        timeout_s=35.0,
    )


def _lisp_autosave_snippet() -> str:
    return (
        '(if (/= (getvar "DWGTITLED") 0) '
        '(progn (setq _fn (strcat (getvar "DWGPREFIX") (getvar "DWGNAME"))) '
        '(if (= (strcase (vl-filename-extension _fn)) ".DXF") '
        '(progn (setvar "FILEDIA" 0) (setvar "EXPERT" 5) '
        '(command "_SAVEAS" "_DXF" "16" _fn) '
        '(setvar "EXPERT" 0) (setvar "FILEDIA" 1)) '
        '(vla-Save (vla-get-ActiveDocument (vlax-get-acad-object))))))\n'
    )


# Commands allowed in the electrical profile, without "_" and ".". Arbitrary commands or AutoLISP would go around
# the project check, the standard and the rollback of the acade_* tools.
ELECTRICAL_COMMANDS = {"ZOOM E", "REGEN", "REGENALL", "QSAVE", "AEREBUILDDB"}


def _profile() -> str:
    return os.environ.get("ACADE_MCP_PROFILE", "full").strip().lower()


def tool_autocad_run_command(args: dict[str, Any]) -> dict[str, Any]:
    command = args.get("command", "").strip()
    auto_save = bool(args.get("auto_save", True))
    if not command:
        raise ValueError("'command' is required")
    if _profile() == "electrical":
        if re.sub(r"[_.]", "", command).upper() not in ELECTRICAL_COMMANDS:
            raise ValueError(f"The electrical profile only allows these commands: {', '.join(sorted(ELECTRICAL_COMMANDS))}. "
                             "Use the acade_* tools for anything that changes a drawing.")
        auto_save = False  # a save after AEREBUILDDB would make the new database out of date
    _ensure_acad_pipe()
    save_s = _lisp_autosave_snippet().strip() if auto_save else ""
    if command.startswith("("):
        dname = _eval_in_acad_lisp(f'(progn {command} {save_s} (getvar "DWGNAME"))', timeout_sec=35.0)
        return {"sent": True, "auto_save": auto_save, "document": dname}
    res = pipe_call(PIPE_NAME, "send_command", {"command": command + ("\n" + save_s if save_s else "\n")}, timeout_s=20.0)
    res["auto_save"] = auto_save
    return res


def tool_autocad_reload_file(args: dict[str, Any]) -> dict[str, Any]:
    _ensure_acad_pipe()
    return pipe_call(
        PIPE_NAME,
        "reload_file",
        {
            "target_path": str(Path(args["target_path"]).resolve()),
            "source_path": str(Path(args["source_path"]).resolve()) if args.get("source_path") else "",
            "force": bool(args.get("force", False)),
        },
        timeout_s=45.0,
    )


def tool_autocad_draw_entities(args: dict[str, Any]) -> dict[str, Any]:
    _ensure_acad_pipe()
    return pipe_call(PIPE_NAME, "draw_entities", args, timeout_s=50.0)


def tool_autocad_audit_and_inspect(_args: dict[str, Any]) -> dict[str, Any]:
    _ensure_acad_pipe()
    return pipe_call(PIPE_NAME, "audit_and_inspect", {}, timeout_s=45.0)


def _lisp_activate_project(wdp_posix: str) -> str:
    """Make a .wdp the active ACADE project and abort unless ACADE confirms it.

    AEOPENPROJECT does not take a path (ACADE 2027: 'Unknown command "WDP"'), so the previous project stayed
    active and AEREBUILDDB would have rebuilt the database of that other project.
    """
    path = _lisp_str(wdp_posix)
    return (
        f'(c:wd_makeproj_current {path}) '
        '(setq _agy_prj (car (c:wd_proj_wdp_data))) '
        f'(if (or (null _agy_prj) (/= (strcase (vl-string-translate "\\\\" "/" _agy_prj)) (strcase {path}))) '
        f'(progn (princ "\\n[ACADE_ERR] active project is not the requested .wdp") (exit)))'
    )


def _wdp_sheet_paths(wdp_path: Path) -> list[Path]:
    """Absolute paths of the drawings listed in a .wdp (relative entries resolve against its folder)."""
    out: list[Path] = []
    for raw in wdp_path.read_text(encoding="utf-8", errors="replace").splitlines():
        ln = raw.strip()
        if ln.lower().endswith(".dwg") and not ln.startswith(("*", "+", "?", "=")):
            out.append((wdp_path.parent / ln.replace("\\", "/")).resolve())
    return out


def _same_path(a: Path | str, b: Path | str) -> bool:
    return os.path.normcase(os.path.abspath(str(a))) == os.path.normcase(os.path.abspath(str(b)))


def _sheet_numbers(std: dict[str, Any], cfg: dict[str, Any] | None, names: list[str]) -> tuple[dict[str, str], list[str]]:
    """Sheet number per file name, plus warnings.

    Projects with acade_project.json use the file prefix and must follow the standard. Legacy projects keep their
    numbering by position (changing it would change their wire numbers); differences are only reported.
    """
    errors = acade_standard.sheet_errors(std, names, cfg["project_code"] if cfg else None)
    if cfg:
        if errors:
            raise ValueError("Sheets do not follow the project standard: " + "; ".join(errors))
        return {n: str(acade_standard.sheet_number(std, n)) for n in names}, []
    by_position = {n: f"{i:02d}" for i, n in enumerate(names, start=1)}
    different = [f"{n}: {num}" for n, num in by_position.items() if acade_standard.sheet_number(std, n) not in (None, num)]
    warnings = [f"Legacy project without {acade_standard.PROJECT_FILE}: sheets keep their numbers by position. "
                f"{len(errors)} name/number difference(s) from the standard."]
    if different:
        warnings.append(f"Numbers that differ from the file prefix: {', '.join(different)}")
    return by_position, warnings


def _active_project_state() -> dict[str, Any]:
    """Active .wdp, active drawing, and whether that drawing is listed in that project."""
    raw = _eval_in_acad_lisp(
        f'(progn {_lisp_acade_load()} '
        '(setq _agy_pd (vl-catch-all-apply (function (lambda () (c:wd_proj_wdp_data))))) '
        '(strcat (if (and (not (vl-catch-all-error-p _agy_pd)) (= (type _agy_pd) \'LIST) (= (type (car _agy_pd)) \'STR)) (car _agy_pd) "") '
        '"|" (if (= (getvar "DWGTITLED") 1) (strcat (getvar "DWGPREFIX") (getvar "DWGNAME")) "")))',
        timeout_sec=30.0,
    )
    wdp, _, dwg = raw.partition("|")
    wdp, dwg = wdp.strip(), dwg.strip()
    wdp_path = Path(wdp) if wdp else None
    exists = wdp_path is not None and wdp_path.exists()
    sheets = _wdp_sheet_paths(wdp_path) if exists else []
    state: dict[str, Any] = {
        "active_wdp": wdp or None,
        "active_drawing": dwg or None,
        "drawing_in_project": bool(dwg) and any(_same_path(dwg, p) for p in sheets),
        "sheet_count": len(sheets),
        "standard": f"{STANDARD['standard_id']} {STANDARD['version']}",
        "project_standard": "none",
        "standard_errors": [],
    }
    if exists:
        try:
            std, cfg = acade_standard.load_project(wdp_path.parent, STANDARD)
            lines = wdp_path.read_text(encoding="utf-8", errors="replace").splitlines()
            state["project_standard"] = "configured" if cfg else "legacy"
            state["standard_errors"] = acade_standard.wdp_errors(std, lines) + acade_standard.sheet_errors(
                std, [p.name for p in sheets], cfg["project_code"] if cfg else None
            ) + acade_standard.family_file_errors(std, wdp_path.parent)
        except acade_standard.StandardError as exc:
            state["project_standard"] = "invalid"
            state["standard_errors"] = [str(exc)]
    return state


def tool_acade_active_project(args: dict[str, Any]) -> dict[str, Any]:
    """Report the active ACADE project; with wdp_path, switch to it first and verify the switch."""
    if not pipe_available(PIPE_NAME, wait_ms=500):
        raise RuntimeError("AutoCAD is not running with the Agy bridge; open AutoCAD Electrical first.")
    if args.get("wdp_path"):
        wdp = Path(args["wdp_path"]).resolve()
        if wdp.suffix.lower() != ".wdp" or not wdp.exists():
            raise FileNotFoundError(f"Project file not found: {wdp}")
        _eval_in_acad_lisp(f'(progn {_lisp_acade_load()} {_lisp_activate_project(wdp.as_posix())} "OK")', timeout_sec=60.0)
    return _active_project_state()


def _require_drawing_in_project() -> None:
    """Guardrail 15: never draw on a sheet outside the active .wdp (ACADE would use another project's settings and database)."""
    st = _active_project_state()
    if not st["drawing_in_project"]:
        raise RuntimeError(
            f"Active drawing {st['active_drawing'] or '(unsaved)'} is not in the active project {st['active_wdp'] or '(none)'}. "
            "Switch with acade_active_project(wdp_path=...), or pass allow_outside_project=true only if the user asked for it."
        )
    # Legacy projects (no acade_project.json) are only reported; a configured project must match its standard.
    if st.get("project_standard") in ("configured", "invalid") and st.get("standard_errors"):
        raise RuntimeError("Nothing was drawn, the project does not match its standard: " + "; ".join(st["standard_errors"]))


def tool_acade_project_init(args: dict[str, Any]) -> dict[str, Any]:
    """Create a .wdp project that follows the ACADE standard (.dwg sheets, WD_M.SHEET, title blocks, acade_project.json).

    dry_run lists what would be created. An existing .wdp or acade_project.json with other content is never overwritten.
    """
    project_dir = Path(args["project_dir"]).resolve()
    project_name = args["project_name"].strip()
    code = str(args.get("project_code") or "").strip()
    if not re.fullmatch(r"[A-Z0-9]{2,12}", code):
        raise ValueError("project_code is required: 2-12 characters A-Z or 0-9 (for example BW500). Ask the user; do not make it up.")
    sheets = args.get("sheets") or [
        {"file": f"01_{code}-EL-SCH-CoverAndIndex.dwg", "desc": "COVER AND DRAWING INDEX"},
        {"file": f"04_{code}-EL-SCH-PowerDistribution.dwg", "desc": "POWER DISTRIBUTION SCHEMATIC"},
        {"file": f"05_{code}-EL-SCH-ControlSchematic.dwg", "desc": "CONTROL SCHEMATIC"},
        {"file": f"06_{code}-EL-SCH-PlcIoWiring.dwg", "desc": "PLC I/O WIRING"},
        {"file": f"07_{code}-EL-LAY-PanelLayout.dwg", "desc": "PANEL LAYOUT", "sub": "PANEL"},
        {"file": f"09_{code}-EL-WIR-TerminalAndCableList.dwg", "desc": "TERMINAL & CABLE LIST"},
    ]
    template_dwt = Path(args.get("template_dwt") or TEMPLATE_DWT).resolve()
    panel_dwt = Path(args.get("panel_template_dwt") or (TEMPLATE_PANEL_DWT if TEMPLATE_PANEL_DWT.exists() else template_dwt)).resolve()
    template_wdp = Path(args.get("template_wdp") or TEMPLATE_WDP).resolve()
    if not template_dwt.exists():
        raise FileNotFoundError(f"Template DWT not found: {template_dwt}")
    if not template_wdp.exists():
        raise FileNotFoundError(f"Template WDP not found: {template_wdp}")

    names = [s["file"] if s["file"].lower().endswith(".dwg") else f"{s['file']}.dwg" for s in sheets]
    std, existing_cfg = acade_standard.load_project(project_dir, STANDARD)
    cfg = existing_cfg or acade_standard.project_config(STANDARD, code)
    if cfg["project_code"] != code:
        raise ValueError(f"{project_dir} already belongs to project {cfg['project_code']}, not {code}.")
    numbers, _ = _sheet_numbers(std, cfg, names)

    wdp_path = project_dir / f"{project_name}.wdp"
    base_lines = template_wdp.read_text(encoding="utf-8", errors="replace").splitlines()
    header_lines = [ln for ln in base_lines if ln.startswith(("*", "+", "?"))]

    descriptions = dict(args.get("descriptions") or {})
    descriptions.setdefault("LINE1", project_name.replace("_", " ").upper())
    for idx in range(1, 11):
        key = f"LINE{idx}"
        if key in descriptions:
            prefix = f"*[{idx}]"
            header_lines = [ln for ln in header_lines if not ln.startswith(prefix)]
            header_lines.insert(idx - 1, f"{prefix}{descriptions[key]}")

    sheet_specs: list[dict[str, Any]] = []
    total_sheets = len(sheets)
    for fname, s in zip(names, sheets):
        fl = fname.lower()
        is_panel = (
            str(s.get("sub", "")).upper() == "PANEL"
            or "panel" in fl
            or "-lay-" in fl
            or "_lay_" in fl
        )
        sub = s.get("sub") or ("PANEL" if is_panel else "SCHEMATIC")
        s_desc = s.get("desc", fname)
        header_lines.extend([f"==={s_desc}", f"=====SUB={sub}", fname])
        sp_path = (project_dir / fname).resolve()
        tb_map = _build_titleblock_attr_map(descriptions, sp_path, numbers[fname], total_sheets, sub=sub)
        sheet_specs.append({
            "path": str(sp_path),
            "dwt": str(panel_dwt if is_panel else template_dwt),
            "sheet_no": numbers[fname],
            "tb": tb_map,
        })

    errors = acade_standard.wdp_errors(std, header_lines)
    if errors:
        raise ValueError(f"{template_wdp.name} does not match the standard: " + "; ".join(errors))
    # Files this tool writes as text. An existing one is kept; a different .wdp stops the tool before anything is written.
    texts = {
        wdp_path: "\n".join(header_lines) + "\n",
        project_dir / acade_standard.PROJECT_FILE: json.dumps(cfg, indent=2, ensure_ascii=False) + "\n",
        # Must exist before the project is activated: ACADE reads it at that moment.
        project_dir / acade_standard.FAMILY_FILE: acade_standard.family_file_text(std).replace("\r\n", "\n"),
    }
    wrong_family_files = [e for e in acade_standard.family_file_errors(std, project_dir) if "is missing" not in e]
    if wrong_family_files:
        raise FileExistsError("Nothing was changed: " + "; ".join(wrong_family_files))
    wdt_src = SKILL_ROOT / "templates" / "default_iec_bilingual.wdt"
    if wdt_src.exists():
        wdt_txt = wdt_src.read_text(encoding="utf-8")
        texts[project_dir / f"{project_name}.wdt"] = texts[project_dir / "DEFAULT.WDT"] = wdt_txt
    if wdp_path.exists() and wdp_path.read_text(encoding="utf-8", errors="replace") != texts[wdp_path]:
        raise FileExistsError(f"{wdp_path} exists with other content; nothing was changed. Use another project_name, or edit it in Project Manager.")
    others = [p.name for p in project_dir.glob("*.wdp") if not _same_path(p, wdp_path)] if project_dir.exists() else []
    if others:
        raise FileExistsError(f"{project_dir} already contains {', '.join(others)}; use one folder per project.")

    warnings = _titleblock_warnings(descriptions)
    root = STANDARD["folders"]["acade_root"]
    if not os.path.normcase(str(project_dir)).startswith(os.path.normcase(os.path.abspath(root)) + os.sep):
        warnings.append(f"{project_dir} is outside the standard ACADE folder {root}.")
    new_texts = [p for p in texts if not p.exists()]
    if args.get("dry_run"):
        return {
            "dry_run": True,
            "wdp": wdp_path.as_posix(),
            "standard": f"{std['standard_id']} {std['version']}",
            "sheets": numbers,
            "would_create": [p.as_posix() for p in new_texts] + [Path(s["path"]).as_posix() for s in sheet_specs if not Path(s["path"]).exists()],
            "warnings": warnings,
        }

    project_dir.mkdir(parents=True, exist_ok=True)
    for path in new_texts:
        path.write_text(texts[path], encoding="utf-8")

    shutil_mod = __import__("shutil")
    created: list[str] = []
    for spec in sheet_specs:
        sp = Path(spec["path"])
        dwt = Path(spec["dwt"])
        if not sp.exists():
            shutil_mod.copy2(dwt, sp)
            created.append(str(sp))

    first_dwg = Path(sheet_specs[0]["path"])
    _ensure_acad_pipe(initial_dwg=first_dwg)

    for spec in sheet_specs:
        sp = Path(spec["path"])
        tool_autocad_open_or_new({"path": str(sp)})
        sync_expr = _lisp_sync_wdm_and_titleblock(spec["sheet_no"], spec["tb"])
        _eval_in_acad_lisp(f'(progn {sync_expr} {_lisp_autosave_snippet().strip()})', timeout_sec=30.0)
        if sp != first_dwg:
            sp_posix = sp.as_posix()
            # AutoLISP cannot close the drawing it runs in ("Drawing is busy"): go back to the first sheet, then close this one.
            tool_autocad_open_or_new({"path": str(first_dwg)})
            _eval_in_acad_lisp(
                f'(vlax-for _d (vla-get-Documents (vlax-get-acad-object)) '
                f'(if (= (strcase (vl-string-translate "\\\\" "/" (vla-get-FullName _d))) (strcase "{sp_posix}")) '
                f'(vla-Close _d :vlax-false)))',
                timeout_sec=20.0,
            )

    tool_autocad_open_or_new({"path": str(first_dwg)})
    wdp_posix = wdp_path.as_posix()
    _eval_in_acad_lisp(
        f'(progn {_lisp_acade_load()} {_lisp_activate_project(wdp_posix)} '
        f'(setvar "FILEDIA" 0) '
        f'(command "_AEREBUILDDB") (setvar "FILEDIA" 1) (getvar "DWGNAME"))',
        timeout_sec=50.0,
    )
    return {"wdp": wdp_posix, "created_dwgs": created, "active": str(first_dwg), "sheets": numbers, "warnings": warnings}


SECOND_POLE_BLOCK_MAP = {
    "VCB11Q13": "VCB21Q13",
    "VCB11Q9": "VCB21Q9",
    "VCB11TH": "VCB21TH",
    "VCB1": "VCB21",
    "VFU1": "VFU2",
    "VFU1_S00371": "VFU2",
    "VDS11": "VDS21",
    "VDS11F": "VDS21F",
    "VMS1NA21F": "VMS21P",
    "VCR21": "VCR21",
    "VCR22": "VCR22",
    "VMS21P": "VMS21P",
    "VPB11": "VPB21",
    "VPB12": "VPB22",
    "VSW11": "VSW21",
    "VSW12": "VSW22",
}


def _lisp_trim_wire_under_ent(ent_var: str = "_ent") -> str:
    """Emit AutoLISP that reads X2/X8 or X4/X1 pins on `ent_var` and splits any crossing wire LINE cleanly."""
    return (
        f'(setq _p2 nil _p8 nil _p4 nil _p1 nil _an (entnext {ent_var})) '
        '(while (and _an (= (cdr (assoc 0 (entget _an))) "ATTRIB")) '
        '(setq _ad (entget _an) _at (strcase (cdr (assoc 2 _ad))) _ap (cdr (assoc 10 _ad))) '
        # "##" = pin number only: "X2TERM*" also matches the X2TERMDESC01 text next to the pin (0.5 mm wire gap on VT0001).
        '(cond ((wcmatch _at "X2TERM##") (setq _p2 (cons _ap _p2))) '
        '((wcmatch _at "X8TERM##") (setq _p8 (cons _ap _p8))) '
        '((wcmatch _at "X4TERM##") (setq _p4 (cons _ap _p4))) '
        '((wcmatch _at "X1TERM##") (setq _p1 (cons _ap _p1)))) '
        '(setq _an (entnext _an))) '
        '(foreach _t2 _p2 (foreach _t8 _p8 '
        '(if (< (abs (- (car _t2) (car _t8))) 0.25) '
        '(progn (setq _vx (car _t2) _vyhi (max (cadr _t2) (cadr _t8)) _vylo (min (cadr _t2) (cadr _t8)) '
        f'_wss (ssget "C" (list (- _vx 0.3) _vylo) (list (+ _vx 0.3) _vyhi) \'((0 . "LINE") (8 . "{WIRE_LAYER_FILTER}")))) '
        '(if _wss (progn (setq _wi 0) (while (< _wi (sslength _wss)) '
        '(setq _wl (ssname _wss _wi) _wd (entget _wl) _la (cdr (assoc 8 _wd)) '
        '_lp1 (cdr (assoc 10 _wd)) _lp2 (cdr (assoc 11 _wd))) '
        '(if (and (< (abs (- (car _lp1) _vx)) 0.25) (< (abs (- (car _lp2) _vx)) 0.25) '
        '(> (max (cadr _lp1) (cadr _lp2)) (+ _vylo 0.2)) (< (min (cadr _lp1) (cadr _lp2)) (- _vyhi 0.2))) '
        '(progn (setq _lymax (max (cadr _lp1) (cadr _lp2)) _lymin (min (cadr _lp1) (cadr _lp2))) '
        '(entdel _wl) '
        '(if (> _lymax (+ _vyhi 0.2)) (entmake (list \'(0 . "LINE") (cons 8 _la) (list 10 _vx _lymax 0.0) (list 11 _vx _vyhi 0.0)))) '
        '(if (< _lymin (- _vylo 0.2)) (entmake (list \'(0 . "LINE") (cons 8 _la) (list 10 _vx _vylo 0.0) (list 11 _vx _lymin 0.0)))))) '
        '(setq _wi (1+ _wi))))))))) '
        '(foreach _t4 _p4 (foreach _t1 _p1 '
        '(if (< (abs (- (cadr _t4) (cadr _t1))) 0.25) '
        '(progn (setq _hy (cadr _t4) _hxhi (max (car _t4) (car _t1)) _hxlo (min (car _t4) (car _t1)) '
        f'_wss (ssget "C" (list _hxlo (- _hy 0.3)) (list _hxhi (+ _hy 0.3)) \'((0 . "LINE") (8 . "{WIRE_LAYER_FILTER}")))) '
        '(if _wss (progn (setq _wi 0) (while (< _wi (sslength _wss)) '
        '(setq _wl (ssname _wss _wi) _wd (entget _wl) _la (cdr (assoc 8 _wd)) '
        '_lp1 (cdr (assoc 10 _wd)) _lp2 (cdr (assoc 11 _wd))) '
        '(if (and (< (abs (- (cadr _lp1) _hy)) 0.25) (< (abs (- (cadr _lp2) _hy)) 0.25) '
        '(> (max (car _lp1) (car _lp2)) (+ _hxlo 0.2)) (< (min (car _lp1) (car _lp2)) (- _hxhi 0.2))) '
        '(progn (setq _lxmax (max (car _lp1) (car _lp2)) _lxmin (min (car _lp1) (car _lp2))) '
        '(entdel _wl) '
        '(if (< _lxmin (- _hxlo 0.2)) (entmake (list \'(0 . "LINE") (cons 8 _la) (list 10 _lxmin _hy 0.0) (list 11 _hxlo _hy 0.0)))) '
        '(if (> _lxmax (+ _hxhi 0.2)) (entmake (list \'(0 . "LINE") (cons 8 _la) (list 10 _hxhi _hy 0.0) (list 11 _lxmax _hy 0.0)))))) '
        '(setq _wi (1+ _wi)))))))))'
    )


# Poles 2..N repeat the tag and location of pole 1 and, at 10-15 mm pole spacing, print over their neighbours.
SECONDARY_POLE_HIDE = ("TAG2", "LOC", "INST")


def _lisp_hide(ent_var: str, tags: tuple[str, ...]) -> str:
    return f"(_agy_hide {ent_var} (list {' '.join(_lisp_str(t) for t in tags)}))"


def _build_symbol_lisp(
    block_name: str,
    pt: list[float],
    attrs: dict[str, Any],
    scale: float = 1.0,
    poles: int = 1,
    pole_spacing: float = 10.0,
    hide: tuple[str, ...] = (),
) -> str:
    """Build AutoLISP to insert 1-pole or multi-pole (2P/3P/4P) linked IEC symbols and cut all phase wires.

    hide: attributes made invisible after insertion (their values are kept for the ACADE database and reports).
    """
    bn_up = block_name.upper().removesuffix(".DWG")
    x0, y0 = float(pt[0]), float(pt[1])
    # Guard 0: insertion points stay in the standard's safe zone and clear of the title block
    max_x = x0 + max(0, poles - 1) * pole_spacing
    sx0, sx1, sy0, sy1 = acade_layout.SAFE_ZONE
    tx0, tx1, ty0, ty1 = acade_layout.TITLEBLOCK_ZONE
    if x0 < sx0 or max_x > sx1 or y0 < sy0 or y0 > sy1:
        raise ValueError(
            f"Safe Zone Violation: Symbol '{block_name}' at ({x0}, {y0}) exceeds Schematic Safe Zone [{sx0:g}..{sx1:g}, {sy0:g}..{sy1:g}]!"
        )
    if max_x > tx0 - acade_layout.TITLEBLOCK_CLEARANCE and y0 < ty1:
        raise ValueError(
            f"Title Block Clash: Symbol '{block_name}' at ({x0}, {y0}) intrudes into Paper Space Title Block zone [{tx0:g}..{tx1:g}, {ty0:g}..{ty1:g}]!"
        )

    is_child_blk = (len(bn_up) >= 4 and bn_up[0] in ("H", "V") and bn_up[3] == "2") or bn_up in ("VW02", "HW02")
    if is_child_blk and "TAG1" in attrs and "TAG2" not in attrs:
        raise ValueError(
            f"IEC Parent/Child Violation: '{block_name}' is a Child symbol (4th char='2', uses TAG2), "
            f"but 'TAG1={attrs['TAG1']}' was passed! Use a Parent symbol (e.g., VCB11Q13, VFU1) or pass 'TAG2'."
        )

    raw_tag = str(attrs.get("TAG1") or attrs.get("TAG2") or "").strip().upper().lstrip("-=+")
    tag_alpha = raw_tag.lstrip("0123456789")
    if bn_up in ("VCR1", "HCR1") and tag_alpha[:1] in ("U", "G", "A"):
        raise ValueError(
            f"IEC 60617 Symbol Misuse: Relay coil '{block_name}' cannot represent '{attrs.get('TAG1')}' (family '{tag_alpha[:1]}'). "
            f"Use 'VU1_VFD_3P' for VFDs (-U*), 'VG1_PSU_24V' for Power Supplies (-G*), 'VA4_NET_BOX' / 'VA1_WEIGH_TRANS' / 'HP1W--L' for Modules (-A*)."
        )

    p1_attrs = dict(attrs)
    if poles >= 2:
        p1_attrs.setdefault("TERM01", "1")
        p1_attrs.setdefault("TERM02", "2")

    mod_exprs = [f'(c:wd_modattrval _ent {_lisp_str(k)} {_lisp_str(str(v))} nil)' for k, v in p1_attrs.items()]
    hide_expr = f" {_lisp_hide('_ent', hide)}" if hide else ""
    parts = [
        f"(setq _ent (_agy_ins {_lisp_str(block_name)} '({x0} {y0} 0.0) {scale} nil)) "
        f"(progn {' '.join(mod_exprs)} (entupd _ent) {_lisp_trim_wire_under_ent('_ent')}{hide_expr})"
    ]

    if poles >= 2:
        sec_blk = SECOND_POLE_BLOCK_MAP.get(bn_up)
        if not sec_blk:
            raise ValueError(
                f"Multi-pole mode (poles={poles}) not supported for '{block_name}'. "
                f"Supported multi-pole roots: {sorted(SECOND_POLE_BLOCK_MAP.keys())}"
            )
        parent_tag = str(attrs.get("TAG1") or attrs.get("TAG2") or "")
        loc_val = str(attrs.get("LOC") or "+MAIN_PNL")
        inst_val = str(attrs.get("INST") or "")
        for p_idx in range(1, poles):
            px = x0 + p_idx * pole_spacing
            t_top = str(p_idx * 2 + 1)
            t_bot = str(p_idx * 2 + 2)
            parts.append(
                f"(setq _entp (_agy_ins {_lisp_str(sec_blk)} '({px} {y0} 0.0) {scale} nil)) "
                f"(if _entp (progn "
                f'(c:wd_modattrval _entp "TAG2" {_lisp_str(parent_tag)} nil) '
                f'(c:wd_modattrval _entp "TERM01" {_lisp_str(t_top)} nil) '
                f'(c:wd_modattrval _entp "TERM02" {_lisp_str(t_bot)} nil) '
                f'(c:wd_modattrval _entp "LOC" {_lisp_str(loc_val)} nil) '
                f'(c:wd_modattrval _entp "INST" {_lisp_str(inst_val)} nil) '
                f"(entupd _entp) {_lisp_trim_wire_under_ent('_entp')} {_lisp_hide('_entp', SECONDARY_POLE_HIDE)}))"
            )
        # Mechanical dashed linkage line on LINK layer across all poles (X0 -> X0 + (poles-1)*spacing)
        link_y = y0 - 8.0 if "Q13" in bn_up else y0
        parts.append(
            f'(entmake (list \'(0 . "LINE") \'(8 . "LINK") (list 10 {x0 - 1.5} {link_y} 0.0) (list 11 {max_x - 1.5} {link_y} 0.0)))'
        )
    return " ".join(parts)


def tool_acade_insert_schematic_symbol(args: dict[str, Any]) -> dict[str, Any]:
    """Insert a 1-pole or multi-pole (poles=2|3|4) IEC-60617 schematic symbol, enforce Safe Zone & family guards, and auto-break all crossed wires."""
    block_name = str(args["block_name"]).strip()
    pt = args["point"]
    scale = float(args.get("scale", 1.0))
    poles = int(args.get("poles", 1))
    pole_spacing = float(args.get("pole_spacing", 10.0))
    attrs = dict(args.get("attributes") or {})
    auto_save = bool(args.get("auto_save", True))
    errors = _symbol_errors(args)
    if errors:
        raise ValueError(f"{block_name} not inserted: " + "; ".join(errors))

    lisp_body = _build_symbol_lisp(block_name, pt, attrs, scale=scale, poles=poles, pole_spacing=pole_spacing)
    return _run_acade_lisp_checked(lisp_body, ["c:wd_insym2", "c:wd_modattrval"], auto_save=auto_save)


def _symbol_errors(args: dict[str, Any]) -> list[str]:
    """Reasons not to insert this symbol: position, parent/child rules, or a part that does not match the symbol."""
    block, attrs = str(args["block_name"]).strip(), dict(args.get("attributes") or {})
    errors: list[str] = []
    try:
        _build_symbol_lisp(block, args["point"], attrs, poles=int(args.get("poles", 1)),
                           pole_spacing=float(args.get("pole_spacing", 10.0)))
    except ValueError as exc:
        errors.append(str(exc))
    if attrs.get("TAG1") and attrs.get("CAT"):
        errors += acade_db.part_issues(_skill_module("select_devices").load_catalog(), [{
            "PAR1_CHLD2": "1", "TAGNAME": str(attrs["TAG1"]), "MFG": str(attrs.get("MFG") or ""),
            "CAT": str(attrs["CAT"]), "BLOCK": block}])[0]
    return errors


def _outside_frame(drawing: dict[str, Any]) -> list[str]:
    """Wires, dots and arrows outside the drawing frame, or in the title block."""
    fx0, fx1, fy0, fy1 = (float(v) for v in STANDARD["drawing"]["frame_zone"])
    tx0, tx1, ty0, ty1 = acade_layout.TITLEBLOCK_ZONE
    points = [("wire", p) for w in drawing.get("wires") or [] for p in (w["p1"], w["p2"])]
    points += [("dot", p) for p in drawing.get("dots") or []]
    points += [("arrow", a["point"]) for a in drawing.get("arrows") or []]
    return [
        f"{kind} at ({float(p[0]):g}, {float(p[1]):g}) is outside the frame or in the title block"
        for kind, p in points
        if not (fx0 <= float(p[0]) <= fx1 and fy0 <= float(p[1]) <= fy1)
        or (tx0 < float(p[0]) < tx1 and ty0 < float(p[1]) < ty1)
    ]


def _split_wires_at_dots(wires: list[dict[str, Any]], dots: list[list[float]]) -> list[dict[str, Any]]:
    """Split orthogonal wire segments at any mid-segment T-junction dot so BFS & ACADE share exact endpoints."""
    result: list[dict[str, Any]] = []
    eps = 0.1
    for w in wires:
        x1, y1 = float(w["p1"][0]), float(w["p1"][1])
        x2, y2 = float(w["p2"][0]), float(w["p2"][1])
        lyr = w["layer"]
        if abs(y1 - y2) <= eps:  # horizontal
            lo, hi = min(x1, x2), max(x1, x2)
            splits = sorted({float(d[0]) for d in dots if abs(float(d[1]) - y1) <= eps and lo + eps < float(d[0]) < hi - eps})
            pts = [lo, *splits, hi]
            if x1 > x2:
                pts.reverse()
            for a, b in zip(pts[:-1], pts[1:]):
                result.append({"p1": [a, y1], "p2": [b, y1], "layer": lyr})
        elif abs(x1 - x2) <= eps:  # vertical
            lo, hi = min(y1, y2), max(y1, y2)
            splits = sorted({float(d[1]) for d in dots if abs(float(d[0]) - x1) <= eps and lo + eps < float(d[1]) < hi - eps})
            pts = [lo, *splits, hi]
            if y1 > y2:
                pts.reverse()
            for a, b in zip(pts[:-1], pts[1:]):
                result.append({"p1": [x1, a], "p2": [x1, b], "layer": lyr})
        else:
            result.append(w)
    return result


def _wire_layer_warnings(layers: list[str]) -> list[str]:
    other = sorted(set(layers) - set(acade_standard.wire_layers(STANDARD)))
    return [f"Wire layers outside the standard: {', '.join(other)}"] if other else []


def _wires_lisp(args: dict[str, Any]) -> str:
    """AutoLISP for wires, dots and signal arrows. Colour and size of each wire type come from its layer name."""
    dots = args.get("dots") or []
    wires = _split_wires_at_dots(args.get("wires") or [], dots)
    prefixes = tuple(p.rstrip("*") for p in STANDARD["layers"]["wire_patterns"])
    bad = sorted({str(w["layer"]) for w in wires if not str(w["layer"]).upper().startswith(prefixes)})
    if bad:
        raise ValueError(f"Layers {bad} are not wire layers in the standard ({WIRE_LAYER_FILTER}); ACADE would not treat these lines as wires.")
    arrows = args.get("arrows") or []
    for wl in args.get("wire_layers") or []:
        named = acade_standard.wire_type(str(wl["layer"]))
        given = tuple(str(wl.get(k) or "") for k in ("wire_color", "wire_size"))
        if named is None or any(g and g != n for g, n in zip(given, named)):
            raise ValueError(f"wire_layers: {wl['layer']} does not match colour and size {given} (the layer name decides them).")

    outside = _outside_frame({"wires": wires, "dots": dots, "arrows": arrows})
    if outside:
        raise ValueError("; ".join(outside))

    wire_exprs = [_set_layer_lisp(str(wl["layer"])) for wl in args.get("wire_layers") or []]
    for w in wires:
        p1, p2 = w["p1"], w["p2"]
        lyr = w["layer"]
        wire_exprs.append(
            _set_layer_lisp(lyr) +
            f'(c:wd_wire_quik \'({float(p1[0])} {float(p1[1])} 0.0) \'({float(p2[0])} {float(p2[1])} 0.0) nil)'
        )

    dot_exprs = [
        f'(if (not (ssget "C" \'({float(d[0]) - 0.35} {float(d[1]) - 0.35}) \'({float(d[0]) + 0.35} {float(d[1]) + 0.35}) \'((0 . "INSERT") (2 . "WDDOT")))) '
        f'(_agy_ins "WDDOT" \'({float(d[0])} {float(d[1])} 0.0) 1.0 nil))'
        for d in dots
    ]

    arrow_exprs = []
    for a in arrows:
        kind = a.get("kind", "source").lower()
        pt = a["point"]
        sig = a["sigcode"]
        wno = a.get("wireno", "")
        blk = "HA1S1" if kind == "source" else "HA1D3"
        arrow_exprs.append(
            f'(setq _a (_agy_ins {_lisp_str(blk)} \'({float(pt[0])} {float(pt[1])} 0.0) 1.0 nil)) '
            f'(if _a (progn (c:wd_modattrval _a "SIGCODE" {_lisp_str(sig)} nil) '
            f'(c:wd_modattrval _a "WIRENO" {_lisp_str(wno)} nil) (entupd _a)))'
        )
    # No wd_retag_update_noprompts here: flag 97 renames every component without a fixed tag (-K7 became -02KF1).

    return " ".join(wire_exprs + dot_exprs + arrow_exprs)


def tool_acade_draw_smart_wires_and_arrows(args: dict[str, Any]) -> dict[str, Any]:
    """Draw ACADE wires with real wire types (split at tee dots), WDDOT and source/destination arrows."""
    res = _run_acade_lisp_checked(_wires_lisp(args), WIRE_FUNCTIONS, auto_save=bool(args.get("auto_save", True)))
    res["warnings"] = _wire_layer_warnings([str(w["layer"]) for w in args.get("wires") or []])
    return res


V_TO_H_PLC_RUNG_SYMBOL = {
    "VPB11": "HPB11",
    "VPB12": "HPB12",
    "VSW11": "HSW11",
    "VSW12": "HSW12",
    "VPX1": "HPX1",
    "VCR1": "HCR1",
    "VCR21": "HCR21",
    "VPB22": "HPB22",
    "VLT1A": "HLT1A",
    "VSV1": "HSV1",
    "VY1": "HSV1",
}


def _plc_modules(args: dict[str, Any]) -> list[tuple[tuple[str, str, str], list[dict[str, str]]]]:
    """Read the PLC CSV and return the modules selected by slot_filter, in file order."""
    csv_path = Path(args["csv_path"]).resolve()
    if not csv_path.exists():
        raise FileNotFoundError(f"PLC CSV not found: {csv_path}")

    modules: dict[tuple[str, str, str], list[dict[str, str]]] = {}
    for row in _skill_module("design_checks").load_plc_rows(csv_path):
        blk, tag = row.get("BLOCK", "").upper(), row.get("TAG", "")
        if blk.startswith("PLC_"):
            raise ValueError(
                f"Invalid fake PLC module name '{blk}' in BLOCK column. "
                "Use real iec-60617 peripheral symbols (e.g., HCR1, HPB11, HLT1A, HSW12) or leave blank."
            )
        if ":" in tag or " " in tag:
            raise ValueError(f"Invalid TAG '{tag}' in PLC CSV: ':' and spaces are not allowed (put channel info in DESC3).")
        modules.setdefault((row.get("RACK", "0"), row.get("SLOT", "2"), row.get("CODE", "")), []).append(row)

    items = list(modules.items())
    if args.get("slot_filter"):
        # Slot numbers only: a list position could select another module (slot 3 was also "the 3rd module", slot 4).
        allowed = {str(s).strip().upper() for s in args["slot_filter"]}
        items = [(k, v) for k, v in items if k[1].upper() in allowed]
    if not items:
        raise ValueError("No PLC module selected (empty CSV, or slot_filter matches no SLOT value).")
    return items


def _plc_errors(args: dict[str, Any]) -> list[str]:
    """Everything that must be fixed before any page of this PLC CSV is drawn."""
    checks = _skill_module("design_checks")
    catalog = _skill_module("select_devices").load_catalog()
    errors = checks.terminal_errors(catalog, args.get("terminal_cat"))
    try:
        items = _plc_modules(args)
    except (OSError, KeyError, ValueError) as exc:
        return errors + [str(exc)]
    for (rack, slot, _code), rows in items:
        errors += [f"rack {rack} slot {slot}: {msg}" for _i, _kind, msg in checks.plc_row_issues(rows, catalog)]
    return errors


def tool_acade_build_plc_from_csv(args: dict[str, Any]) -> dict[str, Any]:
    """Insert real ACADE PLCIO blocks (HP1W--L header + HP1WA-D channels), convert V*->H* horizontal rung peripherals, add ht0001 terminals, and close +24VDC/0VDC common rails."""
    errors = _plc_errors(args)
    if errors:
        raise ValueError("PLC CSV not drawn: " + "; ".join(errors))
    mod_items = _plc_modules(args)
    term_lisp = (
        f'(c:wd_modattrval _tm "MFG" {_lisp_str(_catalog_mfg(args["terminal_cat"]))} nil) '
        f'(c:wd_modattrval _tm "CAT" {_lisp_str(str(args["terminal_cat"]).strip())} nil) '
    )
    total_modules = len(mod_items)
    total_pages = max(1, (total_modules + 1) // 2)
    page_index = int(args.get("page_index", 0) or 0)
    if len(mod_items) > 2:
        start = page_index * 2
        mod_items = mod_items[start:start + 2]
        if not mod_items:
            raise ValueError(f"page_index={page_index} out of range for {total_modules} PLC modules (total_pages={total_pages}).")

    lisp_parts: list[str] = []
    for mod_idx, ((rack, slot, code), ch_rows) in enumerate(mod_items):
        if len(ch_rows) > 10:
            raise ValueError(
                f"PLC Column Overflow: Module Slot {slot} has {len(ch_rows)} rows (max 10 channels per column on A3 without intruding into Title Block)."
            )
        mx = 172.0 + mod_idx * 182.0
        my = 256.0  # Safe Y<=256 so INST/LOC attributes above HP1W--L stay strictly <= 283mm (below Y=287 X-Zone bar!)
        rack_idx = int(rack) if rack.isdigit() else 0
        mod_tag = f"-A{rack_idx + 1}:S{slot}"
        first_inst = (ch_rows[0].get("INST") or f"=PLC{rack_idx + 1}").strip() if ch_rows else f"=PLC{rack_idx + 1}"
        is_do_mod = any((r.get("ADDRESS") or "").strip().upper().lstrip("%").startswith("Q") for r in ch_rows)
        common_layer = "CTRL_0VDC_BUWH_0.75" if is_do_mod else "CTRL_24VDC_DBU_0.75"
        common_sig = str(args.get("do_sigcode") or "BUS_0VDC_PELV") if is_do_mod else str(args.get("di_sigcode") or "BUS_24VDC_PELV")
        common_wno = str(args.get("do_wireno") or "0VDC") if is_do_mod else str(args.get("di_wireno") or "+24VDC")
        rail_x = mx - 115.0

        # Insert real ACADE PLCIO module header block (HP1W--L: TAG, LINE1, LINE2, MFG, CAT, LOC, INST)
        lisp_parts.append(
            f'(setq _pm (_agy_ins "HP1W--L" \'({mx} {my} 0.0) 1.0 nil)) '
            f'(if _pm (progn '
            f'(c:wd_modattrval _pm "TAG" {_lisp_str(mod_tag)} nil) '
            f'(c:wd_modattrval _pm "LINE1" {_lisp_str(f"RACK {rack}")} nil) '
            f'(c:wd_modattrval _pm "LINE2" {_lisp_str(f"SLOT {slot}")} nil) '
            f'(c:wd_modattrval _pm "MFG" {_lisp_str(_catalog_mfg(code))} nil) '
            f'(c:wd_modattrval _pm "CAT" {_lisp_str(code)} nil) '
            f'(c:wd_modattrval _pm "LOC" "+MAIN_PNL" nil) '
            f'(c:wd_modattrval _pm "INST" {_lisp_str(first_inst)} nil) '
            f'(entupd _pm)))'
        )

        wired_ys: list[float] = []
        for ch_idx, row in enumerate(ch_rows):
            cy = my - 20.0 - ch_idx * 20.0
            addr = (row.get("ADDRESS") or "").strip()
            tdesc = (row.get("TERMDESC") or "").strip()
            wtype = (row.get("WIRETYPE") or "SIG_PLC_DBU_0.5").strip()
            raw_blk = (row.get("BLOCK") or "").strip().upper()
            blk = V_TO_H_PLC_RUNG_SYMBOL.get(raw_blk, raw_blk)

            # Insert real PLCIO channel block (HP1WA-D: X4TERM_ @ mx - 7.0)
            lisp_parts.append(
                f'(setq _pc (_agy_ins "HP1WA-D" \'({mx} {cy} 0.0) 1.0 nil)) '
                f'(if _pc (progn '
                f'(c:wd_modattrval _pc "TAGA_" {_lisp_str(addr)} nil) '
                f'(c:wd_modattrval _pc "TERM_" {_lisp_str(tdesc)} nil) '
                f'(c:wd_modattrval _pc "TERMDESC_" {_lisp_str(tdesc)} nil) '
                f'(c:wd_modattrval _pc "DESCA_" {_lisp_str(row.get("DESC1", ""))} nil) '
                f'(c:wd_modattrval _pc "DESCB_" {_lisp_str(row.get("DESC2", ""))} nil) '
                f'(entupd _pc)))'
            )

            if blk:
                wired_ys.append(cy)
                term_x = mx - 30.0
                pe_x = mx - 68.0
                # Wire segment 1: HP1WA-D X4TERM_ (mx-7.0) -> ht0001 X1TERM01 (term_x+1.25)
                lisp_parts.append(
                    _set_layer_lisp(wtype) +
                    f'(c:wd_wire_quik \'({mx - 7.0} {cy} 0.0) \'({term_x + 1.25} {cy} 0.0) nil)'
                )
                # Insert intermediate terminal ht0001 (-X1 / -X2 / -X3)
                t_strip = str(args.get("terminal_strip") or (f"-X{rack_idx + 1}" if rack_idx > 0 else ("-X3" if is_do_mod else "-X2")))
                t_num = f"S{slot}.{ch_idx + 1}"
                lisp_parts.append(
                    f'(setq _tm (_agy_ins "ht0001" \'({term_x} {cy} 0.0) 1.0 nil)) '
                    f'(if _tm (progn '
                    f'(c:wd_modattrval _tm "TAGSTRIP" {_lisp_str(t_strip)} nil) '
                    f'(c:wd_modattrval _tm "TERM01" {_lisp_str(t_num)} nil) '
                    f'{term_lisp}'
                    f'(c:wd_modattrval _tm "LOC" "+MAIN_PNL" nil) '
                    f'(c:wd_modattrval _tm "INST" {_lisp_str(first_inst)} nil) '
                    f'(entupd _tm)))'
                )
                # Wire segment 2: ht0001 X4TERM01 (term_x-1.25) -> H* peripheral X1TERM02 (pe_x+7.5)
                lisp_parts.append(
                    _set_layer_lisp(wtype) +
                    f'(c:wd_wire_quik \'({term_x - 1.25} {cy} 0.0) \'({pe_x + 7.5} {cy} 0.0) nil)'
                )
                # Insert horizontal peripheral symbol (X4TERM01 @ -7.5, X1TERM02 @ +7.5). MFG/CAT come from the CSV only:
                # _plc_errors requires them on parents; children have none (the parent carries the part).
                is_child = len(blk) >= 4 and blk[3] == "2"
                part_lisp = "" if is_child else (
                    f'(c:wd_modattrval _pe "MFG" {_lisp_str(row.get("MFG", "").upper())} nil) '
                    f'(c:wd_modattrval _pe "CAT" {_lisp_str(row.get("CAT", ""))} nil) '
                )
                lisp_parts.append(
                    f'(setq _pe (_agy_ins {_lisp_str(blk)} \'({pe_x} {cy} 0.0) 1.0 nil)) '
                    f'(if _pe (progn '
                    f'(c:wd_modattrval _pe {_lisp_str("TAG2" if is_child else "TAG1")} {_lisp_str(row.get("TAG", ""))} nil) '
                    f'{part_lisp}'
                    f'(c:wd_modattrval _pe "DESC1" {_lisp_str(row.get("DESC1", ""))} nil) '
                    f'(c:wd_modattrval _pe "DESC2" {_lisp_str(row.get("DESC2", ""))} nil) '
                    f'(c:wd_modattrval _pe "LOC" {_lisp_str(row.get("LOC", "+FIELD"))} nil) '
                    f'(c:wd_modattrval _pe "INST" {_lisp_str(row.get("INST", first_inst))} nil) '
                    f'(entupd _pe)))'
                )
                # Wire segment 3 (Closed-Circuit Return / Supply): H* X4TERM01 (pe_x-7.5) -> Common Rail (rail_x)
                lisp_parts.append(
                    _set_layer_lisp(common_layer) +
                    f'(c:wd_wire_quik \'({pe_x - 7.5} {cy} 0.0) \'({rail_x} {cy} 0.0) nil)'
                )
            else:
                # Pre-wired SPARE channel (Hard Guardrail #9): wire cleanly from HP1WA-D X4TERM_ to dedicated spare terminal ht0001!
                term_x = mx - 30.0
                t_strip = str(args.get("terminal_strip") or (f"-X{rack_idx + 1}" if rack_idx > 0 else ("-X3" if is_do_mod else "-X2")))
                t_num = f"S{slot}.{ch_idx + 1}"
                lisp_parts.append(
                    _set_layer_lisp(wtype) +
                    f'(c:wd_wire_quik \'({mx - 7.0} {cy} 0.0) \'({term_x + 1.25} {cy} 0.0) nil) '
                    f'(setq _tm (_agy_ins "ht0001" \'({term_x} {cy} 0.0) 1.0 nil)) '
                    f'(if _tm (progn '
                    f'(c:wd_modattrval _tm "TAGSTRIP" {_lisp_str(t_strip)} nil) '
                    f'(c:wd_modattrval _tm "TERM01" {_lisp_str(t_num)} nil) '
                    f'{term_lisp}'
                    f'(c:wd_modattrval _tm "LOC" "+MAIN_PNL" nil) '
                    f'(c:wd_modattrval _tm "INST" {_lisp_str(first_inst)} nil) '
                    f'(entupd _tm)))'
                )

        # Draw vertical common rail on left (0VDC return for DO coils/lamps; +24VDC supply for DI switches/sensors) + Signal Arrow
        if wired_ys:
            top_y = wired_ys[0] + 12.0
            pts_y = [top_y, *wired_ys]
            for ya, yb in zip(pts_y[:-1], pts_y[1:]):
                lisp_parts.append(
                    _set_layer_lisp(common_layer) +
                    f'(c:wd_wire_quik \'({rail_x} {ya} 0.0) \'({rail_x} {yb} 0.0) nil)'
                )
            for ty in wired_ys[:-1]:
                lisp_parts.append(
                    f'(if (not (ssget "C" \'({rail_x - 0.35} {ty - 0.35}) \'({rail_x + 0.35} {ty + 0.35}) \'((0 . "INSERT") (2 . "WDDOT")))) '
                    f'(_agy_ins "WDDOT" \'({rail_x} {ty} 0.0) 1.0 nil))'
                )
            arr_blk = "HA1D3" if is_do_mod else "HA1S1"
            lisp_parts.append(
                f'(setq _ca (_agy_ins {_lisp_str(arr_blk)} \'({rail_x} {top_y} 0.0) 1.0 nil)) '
                f'(if _ca (progn (c:wd_modattrval _ca "SIGCODE" {_lisp_str(common_sig)} nil) '
                f'(c:wd_modattrval _ca "WIRENO" {_lisp_str(common_wno)} nil) (entupd _ca)))'
            )

    lisp_body = " ".join(lisp_parts)
    res = _run_acade_lisp_checked(
        lisp_body,
        WIRE_FUNCTIONS,
        auto_save=bool(args.get("auto_save", True)),
        timeout_sec=55.0,
    )
    res.update({
        "modules_rendered": len(mod_items),
        "total_modules": total_modules,
        "total_pages": total_pages,
        "page_index": page_index,
        "has_more_pages": (page_index + 1) < total_pages,
    })
    return res


def tool_acade_sync_panel_footprints(args: dict[str, Any]) -> dict[str, Any]:
    """Query COMP (PAR1_CHLD2='1' AND LOC IN ('+MAIN_PNL','+DOOR')) from Scratch .mdb and insert real .dwg footprints at panel coordinates with VIA_WD_FP XDATA."""
    mdb_path = Path(args["mdb_path"]).resolve()
    if not mdb_path.exists():
        raise FileNotFoundError(f"Scratch database not found: {mdb_path}")
    raw_items = _odbc_query_mdb(
        mdb_path,
        "SELECT TAGNAME, MFG, CAT, LOC, INST, DESC1 FROM [COMP] WHERE PAR1_CHLD2='1' AND LOC IN ('+MAIN_PNL','+DOOR') ORDER BY LOC, TAGNAME",
    )
    items = [
        {"tag": r[0], "mfg": r[1], "cat": r[2], "loc": r[3], "inst": r[4], "desc": r[5]}
        for r in raw_items
    ]
    res: dict[str, Any] = {"count": len(items), "components": items}
    if args.get("run_aefootprint") and res.get("components"):
        project_dir = Path(args["project_dir"]).resolve() if args.get("project_dir") else None
        allow_placeholder = bool(args.get("allow_placeholder", False))
        project_custom = project_dir / "Libs_Custom" / "panel" / "CUSTOM" if project_dir else None
        # Search order: project Libs_Custom (reviewed or placeholder blocks) -> shared Libs\panel\CUSTOM (read-only)
        search_roots = [
            r for r in (
                project_custom,
                Path(os.environ["ACADE_LIBS_DIR"]) / "panel" / "CUSTOM" if os.environ.get("ACADE_LIBS_DIR") else None,
                Path(r"C:\Users\Public\Documents\Autodesk\Acade 2027\Libs\panel\CUSTOM"),
            ) if r is not None
        ]
        placements = args.get("placements") or {}
        enc = args.get("enclosure_size") or {}
        enc_w = float(enc.get("width_mm", 800.0))
        enc_h = float(enc.get("height_mm", 1200.0))
        plate_w = float(enc.get("plate_width_mm", enc_w - 60.0))
        plate_h = float(enc.get("plate_height_mm", enc_h - 60.0))
        door_ox, pnl_ox = 0.0, enc_w + 290.0
        plate_x0, plate_y0 = pnl_ox + (enc_w - plate_w) / 2.0, (enc_h - plate_h) / 2.0

        ins_exprs = [
            '(regapp "VIA_WD_FP")',
            '(setq _doc (vla-get-ActiveDocument (vlax-get-acad-object)))',
            '(if (not (tblobjname "LAYER" "PNL_FOOTPRINT")) (entmake \'((0 . "LAYER") (100 . "AcDbSymbolTableRecord") (100 . "AcDbLayerTableRecord") (2 . "PNL_FOOTPRINT") (70 . 0) (62 . 4) (6 . "CONTINUOUS"))))',
            '(if (not (tblobjname "LAYER" "PNL_ENCLOSURE")) (entmake \'((0 . "LAYER") (100 . "AcDbSymbolTableRecord") (100 . "AcDbLayerTableRecord") (2 . "PNL_ENCLOSURE") (70 . 0) (62 . 7) (6 . "CONTINUOUS"))))',
            '(if (not (tblobjname "LAYER" "PNL_PLATE")) (entmake \'((0 . "LAYER") (100 . "AcDbSymbolTableRecord") (100 . "AcDbLayerTableRecord") (2 . "PNL_PLATE") (70 . 0) (62 . 8) (6 . "CONTINUOUS"))))',
            '(setq _ms (vla-get-ModelSpace _doc))',
            # Draw door & mounting plate outlines in 1:1 mm Model Space
            f'(entmake \'((0 . "LWPOLYLINE") (100 . "AcDbEntity") (8 . "PNL_ENCLOSURE") (100 . "AcDbPolyline") (90 . 4) (70 . 1) (10 {door_ox} 0.0) (10 {door_ox + enc_w} 0.0) (10 {door_ox + enc_w} {enc_h}) (10 {door_ox} {enc_h})))',
            f'(entmake \'((0 . "LWPOLYLINE") (100 . "AcDbEntity") (8 . "PNL_ENCLOSURE") (100 . "AcDbPolyline") (90 . 4) (70 . 1) (10 {pnl_ox} 0.0) (10 {pnl_ox + enc_w} 0.0) (10 {pnl_ox + enc_w} {enc_h}) (10 {pnl_ox} {enc_h})))',
            f'(entmake \'((0 . "LWPOLYLINE") (100 . "AcDbEntity") (8 . "PNL_PLATE") (100 . "AcDbPolyline") (90 . 4) (70 . 1) (10 {plate_x0} {plate_y0}) (10 {plate_x0 + plate_w} {plate_y0}) (10 {plate_x0 + plate_w} {plate_y0 + plate_h}) (10 {plate_x0} {plate_y0 + plate_h})))',
        ]
        if str(SKILL_ROOT / "scripts") not in sys.path:
            sys.path.insert(0, str(SKILL_ROOT / "scripts"))
        import csv as _csv
        from seed_acade_databases import _build_panel_footprint_dwg_if_missing

        fp_catalog: dict[str, dict[str, str]] = {}
        fp_csv = SKILL_ROOT / "templates" / "verified_footprints_catalog.csv"
        if fp_csv.exists():
            with fp_csv.open("r", encoding="utf-8-sig", newline="") as _f:
                for _r in _csv.DictReader(_f):
                    if _r.get("CAT"):
                        fp_catalog[_r["CAT"].strip().upper()] = _r

        placed_tags: list[str] = []
        pnl_x, pnl_y, pnl_row_h = plate_x0 + 65.0, plate_y0 + plate_h - 140.0, 0.0
        door_x, door_y = door_ox + 160.0, enc_h - 320.0
        for idx, comp in enumerate(res["components"]):
            mfg = _normalize_mfg(comp.get("mfg") or "SIEMENS")
            cat_raw = (comp.get("cat") or "").strip().upper()
            if not cat_raw:
                raise ValueError(f"Component '{comp.get('tag')}' has empty CAT in [COMP]; assign catalog before syncing footprints!")
            cat_clean = cat_raw.replace("-", "_").replace("/", "_")
            blknam = f"PNL_{mfg.replace(' ', '_')}_{cat_clean}"
            cat_row = fp_catalog.get(cat_raw)
            dwg_path = next((r / mfg / f"{blknam}.dwg" for r in search_roots if (r / mfg / f"{blknam}.dwg").exists()), None)
            if dwg_path is None:
                if not cat_row or not allow_placeholder or project_custom is None:
                    raise FileNotFoundError(
                        f"Missing panel footprint block for '{comp.get('tag')}' ({mfg} {cat_raw}) in {[str(r) for r in search_roots]} "
                        "(Fail-Closed). Place the manufacturer footprint there, or pass project_dir + allow_placeholder=true "
                        "to build a PLACEHOLDER block (Gatekeeper will block release until it is replaced)."
                    )
                dwg_path = _build_panel_footprint_dwg_if_missing(project_custom.parent, mfg, blknam, cat_row)
            w_mm = float((cat_row or {}).get("W_MM") or 60.0)
            h_mm = float((cat_row or {}).get("H_MM") or 100.0)
            tag = comp.get("tag", "")
            loc = comp.get("loc", "+MAIN_PNL")
            base_tag = tag.split(":")[0]
            if tag in placements:
                x, y = float(placements[tag][0]), float(placements[tag][1])
            elif base_tag in placements and ":" not in tag:
                x, y = float(placements[base_tag][0]), float(placements[base_tag][1])
            elif loc.upper() == "+DOOR":
                x, y = door_x, door_y
                door_x += max(90.0, w_mm + 45.0)
                if door_x > door_ox + enc_w - 120.0:
                    door_x = door_ox + 160.0
                    door_y -= 140.0
            else:
                if pnl_x + w_mm > plate_x0 + plate_w - 40.0:
                    pnl_x = plate_x0 + 65.0
                    pnl_y -= max(210.0, pnl_row_h + 60.0)
                    pnl_row_h = 0.0
                x, y = pnl_x, pnl_y
                pnl_x += w_mm + 18.0
                pnl_row_h = max(pnl_row_h, h_mm)
            ins_exprs.append(
                f'(setq _vfp (vla-InsertBlock _ms (vlax-3d-point {x} {y} 0.0) {_lisp_str(str(dwg_path))} 1.0 1.0 1.0 0.0)) '
                f'(vla-put-Layer _vfp "PNL_FOOTPRINT") '
                f'(setq _fp (vlax-vla-object->ename _vfp)) '
                f'(c:wd_modattrval _fp "P_TAG1" {_lisp_str(tag)} nil) '
                f'(c:wd_modattrval _fp "MFG" {_lisp_str(mfg)} nil) '
                f'(c:wd_modattrval _fp "CAT" {_lisp_str(cat_raw)} nil) '
                f'(c:wd_modattrval _fp "LOC" {_lisp_str(loc)} nil) '
                f'(setq _fped (entget _fp)) '
                f'(entmod (append _fped (list (list -3 (list "VIA_WD_FP" (cons 1000 {_lisp_str(tag)}) (cons 1000 {_lisp_str(mfg)}) (cons 1000 {_lisp_str(cat_raw)})))))) '
                f'(entupd _fp)'
            )
            placed_tags.append(tag)
        # Ensure Paper Space ISO_A3 layout is active (TILEMODE=0) if present on Panel Layout sheets
        ins_exprs.append(
            '(if (member "ISO_A3" (layoutlist)) (progn (setvar "TILEMODE" 0) (setvar "CTAB" "ISO_A3")))'
        )
        if placed_tags:
            _run_acade_lisp_checked(" ".join(ins_exprs), ["c:wd_modattrval"], auto_save=True, timeout_sec=50.0)
        res["placed_footprints"] = len(placed_tags)
    return res


REBUILD_HINT = "save every sheet, then run acade_run_reports_and_retag; place several reports in one acade_execute_plan"
WIRES_CHANGED = "The from/to list is now out of date: run acade_run_reports_and_retag after the last edit."
NUMBER_FUNCTIONS = ["c:wd_putwn", "c:wd_putwnf", "c:ace_get_wnum", "c:wd_getattrval", "c:wd_modattrval", "c:wd_tb_process_one"]


def _number_wires_lisp(replace_unlinked: bool = False) -> str:
    """AutoLISP that numbers every wire network without a number, through ACADE (c:wd_putwnf / c:wd_putwn).

    - Signal arrows give their network a fixed number; the others get sheet + counter, from left to right and top to bottom.
    - Existing numbers are kept. Any wire still without a number, or an arrow that disagrees with its network, is an error.
    - Number blocks that belong to no network (older versions of this tool inserted them) are an error unless
      replace_unlinked is true; then they are deleted first.
    """
    return (
        '(defun _agy_num (w / g) (setq g (c:ace_get_wnum w)) (if (and g (car g) (/= (car g) "")) (car g))) '
        '(defun _agy_wires (/ s i r) (setq i 0 s (ssget "_X" (list (cons 0 "LINE") (cons 410 "Model") '
        f'(cons 8 "{WIRE_LAYER_FILTER}")))) '
        '(repeat (if s (sslength s) 0) (setq r (cons (ssname s i) r) i (1+ i))) r) '
        '(defun _agy_blocks (n / s i r) (setq i 0 s (ssget "_X" (list (cons 0 "INSERT") (cons 410 "Model") (cons 2 n)))) '
        '(repeat (if s (sslength s) 0) (setq r (cons (ssname s i) r) i (1+ i))) r) '
        '(defun _agy_key (w / a b) (setq a (cdr (assoc 10 (entget w))) b (cdr (assoc 11 (entget w)))) '
        '(list (min (car a) (car b)) (max (cadr a) (cadr b)))) '
        '(setq _ws (_agy_wires) _sh nil _fix 0 _new 0 _n 1 _del 0) '
        '(if (setq _wm (_agy_blocks "WD_M")) (setq _sh (c:wd_getattrval (car _wm) "SHEET"))) '
        '(if (and _ws (or (null _sh) (= _sh ""))) (_agy_fail "WD_M has no SHEET number, so the wires cannot be numbered")) '
        # Number blocks that no network owns.
        '(setq _own nil) (foreach _w _ws (setq _g (c:ace_get_wnum _w)) '
        '(if (and _g (cadr _g) (not (member (cadr _g) _own))) (setq _own (cons (cadr _g) _own)))) '
        '(setq _loose (vl-remove-if (function (lambda (b) (member b _own))) (_agy_blocks "WD_WN*"))) '
        + ('(foreach _b _loose (entdel _b) (setq _del (1+ _del))) ' if replace_unlinked else
           '(if _loose (_agy_fail (strcat (itoa (length _loose)) " wire number(s) on this sheet are not linked to any wire. '
           'Show the user, then use replace_unlinked_numbers=true to replace them"))) ')
        + '(foreach _a (_agy_blocks "HA?S*,HA?D*") (setq _p (cdr (assoc 10 (entget _a))) _v (c:wd_getattrval _a "WIRENO")) '
        '(if (and _v (/= _v "")) (foreach _w _ws '
        '(if (and (or (< (distance _p (cdr (assoc 10 (entget _w)))) 1.0) (< (distance _p (cdr (assoc 11 (entget _w)))) 1.0)) '
        '(/= (_agy_num _w) _v)) (progn (c:wd_putwnf _w _v) (setq _fix (1+ _fix))))))) '
        '(foreach _a (_agy_blocks "HA?S*,HA?D*") (setq _p (cdr (assoc 10 (entget _a))) _v (c:wd_getattrval _a "WIRENO")) '
        '(if (and _v (/= _v "")) (foreach _w _ws '
        '(if (and (or (< (distance _p (cdr (assoc 10 (entget _w)))) 1.0) (< (distance _p (cdr (assoc 11 (entget _w)))) 1.0)) '
        '(/= (_agy_num _w) _v)) (_agy_fail (strcat "signal arrow " (c:wd_getattrval _a "SIGCODE") " has wire number " _v '
        '" but its network has " (cond ((_agy_num _w)) (T "none")))))))) '
        '(setq _used (mapcar (function _agy_num) _ws)) '
        '(setq _ord (vl-sort (mapcar (function (lambda (w) (list (_agy_key w) w))) _ws) (function (lambda (a b) '
        '(if (equal (car (car a)) (car (car b)) 0.5) (> (cadr (car a)) (cadr (car b))) (< (car (car a)) (car (car b)))))))) '
        '(foreach _it _ord (setq _w (cadr _it)) (if (null (_agy_num _w)) (progn '
        '(while (member (setq _v (strcat _sh (if (< _n 10) "0" "") (itoa _n))) _used) (setq _n (1+ _n))) '
        '(c:wd_putwn _w _v) (setq _n (1+ _n) _new (1+ _new))))) '
        '(setq _bad 0) (foreach _w _ws (if (null (_agy_num _w)) (setq _bad (1+ _bad)))) '
        '(if (> _bad 0) (_agy_fail (strcat (itoa _bad) " wire(s) could not be numbered"))) '
        '(setq _agy_out (strcat (itoa (length _ws)) " wires numbered, " (itoa _new) " new numbers, " (itoa _fix) '
        '" fixed by signal arrows, " (itoa _del) " unlinked numbers replaced"))'
    )


def _rebuild_project_db() -> None:
    """Rebuild the active project's database from the SAVED drawings, then its from/to tables (WFRM2ALL, WNETLST).

    Nothing may be saved afterwards: ACADE compares each drawing's save time with the database.
    """
    out = _eval_in_acad_lisp(
        f'(progn (vl-load-com) {_lisp_acade_load()} (if (null c:ace_update_WFRM2ALL) "ACADE function c:ace_update_WFRM2ALL is not loaded" '
        '(progn (setq _fd (getvar "FILEDIA") _r (vl-catch-all-apply (function (lambda () (setvar "FILEDIA" 0) '
        '(command "_AEREBUILDDB") (c:ace_update_WFRM2ALL 0))))) (setvar "FILEDIA" _fd) '
        '(cond ((vl-catch-all-error-p _r) (vl-catch-all-error-message _r)) '
        '((> (getvar "CMDACTIVE") 0) "ACADE is waiting for input") (T "OK")))))',
        timeout_sec=180.0,
    )
    if out != "OK":
        raise RuntimeError(f"The sheets are saved, but the project database was not rebuilt: {out}")


def tool_acade_run_reports_and_retag(args: dict[str, Any]) -> dict[str, Any]:
    """Number wires as %S%N through ACADE, update title blocks, save, then rebuild the project database and from/to list."""
    sheet_paths = args.get("sheet_paths") or []
    if STANDARD["formats"]["wire_number"] != "%S%N":
        raise ValueError(f"This tool only numbers wires as %S%N, but the standard says {STANDARD['formats']['wire_number']}.")

    # Read the project and its sheet numbers first, so a project that breaks its standard is refused before any change.
    wdp_descs: dict[str, str] = {}
    wdp_sheets: list[str] = []
    wdp_file: Path | None = None
    if args.get("wdp_path"):
        wdp_file = Path(args["wdp_path"]).resolve()
    elif sheet_paths:
        p0 = Path(sheet_paths[0]).resolve()
        wdp_file = next((w for d in (p0.parent, p0.parent.parent) for w in sorted(d.glob("*.wdp"))), None)
    if wdp_file:
        wdp_descs, wdp_sheets = _parse_wdp_metadata(wdp_file)
    sheet_warnings: list[str] = []
    numbers: dict[str, str] = {}
    if sheet_paths:
        std, cfg = acade_standard.load_project(wdp_file.parent if wdp_file else Path(sheet_paths[0]).resolve().parent, STANDARD)
        given = [Path(sp).name for sp in sheet_paths]
        extra = [n for n in given if n not in wdp_sheets]
        if cfg and extra:
            raise ValueError(f"Sheets not listed in {wdp_file.name if wdp_file else 'a .wdp file'}: {', '.join(extra)}")
        numbers, sheet_warnings = _sheet_numbers(std, cfg, wdp_sheets or given)
        for i, name in enumerate(given, start=1):
            numbers.setdefault(name, f"{i:02d}")

    # Flag 97 renames components that have no fixed tag and separates child contacts from their coils: only on request.
    retag = bool(args.get("retag_components", False))
    tb_update = (
        '(c:wd_tb_process_one 1 (list (list 1 1 1 1 1 1 1 1 0 0 1 1 1))) '
        # wd_tb_process_one can leave DWG_NO empty; use the file name in that case.
        '(if (setq _nss (ssget "X" \'((0 . "INSERT") (2 . "TITLE_BLOCK_A3_BILINGUAL")))) '
        '(progn (setq _ni 0) (while (< _ni (sslength _nss)) '
        '(setq _ne (ssname _nss _ni) _na (entnext _ne)) '
        '(while (and _na (= (cdr (assoc 0 (entget _na))) "ATTRIB")) '
        '(setq _nd (entget _na)) '
        '(if (and (= (strcase (cdr (assoc 2 _nd))) "DWG_NO") (= (cdr (assoc 1 _nd)) "")) '
        '(entmod (subst (cons 1 (vl-filename-base (getvar "DWGNAME"))) (assoc 1 _nd) _nd))) '
        '(setq _na (entnext _na))) (entupd _ne) (setq _ni (1+ _ni))))) '
    )
    number = _number_wires_lisp(bool(args.get("replace_unlinked_numbers", False)))
    auto_save = bool(args.get("auto_save", True))
    res: dict[str, Any] = {"components_retagged": retag, "wire_numbers": {}}
    warnings: list[str] = []
    retag_lisp = "(c:wd_retag_update_noprompts 97 nil) " if retag else ""
    retag_fns = ["c:wd_retag_update_noprompts"] if retag else []
    if not sheet_paths:  # with sheet_paths, only the listed sheets are numbered
        out = _run_acade_lisp_checked(f"{retag_lisp}{number} {tb_update}", NUMBER_FUNCTIONS + retag_fns, auto_save=auto_save, timeout_sec=120.0)
        res["wire_numbers"][out["document"]] = out.get("output", "")
    elif retag:
        _run_acade_lisp_checked(retag_lisp, retag_fns, auto_save=auto_save, timeout_sec=120.0)

    # Stamp WD_M.SHEET and TITLE_BLOCK_A3_BILINGUAL on every given sheet
    total_sh = max(len(wdp_sheets), len(sheet_paths), 1)
    for sp in sheet_paths:
        sp_path = Path(sp).resolve()
        sh_str = numbers[sp_path.name]
        fl = sp_path.name.lower()
        sub = "PANEL" if ("panel" in fl or "-lay-" in fl or "_lay_" in fl) else "SCH"
        tb_map = _build_titleblock_attr_map(wdp_descs, sp_path, sh_str, total_sh, sub=sub)
        if not wdp_descs:  # no project data: keep what is already in the title block
            for field in TITLEBLOCK_FIELDS:
                tb_map.pop(field, None)
        sync_tb_lisp = _lisp_sync_wdm_and_titleblock(sh_str, tb_map)
        tool_autocad_open_or_new({"path": str(sp_path)})
        out = _run_acade_lisp_checked(
            # SHEET is needed before numbering; the second sync restores what wd_tb_process_one overwrites (e.g. DWG_NO).
            f'{sync_tb_lisp} {number} {tb_update} {sync_tb_lisp}',
            NUMBER_FUNCTIONS,
            auto_save=True,
            timeout_sec=120.0,
        )
        res["wire_numbers"][sp_path.name] = out.get("output", "")
    if sheet_paths:
        warnings += sheet_warnings + (_titleblock_warnings(wdp_descs) if wdp_descs else [
            "No .wdp project data found: project fields in the title blocks were not written from the project. Pass wdp_path."
        ])
    if auto_save or sheet_paths:
        _rebuild_project_db()
        res["database_rebuilt"] = True
    else:
        res["database_rebuilt"] = False
        warnings.append("The sheet was not saved, so the project database was not rebuilt and is now out of date.")
    res["warnings"] = warnings
    return res


def tool_acade_place_db_reports_on_drawing(args: dict[str, Any]) -> dict[str, Any]:
    """Query live Project Scratch .mdb (BOM rollup by MFG+CAT+ASSYCODE, WIRE_FROM_TO+fallback, PLCIO, TERMS) and place dynamic AcDbTable (auto-detects PaperSpace on TILEMODE=0)."""
    mdb_path = Path(args["mdb_path"]).resolve()
    report_type = args.get("report_type", "BOM").upper()
    insert_pt = args.get("insert") or [232.0, 280.0, 0.0]
    if not mdb_path.exists():
        raise FileNotFoundError(f"Scratch database not found: {mdb_path}")

    if report_type == "BOM":
        sql = (
            "SELECT MFG, CAT, ASSYCODE, MAX(DESC1) AS DESCR, COUNT(*) AS QTY, MAX(LOC) AS LOCS "
            "FROM [COMP] WHERE PAR1_CHLD2='1' AND CAT IS NOT NULL AND CAT<>'' "
            "GROUP BY MFG, CAT, ASSYCODE ORDER BY MFG, CAT"
        )
        headers = ["MFG", "CATALOG NO.", "DESCRIPTION", "QTY", "LOC"]
    elif report_type == "WIRE_FROM_TO":
        sql = (
            "SELECT w.WIRENO, w.NAM1, w.PIN1, w.NAM2, w.PIN2, wt.WIRECOLOR, wt.WIRESIZE, w.WLAY1 "
            # WIRETYPE has one row per layer and sheet: without the sheet, wires are repeated.
            "FROM [WFRM2ALL] w LEFT JOIN [WIRETYPE] wt ON (w.WLAY1 = wt.LAYNAME AND w.DWGIX1 = wt.DWGIX) ORDER BY w.WIRENO"
        )
        headers = ["WIRE NO", "FROM TAG", "PIN1", "TO TAG", "PIN2", "COLOR", "SIZE", "LAYER"]
    elif report_type == "PLCIO":
        sql = "SELECT TAGNAME, ADDR, TERM, TERMDESC, DESCA FROM [PLCIO] ORDER BY TAGNAME, ADDR"
        headers = ["PLC TAG", "ADDRESS", "TERM", "TERMDESC", "DESCRIPTION"]
    elif report_type == "TERMINAL_PLAN":
        sql = "SELECT TAGSTRIP, TERM, WIRENO, LOC, INST FROM [TERMS] ORDER BY TAGSTRIP, TERM"
        headers = ["STRIP", "TERM", "WIRE NO", "LOC", "INST"]
    elif report_type == "CABLE_SUMMARY":
        sql = (
            "SELECT CBL, COUNT(*) AS CORES, MAX(NAM1) AS FROM_TAG, MAX(NAM2) AS TO_TAG, MAX(WLAY1) AS WIRE_LAYER "
            "FROM [WFRM2ALL] WHERE CBL IS NOT NULL AND CBL<>'' GROUP BY CBL ORDER BY CBL"
        )
        headers = ["CABLE TAG", "CORES", "FROM", "TO", "LAYER"]
    else:
        raise ValueError(f"Unsupported report_type: {report_type}")

    drawings = acade_db.table(mdb_path, "drawings")
    stale = acade_db.stale_drawings(drawings, [Path(d["DWGNAME"]) for d in drawings],
                                    wires=report_type in ("WIRE_FROM_TO", "CABLE_SUMMARY"))
    if stale:
        raise RuntimeError(f"{report_type} not placed, its data is out of date ({REBUILD_HINT}): " + "; ".join(stale))

    # Query errors are raised, and there is no substitute data: a report must never show values that are not in the database.
    raw_rows =_odbc_query_mdb(mdb_path, sql)

    if report_type == "BOM":
        db_rows: list[list[str]] = []
        for r in raw_rows:
            mfg, cat, assy, descr, qty_s, loc = r
            db_rows.append([mfg, cat, descr, qty_s, loc])
            if assy:
                for sub_cat in [s.strip() for s in assy.split(";") if s.strip()]:
                    db_rows.append([mfg, sub_cat, f"ACCESSORY FOR {cat} (ASSYCODE)", qty_s, loc])
    else:
        db_rows = raw_rows
    table_data = [headers] + db_rows
    if len(table_data) == 1:
        return {
            "report_type": report_type,
            "rows": 0,
            "placed": False,
            "warnings": [f"{report_type}: the project database has no rows; nothing was placed. Rebuild it (AEREBUILDDB) and check the drawings."],
        }

    # Auto-detect PaperSpace when active drawing is a Layout sheet (TILEMODE == 0) unless explicitly overridden
    target_space = args.get("space")
    if not target_space:
        try:
            st = tool_autocad_status({})
            ad = st.get("activeDocument") or {}
            target_space = "PaperSpace" if int(ad.get("tilemode", 1)) == 0 else "ModelSpace"
        except Exception:
            target_space = "ModelSpace"

    draw_res = tool_autocad_draw_entities({
        "space": target_space,
        "zoom_extents": False,
        "auto_save": bool(args.get("auto_save", True)),
        "entities": [{
            "type": "table",
            "layer": "GRID_TABLE",
            "insert": insert_pt,
            "rows": len(table_data),
            "cols": len(headers),
            "row_height": 6.0,
            "col_width": 26.0,
            "data": table_data,
        }],
    })
    return {"report_type": report_type, "rows": len(db_rows), "placed": True, "space": target_space, "draw": draw_res}


def tool_acade_insert_cable_and_jumper(args: dict[str, Any]) -> dict[str, Any]:
    """Insert ACADE Cable Marker (VW01 Parent / VW02 Child) and assign real ht0001 attributes (LINKTERM, STRIPSEQ, X1PIN01/X4PIN01) + VIA_WD_* XDATA."""
    cables = args.get("cables") or []
    terminals = args.get("terminals") or []
    auto_save = bool(args.get("auto_save", True))

    lisp_parts: list[str] = ['(regapp "VIA_WD_LNUMBER")', '(regapp "VIA_WD_LTOTAL")', '(regapp "VIA_WD_JUMPERS")']
    for c in cables:
        pt = c["point"]
        is_child = bool(c.get("is_child", False))
        blk = c.get("block_name") or ("VW02" if is_child else "VW01")
        tag_attr = "TAG2" if is_child else "TAG1"
        lisp_parts.append(
            f'(setq _cb (_agy_ins {_lisp_str(blk)} \'({float(pt[0])} {float(pt[1])} 0.0) 1.0 nil)) '
            f'(if _cb (progn '
            f'(c:wd_modattrval _cb {_lisp_str(tag_attr)} {_lisp_str(c.get("tag", "-W1"))} nil) '
            f'(c:wd_modattrval _cb "MFG" {_lisp_str(c.get("mfg", ""))} nil) '
            f'(c:wd_modattrval _cb "CAT" {_lisp_str(c.get("cat", ""))} nil) '
            f'(c:wd_modattrval _cb "DESC1" {_lisp_str(c.get("desc1", ""))} nil) '
            f'(entupd _cb)))'
        )
    for t in terminals:
        pt = t["point"]
        blk = t.get("block_name", "ht0001")
        lnum = t.get("lnumber", "")
        ltot = t.get("ltotal", "")
        jmp = t.get("jumper_id", "")
        xdata_exprs = []
        if lnum:
            xdata_exprs.append(f'(list "VIA_WD_LNUMBER" (cons 1000 {_lisp_str(lnum)}))')
        if ltot:
            xdata_exprs.append(f'(list "VIA_WD_LTOTAL" (cons 1000 {_lisp_str(ltot)}))')
        if jmp:
            xdata_exprs.append(f'(list "VIA_WD_JUMPERS" (cons 1000 {_lisp_str(jmp)}))')
        xd_attach = (
            f'(setq _tmed (entget _tm)) (entmod (append _tmed (list (list -3 {" ".join(xdata_exprs)}))))'
            if xdata_exprs
            else ""
        )
        lisp_parts.append(
            f'(setq _tm (_agy_ins {_lisp_str(blk)} \'({float(pt[0])} {float(pt[1])} 0.0) 1.0 nil)) '
            f'(if _tm (progn '
            f'(c:wd_modattrval _tm "TAGSTRIP" {_lisp_str(t.get("tagstrip", "-X3"))} nil) '
            f'(c:wd_modattrval _tm "TERM01" {_lisp_str(t.get("term", "1"))} nil) '
            f'(c:wd_modattrval _tm "LINKTERM" {_lisp_str(t.get("linkterm", ""))} nil) '
            f'(c:wd_modattrval _tm "STRIPSEQ" {_lisp_str(t.get("stripseq", ""))} nil) '
            f'(c:wd_modattrval _tm "X1PIN01" {_lisp_str(t.get("x1pin", ""))} nil) '
            f'(c:wd_modattrval _tm "X4PIN01" {_lisp_str(t.get("x4pin", ""))} nil) '
            f'{xd_attach} (entupd _tm)))'
        )
    lisp_body = " ".join(lisp_parts)
    return _run_acade_lisp_checked(lisp_body, ["c:wd_insym2", "c:wd_modattrval"], auto_save=auto_save)


def _load_catalog_rows() -> dict[str, dict[str, str]]:
    import csv as _csv

    seed = SKILL_ROOT / "templates" / "catalog_master_seed.csv"
    if not seed.exists():
        return {}
    with seed.open("r", encoding="utf-8-sig", newline="") as f:
        return {(r.get("CAT") or "").strip().upper(): r for r in _csv.DictReader(f)}


def _catalog_mfg(cat: Any) -> str:
    """Manufacturer of a catalog part (never assumed)."""
    row = _load_catalog_rows().get(str(cat or "").strip().upper())
    if not row or not (row.get("MFG") or "").strip():
        raise ValueError(f"'{cat}' or its manufacturer is missing from catalog_master_seed.csv (Fail-Closed).")
    return row["MFG"].strip().upper()


def _skill_module(name: str):
    """Import a script module from the skill's scripts/ folder (shared engineering logic)."""
    if str(SKILL_ROOT / "scripts") not in sys.path:
        sys.path.insert(0, str(SKILL_ROOT / "scripts"))
    return __import__(name)


def tool_acade_select_devices(args: dict[str, Any]) -> dict[str, Any]:
    """Pick MPCB/contactor (DOL) or VFD + input protection, and motor cable, from the skill catalog (no AutoCAD needed)."""
    sel = _skill_module("select_devices")
    return sel.select_motor_feeder(
        motor_cat=args.get("motor_cat"),
        power_kw=args.get("power_kw"),
        in_a=args.get("in_a"),
        starter=str(args.get("starter", "DOL")),
        insulation=str(args.get("insulation", "PVC")),
        k_corr=float(args.get("k_corr", 0.8)),
        length_m=args.get("length_m"),
    )


def _auto_mpcb_for_motor(motor_cat: str) -> str:
    res = _skill_module("select_devices").select_motor_feeder(motor_cat=motor_cat, starter="DOL")
    if not res.get("mpcb"):
        raise ValueError(f"Auto MPCB selection failed for motor '{motor_cat}': {res.get('errors')}")
    return res["mpcb"]["cat"]


STAR_DELTA_LOCKED = (
    "STAR_DELTA_3P is locked (Fail-Closed): it needs a 6-terminal motor block (U1 V1 W1 U2 V2 W2 + PE, "
    "catalog WDBLKNAM 'VMO1_YD6') built with AESYMBUILDER into the project Libs_Custom folder. "
    "VMO13 has no U2/V2/W2 pins, so the Delta/Star contactors cannot be wired to the motor."
)


def _resolve_circuit_args(args: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """Choose the DOL MPCB from motor_cat when none is given, then return (args, reasons not to draw this circuit)."""
    ctype = str(args.get("circuit_type") or "").strip().upper()
    if ctype == "STAR_DELTA_3P":
        return args, [STAR_DELTA_LOCKED]
    if ctype == "DOL_3P" and args.get("motor_cat") and not args.get("mpcb_cat"):
        try:
            args = {**args, "mpcb_cat": _auto_mpcb_for_motor(str(args["motor_cat"]))}
        except ValueError as exc:
            return args, [str(exc)]
    return args, _skill_module("design_checks").power_circuit_errors(ctype, args)


def _read_sheet_state() -> acade_layout.SheetState:
    """Dump the active drawing's Model Space boxes/tags via AutoLISP and parse them (see acade_layout)."""
    out = Path(tempfile.gettempdir()) / "acade_sheet_state.txt"
    out.unlink(missing_ok=True)
    _eval_in_acad_lisp(acade_layout.sheet_dump_lisp(str(out)), timeout_sec=30.0)
    if not out.exists():
        raise RuntimeError("acade_sheet_state: AutoLISP dump produced no output (is a drawing open?).")
    text = out.read_text(encoding="utf-8", errors="replace")
    out.unlink(missing_ok=True)
    return acade_layout.parse_sheet_dump(text)


def tool_acade_sheet_state(args: dict[str, Any]) -> dict[str, Any]:
    """Compact state of the active sheet: busbar Ys, parent/child tags, occupied and free X columns, optional slot suggestion."""
    if args.get("path"):
        tool_autocad_open_or_new({"path": args["path"]})
    state = _read_sheet_state()
    res = state.summary()
    ctype = str(args.get("circuit_type") or "").strip().upper()
    if ctype:
        try:
            res["suggested_origin_x"] = acade_layout.allocate_origin_x(state, ctype)
        except ValueError as exc:
            res["suggested_origin_x"] = None
            res["suggestion_error"] = str(exc)
    return res


def _pending_parents(child_tags: list[str], state: "acade_layout.SheetState | None", mdb_path: str | None) -> list[str]:
    """Child tags whose parent coil is neither on this sheet nor (if mdb_path given) in the project Scratch DB."""
    known = set(state.parent_tags) if state else set()
    if mdb_path and Path(mdb_path).exists():
        try:
            rows = _odbc_query_mdb(Path(mdb_path), "SELECT DISTINCT TAGNAME FROM [COMP] WHERE PAR1_CHLD2='1'")
            known |= {str(r[0]) for r in rows}
        except Exception:
            pass
    return sorted(t for t in child_tags if t not in known)


def _expand_circuit(args: dict[str, Any], origin_x: float) -> dict[str, Any]:
    """Exactly what will be drawn for resolved args (no AutoCAD needed)."""
    ctype = str(args["circuit_type"]).strip().upper()
    circuit = acade_circuits.load(ctype, SKILL_ROOT / "circuits")
    bus_ys = [float(v) for v in args.get("bus_ys") or [272.0, 265.0, 258.0, 251.0, 244.0]]  # L1, L2, L3, N, PE
    return acade_circuits.expand(circuit, args, STANDARD, _catalog_mfg, origin_x, bus_ys)


def _circuit_lisp(drawing: dict[str, Any]) -> str:
    """Wires, dots and arrows first, then the symbols, which cut the wires under them. One block, so one rollback."""
    symbols = [
        _build_symbol_lisp(s["block"], s["point"], s["attributes"], poles=s.get("poles", 1),
                           pole_spacing=s.get("pole_spacing", 10.0), hide=tuple(s.get("hide", ())))
        for s in drawing["symbols"]
    ]
    return " ".join([_wires_lisp(drawing), *symbols])


def tool_acade_insert_verified_circuit(args: dict[str, Any]) -> dict[str, Any]:
    """Draw a circuit from circuits/*.json (BUS_3PH_N_PE, DOL_3P, VFD_3P, PSU_24VDC_PELV, SAFETY_3SK1_2CH)."""
    ctype = str(args["circuit_type"]).strip().upper()
    args, errors = _resolve_circuit_args(args)
    if errors:
        raise ValueError(f"{ctype} not drawn: " + "; ".join(errors))
    layout_note: dict[str, Any] = {}
    state = None
    if ctype in acade_layout.MACRO_EXTENTS and not args.get("skip_layout_check"):
        state = _read_sheet_state()
        if args.get("origin_x") in (None, "", "auto"):
            args = {**args, "origin_x": acade_layout.allocate_origin_x(state, ctype)}
            layout_note = {"origin_x": args["origin_x"], "auto_placed": True}
        else:
            acade_layout.check_explicit_origin(state, ctype, float(args["origin_x"]))
            layout_note = {"origin_x": float(args["origin_x"]), "auto_placed": False}
    x0 = float(args.get("origin_x") if args.get("origin_x") not in (None, "", "auto") else 90.0)

    drawing = _expand_circuit(args, x0)
    lisp = _circuit_lisp(drawing)
    result = {"circuit_type": ctype, "circuit": drawing["circuit"], **layout_note}
    if args.get("dry_run"):
        return {**result, "dry_run": True, "origin_x": x0, **drawing}
    draw_res = _run_acade_lisp_checked(lisp, WIRE_FUNCTIONS, auto_save=bool(args.get("auto_save", True)), timeout_sec=60.0)
    warnings = list(drawing["warnings"])
    pending = _pending_parents(drawing["child_tags"], state, args.get("mdb_path"))
    if pending:
        warnings.append(f"Child contacts {pending} have no parent coil yet: insert the coil (e.g. PLC DO row with VCR1) or Gatekeeper will report orphaned_child_contacts.")
    return {**result, "wires_drawn": len(drawing["wires"]), "wire_layers": sorted({w["layer"] for w in drawing["wires"]}),
            "symbols_groups": len(drawing["symbols"]), "pending_parents": pending, "warnings": warnings, "draw_res": draw_res}


# ---- Project checks and edits. Tools that write only preview by default (dry_run=true).

def _project_files(args: dict[str, Any]) -> tuple[Path, list[Path]]:
    """(.wdp, its sheets) from wdp_path, from project_dir, or from the active ACADE project."""
    if args.get("wdp_path"):
        wdp = Path(args["wdp_path"]).resolve()
    elif args.get("project_dir"):
        found = sorted(Path(args["project_dir"]).resolve().glob("*.wdp"))
        if len(found) != 1:
            raise ValueError(f"{args['project_dir']} must contain exactly one .wdp (found {len(found)}); pass wdp_path.")
        wdp = found[0]
    else:
        if not pipe_available(PIPE_NAME, wait_ms=500):
            raise RuntimeError("AutoCAD is not running: pass project_dir or wdp_path.")
        active = _active_project_state()["active_wdp"]
        if not active:
            raise RuntimeError("ACADE has no active project: pass project_dir or wdp_path.")
        wdp = Path(active)
    if wdp.suffix.lower() != ".wdp" or not wdp.exists():
        raise FileNotFoundError(f"Project file not found: {wdp}")
    return wdp, _wdp_sheet_paths(wdp)


def _project_mdb(args: dict[str, Any], wdp: Path) -> Path:
    mdb = Path(args["mdb_path"]).resolve() if args.get("mdb_path") else acade_db.database_path(wdp, os.environ.get("APPDATA", ""))
    if mdb is None or not mdb.exists():
        raise FileNotFoundError(f"No project database for {wdp.name}: open the project in ACADE and run acade_run_reports_and_retag.")
    return mdb


def tool_acade_query_project(args: dict[str, Any]) -> dict[str, Any]:
    """Read-only lookup in the project database, with a warning if it is older than the drawings."""
    what = str(args["what"])
    if what not in acade_db.SEARCHES:
        raise ValueError(f"what must be one of: {', '.join(acade_db.SEARCHES)}")
    wdp, sheets = _project_files(args)
    mdb = _project_mdb(args, wdp)
    drawings = acade_db.table(mdb, "drawings")
    names = {d["DWGIX"]: Path(d["DWGNAME"]).name for d in drawings}
    rows = acade_db.table(mdb, what)
    if what == "cables":
        rows = [r for r in rows if r["CBL"]]
    find = str(args.get("find") or "").strip().upper()
    if find:
        rows = [r for r in rows if any(find in v.upper() for v in r.values())]
    for r in rows:
        if "DWGIX" in r:
            r["DRAWING"] = names.get(r["DWGIX"], "?")
    limit = max(1, min(int(args.get("limit", 100)), 500))
    return {"project": wdp.as_posix(), "what": what, "total": len(rows), "rows": rows[:limit],
            "stale": acade_db.stale_drawings(drawings, sheets)}


def tool_acade_drawing_properties(args: dict[str, Any]) -> dict[str, Any]:
    """Compare WD_M on every sheet with the standard. Read-only: ACADE documents no function that writes WD_M."""
    wdp, sheets = _project_files(args)
    std, cfg = acade_standard.load_project(wdp.parent, STANDARD)
    mdb = _project_mdb(args, wdp)
    drawings = acade_db.table(mdb, "drawings")
    stale = acade_db.stale_drawings(drawings, sheets, wires=False)
    issues = acade_db.drawing_property_issues(std, drawings, acade_db.table(mdb, "drawing_properties"))
    res: dict[str, Any] = {
        "project": wdp.as_posix(),
        "project_standard": "configured" if cfg else "legacy",
        "matches": not issues and not stale,
        "differences": issues,
        "stale": stale,
    }
    if issues:
        res["manual_steps"] = [
            "Back up the listed sheets.",
            "In Project Manager, right-click each sheet, then Properties > Drawing Properties, and enter the expected values.",
            "Changing the sheet number or the tag or wire number format can change numbers that are already in use: ask the user first.",
            "Save, run acade_run_reports_and_retag and run this check again.",
        ]
    return res


def tool_acade_project_standard(args: dict[str, Any]) -> dict[str, Any]:
    """Check the standard a project is locked to, or lock it to the installed version (preview by default, with a backup)."""
    action = str(args.get("action", "check"))
    if action not in ("check", "lock"):
        raise ValueError("action must be check or lock")
    wdp, sheets = _project_files(args)
    path = wdp.parent / acade_standard.PROJECT_FILE
    installed = f"{STANDARD['standard_id']} {STANDARD['version']}"
    old = acade_standard._read_json(path) if path.exists() else None
    if old is not None and old.get("standard_id") != STANDARD["standard_id"]:
        raise ValueError(f"The project uses standard {old.get('standard_id')}, not {STANDARD['standard_id']}; it cannot be moved by this tool.")
    if old is not None:
        new = {**old, "standard_version": STANDARD["version"]}
    else:
        code = str(args.get("project_code") or "").strip()
        new = acade_standard.project_config(STANDARD, code) if code else None

    issues: list[str] = []
    if new is None:
        issues.append("Legacy project (no acade_project.json). Locking it needs project_code from the user.")
    else:
        with tempfile.TemporaryDirectory() as tmp:  # validate the new file exactly as the loader will
            (Path(tmp) / acade_standard.PROJECT_FILE).write_text(json.dumps(new), encoding="utf-8")
            try:
                std, cfg = acade_standard.load_project(Path(tmp), STANDARD)
                lines = wdp.read_text(encoding="utf-8", errors="replace").splitlines()
                issues += (acade_standard.wdp_errors(std, lines) + acade_standard.family_file_errors(std, wdp.parent)
                           + acade_standard.sheet_errors(std, [p.name for p in sheets], cfg["project_code"]))
            except acade_standard.StandardError as exc:
                issues.append(str(exc))
    res: dict[str, Any] = {
        "project": wdp.as_posix(),
        "installed": installed,
        "locked_to": f"{old.get('standard_id')} {old.get('standard_version')}" if old else None,
        "up_to_date": bool(old) and old == new and not issues,
        "issues": issues,
    }
    if action == "check":
        return res
    if issues:
        raise ValueError("Nothing was changed, the project does not match the standard: " + "; ".join(issues))
    if old == new:
        return {**res, "changed": False}
    backup = path.with_name(f"{path.stem}.{old.get('standard_version')}.bak.json") if old else None
    preview = {**res, "would_write": path.as_posix(), "new_content": new, "backup": backup.as_posix() if backup else None}
    if args.get("dry_run", True):
        return {**preview, "dry_run": True}
    original = path.read_bytes() if old else None
    if backup:
        if backup.exists():
            raise FileExistsError(f"Nothing was changed: {backup} already exists.")
        backup.write_bytes(original)
    try:
        path.write_text(json.dumps(new, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        acade_standard.load_project(wdp.parent, STANDARD)
    except Exception as exc:
        if original is None:
            path.unlink(missing_ok=True)
        else:
            path.write_bytes(original)
        raise RuntimeError(f"The new file was not accepted, so the old one was restored: {exc}") from exc
    return {**res, "locked_to": installed, "up_to_date": True, "changed": True, "backup": backup.as_posix() if backup else None}


def tool_acade_preflight(args: dict[str, Any]) -> dict[str, Any]:
    """Read-only check before drawing: standard, sheets, lock files, database, active project and symbols."""
    wdp, sheets = _project_files(args)
    errors: list[str] = []
    warnings: list[str] = []
    standard = tool_acade_project_standard({"wdp_path": str(wdp)})
    if standard["locked_to"] is None:
        warnings += standard["issues"]
    else:
        errors += standard["issues"]
        if not standard["up_to_date"] and not standard["issues"]:
            errors.append(f"The project is locked to {standard['locked_to']}, installed is {standard['installed']}: preview the change with acade_project_standard.")
    errors += [f"sheet is missing: {p}" for p in sheets if not p.exists()]
    if not sheets:
        errors.append("the project lists no sheets")
    errors += [f"template is missing: {p}" for p in (TEMPLATE_DWT, TEMPLATE_PANEL_DWT) if not p.exists()]
    try:
        mdb = _project_mdb(args, wdp)
        for msg in acade_db.stale_drawings(acade_db.table(mdb, "drawings"), sheets):
            # ACADE marks the from/to list as old on every save: that must not block drawing the next sheet.
            (warnings if acade_db.STALE_WIRES in msg else errors).append(f"database is out of date: {msg}")
    except (FileNotFoundError, acade_db.DatabaseError) as exc:
        mdb = None
        errors.append(str(exc))

    running = pipe_available(PIPE_NAME, wait_ms=500)
    opened: list[str] = []
    if running:
        state = _active_project_state()
        if not state["active_wdp"] or not _same_path(state["active_wdp"], wdp):
            errors.append(f"the active project is {state['active_wdp'] or '(none)'}: switch with acade_active_project")
        elif not state["drawing_in_project"]:
            warnings.append(f"the active drawing {state['active_drawing'] or '(unsaved)'} is not in the project")
        blocks = sorted({s["block"] for name in acade_circuits.available(SKILL_ROOT / "circuits")
                         for s in acade_circuits.load(name, SKILL_ROOT / "circuits")["symbols"]})
        blocks += ["vt0001", "VW01", "VW02", *{v for k, v in SECOND_POLE_BLOCK_MAP.items() if k in blocks}]
        raw = _eval_in_acad_lisp(
            '(progn (vl-load-com) (setq _r "") (vlax-for _d (vla-get-Documents (vlax-get-acad-object)) '
            '(setq _r (strcat _r (vla-get-FullName _d) "\\n"))) '
            '(setq _l (nth 1 (nth 4 (c:wd_proj_wdp_data)))) (strcat _r "|" (if (= (type _l) \'STR) _l "")))',
            timeout_sec=30.0,
        )
        docs, _, libraries = raw.partition("|")  # ACADE returns the symbol folders with their real paths
        opened = [d for d in docs.splitlines() if d.strip()]
        folders = [Path(p.strip()) for p in libraries.split(";") if p.strip()]
        missing = [b for b in blocks if not any((f / f"{b}.dwg").exists() for f in folders)]
        if missing:
            errors.append(f"symbols not found in {libraries or '(no library folder)'}: {', '.join(missing)}")
    else:
        warnings.append("AutoCAD is not running: the active project, open drawings and symbols were not checked")
    for sheet in sheets:
        if sheet.with_suffix(".dwl").exists() and not any(_same_path(sheet, d) for d in opened):
            (errors if running else warnings).append(
                f"{sheet.name} has a lock file but is not open in this AutoCAD: it may be open elsewhere (do not delete the .dwl)")
    return {"ready": not errors, "project": wdp.as_posix(), "mdb": mdb.as_posix() if mdb else None,
            "autocad_running": running, "errors": errors, "warnings": warnings}


def _read_component(handle: str) -> dict[str, Any]:
    """Block name, tag, kind (1 parent, 2 child) and attribute values of one Model Space block."""
    if not re.fullmatch(r"[0-9A-Fa-f]{1,16}", handle):
        raise ValueError(f"'{handle}' is not an AutoCAD handle")
    raw = _eval_in_acad_lisp(
        f'(progn (vl-load-com) {_lisp_acade_load()} (setq _e (handent "{handle}") _d (if _e (entget _e))) '
        '(cond ((null _d) "ERR no object has this handle") '
        '((or (/= "INSERT" (cdr (assoc 0 _d))) (/= "Model" (cdr (assoc 410 _d)))) "ERR this is not a block in Model Space") '
        '(T (setq _t (c:ace_get_tag_attrval _e nil) _r (strcat (cdr (assoc 2 _d)) "\\n" (if _t (vl-princ-to-string (nth 2 _t)) "0") "\\n" '
        '(if _t (vl-princ-to-string (car _t)) "")) _a (entnext _e)) '
        '(while (and _a (= "ATTRIB" (cdr (assoc 0 (entget _a))))) (setq _r (strcat _r "\\n" (strcase (cdr (assoc 2 (entget _a)))) "=" '
        '(cdr (assoc 1 (entget _a)))) _a (entnext _a))) _r)))'
    )
    lines = raw.split("\n")
    if raw.startswith("ERR ") or len(lines) < 3:
        raise ValueError(f"{handle}: {raw[4:] or 'could not be read'}")
    attrs = dict(line.split("=", 1) for line in lines[3:] if "=" in line)
    return {"handle": handle.upper(), "block": lines[0], "kind": lines[1], "tag": lines[2], "attributes": attrs}


def tool_acade_edit_component(args: dict[str, Any]) -> dict[str, Any]:
    """Change attributes of one component through ACADE, after checking its parent/child symbols and its part."""
    changes = {str(k).upper(): str(v) for k, v in dict(args["attributes"]).items()}
    comp = _read_component(str(args["handle"]).strip())
    state = _active_project_state()
    wdp, sheets = _project_files({"wdp_path": state["active_wdp"]} if state["active_wdp"] else args)
    std, _cfg = acade_standard.load_project(wdp.parent, STANDARD)
    mdb = _project_mdb(args, wdp)
    drawings = acade_db.table(mdb, "drawings")
    # The active sheet is read live below, so only the other sheets must be up to date in the database.
    stale = acade_db.stale_drawings(
        [d for d in drawings if not _same_path(d["DWGNAME"], state["active_drawing"] or "")],
        [p for p in sheets if not _same_path(p, state["active_drawing"] or "")], wires=False)
    if stale:
        raise RuntimeError(f"Nothing was changed, the database is out of date ({REBUILD_HINT}): " + "; ".join(stale))

    def bare(tag: str) -> str:
        return tag.strip().upper().lstrip("-")

    here = {d["DWGIX"] for d in drawings if state["active_drawing"] and _same_path(d["DWGNAME"], state["active_drawing"])}
    other = [c for c in acade_db.table(mdb, "components") if c["DWGIX"] not in here]
    sheet = _read_sheet_state()
    tag = bare(comp["tag"])
    on_sheet = [bare(t) for o in sheet.objects for t in (o.tag1, o.tag2) if t]
    related = max(0, on_sheet.count(tag) - 1) + sum(bare(c["TAGNAME"]) == tag for c in other)
    parents = {bare(o.tag1) for o in sheet.objects if o.tag1} | {bare(c["TAGNAME"]) for c in other if c["PAR1_CHLD2"] == "1"}
    errors, warnings = _skill_module("design_checks").component_change_issues(
        std, _skill_module("select_devices").load_catalog(), comp, changes, related, parents)
    before = {k: comp["attributes"].get(k) for k in changes}
    res: dict[str, Any] = {"handle": comp["handle"], "tag": comp["tag"], "block": comp["block"], "related_symbols": related,
                           "before": before, "after": changes, "warnings": warnings}
    if errors:
        raise ValueError(f"{comp['tag']} was not changed: " + "; ".join(errors))
    if all(before[k] == v for k, v in changes.items()):
        return {**res, "changed": False}
    if args.get("dry_run", True):
        return {**res, "dry_run": True}
    steps = []
    for key, value in changes.items():
        k, new, old = _lisp_str(key), _lisp_str(value), _lisp_str(str(before[key]))
        steps.append(
            f'(if (/= (c:wd_getattrval _e {k}) {old}) (_agy_fail (strcat {k} " changed after the check"))) '
            f'(if (or (/= 1 (c:wd_modattrval _e {k} {new} nil)) (/= (c:wd_getattrval _e {k}) {new})) '
            f'(_agy_fail (strcat "ACADE did not accept " {k})))'
        )
    _run_acade_lisp_checked(
        f'(setq _e (handent "{comp["handle"]}")) {" ".join(steps)} (entupd _e)',
        ["c:wd_getattrval", "c:wd_modattrval"], auto_save=bool(args.get("auto_save", True)),
    )
    warnings.append(WIRES_CHANGED)
    return {**res, "changed": True}


def _read_wire_types() -> list[dict[str, Any]]:
    """Wire layers of the active drawing: stored colour and size, number of wires, and differences."""
    raw = _eval_in_acad_lisp(
        f'(progn {LISP_HELPERS} (setq _r "" _l (tblnext "LAYER" T)) (while _l (setq _n (cdr (assoc 2 _l))) '
        f'(if (wcmatch (strcase _n) "{WIRE_LAYER_FILTER}") (progn (setq _v (_agy_wtget _n) '
        '_s (ssget "_X" (list (cons 0 "LINE") (cons 410 "Model") (cons 8 _n)))) '
        '(setq _r (strcat _r _n "|" (if (car _v) (car _v) "") "|" (if (cadr _v) (cadr _v) "") "|" '
        '(itoa (if _s (sslength _s) 0)) "\\n")))) (setq _l (tblnext "LAYER"))) _r)'
    )
    allowed = set(acade_standard.wire_layers(STANDARD))
    out: list[dict[str, Any]] = []
    for line in raw.splitlines():
        parts = line.split("|")
        if len(parts) != 4:
            continue
        layer, colour, size, count = parts
        named = acade_standard.wire_type(layer)
        stored = (colour, size)
        status = ("not in the standard" if layer not in allowed else "ok" if stored == named
                  else "no data" if stored == ("", "") else "different data")
        out.append({"layer": layer, "colour": colour, "size": size, "wires": int(count), "status": status})
    return out


def tool_acade_manage_wire_types(args: dict[str, Any]) -> dict[str, Any]:
    """List wire types, fill in missing colour and size, or move wires to another size of the same conductor."""
    action = str(args.get("action", "list"))
    dry_run = bool(args.get("dry_run", True))
    auto_save = bool(args.get("auto_save", True))
    if action not in ("list", "fill", "move"):
        raise ValueError("action must be list, fill or move")
    if action in ("list", "fill"):
        types = _read_wire_types()
        missing = [t["layer"] for t in types if t["status"] == "no data"]
        res: dict[str, Any] = {"wire_types": types, "missing_data": missing,
                               "problems": [t for t in types if t["status"] in ("different data", "not in the standard") and t["wires"]]}
        if action == "list":
            return res
        if dry_run or not missing:
            return {**res, "dry_run": dry_run, "would_fill": missing}
        current = '(setq _cl (getvar "CLAYER")) '
        body = current + " ".join(_set_layer_lisp(layer) for layer in missing) + '(setvar "CLAYER" _cl)'
        _run_acade_lisp_checked(body, WIRE_FUNCTIONS, auto_save=auto_save)
        return {**res, "filled": missing}

    source, target = str(args.get("from_layer") or ""), str(args.get("to_layer") or "")
    numbers = [str(n) for n in args.get("wire_numbers") or []]
    if not numbers or not str(args.get("size_source") or "").strip():
        raise ValueError("move needs wire_numbers and size_source (the calculation that confirms the new size)")
    if target not in acade_standard.wire_layers(STANDARD):
        raise ValueError(f"to_layer '{target}' is not a wire layer of the standard")
    if source == target or acade_standard.wire_type(source) is None or source.rsplit("_", 1)[0] != target.rsplit("_", 1)[0]:
        raise ValueError("move only changes the size: from_layer and to_layer must be the same conductor and colour")
    wanted = " ".join(_lisp_str(n) for n in numbers)
    collect = (
        f'(setq _ms nil _s (ssget "_X" (list (cons 0 "LINE") (cons 410 "Model") (cons 8 {_lisp_str(source)}))) _i 0) '
        '(repeat (if _s (sslength _s) 0) (setq _w (ssname _s _i) _g (car (c:ace_get_wnum _w)) _i (1+ _i)) '
        f'(if (member _g (list {wanted})) (setq _ms (cons (list _w _g) _ms)))) '
    )
    raw = _eval_in_acad_lisp(
        f'(progn (vl-load-com) {_lisp_acade_load()} {collect} (setq _r "") '
        '(foreach _m _ms (setq _r (strcat _r (cdr (assoc 5 (entget (car _m)))) "|" (cadr _m) "\\n"))) _r)',
        timeout_sec=60.0,
    )
    wires = [dict(zip(("handle", "wire_number"), line.split("|", 1))) for line in raw.splitlines() if "|" in line]
    absent = sorted(set(numbers) - {w["wire_number"] for w in wires})
    if absent:
        raise ValueError(f"Nothing was changed: no wire on {source} has number {', '.join(absent)}")
    res = {"from_layer": source, "to_layer": target, "size_source": args["size_source"], "wires": wires}
    if dry_run:
        return {**res, "dry_run": True}
    body = (
        f'(setq _cl (getvar "CLAYER")) {_set_layer_lisp(target)} (setvar "CLAYER" _cl) {collect} '
        f'(if (/= (length _ms) {len(wires)}) (_agy_fail "the wires changed after the check")) '
        f'(foreach _m _ms (setq _d (entget (car _m))) (if (null (entmod (subst (cons 8 {_lisp_str(target)}) (assoc 8 _d) _d))) '
        '(_agy_fail "a wire could not be moved"))) '
        f'(foreach _m _ms (if (or (/= (cdr (assoc 8 (entget (car _m)))) {_lisp_str(target)}) '
        '(/= (car (c:ace_get_wnum (car _m))) (cadr _m))) (_agy_fail "a wire lost its layer or number")))'
    )
    _run_acade_lisp_checked(body, WIRE_FUNCTIONS + ["c:ace_get_wnum"], auto_save=auto_save, timeout_sec=60.0)
    return {**res, "moved": len(wires), "warnings": [
        "Other parts of these networks can still have another size, for example behind a terminal.",
        WIRES_CHANGED]}


def tool_acade_sync_signals(args: dict[str, Any]) -> dict[str, Any]:
    """Find signal arrows without a partner and update numbers and cross-references of the unambiguous ones."""
    state = _active_project_state()
    if not state["active_wdp"] or not state["drawing_in_project"]:
        raise RuntimeError("Open a sheet of the active project first.")
    wdp, sheets = _project_files({"wdp_path": state["active_wdp"]})
    mdb = _project_mdb(args, wdp)
    drawings = acade_db.table(mdb, "drawings")
    stale = acade_db.stale_drawings(drawings, sheets, wires=False)
    if stale:
        raise RuntimeError(f"Nothing was changed, the database is out of date ({REBUILD_HINT}): " + "; ".join(stale))
    here = {d["DWGIX"] for d in drawings if _same_path(d["DWGNAME"], state["active_drawing"])}
    read = (
        f'(progn (vl-load-com) {_lisp_acade_load()} (setq _r "" _i 0 '
        '_s (ssget "_X" (list (cons 0 "INSERT") (cons 410 "Model") (cons 2 "HA?S*,HA?D*")))) '
        '(repeat (if _s (sslength _s) 0) (setq _a (ssname _s _i) _i (1+ _i)) '
        '(setq _r (strcat _r (cdr (assoc 5 (entget _a))) "|" (strcase (substr (cdr (assoc 2 (entget _a))) 4 1)) '
        '(apply (function strcat) (mapcar (function (lambda (k) (strcat "|" (cond ((c:wd_getattrval _a k)) (T ""))))) '
        '(list "SIGCODE" "WIRENO" "XREF"))) "\\n"))) _r)'
    )

    def arrows() -> list[dict[str, str]]:
        keys = ("HDL", "TYP", "SIGCODE", "WIRENO", "XREF")
        return [dict(zip(keys, ln.split("|"))) for ln in _eval_in_acad_lisp(read).splitlines() if ln.count("|") == 4]

    before = arrows()
    others = [s for s in acade_db.table(mdb, "signals") if s["DWGIX"] not in here]
    clear, issues = acade_db.signal_pairs(before, others)
    handles = [a["HDL"] for a in before if a["SIGCODE"] in clear]
    res: dict[str, Any] = {"sheet": state["active_drawing"], "arrows": before, "clear_codes": sorted(clear), "issues": issues}
    if args.get("dry_run", True):
        return {**res, "dry_run": True, "would_update": handles}
    if not handles:
        return {**res, "updated": 0}
    checks = " ".join(
        f'(if (/= (c:wd_getattrval (handent "{a["HDL"]}") "WIRENO") {_lisp_str(clear[a["SIGCODE"]])}) '
        f'(_agy_fail {_lisp_str("signal " + a["SIGCODE"] + " did not get wire number " + clear[a["SIGCODE"]])}))'
        for a in before if a["TYP"] == "D" and a["SIGCODE"] in clear
    )
    _run_acade_lisp_checked(
        f'(c:ace_sig_update (list 1 1 1 0 (list {" ".join(f"(handent {chr(34)}{h}{chr(34)})" for h in handles)}) nil)) {checks}',
        ["c:ace_sig_update", "c:wd_getattrval"], auto_save=bool(args.get("auto_save", True)), timeout_sec=90.0,
    )
    return {**res, "arrows": arrows(), "updated": len(handles),
            "warnings": [WIRES_CHANGED,
                         "Run this on every sheet that has arrows of these signals."]}


PROJECT_EDIT_TOOLS = {"acade_edit_component", "acade_manage_wire_types", "acade_sync_signals"}

PLAN_TOOLS = (
    "autocad_open_or_new",
    "acade_select_devices",
    "acade_sheet_state",
    "acade_insert_verified_circuit",
    "acade_insert_schematic_symbol",
    "acade_draw_smart_wires_and_arrows",
    "acade_insert_cable_and_jumper",
    "acade_build_plc_from_csv",
    "acade_sync_panel_footprints",
    "acade_place_db_reports_on_drawing",
    "acade_run_reports_and_retag",
    "acade_electrical_audit",
)
PLAN_DRAWING_TOOLS = {
    "acade_insert_verified_circuit", "acade_insert_schematic_symbol", "acade_draw_smart_wires_and_arrows",
    "acade_insert_cable_and_jumper", "acade_build_plc_from_csv", "acade_sync_panel_footprints", "acade_place_db_reports_on_drawing",
}
PLAN_SAVE_BEFORE = {"autocad_open_or_new", "acade_run_reports_and_retag", "acade_electrical_audit"}
PLAN_PARENT_TAG_ARGS = ("mpcb_tag", "mcb_tag", "motor_tag", "vfd_tag", "psu_tag", "safety_tag", "estop_tag")
PLAN_MAX_STEPS = 200


def _tool_schema(name: str) -> dict[str, Any]:
    return next((t["inputSchema"] for t in TOOLS if t["name"] == name), {})


def _preview_step(tool: str, args: dict[str, Any]) -> tuple[list[str], dict[str, Any]]:
    """(errors, what this step will draw). Uses the same code as the drawing itself and never calls AutoCAD."""
    try:
        if tool == "acade_insert_verified_circuit":
            resolved, errors = _resolve_circuit_args(args)
            if errors:
                return errors, {}
            ctype, origin = str(resolved["circuit_type"]).strip().upper(), resolved.get("origin_x")
            # Only the open sheet can decide an automatic position; the preview then uses a position that always fits.
            auto = ctype in acade_layout.MACRO_EXTENTS and origin in (None, "", "auto")
            drawing = _expand_circuit(resolved, 100.0 if auto or origin in (None, "") else float(origin))
            _circuit_lisp(drawing)  # checks the safe zone, title block, parent/child and wire layers
            note = {"position": "chosen when drawn: x values below are examples (origin_x=100), everything else is exact"}
            return [], {**drawing, **(note if auto else {})}
        if tool == "acade_insert_schematic_symbol":
            errors = _symbol_errors(args)
            attrs = dict(args.get("attributes") or {})
            return errors, {} if errors else {"symbols": [{
                "block": args["block_name"], "point": args["point"], "attributes": attrs,
                "poles": int(args.get("poles", 1)), "pole_spacing": float(args.get("pole_spacing", 10.0))}]}
        if tool == "acade_draw_smart_wires_and_arrows":
            _wires_lisp(args)
            drawing = {"wires": _split_wires_at_dots(args.get("wires") or [], args.get("dots") or []),
                       "dots": args.get("dots") or [], "arrows": args.get("arrows") or []}
            notes = _wire_layer_warnings([str(w["layer"]) for w in drawing["wires"]])
            return [], {**drawing, "warnings": notes}
    except (ValueError, KeyError, TypeError, IndexError) as exc:
        return [f"{type(exc).__name__}: {exc}" if isinstance(exc, (KeyError, TypeError, IndexError)) else str(exc)], {}
    # These steps depend on files, the database or the open sheet, so only their inputs can be shown.
    return [], {"inputs": args}


def _validate_plan(steps: Any) -> list[str]:
    """Check the whole plan before anything is drawn: tool names, required args, enums, duplicate parent tags, motor protection."""
    errors: list[str] = []
    if not isinstance(steps, list) or not steps:
        return ["steps must be a non-empty list of {tool, args}"]
    if len(steps) > PLAN_MAX_STEPS:
        return [f"plan has {len(steps)} steps (max {PLAN_MAX_STEPS}); split it per sheet"]
    tag_owner: dict[str, int] = {}
    for i, st in enumerate(steps):
        if not isinstance(st, dict) or "tool" not in st:
            errors.append(f"step {i}: must be an object with 'tool' and 'args'")
            continue
        tool, a = st["tool"], st.get("args") or {}
        if tool not in PLAN_TOOLS:
            errors.append(f"step {i}: tool '{tool}' not allowed in a plan (allowed: {', '.join(PLAN_TOOLS)})")
            continue
        schema = _tool_schema(tool)
        for req in schema.get("required") or []:
            if req not in a:
                errors.append(f"step {i} ({tool}): missing required '{req}'")
        for key, spec in (schema.get("properties") or {}).items():
            if key in a and "enum" in spec and a[key] not in spec["enum"]:
                errors.append(f"step {i} ({tool}): {key}={a[key]!r} not in {spec['enum']}")
        if a.get("dry_run"):
            errors.append(f"step {i} ({tool}): set dry_run on the plan, not on a step")
        if tool == "acade_build_plc_from_csv" and a.get("csv_path"):
            errors.extend(f"step {i} ({tool}): {msg}" for msg in _plc_errors(a))
        step_errors, preview = _preview_step(tool, a)
        errors.extend(f"step {i} ({a.get('circuit_type') or tool}): {msg}" for msg in step_errors)
        # With the drawing known, tags that come from a circuit's defaults are compared too.
        symbols = preview.get("symbols") or []
        tags = {str(s["attributes"]["TAG1"]) for s in symbols if s["attributes"].get("TAG1")}
        tags |= {str(a[k]) for k in PLAN_PARENT_TAG_ARGS if a.get(k)}
        for t in tags:
            if t in tag_owner and tag_owner[t] != i:
                errors.append(f"step {i}: parent tag {t} already used by step {tag_owner[t]}")
            tag_owner.setdefault(t, i)
    return errors


def _compact_result(out: Any) -> Any:
    """Keep what the agent needs to decide the next step; drop bulky raw LISP/pipe payloads."""
    if not isinstance(out, dict):
        return out
    keep: dict[str, Any] = {}
    for k, v in out.items():
        if k in ("wire_res", "sym_res", "components", "raw"):
            continue
        if isinstance(v, (str, int, float, bool)) or v is None:
            keep[k] = v
        elif isinstance(v, list) and len(v) <= 20:
            keep[k] = v
        elif isinstance(v, list):
            keep[k] = v[:20] + [f"... {len(v) - 20} more"]
        elif k in ("counts", "mpcb", "contactor", "vfd", "motor_cable", "input_protection"):
            keep[k] = v
    return keep


def _plan_save() -> None:
    _eval_in_acad_lisp("(progn " + _lisp_autosave_snippet().strip() + " T)", timeout_sec=60.0)


def _plan_set_mark() -> int:
    """Set the plan's UNDO mark and return how many marks existed before it."""
    return int(_eval_in_acad_lisp(
        '(progn (setq _agy_m0 (getvar "UNDOMARKS")) (vl-cmdf "_.UNDO" "_Mark") '
        '(if (<= (getvar "UNDOMARKS") _agy_m0) (exit)) (itoa _agy_m0))'
    ))


def _plan_rollback(marks_before: int) -> bool:
    """Undo back to the plan's own mark; True only if UNDOMARKS is back to its value before that mark.

    ACADE sets its own UNDO marks while drawing, so a single Back only reaches the latest of them.
    Back never runs once the count is down to marks_before, so earlier work is not undone.
    """
    left = _eval_in_acad_lisp(
        f'(progn {_lisp_undo_to(str(marks_before))} (itoa (getvar "UNDOMARKS")))',
        timeout_sec=120.0,
    )
    return int(left) == marks_before


def tool_acade_execute_plan(args: dict[str, Any]) -> dict[str, Any]:
    """Validate a whole multi-step plan, then run it with one save per sheet and UNDO rollback of the current sheet on failure."""
    steps = args.get("steps")
    errors = _validate_plan(steps)
    if errors:
        return {"ok": False, "phase": "validate", "errors": errors}
    if args.get("dry_run"):
        return {"ok": True, "phase": "validate", "steps": len(steps),
                "preview": [{"step": i, "tool": st["tool"], **_preview_step(st["tool"], st.get("args") or {})[1]}
                            for i, st in enumerate(steps)]}

    results: list[dict[str, Any]] = []
    mark_set = False
    marks_before = 0
    dirty = False
    sheets_saved = 0
    for i, st in enumerate(steps):
        tool, a = st["tool"], dict(st.get("args") or {})
        try:
            if tool in PLAN_SAVE_BEFORE and dirty:
                _plan_save()
                sheets_saved += 1
                dirty = False
                # Saved work must not be undone later, and the next tool may switch to another drawing.
                mark_set = False
            if tool in PLAN_SAVE_BEFORE:
                mark_set = False
            if tool == "acade_run_reports_and_retag" and not args.get("allow_outside_project"):
                _require_drawing_in_project()
            if tool in PLAN_DRAWING_TOOLS and not mark_set:
                if not args.get("allow_outside_project"):
                    _require_drawing_in_project()
                marks_before = _plan_set_mark()
                mark_set = True
            # acade_run_reports_and_retag saves by itself: its database must be rebuilt after the last save.
            if tool in PLAN_DRAWING_TOOLS and "auto_save" in (_tool_schema(tool).get("properties") or {}):
                a["auto_save"] = False
            out = HANDLERS[tool](a)
            if tool == "autocad_open_or_new":
                mark_set = False
            if tool in PLAN_DRAWING_TOOLS:
                dirty = True
            results.append({"step": i, "tool": tool, "ok": True, "result": _compact_result(out)})
        except Exception as exc:
            rolled_back = False
            if mark_set:
                try:
                    rolled_back = _plan_rollback(marks_before)
                except Exception:
                    rolled_back = False
            return {
                "ok": False,
                "phase": "execute",
                "failed_step": i,
                "tool": tool,
                "error": str(exc),
                "rolled_back_current_sheet": rolled_back,
                "sheets_saved_before_failure": sheets_saved,
                "completed": results,
            }
    if dirty:
        _plan_save()
        sheets_saved += 1
    warnings = [w for r in results for w in (r["result"].get("warnings") or [])] if results else []
    pending = sorted({p for r in results for p in (r["result"].get("pending_parents") or [])})
    return {"ok": True, "phase": "execute", "steps": len(results), "sheets_saved": sheets_saved,
            "pending_parents": pending, "warnings": warnings, "results": results}


def tool_acade_electrical_audit(args: dict[str, Any]) -> dict[str, Any]:
    """Run Fail-Closed Database + DWG Gatekeeper v3.3 audit on Project Scratch .mdb and project_dir (both required)."""
    mdb_path = Path(args["mdb_path"]).resolve()
    if not args.get("project_dir"):
        raise ValueError("FAIL-CLOSED: project_dir is required (Gatekeeper v3.3 never passes without inspecting every DWG).")
    cmd = [sys.executable, str(AUDIT_SCRIPT), "--mdb", str(mdb_path), "--project-dir", str(Path(args["project_dir"]).resolve())]
    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=1800,
    )
    if proc.returncode not in (0, 2):
        raise RuntimeError((proc.stderr or proc.stdout or "Audit script failed").strip())
    return json.loads(proc.stdout.strip())


PROJECT_ARGS = {
    "project_dir": {"type": "string", "description": "Folder with exactly one .wdp. Omit to use the active ACADE project."},
    "wdp_path": {"type": "string", "description": "Full path of the .wdp, instead of project_dir."},
}
MDB_ARG = {"type": "string", "description": "Project database. Omit to use the one ACADE named after the .wdp."}

TOOLS = [
    {
        "name": "autocad_status",
        "description": "Inspect the running Autodesk AutoCAD 2027 instance via in-process .NET Add-in Named Pipe: active document, open documents, active layout, DBMOD, CMDACTIVE, and $INSUNITS.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "autocad_open_or_new",
        "description": "Open a .dwg/.dxf file or create a new 1:1 mm drawing with ISO linetypes, VN_ARIAL font, and ISO_MM DimStyle.",
        "inputSchema": {
            "type": "object",
            "properties": {"path": {"type": "string", "description": "Absolute path to .dwg/.dxf. Omit to create a new 1:1 mm drawing."}},
        },
    },
    {
        "name": "autocad_run_command",
        "description": "Execute an AutoCAD command or AutoLISP expression in-process via Named Pipe and auto-save if titled. In the electrical profile only ZOOM E, REGEN, REGENALL, QSAVE and AEREBUILDDB are allowed, without auto-save.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "command": {"type": "string", "description": "AutoCAD command or LISP expression."},
                "auto_save": {"type": "boolean", "default": True, "description": "Auto-save the active drawing after executing."},
            },
            "required": ["command"],
        },
    },
    {
        "name": "autocad_reload_file",
        "description": "Reload a .dwg/.dxf tab in AutoCAD via in-process .NET Add-in safely (backs up unsaved edits if DBMOD != 0 unless force=true).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "target_path": {"type": "string", "description": "Target .dwg/.dxf path to reload."},
                "source_path": {"type": "string", "description": "Optional staged file to move onto target_path while unlocked."},
                "force": {"type": "boolean", "default": False, "description": "Skip DBMOD backup when true."},
            },
            "required": ["target_path"],
        },
    },
    {
        "name": "autocad_draw_entities",
        "description": "Draw CAD entities (line, circle, arc, lwpolyline, text, mtext, hatch, insert_block, mleader, table, dim_aligned, dim_linear, dim_diameter) directly into ModelSpace or PaperSpace inside an atomic .NET Transaction (auto-rollback on error) and auto-save.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "space": {"type": "string", "enum": ["ModelSpace", "PaperSpace"], "default": "ModelSpace"},
                "zoom_extents": {"type": "boolean", "default": True},
                "auto_save": {"type": "boolean", "default": True},
                "entities": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "type": {"type": "string", "enum": ["line", "circle", "arc", "lwpolyline", "text", "mtext", "hatch", "insert_block", "mleader", "table", "dim_aligned", "dim_linear", "dim_diameter"]},
                            "layer": {"type": "string"},
                            "color": {"type": "integer"},
                            "linetype": {"type": "string"},
                            "lineweight": {"type": "integer"},
                            "p1": {"type": "array", "items": {"type": "number"}},
                            "p2": {"type": "array", "items": {"type": "number"}},
                            "center": {"type": "array", "items": {"type": "number"}},
                            "radius": {"type": "number"},
                            "start_angle_rad": {"type": "number"},
                            "end_angle_rad": {"type": "number"},
                            "points": {"type": "array", "items": {"type": "array", "items": {"type": "number"}}},
                            "closed": {"type": "boolean"},
                            "text": {"type": "string"},
                            "insert": {"type": "array", "items": {"type": "number"}},
                            "height": {"type": "number"},
                            "width": {"type": "number"},
                            "pattern": {"type": "string"},
                            "scale": {"type": "number"},
                            "boundary_points": {"type": "array", "items": {"type": "array", "items": {"type": "number"}}},
                            "block_name": {"type": "string"},
                            "attributes": {"type": "object"},
                            "rows": {"type": "integer"},
                            "cols": {"type": "integer"},
                            "data": {"type": "array", "items": {"type": "array", "items": {"type": "string"}}},
                            "text_pos": {"type": "array", "items": {"type": "number"}},
                            "angle_rad": {"type": "number"},
                            "chord1": {"type": "array", "items": {"type": "number"}},
                            "chord2": {"type": "array", "items": {"type": "number"}},
                            "leader_len": {"type": "number"},
                            "text_override": {"type": "string"},
                        },
                        "required": ["type"],
                    },
                },
            },
            "required": ["entities"],
        },
    },
    {
        "name": "autocad_audit_and_inspect",
        "description": "Audit active AutoCAD drawing in-process via .NET Transaction for hardcoded Dimension TextOverride, Text/Dim bounding-box overlaps, out-of-frame PaperSpace entities, CMDACTIVE, and LASTPROMPT.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "acade_active_project",
        "description": "Report the active ACADE project (.wdp), the active drawing and whether that drawing belongs to the project. With wdp_path, switch to that project first and verify the switch. Call before drawing: acade_execute_plan refuses drawings outside the active project.",
        "inputSchema": {
            "type": "object",
            "properties": {"wdp_path": {"type": "string", "description": "Full path of the .wdp to activate (omit to only read the state)."}},
            "additionalProperties": False,
        },
    },
    {
        "name": "acade_project_init",
        "description": "Initialize a native ACADE .wdp project, create .dwg sheets from TEMPLATE_IEC_A3.dwt, activate project, and rebuild Scratch Database.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_dir": {"type": "string"},
                "project_name": {"type": "string", "description": "Name of the .wdp file. ACADE names the project database after it, so keep it unique."},
                "project_code": {"type": "string", "description": "2-12 characters A-Z or 0-9, used in every sheet name. Ask the user."},
                "sheets": {"type": "array", "items": {"type": "object"}, "description": "[{file, desc, sub}]. file = [Sheet]_[project_code]-EL-[SCH|LAY|WIR|DET|ASM]-[PascalCase].dwg. The unique prefix (04, 06B) is the sheet number."},
                "descriptions": {"type": "object"},
                "template_dwt": {"type": "string"},
                "template_wdp": {"type": "string"},
                "dry_run": {"type": "boolean", "default": False, "description": "Only list what would be created. Show it to the user first."},
            },
            "required": ["project_dir", "project_name", "project_code"],
        },
    },
    {
        "name": "acade_insert_schematic_symbol",
        "description": "Insert a 1-pole or multi-pole (poles=2|3|4) IEC-60617 symbol via (c:wd_insym2) in Safe Zone [25..405, 12..276], link mechanical poles on LINK layer, and auto-break all crossed phase wires.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "block_name": {"type": "string"},
                "point": {"type": "array", "items": {"type": "number"}},
                "poles": {"type": "integer", "enum": [1, 2, 3, 4], "default": 1, "description": "Number of linked poles (use 3 for 3-phase CB/MPCB/Fuse/Contactor, 2 for L+N 2-pole MCB)."},
                "pole_spacing": {"type": "number", "default": 10.0, "description": "Horizontal spacing in mm between adjacent poles."},
                "scale": {"type": "number", "default": 1.0},
                "options": {"type": "integer", "default": 0},
                "attributes": {"type": "object"},
                "auto_save": {"type": "boolean", "default": True},
            },
            "required": ["block_name", "point"],
        },
    },
    {
        "name": "acade_insert_verified_circuit",
        "description": "Insert a pre-engineered, DRC-clean industrial circuit macro: BUS_3PH_N_PE, DOL_3P, VFD_3P, PSU_24VDC_PELV or SAFETY_3SK1_2CH (STAR_DELTA_3P is locked). Nothing is assumed: BUS/DOL/VFD/PSU need panel_wire_mm2 (2.5, 4, 6, 10 or 16, as calculated) + panel_wire_source. Each conductor is drawn on the wire type of its size; DOL/VFD wires below the terminals use motor_cable_mm2. dry_run returns exactly what would be drawn. Circuits come from versioned files (circuits/*.json). BUS also needs upstream_protection_a + terminal_cat; PSU needs psu_cat; DOL and VFD need motor_cat, terminal_cat, motor_cable_mm2 and motor_cable_length_m; VFD also needs vfd_cat, mpcb_cat and datasheet input data. Ask the user for missing values; never make them up.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "circuit_type": {"type": "string", "enum": ["BUS_3PH_N_PE", "DOL_3P", "VFD_3P", "PSU_24VDC_PELV", "STAR_DELTA_3P", "SAFETY_3SK1_2CH"]},
                "origin_x": {"type": ["number", "string"], "description": "Omit or 'auto' to auto-place in the first free column (reads the active sheet). An explicit value is checked for overlap (Fail-Closed)."},
                "skip_layout_check": {"type": "boolean", "default": False, "description": "Skip sheet read/overlap check (only for an empty, freshly opened sheet)."},
                "motor_cat": {"type": "string", "description": "Motor catalog number (DOL_3P/VFD_3P). With motor_cat and no mpcb_cat, DOL_3P selects the MPCB automatically."},
                "mpcb_cat": {"type": "string", "description": "DOL_3P: 3-pole MPCB whose IR_RANGE_A contains motor In. VFD_3P (required): 3-pole input protection within the VFD datasheet limits."},
                "vfd_cat": {"type": "string", "description": "VFD_3P (required)."},
                "psu_cat": {"type": "string", "description": "PSU_24VDC_PELV (required)."},
                "panel_wire_mm2": {"type": "number", "description": "Calculated panel conductor size: 2.5, 4, 6, 10 or 16 (N and PE get the same size). Required for BUS/DOL/VFD/PSU."},
                "panel_wire_source": {"type": "string", "description": "Calculation or document that confirms panel_wire_mm2."},
                "upstream_protection_a": {"type": "number", "description": "BUS_3PH_N_PE: rating of the device protecting the bus."},
                "motor_cable_mm2": {"type": "number", "description": "DOL_3P/VFD_3P: calculated motor cable size: 2.5, 4, 6, 10 or 16."},
                "motor_cable_length_m": {"type": "number", "description": "DOL_3P/VFD_3P: cable length for the voltage-drop check."},
                "k_corr": {"type": "number", "description": "Cable correction factor for the rough size check; values above 0.8 are treated as 0.8."},
                "vfd_input_a": {"type": "number", "description": "VFD_3P: rated input current from the VFD datasheet."},
                "vfd_max_protection_a": {"type": "number", "description": "VFD_3P: largest upstream protection allowed by the VFD datasheet."},
                "vfd_data_source": {"type": "string", "description": "VFD_3P: datasheet and page for the two values above."},
                "terminal_strip": {"type": "string", "default": "-X1", "description": "Strip for +FIELD motor terminals (TERM01 = <motor>.U/V/W/PE)."},
                "terminal_cat": {"type": "string", "description": "Required for BUS/DOL/VFD: catalog terminal that uses block HT0001."},
                "pe_terminal_cat": {"type": "string", "description": "Verified PE terminal block catalog number (warning if missing)."},
                "cable_tag": {"type": "string", "description": "Default -W<n> from motor tag -M<n>."},
                "cable_cat": {"type": "string"},
                "cable_desc": {"type": "string", "description": "e.g. 4G1.5 mm2 from acade_select_devices."},
                "mdb_path": {"type": "string", "description": "Project Scratch DB, used to look up parent coils on other sheets."},
                "bus_ys": {"type": "array", "items": {"type": "number"}, "description": "[y_L1, y_L2, y_L3, y_N, y_PE]"},
                "mpcb_tag": {"type": "string"},
                "mcb_tag": {"type": "string"},
                "contactor_tag": {"type": "string"},
                "delta_tag": {"type": "string"},
                "star_tag": {"type": "string"},
                "estop_tag": {"type": "string"},
                "safety_tag": {"type": "string"},
                "vfd_tag": {"type": "string"},
                "psu_tag": {"type": "string"},
                "motor_tag": {"type": "string"},
                "phase": {"type": "string", "enum": ["L1", "L2", "L3"]},
                "inst": {"type": "string"},
                "desc1": {"type": "string"},
                "dry_run": {"type": "boolean", "default": False, "description": "Return the wires, parts, tags and positions without drawing."},
                "auto_save": {"type": "boolean", "default": True},
            },
            "required": ["circuit_type"],
        },
    },
    {
        "name": "acade_draw_smart_wires_and_arrows",
        "description": "Draw orthogonal wires on real ACADE wire types (colour and size come from the layer name, for example PWR_L1_BN_4; missing types are created), place WDDOT at tees, and insert Source/Destination signal arrows (SIGCODE). Refuses anything outside the frame or in the title block.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "wire_layers": {"type": "array", "items": {"type": "object"}},
                "wires": {"type": "array", "items": {"type": "object"}},
                "dots": {"type": "array", "items": {"type": "array", "items": {"type": "number"}}},
                "arrows": {"type": "array", "items": {"type": "object"}},
                "auto_save": {"type": "boolean", "default": True},
            },
        },
    },
    {
        "name": "acade_build_plc_from_csv",
        "description": "Check the PLC I/O CSV, then draw its PLC modules (2 per sheet). Every parent device needs MFG and CAT from the catalog; nothing is filled in. Fail-safe inputs (F-DI, SAFE_* wires, VS0/VS1 test pulses) are refused: draw them from the approved safety design and select the other slots with slot_filter.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "csv_path": {"type": "string"},
                "wdi_path": {"type": "string"},
                "terminal_cat": {"type": "string", "description": "Catalog terminal that uses block HT0001 (fuse terminals are refused)."},
                "terminal_strip": {"type": "string"},
                "slot_filter": {"type": "array", "items": {"type": "string"}, "description": "SLOT values to draw (not list positions)."},
                "page_index": {"type": "integer", "default": 0},
                "auto_save": {"type": "boolean", "default": True},
            },
            "required": ["csv_path", "terminal_cat"],
        },
    },
    {
        "name": "acade_sync_panel_footprints",
        "description": "Query COMP (+MAIN_PNL, +DOOR) from Project Scratch .mdb and insert 1:1 Panel Footprints (P_TAG1) on the panel layout sheet. Fail-Closed if the footprint block is missing, unless allow_placeholder=true (PLACEHOLDER blocks fail the Gatekeeper).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "mdb_path": {"type": "string"},
                "enclosure_size": {"type": "object", "description": "{\"width_mm\": 800, \"height_mm\": 1200}"},
                "placements": {"type": "object", "description": "Optional {\"-Q1\": [x, y], ...} overrides"},
                "run_aefootprint": {"type": "boolean", "default": False},
                "project_dir": {"type": "string", "description": "Project folder; footprints are looked up in <project_dir>/Libs_Custom/panel/CUSTOM first."},
                "allow_placeholder": {"type": "boolean", "default": False, "description": "Build PLACEHOLDER=1 footprints for missing blocks (Gatekeeper blocks release until replaced)."},
            },
            "required": ["mdb_path"],
        },
    },
    {
        "name": "acade_run_reports_and_retag",
        "description": "Number every wire network through ACADE (%S%N; signal arrows give fixed numbers; existing numbers are kept), update title blocks and WD_M.SHEET, save, then rebuild the database and the from/to list. Uses the given sheets, or the active sheet if none are given. Component tags are kept unless retag_components=true. Do not save any sheet afterwards.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "replace_unlinked_numbers": {"type": "boolean", "default": False, "description": "Delete wire numbers that are not linked to any wire (from older versions of this tool) and number those wires again. Printed numbers can change: only after the user agrees."},
                "retag_components": {"type": "boolean", "default": False, "description": "Let ACADE rename every component without a fixed tag on the active sheet (for example -K7 to -02KF1). This separates child contacts from their coils. Only when the user asked for automatic tags."},
                "sheet_paths": {"type": "array", "items": {"type": "string"}},
                "wdp_path": {"type": "string"},
                "rgf_path": {"type": "string"},
                "auto_save": {"type": "boolean", "default": True},
            },
        },
    },
    {
        "name": "acade_place_db_reports_on_drawing",
        "description": "Query live Project Scratch .mdb (COMP, WFRM2ALL, PLCIO, TERMS) and place dynamic AcDbTable reports (BOM, WIRE_FROM_TO, PLCIO, TERMINAL_PLAN) with auto PaperSpace detection when TILEMODE=0.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "mdb_path": {"type": "string"},
                "report_type": {"type": "string", "enum": ["BOM", "WIRE_FROM_TO", "PLCIO", "TERMINAL_PLAN", "CABLE_SUMMARY"], "default": "BOM"},
                "insert": {"type": "array", "items": {"type": "number"}},
                "space": {"type": "string", "enum": ["ModelSpace", "PaperSpace"]},
                "auto_save": {"type": "boolean", "default": True},
            },
            "required": ["mdb_path"],
        },
    },
    {
        "name": "acade_insert_cable_and_jumper",
        "description": "Insert ACADE Cable Marker (VW01 Parent / VW02 Child) for field cables and assign real ht0001 attributes (LINKTERM, STRIPSEQ, X1PIN01/X4PIN01) + VIA_WD_* XDATA.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "cables": {"type": "array", "items": {"type": "object"}},
                "terminals": {"type": "array", "items": {"type": "object"}},
                "auto_save": {"type": "boolean", "default": True},
            },
        },
    },
    {
        "name": "acade_execute_plan",
        "description": "Run many drawing steps in ONE call. The whole plan is validated first (allowed tools, required args, enums, duplicate parent tags, parts, wire sizes, symbols, drawing limits, locked macros); nothing is drawn if any step is invalid. Steps run with auto_save off, one save per sheet (before switching sheet / retag / audit and at the end); on failure the current sheet is rolled back to its UNDO mark. Returns compact per-step results plus aggregated warnings and pending_parents. dry_run returns a preview of every step: exact wires, parts, tags and positions (example x positions for circuits without origin_x), or the inputs of steps that depend on files or the open sheet.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "steps": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {"tool": {"type": "string", "enum": list(PLAN_TOOLS)}, "args": {"type": "object"}},
                        "required": ["tool"],
                    },
                },
                "allow_outside_project": {"type": "boolean", "default": False, "description": "Allow drawing on a sheet outside the active .wdp. Only when the user asked for it."},
                "dry_run": {"type": "boolean", "default": False},
            },
            "required": ["steps"],
        },
    },
    {
        "name": "acade_select_devices",
        "description": "Select motor-feeder parts from the skill catalog BEFORE drawing: DOL -> MPCB whose setting range contains motor In + AC-3 contactor; VFD -> VFD >= In + input protection; plus motor cable (ampacity x k_corr, voltage drop <= 5%). Returns errors instead of inventing parts. No AutoCAD needed.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "motor_cat": {"type": "string", "description": "Motor catalog number in catalog_master_seed.csv (preferred: uses nameplate In)."},
                "power_kw": {"type": "number"},
                "in_a": {"type": "number", "description": "Motor rated current (nameplate)."},
                "starter": {"type": "string", "enum": ["DOL", "VFD"], "default": "DOL"},
                "insulation": {"type": "string", "enum": ["PVC", "XLPE"], "default": "PVC"},
                "k_corr": {"type": "number", "default": 0.8, "description": "Ambient/grouping correction (0.75-0.88 in VN cabinets)."},
                "length_m": {"type": "number", "description": "Motor cable length for voltage-drop check."},
            },
        },
    },
    {
        "name": "acade_sheet_state",
        "description": "Read the ACTIVE sheet compactly before drawing: busbar Ys, parent/child tags (and children whose parent is not on this sheet), occupied and free X columns. Pass circuit_type to get suggested_origin_x. Use this instead of remembering coordinates.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Optional .dwg to open first."},
                "circuit_type": {"type": "string", "enum": sorted(acade_layout.MACRO_EXTENTS)},
            },
        },
    },
    {
        "name": "acade_electrical_audit",
        "description": "Fail-closed Gatekeeper v3.6 audit on ACADE Project Scratch .mdb and every .dwg sheet listed in the .wdp (Netlist DRC, motor PE pins, PINLIST quota & dup pins, cross-sheet SIGCODE domain DRC, duplicate terminals, wire type data, parts and symbols, out-of-date database, Title Block, Panel Layout). Fails if any sheet cannot be inspected or any query fails. engineer_review lists points an engineer must still confirm.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "mdb_path": {"type": "string"},
                "project_dir": {"type": "string", "description": "Project folder containing the .wdp (or its 01_Drawings folder). Required."},
            },
            "required": ["mdb_path", "project_dir"],
        },
    },
    {
        "name": "acade_project_standard",
        "description": "Check which version of the ACADE standard a project is locked to, or lock it to the installed version. action=lock only previews unless dry_run=false, backs up acade_project.json first, and refuses a project that does not match the standard. Show the preview to the user before applying it.",
        "inputSchema": {
            "type": "object",
            "properties": {
                **PROJECT_ARGS,
                "action": {"type": "string", "enum": ["check", "lock"], "default": "check"},
                "project_code": {"type": "string", "description": "Only to lock a legacy project (no acade_project.json). Ask the user."},
                "dry_run": {"type": "boolean", "default": True},
            },
        },
    },
    {
        "name": "acade_drawing_properties",
        "description": "Read-only: compare WD_M (tag and wire formats, sheet number, X-zones, wire layers) on every sheet with the standard, using the project database. Returns manual steps for differences; it never changes WD_M.",
        "inputSchema": {"type": "object", "properties": {**PROJECT_ARGS, "mdb_path": MDB_ARG}},
    },
    {
        "name": "acade_preflight",
        "description": "Read-only check to run before drawing: standard, sheets, templates, lock files, whether the database is out of date and, if AutoCAD is running, the active project and the circuit symbols. Draw only when ready=true.",
        "inputSchema": {"type": "object", "properties": {**PROJECT_ARGS, "mdb_path": MDB_ARG}},
    },
    {
        "name": "acade_query_project",
        "description": "Read-only lookup in the project database. 'stale' lists the sheets that are newer than the database; their rows may be wrong.",
        "inputSchema": {
            "type": "object",
            "properties": {
                **PROJECT_ARGS,
                "mdb_path": MDB_ARG,
                "what": {"type": "string", "enum": list(acade_db.SEARCHES)},
                "find": {"type": "string", "description": "Text to find in any column, for example a tag, wire number or part number."},
                "limit": {"type": "integer", "default": 100, "description": "1-500"},
            },
            "required": ["what"],
        },
    },
    {
        "name": "acade_edit_component",
        "description": "Change attributes (TAG, INST, LOC, MFG, CAT, DESC, RATING) of one component on the active sheet. Checks parent/child symbols, part and symbol, and shows before/after. Only previews unless dry_run=false; any failure is rolled back. Show the preview to the user before applying it.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "handle": {"type": "string", "description": "Component handle, for example HDL from acade_query_project without 'h='. It must be on the active sheet."},
                "attributes": {"type": "object", "description": "New values, for example {\"DESC1\": \"PUMP 1\"}."},
                "mdb_path": MDB_ARG,
                "dry_run": {"type": "boolean", "default": True},
                "auto_save": {"type": "boolean", "default": True},
            },
            "required": ["handle", "attributes"],
        },
    },
    {
        "name": "acade_manage_wire_types",
        "description": "Wire types on the active sheet. list: stored colour and size, number of wires, problems. fill: store the missing colour and size from the layer name. move: move all wires with the given numbers from one size to another size of the same conductor. fill and move only preview unless dry_run=false; any failure is rolled back. Show the preview to the user before applying it.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["list", "fill", "move"], "default": "list"},
                "from_layer": {"type": "string"},
                "to_layer": {"type": "string"},
                "wire_numbers": {"type": "array", "items": {"type": "string"}},
                "size_source": {"type": "string", "description": "Calculation that confirms the new size. Ask the user; never make it up."},
                "dry_run": {"type": "boolean", "default": True},
                "auto_save": {"type": "boolean", "default": True},
            },
        },
    },
    {
        "name": "acade_sync_signals",
        "description": "Signal arrows on the active sheet: list arrows without a code, source or destination, and update wire numbers and cross-references of codes with exactly one numbered source. It never invents or changes a SIGCODE. Only previews unless dry_run=false; any failure is rolled back. Show the preview to the user before applying it.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "mdb_path": MDB_ARG,
                "dry_run": {"type": "boolean", "default": True},
                "auto_save": {"type": "boolean", "default": True},
            },
        },
    },
]

HANDLERS = {
    "autocad_status": tool_autocad_status,
    "autocad_open_or_new": tool_autocad_open_or_new,
    "autocad_run_command": tool_autocad_run_command,
    "autocad_reload_file": tool_autocad_reload_file,
    "autocad_draw_entities": tool_autocad_draw_entities,
    "autocad_audit_and_inspect": tool_autocad_audit_and_inspect,
    "acade_active_project": tool_acade_active_project,
    "acade_project_init": tool_acade_project_init,
    "acade_insert_schematic_symbol": tool_acade_insert_schematic_symbol,
    "acade_insert_verified_circuit": tool_acade_insert_verified_circuit,
    "acade_draw_smart_wires_and_arrows": tool_acade_draw_smart_wires_and_arrows,
    "acade_build_plc_from_csv": tool_acade_build_plc_from_csv,
    "acade_sync_panel_footprints": tool_acade_sync_panel_footprints,
    "acade_run_reports_and_retag": tool_acade_run_reports_and_retag,
    "acade_place_db_reports_on_drawing": tool_acade_place_db_reports_on_drawing,
    "acade_insert_cable_and_jumper": tool_acade_insert_cable_and_jumper,
    "acade_execute_plan": tool_acade_execute_plan,
    "acade_select_devices": tool_acade_select_devices,
    "acade_sheet_state": tool_acade_sheet_state,
    "acade_electrical_audit": tool_acade_electrical_audit,
    "acade_project_standard": tool_acade_project_standard,
    "acade_drawing_properties": tool_acade_drawing_properties,
    "acade_preflight": tool_acade_preflight,
    "acade_query_project": tool_acade_query_project,
    "acade_edit_component": tool_acade_edit_component,
    "acade_manage_wire_types": tool_acade_manage_wire_types,
    "acade_sync_signals": tool_acade_sync_signals,
}


def _send(msg: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(msg, ensure_ascii=False) + "\n")
    sys.stdout.flush()


# ACADE_MCP_PROFILE=electrical hides free-form drawing tools that the Skill forbids for schematics (Guardrail 7)
# and that cost ~5 KB of schema per request. Default "full" keeps every tool for mechanical/DXF work.
PROFILE_HIDDEN = {"electrical": {"autocad_draw_entities", "autocad_reload_file"}}


def _active_tools() -> list[dict[str, Any]]:
    hidden = PROFILE_HIDDEN.get(_profile(), set())
    return [t for t in TOOLS if t["name"] not in hidden]


def dump_schemas(out_dir: Path) -> list[Path]:
    """Write one <tool>.json per MCP tool as {name, description, parameters}.

    Antigravity's schema cache stores the JSON Schema under "parameters"; only the MCP protocol
    (tools/list) uses "inputSchema".
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    written = []
    for tool in _active_tools():
        path = out_dir / f"{tool['name']}.json"
        schema = {"name": tool["name"], "description": tool["description"], "parameters": tool["inputSchema"]}
        path.write_text(json.dumps(schema, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        written.append(path)
    return written


def main() -> None:
    if len(sys.argv) == 3 and sys.argv[1] == "--dump-schemas":
        for path in dump_schemas(Path(sys.argv[2])):
            print(path)
        return
    for raw in sys.stdin:
        line = raw.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError:
            continue
        req_id = req.get("id")
        method = req.get("method", "")
        params = req.get("params") or {}

        if req_id is None:
            continue

        try:
            if method == "initialize":
                result = {
                    "protocolVersion": PROTOCOL_VERSION,
                    "capabilities": {"tools": {}},
                    "serverInfo": SERVER_INFO,
                }
            elif method == "ping":
                result = {}
            elif method == "tools/list":
                result = {"tools": _active_tools()}
            elif method == "tools/call":
                tname = params.get("name", "")
                targs = params.get("arguments") or {}
                if tname not in HANDLERS or tname not in {t["name"] for t in _active_tools()}:
                    raise ValueError(f"Unknown tool: {tname}")
                if tname in PLAN_DRAWING_TOOLS | PROJECT_EDIT_TOOLS or tname == "acade_run_reports_and_retag":  # acade_execute_plan makes this check itself, once per sheet
                    _require_drawing_in_project()
                out = HANDLERS[tname](targs)
                result = {"content": [{"type": "text", "text": json.dumps(out, ensure_ascii=False)}], "isError": False}
            else:
                _send({"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": f"Method not found: {method}"}})
                continue
            _send({"jsonrpc": "2.0", "id": req_id, "result": result})
        except Exception as exc:
            if method == "tools/call":
                _send({
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {"content": [{"type": "text", "text": f"Error: {exc}"}], "isError": True},
                })
            else:
                _send({"jsonrpc": "2.0", "id": req_id, "error": {"code": -32000, "message": str(exc)}})


if __name__ == "__main__":
    main()
