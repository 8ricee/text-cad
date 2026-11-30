"""Tests for acade_insert_verified_circuit macro generation with AutoCAD calls stubbed out (runs on Linux)."""

import sys
import types
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.modules.setdefault("pipe_client", types.SimpleNamespace(launch_on_desktop=None, pipe_available=None, pipe_call=None))

import acade_layout as L  # noqa: E402
import autocad_mcp_server as M  # noqa: E402

sys.path.insert(0, str(HERE))
import sample_data as X  # noqa: E402

BUSES = "\n".join(
    f"OBJ|LINE|{lyr}||||42|{y}|395|{y}"
    for lyr, y in (("PWR_L1_BN_2.5", 272), ("PWR_L2_BK_2.5", 265), ("PWR_L3_GY_2.5", 258), ("PWR_N_BU_2.5", 251), ("PWR_PE_GNYE_2.5", 244))
)


class Capture:
    def __init__(self, dump: str):
        self.dump = dump
        self.sym_lisp = ""
        self.wires = []

    def install(self):
        M._read_sheet_state = lambda: L.parse_sheet_dump(self.dump)
        M.tool_acade_draw_smart_wires_and_arrows = lambda a: self.wires.extend(a["wires"]) or {"ok": True}
        M._run_acade_lisp_checked = lambda body, fns, **kw: setattr(self, "sym_lisp", body) or {"ok": True}


class VerifiedCircuitTests(unittest.TestCase):
    def test_dol_auto_place_field_interface_and_pending_parent(self):
        cap = Capture("DWG|04.dwg\n" + BUSES)
        cap.install()
        res = M.tool_acade_insert_verified_circuit({**X.DOL, "motor_tag": "-M3"})
        self.assertTrue(res["auto_placed"])
        self.assertEqual(res["origin_x"], 68.0)
        # Pin attributes only: "X2TERM*" also matched X2TERMDESC01 and left a 0.5 mm gap at VT0001.
        self.assertIn('"X2TERM##"', cap.sym_lisp)
        self.assertNotIn('TERM*"', cap.sym_lisp)
        self.assertEqual(cap.sym_lisp.count('"vt0001"'), 4)
        for term in ("M3.U", "M3.V", "M3.W", "M3.PE"):
            self.assertIn(f'"{term}"', cap.sym_lisp)
        self.assertEqual(cap.sym_lisp.count('"VW01"'), 1)
        self.assertEqual(cap.sym_lisp.count('"VW02"'), 3)
        self.assertIn('"-W3"', cap.sym_lisp)
        self.assertIn('"3RV2021-1JA10"', cap.sym_lisp)  # auto-selected MPCB
        self.assertEqual(res["pending_parents"], ["-K1"])
        self.assertTrue(any("PE terminal" in w for w in res["warnings"]))

    def test_parent_on_sheet_clears_pending(self):
        cap = Capture("DWG|04.dwg\n" + BUSES + "\nOBJ|INSERT|SYMS|VCR1|-K1||300|100|310|110")
        cap.install()
        res = M.tool_acade_insert_verified_circuit({**X.DOL, "origin_x": 100})
        self.assertFalse(res["auto_placed"])
        self.assertEqual(res["pending_parents"], [])

    def test_explicit_overlap_rejected(self):
        cap = Capture("DWG|04.dwg\n" + BUSES + "\nOBJ|INSERT|SYMS|VMO13|-M1||40|77|60|93")
        cap.install()
        with self.assertRaisesRegex(ValueError, "overlaps existing content"):
            M.tool_acade_insert_verified_circuit({**X.VFD, "origin_x": 45})

    def test_wrong_mpcb_rejected(self):
        cap = Capture("DWG|04.dwg\n" + BUSES)
        cap.install()
        with self.assertRaisesRegex(ValueError, "Overload range mismatch"):
            M.tool_acade_insert_verified_circuit({**X.DOL, "mpcb_cat": "3RV2021-4AA10"})

    def test_star_delta_still_locked(self):
        cap = Capture("DWG|04.dwg\n" + BUSES)
        cap.install()
        with self.assertRaises(ValueError):
            M.tool_acade_insert_verified_circuit({"circuit_type": "STAR_DELTA_3P", "skip_layout_check": True})


if __name__ == "__main__":
    unittest.main()
