"""Tests for generated AutoLISP, fail-closed insertion, reports and the active-project check (no AutoCAD needed)."""

import importlib.util
import inspect
import io
import json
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

import sample_data as X  # noqa: E402


def load_fresh_server():
    """Other test modules replace server functions permanently, so load a private copy of the module."""
    spec = importlib.util.spec_from_file_location("autocad_mcp_server_safety", HERE.parent / "autocad_mcp_server.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


M = load_fresh_server()


def paren_depth(lisp: str) -> int:
    """Final parenthesis depth, ignoring strings; raises if it ever goes below zero."""
    depth, in_str, esc = 0, False, False
    for ch in lisp:
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
        elif ch == '"':
            in_str = True
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth < 0:
                raise AssertionError("unbalanced ')' in generated AutoLISP")
    if in_str:
        raise AssertionError("unterminated string in generated AutoLISP")
    return depth


class GeneratedLispTests(unittest.TestCase):
    def capture(self, func, args):
        calls = []
        with mock.patch.object(M, "_stale_active_project", lambda: []), \
                mock.patch.object(M, "_eval_in_acad_lisp", lambda expr, **kw: calls.append(expr) or ("OK" if "_AEREBUILDDB" in expr else "x.dwg|")):
            func(args)
        self.assertTrue(calls)
        return calls

    def check(self, calls):
        for expr in calls:
            self.assertEqual(paren_depth(expr), 0)
            # The only direct call is inside the _agy_ins helper.
            self.assertEqual(expr.count("(c:wd_insym2 "), expr.count("(defun _agy_ins "))

    def test_symbol_single_and_multi_pole(self):
        for poles in (1, 2, 3):
            for hide in ((), ("LOC", "INST")):
                body = M._build_symbol_lisp("VCB11Q13", [100, 200], {"TAG1": "-Q1"}, poles=poles, hide=hide)
                self.assertEqual(paren_depth(body), 0)
                self.assertEqual(body.count("(_agy_hide _entp"), poles - 1)
                self.assertEqual(body.count("(_agy_hide _ent "), 1 if hide else 0)

    def test_drawing_tools_generate_balanced_lisp(self):
        for auto_save in (True, False):
            self.check(self.capture(M.tool_acade_insert_schematic_symbol, {
                "block_name": "VCB11Q13", "point": [100, 200], "poles": 3, "attributes": {"TAG1": "-Q1"}, "auto_save": auto_save}))
            self.check(self.capture(M.tool_acade_draw_smart_wires_and_arrows, {
                "wires": [{"p1": [50, 100], "p2": [90, 100], "layer": "PWR_L1_BN_2.5"}], "dots": [[70, 100]],
                "arrows": [{"kind": "source", "point": [90, 100], "sigcode": "S1"}],
                "wire_layers": [{"layer": "PWR_L1_BN_2.5", "wire_color": "BN", "wire_size": "2.5"}], "auto_save": auto_save}))
            self.check(self.capture(M.tool_acade_insert_cable_and_jumper, {
                "cables": [{"point": [50, 100], "tag": "-W1"}],
                "terminals": [{"point": [60, 100], "tagstrip": "-X1", "term": "1", "cat": "3044199"}], "auto_save": auto_save}))

    def test_circuit_macros_generate_balanced_lisp(self):
        for base in (X.BUS, X.DOL, X.VFD, X.PSU, X.SAFETY):
            with self.subTest(ctype=base["circuit_type"]):
                self.check(self.capture(M.tool_acade_insert_verified_circuit, {
                    **base, "origin_x": 100, "skip_layout_check": True}))

    def test_reports_and_plc_generate_balanced_lisp(self):
        self.check(self.capture(M.tool_acade_run_reports_and_retag, {}))
        # The template's field devices have no part numbers yet, so only test the generated LISP here.
        csv_path = M.SKILL_ROOT / "templates" / "plc_io_import_template.csv"
        with mock.patch.object(M, "_plc_errors", lambda args: []):
            self.check(self.capture(M.tool_acade_build_plc_from_csv, {"csv_path": str(csv_path), "terminal_cat": "3044199"}))

    def test_components_are_only_renamed_on_request(self):
        arrows = self.capture(M.tool_acade_draw_smart_wires_and_arrows, {
            "wires": [], "arrows": [{"kind": "source", "point": [90, 100], "sigcode": "S1", "side": "left"}]})
        default = self.capture(M.tool_acade_run_reports_and_retag, {})
        on_request = self.capture(M.tool_acade_run_reports_and_retag, {"retag_components": True})
        self.check(arrows + default + on_request)
        self.assertNotIn("wd_retag_update_noprompts", "".join(arrows + default))
        self.assertIn("(c:wd_retag_update_noprompts 97 nil)", "".join(on_request))

    def test_title_block_is_filled_after_acade_update(self):
        with mock.patch.object(M, "tool_autocad_open_or_new", lambda a: {}):
            calls = self.capture(M.tool_acade_run_reports_and_retag, {"sheet_paths": ["C:/p/01_power.dwg"]})
        self.check(calls)
        sheet = next(c for c in calls if "_tbmap" in c)
        self.assertGreater(sheet.rindex('(cons "DWG_NO" "01_power")'), sheet.rindex("(c:wd_tb_process_one"))

    def test_undo_closes_an_open_group_before_going_back(self):
        lisp = M._lisp_undo_to("5")
        self.assertEqual(paren_depth(lisp), 0)
        self.assertLess(lisp.index('"_End"'), lisp.index('"_Back"'))

    def test_project_state_and_activation_are_balanced(self):
        calls = []
        with mock.patch.object(M, "_eval_in_acad_lisp", lambda expr, **kw: calls.append(expr) or "|"):
            state = M._active_project_state()
        self.assertFalse(state["drawing_in_project"])
        self.assertEqual(paren_depth(calls[0]), 0)
        self.assertEqual(paren_depth(M._lisp_activate_project("F:/p/Demo.wdp")), 0)


class FailClosedTests(unittest.TestCase):
    def test_lisp_error_is_raised_with_its_reason(self):
        def fake_eval(expr, **kw):
            (Path(tempfile.gettempdir()) / "acade_mcp_err.txt").write_text(
                "ACADE could not insert block NOPE at 1,2 [rolled back]\n", encoding="utf-8")
            return "x.dwg|"

        with mock.patch.object(M, "_eval_in_acad_lisp", fake_eval):
            with self.assertRaisesRegex(RuntimeError, "could not insert block NOPE.*rolled back"):
                M._run_acade_lisp_checked("(princ)", [])

    def test_error_path_undoes_to_its_own_mark_and_never_saves(self):
        calls = []
        with mock.patch.object(M, "_eval_in_acad_lisp", lambda expr, **kw: calls.append(expr) or ("OK" if "_AEREBUILDDB" in expr else "x.dwg|")):
            M._run_acade_lisp_checked("(princ)", [], auto_save=True)
        expr = calls[0]
        self.assertNotIn('"_.U")', expr)
        self.assertIn('(> (getvar "UNDOMARKS") _agy_m0)', expr)
        self.assertLess(expr.index("ROLLBACK INCOMPLETE"), expr.index("vla-Save"))

    def report(self, rtype, query):
        with tempfile.TemporaryDirectory() as tmp:
            mdb = Path(tmp) / "p.mdb"
            mdb.write_bytes(b"")
            with mock.patch.object(M, "_odbc_query_mdb", query), \
                    mock.patch.object(M.acade_db, "table", lambda _m, what: self.drawings(mdb) if what == "drawings" else query(mdb, what)), \
                    mock.patch.object(M, "tool_autocad_draw_entities", side_effect=AssertionError("must not draw")):
                return M.tool_acade_place_db_reports_on_drawing({"mdb_path": str(mdb), "report_type": rtype})

    def drawings(self, mdb):
        """One sheet whose components are up to date; wstamp decides whether its wires are too."""
        stamp = datetime.fromtimestamp(int(mdb.stat().st_mtime)).strftime("%Y%m%d.%H%M%S")
        return [{"DWGIX": "1", "DWGNAME": str(mdb), "STAMP": stamp, "WSTAMP": getattr(self, "wstamp", None) or stamp}]

    def test_old_wire_data_is_never_placed(self):
        self.wstamp = "???"  # what ACADE writes when a sheet is saved after the from/to list was built
        for rtype in ("WIRE_FROM_TO", "CABLE_SUMMARY"):
            with self.subTest(report=rtype), self.assertRaisesRegex(RuntimeError, "out of date"):
                self.report(rtype, mock.Mock(side_effect=AssertionError("must not query")))
        self.assertFalse(self.report("BOM", lambda p, sql: [])["placed"])  # the BOM does not use wires

    def test_wire_report_joins_by_sheet(self):
        queries = []
        self.report("WIRE_FROM_TO", lambda p, sql: queries.append(sql) or [])
        self.assertIn("w.DWGIX1 = wt.DWGIX", queries[0])  # without it, 45 wires became 67 rows

    def test_empty_wire_list_places_nothing_and_invents_nothing(self):
        queries = []
        res = self.report("WIRE_FROM_TO", lambda p, sql: queries.append(sql) or [])
        self.assertFalse(res["placed"])
        self.assertTrue(res["warnings"])
        self.assertEqual(len(queries), 1)  # no TERMS / PLCIO substitute data
        self.assertNotIn('"DBU"', inspect.getsource(M.tool_acade_place_db_reports_on_drawing))

    def test_report_query_error_is_raised(self):
        def broken(p, sql):
            raise RuntimeError("ODBC failure")

        with self.assertRaisesRegex(RuntimeError, "ODBC failure"):
            self.report("BOM", broken)


class ProjectInitTests(unittest.TestCase):
    def test_sheets_are_closed_from_another_drawing(self):
        active, closed = [None], []
        names = [f"{n}_DEMO-EL-SCH-Sheet.dwg" for n in ("01", "04", "06B")]

        def fake_open(args):
            active[0] = Path(args["path"]).name
            return {}

        def fake_eval(expr, **kw):
            self.assertEqual(paren_depth(expr), 0)
            if "vla-Close" in expr:
                target = next(n for n in names if n in expr)
                self.assertNotEqual(target, active[0])
                closed.append(target)
            return "OK"

        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(M, "_ensure_acad_pipe", lambda **kw: None), \
                mock.patch.object(M, "tool_autocad_open_or_new", fake_open), \
                mock.patch.object(M, "_eval_in_acad_lisp", fake_eval):
            res = M.tool_acade_project_init({
                "project_dir": tmp, "project_name": "Demo", "project_code": "DEMO",
                "sheets": [{"file": n} for n in names]})
        self.assertEqual(closed, names[1:])
        self.assertEqual(active[0], names[0])
        self.assertEqual(list(res["sheets"].values()), ["01", "04", "06B"])


class ActiveProjectTests(unittest.TestCase):
    def state_for(self, drawing_name):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp).resolve()
            (folder / "sub").mkdir()
            wdp = folder / "demo.wdp"
            wdp.write_text("*[1]DEMO\n===POWER\n=====SUB=P\n04.dwg\nsub/05.dwg\n", encoding="utf-8")
            with mock.patch.object(M, "_eval_in_acad_lisp", lambda expr, **kw: f"{wdp}|{folder / drawing_name}"):
                return M._active_project_state()

    def test_membership_uses_full_paths(self):
        self.assertEqual(self.state_for("04.dwg")["sheet_count"], 2)
        self.assertTrue(self.state_for("04.dwg")["drawing_in_project"])
        self.assertTrue(self.state_for("sub/05.dwg")["drawing_in_project"])
        # Same file name in another folder is another drawing (for example a copied project).
        self.assertFalse(self.state_for("sub/04.dwg")["drawing_in_project"])

    def test_single_drawing_tool_is_refused_outside_the_project(self):
        drew = []
        request = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                   "params": {"name": "acade_insert_schematic_symbol", "arguments": {"block_name": "VCR1", "point": [100, 100]}}}
        state = {"active_wdp": "C:/a.wdp", "active_drawing": "C:/b.dwg", "drawing_in_project": False, "sheet_count": 1}
        out = io.StringIO()
        with mock.patch.object(M, "_active_project_state", lambda: state), \
                mock.patch.dict(M.HANDLERS, {"acade_insert_schematic_symbol": lambda a: drew.append(a) or {}}), \
                mock.patch.object(sys, "argv", ["server"]), \
                mock.patch.object(sys, "stdin", io.StringIO(json.dumps(request) + "\n")), \
                mock.patch.object(sys, "stdout", out):
            M.main()
        result = json.loads(out.getvalue())["result"]
        self.assertTrue(result["isError"])
        self.assertIn("not in the active project", result["content"][0]["text"])
        self.assertEqual(drew, [])


if __name__ == "__main__":
    unittest.main()
