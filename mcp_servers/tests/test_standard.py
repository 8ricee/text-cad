"""The ACADE standard: validation, project configuration, sheet numbers, and detection of every deliberate mismatch."""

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
SKILL = HERE.parents[1] / "skills" / "autocad-electrical"
NAMING = HERE.parents[1] / "skills" / "cad-project-naming" / "SKILL.md"
LAYERS = SKILL / "references" / "cad-layers-and-colors.md"
sys.path[:0] = [str(HERE.parent), str(SKILL / "scripts")]
sys.modules.setdefault("pipe_client", types.SimpleNamespace(launch_on_desktop=None, pipe_available=None, pipe_call=None))

import acade_electrical_audit as G  # noqa: E402
import acade_standard as A  # noqa: E402
import check_conventions as C  # noqa: E402

_spec = importlib.util.spec_from_file_location("autocad_mcp_server_standard", HERE.parent / "autocad_mcp_server.py")
M = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(M)

STD = A.load()
NAMES = ["01_DEMO-EL-SCH-Cover.dwg", "04_DEMO-EL-SCH-Power.dwg", "06B_DEMO-EL-SCH-PlcIoWiring.dwg"]


def changed(key, value):
    std = copy.deepcopy(STD)
    parent, _, leaf = key.rpartition(".")
    (A.get(std, parent) if parent else std)[leaf] = value
    return std


def errors_of(check, *args):
    rep = C.Report()
    check(rep, *args)
    return " | ".join(rep.errors)


class TempCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name).resolve()

    def file(self, name, text):
        path = self.dir / name
        path.write_text(text, encoding="utf-8")
        return path

    def family_file(self):
        (self.dir / A.FAMILY_FILE).write_bytes(A.family_file_text(STD).encode("ascii"))

    def config(self, **changes):
        self.file(A.PROJECT_FILE, json.dumps({**A.project_config(STD, "DEMO"), **changes}))


class StandardFileTests(TempCase):
    def test_every_key_is_required_and_checked(self):
        for key in A.RULES:
            with self.subTest(key=key):
                std = copy.deepcopy(STD)
                parent, _, leaf = key.rpartition(".")
                del (A.get(std, parent) if parent else std)[leaf]
                self.assertIn(key, " ".join(A.validate(std)))
                self.assertIn(key, " ".join(A.validate(changed(key, {"wrong": "type"} if key != "drawing.wd_m" else []))))

    def test_inconsistent_values_are_refused(self):
        self.assertTrue(A.validate(changed("drawing.safe_zone", [0, 405, 12, 276])))  # outside the frame
        self.assertTrue(A.validate(changed("drawing.safe_zone", [25, float("nan"), 12, 276])))
        self.assertTrue(A.validate(changed("layers.phases", ["PWR_X_BN_9"] * 5)))
        self.assertTrue(A.validate(changed("layers.wires", STD["layers"]["wires"] + ["OTHER_1"])))
        self.assertTrue(A.validate(changed("families", ["K", "KF"])))
        self.assertTrue(A.validate(changed("overridable", ["formats.typo"])))
        self.assertTrue(A.validate(changed("schema_version", 2)))

    def test_missing_or_broken_file_stops_loading(self):
        with self.assertRaisesRegex(A.StandardError, "not found"):
            A.load(self.dir / "none.json")
        with self.assertRaisesRegex(A.StandardError, "cannot be read"):
            A.load(self.file("bad.json", "{"))
        with self.assertRaisesRegex(A.StandardError, "JSON object"):
            A.load(self.file("list.json", "[]"))


