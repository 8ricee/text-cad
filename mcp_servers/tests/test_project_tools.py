"""Tests for the project check and edit tools and the database checks (no AutoCAD needed)."""

import importlib.util
import inspect
import json
import os
import sys
import tempfile
import types
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
sys.modules.setdefault("pipe_client", types.SimpleNamespace(launch_on_desktop=None, pipe_available=None, pipe_call=None))

spec = importlib.util.spec_from_file_location("autocad_mcp_server_project", HERE.parent / "autocad_mcp_server.py")
M = importlib.util.module_from_spec(spec)
spec.loader.exec_module(M)
D, A = M.acade_db, M.acade_standard
CHECKS = M._skill_module("design_checks")
CATALOG = M._skill_module("select_devices").load_catalog()
NO_AUTOCAD = {"side_effect": AssertionError("must not reach AutoCAD")}


def comp(**kw):
    return {"DWGIX": "2", "PAR1_CHLD2": "1", "TAGNAME": "K1", "MFG": "SIEMENS", "CAT": "3RT2026-1BB40", "BLOCK": "VCR1", **kw}


def project(tmp, version=None, sheet="04_DEMO-EL-SCH-Power.dwg"):
    folder = Path(tmp)
    lines = M.TEMPLATE_WDP.read_text(encoding="utf-8").splitlines() + [f"==={sheet}", "=====SUB=SCH", sheet]
    (folder / "Demo.wdp").write_text("\n".join(lines), encoding="utf-8")
    (folder / A.FAMILY_FILE).write_text(A.family_file_text(M.STANDARD), encoding="ascii", newline="")
    (folder / sheet).write_bytes(b"dwg")
    if version:
        cfg = {**A.project_config(M.STANDARD, "DEMO"), "standard_version": version}
        (folder / A.PROJECT_FILE).write_text(json.dumps(cfg), encoding="utf-8")
    return folder


