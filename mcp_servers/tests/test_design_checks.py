"""No assumed parts, wire sizes, VFD data, safety wiring or title block names (no AutoCAD needed)."""

import csv
import importlib.util
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parents[1] / "skills" / "autocad-electrical" / "scripts"
sys.path[:0] = [str(HERE), str(HERE.parent), str(SCRIPTS)]
sys.modules.setdefault("pipe_client", types.SimpleNamespace(launch_on_desktop=None, pipe_available=None, pipe_call=None))

import design_checks as D  # noqa: E402
import sample_data as X  # noqa: E402
import select_devices as S  # noqa: E402

_spec = importlib.util.spec_from_file_location("autocad_mcp_server_design", HERE.parent / "autocad_mcp_server.py")
M = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(M)

FIELDS = ["CODE", "BLOCK", "RACK", "SLOT", "ADDRESS", "TAG", "DESC1", "TERMDESC", "WIRETYPE", "LOC", "INST", "MFG", "CAT"]


def plc_row(**kw):
    row = dict.fromkeys(FIELDS, "")
    row.update(CODE="6ES7521-1BH00-0AB0", RACK="0", SLOT="2", ADDRESS="%I0.0", WIRETYPE="SIG_PLC_DBU_0.5", TAG="SPARE")
    row.update(kw)
    return row


def coil(**kw):
    return plc_row(**{"CODE": "6ES7522-1BH01-0AB0", "SLOT": "3", "ADDRESS": "%Q0.0", "BLOCK": "VCR1", "TAG": "-K1",
                      "MFG": "SIEMENS", "CAT": "3RT2026-1BB40", **kw})


def errors(base, **changes):
    args = {k: v for k, v in {**base, **changes}.items() if v is not None}
    return " | ".join(M._resolve_circuit_args(args)[1])


class PowerCircuitTests(unittest.TestCase):
    def test_complete_inputs_are_accepted(self):
        for name in ("BUS", "DOL", "VFD", "PSU", "SAFETY"):
            with self.subTest(name=name):
                self.assertEqual(errors(getattr(X, name)), "")

    def test_every_required_value_is_enforced(self):
        wires = ("panel_wire_mm2", "panel_wire_source")
        motor = ("motor_cat", "motor_cable_mm2", "motor_cable_length_m", "terminal_cat")
        required = {
            "BUS": (*wires, "upstream_protection_a", "terminal_cat"),
            "PSU": (*wires, "psu_cat"),
            "DOL": (*wires, *motor),
            "VFD": (*wires, *motor, "vfd_cat", "mpcb_cat", "vfd_input_a", "vfd_max_protection_a", "vfd_data_source"),
        }
        for name, keys in required.items():
            for key in keys:
                with self.subTest(circuit=name, missing=key):
                    self.assertIn(f"{key} is required", errors(getattr(X, name), **{key: None}))

    def test_sizes_outside_the_standard_are_refused(self):
        self.assertEqual(errors(X.DOL, panel_wire_mm2=4, motor_cable_mm2=6), "")
        self.assertIn("not a power wire size", errors(X.DOL, panel_wire_mm2=3))
        self.assertIn("not a power wire size", errors(X.DOL, motor_cable_mm2=1.5))
        self.assertIn("not a power wire size", errors(X.BUS, panel_wire_mm2=25))
        for bad in (True, "abc", float("nan"), float("inf"), -2.5, 0):
            with self.subTest(value=bad):
                self.assertIn("panel_wire_mm2 is required", errors(X.DOL, panel_wire_mm2=bad))

    def test_undersized_conductors_are_refused(self):
        self.assertIn("bus conductor", errors(X.BUS, upstream_protection_a=63))
        self.assertEqual(errors(X.BUS, upstream_protection_a=32, panel_wire_mm2=16), "")  # checked with the given size
        self.assertIn("motor cable", errors(X.DOL, motor_cable_length_m=500))
        # A favourable correction factor must not make the rough check more permissive.
        self.assertIn("bus conductor", errors(X.BUS, upstream_protection_a=20, k_corr=1.0))

    def test_dol_protection(self):
        self.assertIn("Overload range mismatch", errors(X.DOL, mpcb_cat="3RV2021-4AA10"))
        args, errs = M._resolve_circuit_args(X.DOL)
        self.assertEqual((args["mpcb_cat"], errs), ("3RV2021-1JA10", []))
        self.assertIn("VMO1_YD6", errors(X.DOL, motor_cat="1LE1001-1CB23"))

    def test_vfd_protection_uses_input_data(self):
        # 3RV2021-1JA10 (7-10 A) was the old default and was never checked.
        self.assertIn("does not suit the VFD input current", errors(X.VFD, mpcb_cat="3RV2021-1JA10"))
        self.assertIn("exceeds the VFD limit", errors(X.VFD, vfd_max_protection_a=15))
        self.assertIn("draws 3 poles", errors(X.VFD, mpcb_cat="5SL6210-7"))
        self.assertIn("draws 3 poles", errors(X.VFD, mpcb_cat="3VA1163-4FF42"))

    def test_wrong_kind_of_part_is_refused(self):
        self.assertIn("FAMILY", errors(X.DOL, motor_cat="3RT2026-1BB40"))
        self.assertIn("not in catalog", errors(X.PSU, psu_cat="NOPE"))
        self.assertIn("HT1001", errors(X.DOL, terminal_cat="3004100"))
        self.assertIn("pe_terminal_cat", errors(X.DOL, pe_terminal_cat="3004100"))

    def test_unverified_part_is_refused(self):
        catalog = [dict(r, VERIFIED="N") if r["CAT"] == "6EP1334-2BA20" else r for r in S.load_catalog()]
        self.assertIn("VERIFIED=N", " ".join(D.power_circuit_errors("PSU_24VDC_PELV", X.PSU, catalog=catalog)))

    def test_refused_circuit_never_reaches_autocad(self):
        with mock.patch.object(M, "_eval_in_acad_lisp", side_effect=AssertionError("must not reach AutoCAD")):
            for args in ({"circuit_type": "DOL_3P"}, {"circuit_type": "VFD_3P"}, {"circuit_type": "BUS_3PH_N_PE"},
                         {"circuit_type": "PSU_24VDC_PELV"}, {"circuit_type": "STAR_DELTA_3P"}):
                with self.subTest(args=args), self.assertRaisesRegex(ValueError, "not drawn"):
                    M.tool_acade_insert_verified_circuit(args)
                self.assertFalse(M.tool_acade_execute_plan(
                    {"dry_run": True, "steps": [{"tool": "acade_insert_verified_circuit", "args": args}]})["ok"])

    def test_manufacturer_comes_from_the_catalog(self):
        self.assertEqual(M._catalog_mfg("3044199"), "PHOENIX CONTACT")
        with self.assertRaises(ValueError):
            M._catalog_mfg("NOPE")


