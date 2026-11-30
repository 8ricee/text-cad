"""Tests for acade_execute_plan (validation, save points, rollback) with AutoCAD stubbed out."""

import sys
import types
import unittest
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parent.parent)]
sys.modules.setdefault("pipe_client", types.SimpleNamespace(launch_on_desktop=None, pipe_available=None, pipe_call=None))

import autocad_mcp_server as M  # noqa: E402
import sample_data as X  # noqa: E402


class PlanTests(unittest.TestCase):
    def setUp(self):
        self.lisp_calls = []
        self.tool_calls = []
        self.marks = 5  # UNDO marks that exist before the plan
        self.back_works = True

        def lisp(expr, **kw):
            self.lisp_calls.append(expr)
            if "_Mark" in expr:
                return str(self.marks)
            if "_Back" in expr:
                return str(self.marks if self.back_works else self.marks + 3)
            return "OK"

        M._eval_in_acad_lisp = lisp
        self.in_project = True
        self._orig_state = M._active_project_state
        M._active_project_state = lambda: {
            "active_wdp": "C:/p/demo.wdp",
            "active_drawing": "C:/p/04.dwg",
            "drawing_in_project": self.in_project,
            "sheet_count": 2,
        }
        self._orig_plc = M._plc_errors
        M._plc_errors = lambda args: []  # io.csv does not exist; the CSV checks have their own tests
        self._orig = dict(M.HANDLERS)

        def fake(name, fail=False):
            def h(a):
                self.tool_calls.append((name, a))
                if fail:
                    raise ValueError("boom")
                return {"ok": True, "wire_res": "x" * 5000, "warnings": [f"w-{name}"], "pending_parents": ["-K1"] if name.endswith("circuit") else []}
            return h

        for n in M.PLAN_TOOLS:
            M.HANDLERS[n] = fake(n)
        self.fake = fake

    def tearDown(self):
        M._active_project_state = self._orig_state
        M._plc_errors = self._orig_plc
        M.HANDLERS.clear()
        M.HANDLERS.update(self._orig)

    def plan(self):
        return [
            {"tool": "autocad_open_or_new", "args": {"path": "C:/p/04.dwg"}},
            {"tool": "acade_insert_verified_circuit", "args": {**X.DOL, "motor_tag": "-M1", "mpcb_tag": "-Q2"}},
            {"tool": "acade_insert_verified_circuit", "args": {**X.VFD, "motor_tag": "-M2", "mpcb_tag": "-Q6"}},
            {"tool": "autocad_open_or_new", "args": {"path": "C:/p/06.dwg"}},
            {"tool": "acade_build_plc_from_csv", "args": {"csv_path": "io.csv", "terminal_cat": "3044199"}},
        ]

    def test_validation_blocks_everything(self):
        bad = self.plan()
        bad[2]["args"]["mpcb_tag"] = "-Q2"  # duplicate parent tag
        bad.append({"tool": "autocad_run_command", "args": {"command": "ERASE"}})
        bad.append({"tool": "acade_insert_verified_circuit", "args": {"circuit_type": "DOL_3P", "motor_cat": "1LE1001-1BB22", "mpcb_cat": "3RV2021-4AA10", "motor_tag": "-M9", "mpcb_tag": "-Q9"}})
        res = M.tool_acade_execute_plan({"steps": bad})
        self.assertFalse(res["ok"])
        self.assertEqual(res["phase"], "validate")
        joined = " ".join(res["errors"])
        self.assertIn("-Q2 already used", joined)
        self.assertIn("not allowed", joined)
        self.assertIn("Overload range mismatch", joined)
        self.assertEqual(self.tool_calls, [])
        self.assertEqual(self.lisp_calls, [])

    def test_success_one_save_per_sheet_and_compact(self):
        res = M.tool_acade_execute_plan({"steps": self.plan()})
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["sheets_saved"], 2)
        self.assertEqual(sum("vla-Save" in c for c in self.lisp_calls), 2)
        self.assertEqual(sum("_Mark" in c for c in self.lisp_calls), 2)
        self.assertTrue(all(a.get("auto_save") is False for n, a in self.tool_calls if n != "autocad_open_or_new"))
        self.assertNotIn("wire_res", res["results"][1]["result"])
        self.assertEqual(res["pending_parents"], ["-K1"])

    def test_failure_rolls_back_current_sheet(self):
        M.HANDLERS["acade_build_plc_from_csv"] = self.fake("acade_build_plc_from_csv", fail=True)
        res = M.tool_acade_execute_plan({"steps": self.plan()})
        self.assertFalse(res["ok"])
        self.assertEqual(res["failed_step"], 4)
        self.assertTrue(res["rolled_back_current_sheet"])
        self.assertEqual(res["sheets_saved_before_failure"], 1)
        self.assertIn("_Back", self.lisp_calls[-1])
        # ACADE adds its own marks: Back must repeat until the count from before the plan, and never go below it.
        self.assertIn('(while (and (> (getvar "UNDOMARKS") 5)', self.lisp_calls[-1])

    def test_incomplete_rollback_is_reported(self):
        self.back_works = False
        M.HANDLERS["acade_build_plc_from_csv"] = self.fake("acade_build_plc_from_csv", fail=True)
        res = M.tool_acade_execute_plan({"steps": self.plan()})
        self.assertFalse(res["ok"])
        self.assertFalse(res["rolled_back_current_sheet"])

    def test_project_activation_is_verified(self):
        lisp = M._lisp_activate_project("F:/p/Demo.wdp")
        self.assertIn('(c:wd_makeproj_current "F:/p/Demo.wdp")', lisp)
        self.assertIn("(exit)", lisp)
        self.assertNotIn("AEOPENPROJECT", lisp)
        self.assertEqual(lisp.count("("), lisp.count(")"))

    def test_drawing_outside_active_project_is_refused(self):
        self.in_project = False
        res = M.tool_acade_execute_plan({"steps": self.plan()})
        self.assertFalse(res["ok"])
        self.assertEqual(res["failed_step"], 1)
        self.assertIn("not in the active project", res["error"])
        self.assertEqual([n for n, _ in self.tool_calls], ["autocad_open_or_new"])  # nothing was drawn
        self.assertTrue(M.tool_acade_execute_plan({"steps": self.plan(), "allow_outside_project": True})["ok"])

    def test_failure_after_mid_plan_save_keeps_saved_work(self):
        M.HANDLERS["acade_electrical_audit"] = self.fake("acade_electrical_audit", fail=True)
        steps = self.plan()[:2] + [{"tool": "acade_electrical_audit", "args": {"mdb_path": "a.mdb", "project_dir": "C:/p"}}]
        res = M.tool_acade_execute_plan({"steps": steps})
        self.assertFalse(res["ok"])
        self.assertEqual(res["sheets_saved_before_failure"], 1)
        self.assertFalse(any("_Back" in c for c in self.lisp_calls))

    def test_dry_run(self):
        res = M.tool_acade_execute_plan({"steps": self.plan(), "dry_run": True})
        self.assertEqual(res, {"ok": True, "phase": "validate", "steps": 5})
        self.assertEqual(self.tool_calls, [])


if __name__ == "__main__":
    unittest.main()