class ProjectConfigTests(TempCase):
    def test_project_without_config_is_legacy(self):
        self.assertEqual(A.load_project(self.dir, STD), (STD, None))

    def test_approved_override_is_applied_to_this_project_only(self):
        locations = ["+MAIN_PNL", "+REMOTE_IO"]
        self.config(overrides=[{"key": "locations", "value": locations, "reason": "Remote I/O box", "approved_by": "Engineer"}])
        std, cfg = A.load_project(self.dir, STD)
        self.assertEqual((std["locations"], cfg["project_code"]), (locations, "DEMO"))
        self.assertNotEqual(STD["locations"], locations)

    def test_wrong_configurations_are_refused(self):
        good = {"key": "locations", "value": ["+A"], "reason": "r", "approved_by": "a"}
        cases = {
            "other version": dict(standard_version="9.9.9"),
            "other standard": dict(standard_id="OTHER"),
            "bad code": dict(project_code="demo 1"),
            "schema": dict(schema_version=True),
            "not a list": dict(overrides={}),
            "locked key": dict(overrides=[{**good, "key": "layers.neutral_only_colors", "value": ["RD"]}]),
            "no reason": dict(overrides=[{**good, "reason": " "}]),
            "no approver": dict(overrides=[{**good, "approved_by": None}]),
            "bad value": dict(overrides=[{**good, "value": ["NO_PLUS"]}]),
            "twice": dict(overrides=[good, good]),
            "not an object": dict(overrides=["locations"]),
        }
        for name, change in cases.items():
            with self.subTest(case=name):
                self.config(**change)
                with self.assertRaises(A.StandardError):
                    A.load_project(self.dir, STD)


class SheetTests(unittest.TestCase):
    def test_number_is_the_prefix(self):
        self.assertEqual([A.sheet_number(STD, n) for n in NAMES], ["01", "04", "06B"])
        for bad in ("04_power_distribution.dwg", "4_DEMO-EL-SCH-Power.dwg", "04_DEMO-ME-SCH-Power.dwg",
                    "04_DEMO-EL-XXX-Power.dwg", "04_DEMO-EL-SCH-power.dwg", "06b_DEMO-EL-SCH-Power.dwg"):
            self.assertIsNone(A.sheet_number(STD, bad), bad)

    def test_duplicates_and_other_codes_are_reported(self):
        self.assertIn("used by both", " ".join(A.sheet_errors(STD, NAMES + ["04_DEMO-EL-WIR-Cables.dwg"])))
        self.assertIn("expected DEMO", " ".join(A.sheet_errors(STD, ["01_OTHER-EL-SCH-Cover.dwg"], "DEMO")))
        self.assertEqual(A.sheet_errors(STD, NAMES, "DEMO"), [])

    def test_configured_projects_use_prefixes_and_legacy_numbers_do_not_change(self):
        cfg = A.project_config(STD, "DEMO")
        self.assertEqual(list(M._sheet_numbers(STD, cfg, NAMES)[0].values()), ["01", "04", "06B"])
        numbers, warnings = M._sheet_numbers(STD, None, NAMES)
        self.assertEqual(list(numbers.values()), ["01", "02", "03"])
        self.assertIn("04_DEMO-EL-SCH-Power.dwg: 02", " ".join(warnings))
        with self.assertRaisesRegex(ValueError, "do not follow"):
            M._sheet_numbers(STD, cfg, ["04_power.dwg"])


