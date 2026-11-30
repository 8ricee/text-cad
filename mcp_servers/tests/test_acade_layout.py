"""Unit tests for acade_layout (run: python -m unittest discover -s mcp_servers/tests)."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import acade_layout as L  # noqa: E402

BUSES = "\n".join(
    f"OBJ|LINE|{lyr}|||| 42.00|{y}|395.00|{y}"
    for lyr, y in (("PWR_L1_BN_2.5", 272), ("PWR_L2_BK_2.5", 265), ("PWR_L3_GY_2.5", 258), ("PWR_N_BU_2.5", 251), ("PWR_PE_GNYE_2.5", 244))
)
HEADER = "DWG|04_power.dwg\nSHEET|04\n"


def dol_objects(x0: float) -> str:
    """Approximate what DOL_3P leaves on the sheet at origin_x=x0."""
    return "\n".join([
        f"OBJ|INSERT|SYMS|VCB11Q13|-Q2||{x0 - 4}|208|{x0 + 24}|222",
        f"OBJ|INSERT|SYMS|VCR21||-K1|{x0 - 4}|150|{x0 + 24}|160",
        f"OBJ|INSERT|SYMS|VMO13|-M1||{x0 + 2}|77|{x0 + 18}|93",
        f"OBJ|LINE|PWR_PE_GNYE_2.5||||{x0 + 30}|71|{x0 + 30}|244",
    ])


class LayoutTests(unittest.TestCase):
    def test_parse_and_bus_detection(self):
        st = L.parse_sheet_dump(HEADER + BUSES)
        self.assertEqual(st.dwg, "04_power.dwg")
        self.assertEqual(st.sheet, "04")
        self.assertEqual(st.bus_ys, [244.0, 251.0, 258.0, 265.0, 272.0])
        self.assertEqual(st.occupied(), [])
        self.assertEqual(st.column_band(), (12.0, 243.0))

    def test_auto_place_first_and_second_dol(self):
        st = L.parse_sheet_dump(HEADER + BUSES)
        x_first = L.allocate_origin_x(st, "DOL_3P")
        self.assertEqual(x_first, 68.0)  # 25 - (-43): room for the visible DESC1 text
        st2 = L.parse_sheet_dump(HEADER + BUSES + "\n" + dol_objects(x_first))
        x_second = L.allocate_origin_x(st2, "DOL_3P")
        # occupied right edge = x_first + 30 (PE drop) -> + margin 6 -> + 43 (x_lo offset)
        self.assertEqual(x_second, x_first + 30 + L.SLOT_MARGIN + 43)
        L.check_explicit_origin(st2, "DOL_3P", x_second)  # must not raise

    def test_explicit_overlap_fails_closed(self):
        st = L.parse_sheet_dump(HEADER + BUSES + "\n" + dol_objects(33.0))
        with self.assertRaises(ValueError):
            L.check_explicit_origin(st, "VFD_3P", 50.0)
        with self.assertRaises(ValueError):
            L.check_explicit_origin(st, "DOL_3P", 390.0)  # leaves the Safe Zone

    def test_full_sheet_raises(self):
        many = "\n".join(dol_objects(x) for x in range(33, 400, 44))
        st = L.parse_sheet_dump(HEADER + BUSES + "\n" + many)
        with self.assertRaises(ValueError):
            L.allocate_origin_x(st, "VFD_3P")

    def test_ignored_blocks_and_tags(self):
        dump = HEADER + BUSES + "\nOBJ|INSERT|0|WD_M||||0|0|5|5\n" + dol_objects(33.0)
        st = L.parse_sheet_dump(dump)
        summary = st.summary()
        self.assertEqual(summary["parent_tags"], ["-M1", "-Q2"])
        self.assertEqual(summary["children_without_parent_on_sheet"], ["-K1"])
        self.assertTrue(all(a >= 25 for a, _ in summary["occupied_x"]))

    def test_short_horizontal_is_not_a_bus(self):
        st = L.parse_sheet_dump(HEADER + "OBJ|LINE|SIG_PLC_DBU_0.5||||100|150|220|150")
        self.assertEqual(st.bus_ys, [])
        self.assertEqual(st.occupied(), [(100.0, 220.0)])

    def test_lisp_parentheses_balanced(self):
        lisp = L.sheet_dump_lisp(r"C:\Temp\acade_sheet_state.txt")
        depth, in_str, esc = 0, False, False
        for ch in lisp:
            if in_str:
                if esc:
                    esc = False
                elif ch == "\\":
                    esc = True
                elif ch == '"':
                    in_str = False
                continue
            if ch == '"':
                in_str = True
            elif ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                self.assertGreaterEqual(depth, 0)
        self.assertEqual(depth, 0)
        self.assertFalse(in_str)
        self.assertIn("C:/Temp/acade_sheet_state.txt", lisp)


if __name__ == "__main__":
    unittest.main()
