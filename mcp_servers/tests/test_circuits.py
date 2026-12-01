"""Tests for circuit files, wire types with calculated sizes and wire numbering (no AutoCAD needed)."""

import copy
import importlib.util
import json
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
sys.modules.setdefault("pipe_client", types.SimpleNamespace(launch_on_desktop=None, pipe_available=None, pipe_call=None))

import sample_data as X  # noqa: E402

spec = importlib.util.spec_from_file_location("autocad_mcp_server_circuits", HERE.parent / "autocad_mcp_server.py")
M = importlib.util.module_from_spec(spec)
spec.loader.exec_module(M)
C, A = M.acade_circuits, M.acade_standard


def expand(base, x0=100.0, **changes):
    args, errors = M._resolve_circuit_args({**base, **changes})
    if errors:
        raise ValueError("; ".join(errors))
    return M._expand_circuit(args, x0)


def layers(drawing):
    return {w["layer"] for w in drawing["wires"]}


class StandardLayerTests(unittest.TestCase):
    def test_layer_names(self):
        self.assertEqual(A.power_layer(M.STANDARD, "L1", 4), "PWR_L1_BN_4")
        self.assertEqual(A.power_layer(M.STANDARD, "PE", 2.5), "PWR_PE_GNYE_2.5")
        self.assertEqual(A.wire_type("CTRL_0VDC_BUWH_0.75"), ("BUWH", "0.75"))
        self.assertEqual(A.wire_type("PWR_L1_BN_16"), ("BN", "16"))
        for name in ("SYMS", "PWR_L1", "PWR_L1_BN", "PWR_L1_BN_2.5x"):
            self.assertIsNone(A.wire_type(name), name)
        for role, size in (("L4", 4), ("L1", 3), ("L1", 25)):
            with self.subTest(role=role, size=size), self.assertRaises(A.StandardError):
                A.power_layer(M.STANDARD, role, size)

    def test_invalid_sizes_in_the_standard_are_refused(self):
        for bad in ([], [0], [25], ["2.5"], [2.5, 2.5], None):
            std = copy.deepcopy(M.STANDARD)
            std["layers"]["power_sizes_mm2"] = bad
            with self.subTest(sizes=bad):
                self.assertTrue(A.validate(std))


class CircuitTests(unittest.TestCase):
    def test_every_size_role_and_cable_reaches_the_drawing(self):
        dol = expand(X.DOL, panel_wire_mm2=4, motor_cable_mm2=6)
        self.assertEqual(layers(dol), {f"PWR_{r}_{s}" for r in ("L1_BN", "L2_BK", "L3_GY", "PE_GNYE") for s in (4, 6)})
        # Panel wires end at the terminals (y=125); everything below them is the motor cable.
        for w in dol["wires"]:
            below = max(w["p1"][1], w["p2"][1]) <= 125.0
            self.assertTrue(w["layer"].endswith("_6" if below else "_4"), w)
        self.assertEqual(layers(expand(X.BUS, panel_wire_mm2=16, upstream_protection_a=32)),
                         {"PWR_L1_BN_16", "PWR_L2_BK_16", "PWR_L3_GY_16", "PWR_N_BU_16", "PWR_PE_GNYE_16"})

    def test_every_circuit_uses_standard_layers_and_catalog_manufacturers(self):
        for base in (X.BUS, X.DOL, X.VFD, X.PSU, X.SAFETY):
            with self.subTest(circuit=base["circuit_type"]):
                drawing = expand(base)
                self.assertLessEqual(layers(drawing), set(A.wire_layers(M.STANDARD)))
                for s in drawing["symbols"]:
                    if s["attributes"].get("CAT"):
                        self.assertEqual(s["attributes"]["MFG"], M._catalog_mfg(s["attributes"]["CAT"]))

    def test_fixed_parts_cannot_be_replaced_by_the_caller(self):
        cats = {s["attributes"].get("CAT") for s in expand(X.PSU, psu_mcb="OTHER")["symbols"]}
        self.assertIn(M._skill_module("design_checks").PSU_MCB_CAT, cats)
        self.assertNotIn("OTHER", cats)

    def test_wrong_phase_is_refused(self):
        with self.assertRaisesRegex(ValueError, "phase"):
            expand(X.PSU, phase="L9")

    def test_dry_run_returns_the_drawing_and_never_draws(self):
        with mock.patch.object(M, "_eval_in_acad_lisp", side_effect=AssertionError("must not reach AutoCAD")):
            res = M.tool_acade_insert_verified_circuit({**X.DOL, "origin_x": 100, "skip_layout_check": True, "dry_run": True})
        self.assertTrue(res["dry_run"])
        self.assertEqual(res["circuit"], "DOL_3P 1.1.0")
        self.assertEqual(res["wires"], expand(X.DOL)["wires"])

    def test_broken_files_are_refused(self):
        good = json.loads((C.CIRCUIT_DIR / "DOL_3P.json").read_text(encoding="utf-8"))
        changes = {
            "unknown key": lambda d: d.update(code="x"),
            "missing key": lambda d: d.pop("wires"),
            "version": lambda d: d.update(version="1"),
            "either a layer or a role": lambda d: d["wires"][0].update(layer="PWR_L1_BN_2.5"),
            "needs size": lambda d: d["wires"][0].pop("size"),
            "MFG always comes": lambda d: d["symbols"][0]["attributes"].update(MFG="ABB"),
            "file name": lambda d: d.update(circuit_type="OTHER"),
        }
        for text, change in changes.items():
            data = copy.deepcopy(good)
            change(data)
            with self.subTest(text=text), tempfile.TemporaryDirectory() as tmp:
                (Path(tmp) / "DOL_3P.json").write_text(json.dumps(data), encoding="utf-8")
                with self.assertRaisesRegex(C.CircuitError, text):
                    C.load("DOL_3P", Path(tmp))
        for name in ("NOPE", "../DOL_3P", ""):
            with self.subTest(name=name), self.assertRaises(C.CircuitError):
                C.load(name)

    def test_only_simple_coordinates_are_accepted(self):
        names = {"x0": 10.0}
        self.assertEqual(C._number("x0-2.5", names, {}), 7.5)
        self.assertEqual(C._number({"min": [5, "x0"]}, names, {}), 5.0)
        for bad in ("x0*2", "__import__('os')", "x0+x0", "y1", None, True, "x0 + 1"):
            with self.subTest(value=bad), self.assertRaises(C.CircuitError):
                C._number(bad, names, {})