class MismatchTests(TempCase):
    """Change one convention at a time: the check must find it."""

    def test_current_files_match(self):
        self.assertEqual(errors_of(C.check_skill_block, STD, SKILL / "SKILL.md"), "")
        self.assertEqual(errors_of(C.check_wdp, STD, C.TPL / "TEMPLATE_PROJECT.wdp"), "")
        self.assertEqual(errors_of(C.check_layers_and_names, STD, LAYERS, NAMING), "")
        self.assertEqual(errors_of(C.check_sources, STD, HERE.parent / "autocad_mcp_server.py",
                                   HERE.parent / "acade_layout.py", SKILL / "scripts" / "acade_electrical_audit.py"), "")

    def test_every_value_in_section_0_is_compared(self):
        text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
        for key, value in A.conventions(STD).items():
            with self.subTest(key=key):
                line = f"{key:<20}= {value}\n"
                self.assertIn(line, text)
                path = self.file("SKILL.md", text.replace(line, f"{key:<20}= {value}x\n"))
                self.assertIn("section 0 differs", errors_of(C.check_skill_block, STD, path))

    def test_every_wdp_setting_is_compared(self):
        lines = (C.TPL / "TEMPLATE_PROJECT.wdp").read_text(encoding="utf-8").splitlines()
        for idx in A.wdp_settings(STD):
            with self.subTest(setting=idx):
                line = next(ln for ln in lines if ln.startswith(f"?[{idx}]"))
                self.assertIn(f"?[{idx}]", " ".join(A.wdp_errors(STD, [ln + "x" if ln == line else ln for ln in lines])))
                self.assertTrue(A.wdp_errors(STD, [ln for ln in lines if ln != line]))
                self.assertTrue(A.wdp_errors(STD, lines + [line]))  # repeated setting

    def test_documents_are_compared(self):
        layers, naming = LAYERS.read_text(encoding="utf-8"), NAMING.read_text(encoding="utf-8")
        for layer in STD["layers"]["wires"]:
            with self.subTest(layer=layer):
                path = self.file("layers.md", layers.replace(layer, "PWR_OTHER"))
                self.assertIn(layer, errors_of(C.check_layers_and_names, STD, path, NAMING))
        for root in STD["folders"].values():
            with self.subTest(root=root):
                path = self.file("naming.md", naming.replace(f"`{root.replace('/', chr(92))}`", "`X`"))
                self.assertIn(root, errors_of(C.check_layers_and_names, STD, LAYERS, path))
        path = self.file("naming.md", naming.replace("07_BW500-EL-LAY-", "07_BW500-EL-ABC-"))
        self.assertIn("does not follow", errors_of(C.check_layers_and_names, STD, LAYERS, path))

    def test_repeated_values_in_code_are_found(self):
        cases = {
            "SAFE_ZONE = (22.0, 410.0, 10.0, 278.0)\n": "repeats the standard",
            "x = '(8 . \"PWR_*,CTRL_*,SIG_*,SAFE_*\")'\n": "filter is hard-coded",
            "layer = 'PWR_L1_BN_3'\n": "PWR_L1_BN_3 is not in the standard",
        }
        ok = self.file("ok.py", "x = 1\n")
        for source, expected in cases.items():
            with self.subTest(source=source):
                self.assertIn(expected, errors_of(C.check_sources, STD, self.file("bad.py", source), ok, ok))

    def test_codes_in_data_are_compared(self):
        self.assertIn("'KF'", errors_of(C.check_families, STD, [{"CAT": "X", "FAMILY": "KF"}]))
        cat_rows = C.read_csv(C.TPL / "catalog_master_seed.csv")
        rows = C.read_csv(C.TPL / "plc_io_import_template.csv")
        for field, value in (("LOC", "+UNKNOWN"), ("WIRETYPE", "SIG_OTHER_DBU_0.5")):
            with self.subTest(field=field):
                bad = [dict(rows[0], **{field: value}), *rows[1:]]
                self.assertIn(value, errors_of(C.check_plc, STD, bad, cat_rows, "io.csv"))

    def test_gatekeeper_finds_every_wd_m_difference(self):
        good = ("04", STD["formats"]["tag"], STD["formats"]["wire_number"])
        self.assertEqual(G.wdm_differences(STD, NAMES[1], *good), [])
        for pos, field in enumerate(("SHEET", "TAGFMT", "WIREFMT")):
            with self.subTest(field=field):
                values = [v if i != pos else "wrong" for i, v in enumerate(good)]
                self.assertEqual([d["field"] for d in G.wdm_differences(STD, NAMES[1], *values)], [f"WD_M.{field}"])

    def test_gatekeeper_finds_project_differences(self):
        cfg = A.project_config(STD, "DEMO")
        wdp = self.file("demo.wdp", (C.TPL / "TEMPLATE_PROJECT.wdp").read_text(encoding="utf-8"))
        self.assertIn("wd_fam.dat is missing", str(G.project_differences(STD, cfg, wdp, NAMES)))
        self.family_file()
        self.assertEqual(G.project_differences(STD, cfg, wdp, NAMES), [])
        self.assertTrue(G.project_differences(STD, cfg, None, NAMES))
        self.assertTrue(G.project_differences(STD, cfg, wdp, NAMES + ["04_power.dwg"]))
        self.assertTrue(G.project_differences(changed("formats.tag", "%N%F"), cfg, wdp, NAMES))