class SelectionTests(unittest.TestCase):
    def test_vfd_cable_is_sized_for_the_chosen_device(self):
        res = S.select_motor_feeder(motor_cat="1LE1001-1BB22", starter="VFD")
        chosen = D.find_part(S.load_catalog(), res["input_protection"]["cat"])
        self.assertIn(chosen["RATING3"], ("3P", "4P"))
        self.assertEqual(res["motor_cable"]["sized_for_A"], D.protection_rating(chosen))

    def test_two_pole_breaker_is_never_chosen_for_three_phases(self):
        self.assertNotEqual(S.pick_protection_at_least(S.load_catalog(), 9.5)["CAT"], "5SL6210-7")


class PlcTests(unittest.TestCase):
    def build(self, rows, **args):
        calls = []
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "io.csv"
            with path.open("w", encoding="utf-8", newline="") as f:
                writer = csv.DictWriter(f, fieldnames=FIELDS)
                writer.writeheader()
                writer.writerows(rows)
            with mock.patch.object(M, "_eval_in_acad_lisp", lambda expr, **kw: calls.append(expr) or "x.dwg|"):
                try:
                    M.tool_acade_build_plc_from_csv({"csv_path": str(path), "terminal_cat": "3044199", **args})
                except ValueError as exc:
                    self.assertEqual(calls, [], "AutoCAD was called before the CSV was accepted")
                    return str(exc)
        return calls[0]

    def test_parent_without_part_is_refused_and_never_becomes_an_estop(self):
        for blk, tag in (("VPB11", "-S11"), ("VPB12", "-S12"), ("VSW11", "-S13"), ("VSW12", "-S14"),
                         ("VPX1", "-B1"), ("VSV1", "-Y1"), ("VCR1", "-K1"), ("VLT1A", "-H1")):
            with self.subTest(blk=blk):
                msg = self.build([plc_row(BLOCK=blk, TAG=tag)])
                self.assertIn("MFG and CAT are required", msg)
                self.assertNotIn("3SU1150", msg)

    def test_valid_part_and_terminal_are_written_as_given(self):
        lisp = self.build([coil()])
        self.assertIn('"CAT" "3RT2026-1BB40"', lisp)
        self.assertIn('"CAT" "3044199"', lisp)
        self.assertNotIn("3004100", lisp)

    def test_part_mismatches_are_refused(self):
        self.assertIn("does not match the tag", self.build([coil(TAG="-H1")]))
        self.assertIn("does not match 'SIEMENS'", self.build([coil(MFG="ABB")]))
        self.assertIn("not in catalog", self.build([coil(CAT="SY5120-5DZ-01")]))
        self.assertIn("must not have CAT", self.build([coil(BLOCK="VCR21")]))

    def test_child_carries_no_part(self):
        lisp = self.build([plc_row(BLOCK="VCR21", TAG="-K_SAF1")])
        self.assertIn('"TAG2" "-K_SAF1"', lisp)
        self.assertNotIn('_pe "CAT"', lisp)

    def test_fuse_or_missing_terminal_is_refused(self):
        self.assertIn("HT1001", self.build([coil()], terminal_cat="3004100"))
        self.assertIn("terminal_cat is required", self.build([coil()], terminal_cat=None))

    def test_safety_inputs_are_refused(self):
        estop = {"BLOCK": "VPB12", "TAG": "-S10", "MFG": "SIEMENS", "CAT": "3SU1150-1HB20-1CG0"}
        cases = {
            "module": dict(CODE="6ES7526-1BH00-0AB0"),  # a normal wire type must not hide a fail-safe module
            "wire": dict(WIRETYPE="SAFE_24VDC_YE_0.75"),
            "pulse": dict(TERMDESC="DI0.0/VS0"),
            "child": dict(CODE="6ES7526-1BH00-0AB0", BLOCK="VPB22", MFG="", CAT=""),
        }
        for name, change in cases.items():
            with self.subTest(case=name):
                self.assertIn("safety input", self.build([plc_row(**{**estop, **change})]))

    def test_slot_filter_uses_slot_numbers_only(self):
        rows = [plc_row(), coil(), plc_row(CODE="6ES7526-1BH00-0AB0", SLOT="4", BLOCK="VPB22", TAG="-S10")]
        # Slot 4 is the third module, so filtering on "3" used to draw the fail-safe module too.
        lisp = self.build(rows, slot_filter=["3"])
        self.assertIn('"SLOT 3"', lisp)
        self.assertNotIn('"SLOT 4"', lisp)
        self.assertIn("No PLC module selected", self.build(rows, slot_filter=["9"]))

    def test_every_page_is_checked_before_the_first_is_drawn(self):
        rows = [plc_row(SLOT=str(s)) for s in (2, 3, 4)] + [plc_row(SLOT="5", BLOCK="VPB11", TAG="-S11")]
        self.assertIn("slot 5", self.build(rows, page_index=0))

    def test_plan_dry_run_checks_the_csv(self):
        template = M.SKILL_ROOT / "templates" / "plc_io_import_template.csv"
        res = M.tool_acade_execute_plan({"dry_run": True, "steps": [
            {"tool": "acade_build_plc_from_csv", "args": {"csv_path": str(template), "terminal_cat": "3044199"}}]})
        text = " ".join(res["errors"])
        self.assertIn("MFG and CAT are required", text)
        self.assertIn("safety input", text)