class DatabaseCheckTests(unittest.TestCase):
    def test_stale_missing_and_extra_drawings(self):
        with tempfile.TemporaryDirectory() as tmp:
            sheet = Path(tmp) / "04.dwg"
            sheet.write_bytes(b"x")
            stamp = datetime.fromtimestamp(int(sheet.stat().st_mtime)).strftime("%Y%m%d.%H%M%S")
            row = {"DWGIX": "1", "DWGNAME": str(sheet).replace("\\", "/").upper(), "SH": "04", "STAMP": stamp, "WSTAMP": stamp}
            self.assertEqual(D.stale_drawings([row], [sheet]), [])
            for old in ("???", "", "20200101.000000"):
                with self.subTest(wstamp=old):
                    self.assertIn(D.STALE_WIRES, D.stale_drawings([{**row, "WSTAMP": old}], [sheet])[0])
                    self.assertEqual(D.stale_drawings([{**row, "WSTAMP": old}], [sheet], wires=False), [])
            self.assertIn("database has", D.stale_drawings([{**row, "STAMP": "20200101.000000"}], [sheet])[0])
            self.assertIn("not in the database", D.stale_drawings([], [sheet])[0])
            self.assertIn("not in the project", D.stale_drawings([row], [])[0])
            self.assertIn("missing", D.stale_drawings([], [Path(tmp) / "05.dwg"])[0])

    def test_wire_types(self):
        wires = [{"WLAY1": "PWR_L1_BN_4", "WLAY2": ""}]
        stored = {"DWGIX": "2", "LAYNAME": "PWR_L1_BN_4", "WIRECOLOR": "BN", "WIRESIZE": "4"}
        self.assertEqual(D.wire_type_issues(M.STANDARD, [stored], wires), [])
        self.assertIn("no colour", D.wire_type_issues(M.STANDARD, [{**stored, "WIRECOLOR": "", "WIRESIZE": ""}], wires)[0])
        self.assertIn("layer name says", D.wire_type_issues(M.STANDARD, [{**stored, "WIRESIZE": "2.5"}], wires)[0])
        self.assertIn("not a wire layer", D.wire_type_issues(M.STANDARD, [], [{"WLAY1": "PWR_L1_RD_4", "WLAY2": ""}])[0])

    def test_parts(self):
        self.assertEqual(D.part_issues(CATALOG, [comp(), comp(BLOCK="HCR1"), comp(PAR1_CHLD2="2", CAT="NOPE")]), ([], []))
        for text, change in (("not in catalog", {"CAT": "NOPE"}), ("MFG is", {"MFG": "ABB"}), ("catalog symbol", {"BLOCK": "VLT1A"})):
            with self.subTest(text=text):
                self.assertIn(text, D.part_issues(CATALOG, [comp(**change)])[0][0])
        errors, review = D.part_issues(CATALOG, [comp(TAGNAME="Q1", CAT="3RV2021-1JA10", BLOCK="VCB11Q13")])
        self.assertEqual(errors, [])
        self.assertIn("VMS1NA21F", review[0])

    def test_pins_contacts_and_signals(self):
        def pin(hdl, term):
            return {"DWGIX": "2", "TAGNAME": "K1", "TERM": term, "WIRENO": "", "HDL": hdl}

        good = [pin("a", "13"), pin("a", "14"), pin("b", "21"), pin("b", "22"), pin("c", ""), pin("d", "")]
        self.assertEqual(D.duplicate_pins(good), [])
        self.assertEqual(D.duplicate_pins(good + [pin("e", "14"), pin("e", "13")])[0]["PINS"], "13,14")
        # Changeover contacts share their common pin.
        self.assertEqual(D.duplicate_pins([pin("a", "9"), pin("a", "1"), pin("b", "9"), pin("b", "5")]), [])
        child = {"PAR1_CHLD2": "2"}
        self.assertEqual(D.contact_counts([comp(), comp(**child, BLOCK="VCR21"), comp(**child, TAGNAME="Q1", BLOCK="VCB21Q13")]), {"K1": 1})

        def sig(typ, code="S1", wire="L1"):
            return {"DWGIX": "2", "SIGCODE": code, "TYP": typ, "WIRENO": wire}

        self.assertEqual(D.signal_issues([sig("S"), sig("D"), sig("D")]), [])
        for text, rows in (("no source", [sig("D")]), ("no destination", [sig("S")]), ("2 sources", [sig("S"), sig("S"), sig("D")]),
                           ("different wire numbers", [sig("S"), sig("D", wire="L2")]), ("without SIGCODE", [sig("S", code="")])):
            with self.subTest(text=text):
                self.assertIn(text, D.signal_issues(rows)[0]["ISSUE"])

    def test_only_unambiguous_signals_are_paired(self):
        def sig(typ, code, wire):
            return {"HDL": "1", "SIGCODE": code, "TYP": typ, "WIRENO": wire}

        here = [sig("D", "OK", ""), sig("D", "TWO", ""), sig("D", "NONE", ""), sig("D", "NONUM", "")]
        others = [sig("S", "OK", "L1"), sig("S", "TWO", "1"), sig("S", "TWO", "2"), sig("S", "NONUM", ""), sig("S", "ELSEWHERE", "9")]
        clear, issues = D.signal_pairs(here, others)
        self.assertEqual(clear, {"OK": "L1"})
        self.assertEqual({i["SIGCODE"] for i in issues}, {"TWO", "NONE", "NONUM"})

    def test_drawing_properties(self):
        drawing = {"DWGIX": "1", "DWGNAME": "C:/P/04_DEMO-EL-SCH-Power.dwg"}
        good = {"TAGFMT": "-%F%N", "WIREFMT": "%S%N", "SHEET": "04", "DATUMX": "20", "DATUMY": "287.0", "DISTH": "39.5",
                "WIRELAYS": M.WIRE_LAYER_FILTER, "LINK_LAY": "LINK", "LOCBOX_LAY": "LOCBOX"}

        def issues(**changes):
            rows = [{"DWGIX": "1", "ATTR_NAME": k, "ATTR_VAL": v} for k, v in {**good, **changes}.items()]
            return D.drawing_property_issues(M.STANDARD, [drawing], rows)

        self.assertEqual(issues(), [])
        for key in good:
            with self.subTest(key=key):
                self.assertEqual([i["property"] for i in issues(**{key: "x"})], [key])
        self.assertEqual(D.drawing_property_issues(M.STANDARD, [drawing], [])[0]["value"], "missing")

    def test_gatekeeper_never_hides_a_failed_query(self):
        source = (M.SKILL_ROOT / "scripts" / "acade_electrical_audit.py").read_text(encoding="utf-8")
        self.assertIn("$ErrorActionPreference = 'Stop'", source)
        for text in ("SELECT SIGCODE, CODE,", "TERM01, TERM02, MFG", "SELECT FULLFILENAME"):
            self.assertNotIn(text, source)


