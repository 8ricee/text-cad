"""Unit tests for skills/autocad-electrical/scripts/select_devices.py."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "autocad-electrical" / "scripts"))

import select_devices as S  # noqa: E402


class SelectDevicesTests(unittest.TestCase):
    def test_cable_table_parsed_from_reference(self):
        table = S.load_cable_table()
        self.assertEqual(table[0], {"mm2": 1.5, "PVC": 15.0, "XLPE": 20.0})
        self.assertEqual(table[-1]["mm2"], 240.0)

    def test_dol_4kw_uses_7_10a_mpcb(self):
        res = S.select_motor_feeder(motor_cat="1LE1001-1BB22", starter="DOL")
        self.assertTrue(res["ok"], res["errors"])
        self.assertEqual(res["mpcb"]["cat"], "3RV2021-1JA10")
        self.assertEqual(res["contactor"]["cat"], "3RT2026-1BB40")
        self.assertGreaterEqual(res["motor_cable"]["Iz_A"], 10.0)  # sized for Ir_max of the MPCB

    def test_dol_11kw_uses_20_25a_mpcb(self):
        res = S.select_motor_feeder(motor_cat="1LE1001-1CB23", starter="DOL")
        self.assertEqual(res["mpcb"]["cat"], "3RV2021-4DA10")

    def test_voltage_drop_bumps_cable(self):
        short = S.select_motor_feeder(motor_cat="1LE1001-1BB22", length_m=10)
        long = S.select_motor_feeder(motor_cat="1LE1001-1BB22", length_m=150)
        self.assertGreater(long["motor_cable"]["mm2"], short["motor_cable"]["mm2"])
        self.assertLessEqual(long["motor_cable"]["voltage_drop_pct"], S.VDROP_LIMIT_PCT)

    def test_no_match_reports_error_instead_of_inventing(self):
        res = S.select_motor_feeder(power_kw=30)
        self.assertFalse(res["ok"])
        self.assertIsNone(res["mpcb"])
        self.assertTrue(any("estimated" in n for n in res["notes"]))

    def test_vfd_path(self):
        res = S.select_motor_feeder(motor_cat="1LE1001-1BB22", starter="VFD", length_m=60)
        self.assertEqual(res["vfd"]["cat"], "6SL3210-1KE18-8UF2")
        self.assertIsNotNone(res["input_protection"])
        self.assertTrue(any("reactor" in n for n in res["notes"]))

    def test_unknown_motor_raises(self):
        with self.assertRaises(ValueError):
            S.select_motor_feeder(motor_cat="NOPE-123")


if __name__ == "__main__":
    unittest.main()