class FamilyTests(TempCase):
    def test_every_library_code_maps_to_one_standard_letter(self):
        # TAG1 defaults read from the ACADE 2027 blocks that the tools use.
        for code in ("KF", "QA", "QB", "FA", "FC", "SF", "EA", "QM", "MA", "-U1", "-G1", "-K_SAF1", "-A2", "-A3"):
            self.assertIn(STD["family_map"].get(code), STD["families"], code)
        self.assertIn("not in families", " ".join(A.validate(changed("family_map", {"KF": "KF"}))))

    def test_file_syntax_that_acade_accepts(self):
        lines = A.family_file_text(STD).splitlines()
        self.assertIn("KF,K", lines)
        self.assertTrue(all(ln.count(",") == 1 and " " not in ln for ln in lines))

    def test_missing_changed_and_user_files_are_found(self):
        self.assertIn("missing", " ".join(A.family_file_errors(STD, self.dir, "")))
        self.family_file()
        self.assertEqual(A.family_file_errors(STD, self.dir, ""), [])
        # ACADE looks in the user folder first, so a different file there wins over the project's.
        user = self.dir / "Autodesk" / "AutoCAD Electrical 2027" / "R26.0" / "enu" / "Support" / "User"
        user.mkdir(parents=True)
        (user / A.FAMILY_FILE).write_text("CR,K\n", encoding="ascii")
        self.assertIn("differs", " ".join(A.family_file_errors(STD, self.dir, str(self.dir))))
        (self.dir / A.FAMILY_FILE).write_text("KF:K\n", encoding="ascii")
        self.assertIn("differs", " ".join(A.family_file_errors(STD, self.dir, "")))

    def test_tags(self):
        for tag in ("", "-K1", "K1", "=PLC1+MAIN_PNL-K1", "-K_SAF1", "-W91", "-A1:S2", "-M1"):
            self.assertIsNone(A.tag_error(STD, tag), tag)
        for tag in ("-KF1", "=PLC1+MAIN_PNL-QA1", "--U11", "-04K1", "-"):
            self.assertIsNotNone(A.tag_error(STD, tag), tag)