class ComponentChangeTests(unittest.TestCase):
    def issues(self, changes, related=0, **kw):
        c = {"kind": "1", "tag": "-K1", "block": "VCR1", "attributes": {
            "TAG1": "-K1", "MFG": "SIEMENS", "CAT": "3RT2026-1BB40", "DESC1": "", "LOC": "+MAIN_PNL", "WIRENO": ""}, **kw}
        errors, warnings = CHECKS.component_change_issues(M.STANDARD, CATALOG, c, changes, related, {"K1", "K2"})
        return " ".join(errors), " ".join(warnings)

    def test_allowed_changes(self):
        self.assertEqual(self.issues({"DESC1": "PUMP"}), ("", ""))
        self.assertEqual(self.issues({"TAG1": "-K7"}), ("", ""))
        self.assertEqual(self.issues({"LOC": "+DOOR"})[0], "")
        self.assertIn("keep their description", self.issues({"DESC1": "PUMP"}, related=2)[1])

    def test_refused_changes(self):
        cases = [
            ("cannot be changed", {"WIRENO": "L1"}, {}), ("no attribute DESC2", {"DESC2": "x"}, {}),
            ("other symbol", {"TAG1": "-K7"}, {"related": 2}), ("other symbol", {"LOC": "+DOOR"}, {"related": 1}),
            ("already used", {"TAG1": "-K2"}, {}), ("does not follow", {"TAG1": "-KF7"}, {}), ("does not follow", {"TAG1": "K7"}, {}),
            ("LOC", {"LOC": "+ROOF"}, {}), ("not in catalog", {"CAT": "NOPE"}, {}), ("catalog symbol", {"CAT": "3SU1152-6AA20-1AA0"}, {}),
            ("both be filled", {"CAT": ""}, {}), ("backslash", {"DESC1": "a\\b"}, {}), ("no attributes", {}, {}),
            ("not a parent or child", {"DESC1": "x"}, {"kind": "0"}),
        ]
        for text, changes, kw in cases:
            with self.subTest(text=text, changes=changes):
                self.assertIn(text, self.issues(changes, **kw)[0])
        child = {"kind": "2", "attributes": {"TAG2": "-K1", "MFG": "", "CAT": ""}}
        self.assertIn("child has no part", self.issues({"MFG": "SIEMENS", "CAT": "3RT2026-1BB40"}, **child)[0])
        self.assertIn("no parent", self.issues({"TAG2": "-K9"}, **child)[0])