class TitleBlockTests(unittest.TestCase):
    def test_names_and_ratings_are_never_made_up(self):
        for descs in ({}, {f"LINE{i}": f for i, f in enumerate(M.TITLEBLOCK_FIELDS, start=1)}):
            values = M._build_titleblock_attr_map(descs, Path("C:/Demo/01.dwg"), "01", 2)
            for field in M.TITLEBLOCK_FIELDS[1:]:
                self.assertEqual(values[field], "", field)
            self.assertEqual(values["PROJECT_NAME"], "Demo")
            self.assertIn("APPROVED_BY", M._titleblock_warnings(descs)[0])

    def test_project_values_are_kept(self):
        descs = {f"LINE{i}": f"value {i}" for i in range(1, 11)}
        self.assertEqual(M._build_titleblock_attr_map(descs, Path("C:/Demo/01.dwg"), "01", 2)["CHECKED_BY"], "value 6")
        self.assertEqual(M._titleblock_warnings(descs), [])

    def test_existing_title_block_is_kept_without_a_project_file(self):
        calls = []
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(M, "tool_autocad_open_or_new", lambda a: {}), \
                mock.patch.object(M, "_rebuild_project_db", lambda: None), \
                mock.patch.object(M, "_eval_in_acad_lisp", lambda expr, **kw: calls.append(expr) or "x.dwg|"):
            res = M.tool_acade_run_reports_and_retag({"sheet_paths": [str(Path(tmp) / "sub" / "01.dwg")]})
        sheet = next(c for c in calls if "_tbmap" in c)
        self.assertNotIn('(cons "DESIGNED_BY"', sheet)
        self.assertIn("No .wdp project data", " ".join(res["warnings"]))


if __name__ == "__main__":
    unittest.main()