class ToolTests(TempCase):
    def init(self, **kw):
        args = {"project_dir": str(self.dir / "P"), "project_name": "Demo", "project_code": "DEMO", "dry_run": True, **kw}
        with mock.patch.object(M, "_ensure_acad_pipe", side_effect=AssertionError("AutoCAD must not be used")):
            return M.tool_acade_project_init(args)

    def test_dry_run_creates_nothing(self):
        res = self.init()
        self.assertFalse((self.dir / "P").exists())
        self.assertEqual(list(res["sheets"].values()), ["01", "04", "05", "06", "07", "09"])
        self.assertTrue(any(p.endswith(A.PROJECT_FILE) for p in res["would_create"]))
        self.assertIn("outside the standard ACADE folder", " ".join(res["warnings"]))

    def test_project_code_is_never_made_up(self):
        for code in (None, "", "demo", "A", "TOO-LONG!"):
            with self.subTest(code=code), self.assertRaisesRegex(ValueError, "project_code is required"):
                self.init(project_code=code)

    def test_bad_sheets_and_templates_are_refused(self):
        with self.assertRaisesRegex(ValueError, "does not follow"):
            self.init(sheets=[{"file": "04_power_distribution.dwg"}])
        with self.assertRaisesRegex(ValueError, "used by both"):
            self.init(sheets=[{"file": NAMES[1]}, {"file": "04_DEMO-EL-WIR-Cables.dwg"}])
        text = (C.TPL / "TEMPLATE_PROJECT.wdp").read_text(encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "does not match the standard"):
            self.init(template_wdp=str(self.file("other.wdp", text.replace("?[9]%S%N", "?[9]%N"))))

    def test_existing_projects_are_never_overwritten(self):
        folder = self.dir / "P"
        folder.mkdir()
        wdp = folder / "Demo.wdp"
        wdp.write_text("*[1]REAL PROJECT\n", encoding="utf-8")
        for dry_run in (True, False):
            with self.subTest(dry_run=dry_run), self.assertRaises(FileExistsError):
                self.init(dry_run=dry_run)
        self.assertEqual(wdp.read_text(encoding="utf-8"), "*[1]REAL PROJECT\n")
        self.assertEqual([p.name for p in folder.iterdir()], ["Demo.wdp"])
        with self.assertRaises(FileExistsError):  # another project in the same folder
            self.init(project_name="Other")

    def state(self, names, config=None):
        if config is not None:
            self.config(**config)
            self.family_file()
        header = (C.TPL / "TEMPLATE_PROJECT.wdp").read_text(encoding="utf-8").rstrip() + "\n"
        wdp = self.file("demo.wdp", header + "".join(n + "\n" for n in names))
        return mock.patch.object(M, "_eval_in_acad_lisp", lambda expr, **kw: f"{wdp}|{self.dir / names[0]}")

    def test_drawing_is_refused_only_when_a_configured_project_is_wrong(self):
        with self.state(NAMES, {}):
            self.assertEqual(M._active_project_state()["project_standard"], "configured")
            M._require_drawing_in_project()
        with self.state(["04_power.dwg"]), self.assertRaisesRegex(RuntimeError, "does not match its standard"):
            M._require_drawing_in_project()
        with self.state(NAMES, {"standard_version": "0.0.1"}), self.assertRaisesRegex(RuntimeError, "does not match its standard"):
            M._require_drawing_in_project()

    def test_legacy_project_is_reported_but_not_blocked(self):
        with self.state(["04_power.dwg"]):
            state = M._active_project_state()
            self.assertEqual(state["project_standard"], "legacy")
            self.assertTrue(state["standard_errors"])
            M._require_drawing_in_project()

    def test_reports_refuse_a_wrong_project_before_touching_autocad(self):
        self.config()
        wdp = self.file("demo.wdp", "\n".join(NAMES[:2]) + "\n")
        with mock.patch.object(M, "_eval_in_acad_lisp", side_effect=AssertionError("AutoCAD must not be used")):
            with self.assertRaisesRegex(ValueError, "not listed"):
                M.tool_acade_run_reports_and_retag({"wdp_path": str(wdp), "sheet_paths": [str(self.dir / NAMES[2])]})
            with mock.patch.object(M, "STANDARD", changed("formats.wire_number", "%N")), \
                    self.assertRaisesRegex(ValueError, "only numbers wires as %S%N"):
                M.tool_acade_run_reports_and_retag({})

    def test_zones_and_wire_layers_follow_the_standard(self):
        x0, x1, y0, y1 = STD["drawing"]["safe_zone"]
        # Points that the old limits (22-410, 10-278) accepted.
        for pt in ((x0 - 1, 100), (x1 + 1, 100), (100, y0 - 1), (100, y1 + 1)):
            with self.subTest(point=pt), self.assertRaisesRegex(ValueError, "Safe Zone"):
                M._build_symbol_lisp("VCR1", list(pt), {"TAG1": "-K1"})
        M._build_symbol_lisp("VCR1", [x0, y1], {"TAG1": "-K1"})
        with mock.patch.object(M, "_eval_in_acad_lisp", side_effect=AssertionError("AutoCAD must not be used")), \
                self.assertRaisesRegex(ValueError, "not wire layers"):
            M.tool_acade_draw_smart_wires_and_arrows({"wires": [{"p1": [50, 50], "p2": [60, 50], "layer": "DESC"}]})


if __name__ == "__main__":
    unittest.main()