class ProjectStandardTests(unittest.TestCase):
    def run_tool(self, folder, **args):
        with mock.patch.object(M, "_eval_in_acad_lisp", **NO_AUTOCAD), mock.patch.dict(os.environ, {"APPDATA": ""}):
            return M.tool_acade_project_standard({"project_dir": str(folder), **args})

    def test_preview_changes_nothing_and_lock_keeps_a_backup(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = project(tmp, "1.0.0")
            path = folder / A.PROJECT_FILE
            old = path.read_bytes()
            self.assertFalse(self.run_tool(folder)["up_to_date"])
            preview = self.run_tool(folder, action="lock")
            self.assertTrue(preview["dry_run"])
            self.assertEqual(path.read_bytes(), old)
            res = self.run_tool(folder, action="lock", dry_run=False)
            self.assertTrue(res["changed"])
            self.assertEqual(Path(res["backup"]).read_bytes(), old)
            self.assertEqual(A.load_project(folder)[1]["standard_version"], M.STANDARD["version"])
            self.assertFalse(self.run_tool(folder, action="lock", dry_run=False)["changed"])

    def test_wrong_projects_are_refused_and_unchanged(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = project(tmp, "1.0.0", sheet="04_OTHER-EL-SCH-Power.dwg")
            old = (folder / A.PROJECT_FILE).read_bytes()
            with self.assertRaisesRegex(ValueError, "Nothing was changed"):
                self.run_tool(folder, action="lock", dry_run=False)
            self.assertEqual((folder / A.PROJECT_FILE).read_bytes(), old)
        with tempfile.TemporaryDirectory() as tmp:
            folder = project(tmp)  # legacy: never converted without a project code
            with self.assertRaisesRegex(ValueError, "project_code"):
                self.run_tool(folder, action="lock", dry_run=False)
            self.assertFalse((folder / A.PROJECT_FILE).exists())
            self.assertTrue(self.run_tool(folder, action="lock", project_code="DEMO")["dry_run"])

    def test_preflight_reports_problems_without_autocad(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(M, "pipe_available", lambda *a, **k: False), \
                mock.patch.dict(os.environ, {"APPDATA": ""}):
            folder = project(tmp, "1.0.0")
            (folder / "04_DEMO-EL-SCH-Power.dwl").write_bytes(b"")
            res = M.tool_acade_preflight({"project_dir": str(folder)})
        self.assertFalse(res["ready"])
        self.assertIn("locked to", " ".join(res["errors"]))
        self.assertIn("No project database", " ".join(res["errors"]))
        self.assertIn("lock file", " ".join(res["warnings"]))


class EditToolTests(unittest.TestCase):
    def test_every_edit_tool_previews_by_default_and_checks_the_project(self):
        for name in ("acade_edit_component", "acade_manage_wire_types", "acade_sync_signals", "acade_project_standard"):
            with self.subTest(tool=name):
                self.assertIs(M._tool_schema(name)["properties"]["dry_run"]["default"], True)
                self.assertNotIn(name, M.PLAN_TOOLS)
        self.assertIn("PLAN_DRAWING_TOOLS | PROJECT_EDIT_TOOLS", inspect.getsource(M.main))

    def test_handles_are_validated(self):
        with mock.patch.object(M, "_eval_in_acad_lisp", **NO_AUTOCAD):
            for bad in ("", "h=84D", '84D")(x', "XYZ"):
                with self.subTest(handle=bad), self.assertRaisesRegex(ValueError, "not an AutoCAD handle"):
                    M._read_component(bad)
        with mock.patch.object(M, "_eval_in_acad_lisp", lambda e, **k: "ERR no object has this handle"):
            with self.assertRaisesRegex(ValueError, "no object"):
                M._read_component("84D")

    def test_moving_wires(self):
        calls = []
        args = {"action": "move", "from_layer": "PWR_L1_BN_2.5", "to_layer": "PWR_L1_BN_4", "wire_numbers": ["0401"], "size_source": "CALC"}

        def lisp(expr, **kw):
            calls.append(expr)
            return "805|0401\n9B0|0401\n"

        with mock.patch.object(M, "_eval_in_acad_lisp", lisp):
            res = M.tool_acade_manage_wire_types(args)
            self.assertEqual((res["dry_run"], len(res["wires"]), len(calls)), (True, 2, 1))
            self.assertNotIn("entmod", calls[0])
            for text, change in (("same conductor", {"to_layer": "PWR_L2_BK_4"}), ("not a wire layer", {"to_layer": "PWR_L1_BN_3"}),
                                 ("size_source", {"size_source": ""}), ("no wire on", {"wire_numbers": ["0401", "0499"]})):
                with self.subTest(text=text), self.assertRaisesRegex(ValueError, text):
                    M.tool_acade_manage_wire_types({**args, **change, "dry_run": False})
            calls.clear()
            self.assertEqual(M.tool_acade_manage_wire_types({**args, "dry_run": False})["moved"], 2)
        self.assertIn("a wire lost its layer or number", calls[-1])
        self.assertIn('(/= (length _ms) 2)', calls[-1])

    def test_wire_type_status(self):
        raw = "PWR_L1_BN_4|BN|4|3\nPWR_L2_BK_2.5|||2\nPWR_N_BU_2.5|BU|4|1\nPWR_L1_RD_2.5|RD|2.5|1\n"
        with mock.patch.object(M, "_eval_in_acad_lisp", lambda e, **k: raw):
            res = M.tool_acade_manage_wire_types({})
            self.assertEqual([t["status"] for t in res["wire_types"]], ["ok", "no data", "different data", "not in the standard"])
            self.assertEqual(M.tool_acade_manage_wire_types({"action": "fill"})["would_fill"], ["PWR_L2_BK_2.5"])


class ElectricalProfileTests(unittest.TestCase):
    def test_only_safe_commands_run(self):
        sent = []
        with mock.patch.dict(os.environ, {"ACADE_MCP_PROFILE": "electrical"}), \
                mock.patch.object(M, "_ensure_acad_pipe", lambda *a, **k: None), \
                mock.patch.object(M, "pipe_call", lambda *a, **k: sent.append(a) or {}):
            for bad in ('(command "_.ERASE")', "_.ERASE ALL", "REGEN\n_.ERASE", "REGEN;ERASE", "_AEPROJECT"):
                with self.subTest(command=bad), self.assertRaisesRegex(ValueError, "only allows"):
                    M.tool_autocad_run_command({"command": bad})
            self.assertEqual(sent, [])
            self.assertFalse(M.tool_autocad_run_command({"command": "_.ZOOM _E"})["auto_save"])
        self.assertEqual(len(sent), 1)
        self.assertNotIn("vla-Save", str(sent))


class SaveDxfTests(unittest.TestCase):
    def test_locked_file_is_never_touched(self):
        sync = M._skill_module("live_autocad_sync")

        class Doc:
            def __init__(self, locked):
                self.locked, self.saved = locked, []

            def saveas(self, path):
                if path.name == self.locked:
                    raise PermissionError
                self.saved.append(path.name)
                path.write_bytes(b"new")

        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "panel.dxf"
            target.write_bytes(b"old")
            doc = Doc("panel.dxf")
            self.assertEqual(sync.save_dxf_zero_touch_in_place(doc, target).name, "panel_new1.dxf")
            self.assertEqual(sync.save_dxf_zero_touch_in_place(doc, target).name, "panel_new2.dxf")
            self.assertEqual(target.read_bytes(), b"old")
            with self.assertRaisesRegex(ValueError, "only .dxf"):
                sync.save_dxf_zero_touch_in_place(doc, Path(tmp) / "panel.dwg")
        self.assertNotIn("SendMessage", inspect.getsource(sync))


if __name__ == "__main__":
    unittest.main()