class WireTypeTests(unittest.TestCase):
    def test_colour_and_size_come_from_the_layer_name(self):
        lisp = M._set_layer_lisp("PWR_L1_BN_4")
        self.assertIn('(_agy_wt "PWR_L1_BN_4" "BN" "4")', lisp)
        self.assertNotIn("entmake", lisp)
        with self.assertRaisesRegex(ValueError, "_COLOUR_SIZE"):
            M._set_layer_lisp("PWR_L1")

    def test_conflicting_wire_data_is_refused_before_drawing(self):
        with mock.patch.object(M, "_eval_in_acad_lisp", side_effect=AssertionError("must not reach AutoCAD")):
            with self.assertRaisesRegex(ValueError, "does not match"):
                M.tool_acade_draw_smart_wires_and_arrows({"wires": [], "wire_layers": [
                    {"layer": "PWR_L1_BN_4", "wire_color": "BN", "wire_size": "2.5"}]})

    def test_layers_outside_the_standard_are_reported(self):
        with mock.patch.object(M, "_eval_in_acad_lisp", lambda expr, **kw: "x.dwg|"):
            res = M.tool_acade_draw_smart_wires_and_arrows({"wires": [{"p1": [50, 100], "p2": [60, 100], "layer": "PWR_L1_RD_2.5"}]})
        self.assertIn("PWR_L1_RD_2.5", res["warnings"][0])

    def test_ineffective_xdata_is_gone(self):
        self.assertNotIn('"VIA_WD_WIRETYPE"', (HERE.parent / "autocad_mcp_server.py").read_text(encoding="utf-8"))


class NumberingTests(unittest.TestCase):
    def test_numbers_go_through_acade_and_unlinked_blocks_are_never_inserted(self):
        lisp = M._number_wires_lisp()
        for part in ("(c:wd_putwnf ", "(c:wd_putwn ", "(c:ace_get_wnum ", "could not be numbered", "not linked to any wire"):
            self.assertIn(part, lisp)
        self.assertNotIn("_agy_ins", lisp)
        self.assertNotIn("(entdel", lisp)  # only when the user asked for it
        self.assertIn("(entdel", M._number_wires_lisp(True))

    def test_database_is_rebuilt_after_the_last_save(self):
        calls = []

        def lisp(expr, **kw):
            calls.append(expr)
            return "OK" if "_AEREBUILDDB" in expr else "04.dwg|27 wires numbered"

        with mock.patch.object(M, "_eval_in_acad_lisp", lisp), mock.patch.object(M, "_stale_active_project", lambda: []):
            res = M.tool_acade_run_reports_and_retag({})
        self.assertEqual(res["wire_numbers"], {"04.dwg": "27 wires numbered"})
        self.assertIn("vla-Save", calls[0])
        rebuild = next(i for i, c in enumerate(calls) if "c:ace_update_WFRM2ALL 0" in c)
        self.assertFalse(any("vla-Save" in c for c in calls[rebuild:]))

    def test_rebuild_is_checked_and_repeated_in_full_once(self):
        for stale, options in (([[]], [0]), ([["05"], []], [0, 1]), ([["05"], ["05"]], [0, 1])):
            calls, left = [], list(stale)
            with self.subTest(stale=stale), mock.patch.object(M, "_stale_active_project", lambda: left.pop(0)), \
                    mock.patch.object(M, "_eval_in_acad_lisp", lambda expr, **kw: calls.append(expr) or "OK"):
                if stale[-1]:
                    with self.assertRaisesRegex(RuntimeError, "still out of date"):
                        M._rebuild_project_db()
                else:
                    M._rebuild_project_db()
                self.assertEqual([int("WFRM2ALL 1" in c) for c in calls], options)

    def test_numbers_are_refreshed_and_signals_cannot_replace_each_other(self):
        lisp = M._number_wires_lisp()
        self.assertIn("changed while it was refreshed", lisp)  # pins added later get their number
        # The arrow texts are read before the first number is set, because ACADE changes them too.
        self.assertLess(lisp.index("(setq _src "), lisp.index("(c:wd_putwnf _w _v)"))
        self.assertNotIn('(_agy_blocks "HA?S*,HA?D*")', lisp)  # numbers are never set from a destination
        self.assertIn("of length 0", lisp)

    def test_failed_rebuild_is_an_error_and_unsaved_work_is_reported(self):
        with mock.patch.object(M, "_eval_in_acad_lisp", lambda expr, **kw: "x.dwg|"):
            with self.assertRaisesRegex(RuntimeError, "not rebuilt"):
                M.tool_acade_run_reports_and_retag({})
            res = M.tool_acade_run_reports_and_retag({"auto_save": False})
        self.assertFalse(res["database_rebuilt"])
        self.assertIn("out of date", res["warnings"][0])


if __name__ == "__main__":
    unittest.main()
