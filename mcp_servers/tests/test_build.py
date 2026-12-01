"""Tests for terminals, cables, panel, BOM, signal arrows and the shared LISP runner (no AutoCAD needed)."""

import importlib.util
import inspect
import os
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

spec = importlib.util.spec_from_file_location("autocad_mcp_server_build", HERE.parent / "autocad_mcp_server.py")
M = importlib.util.module_from_spec(spec)
spec.loader.exec_module(M)
B = M.acade_build
CATALOG = M._skill_module("select_devices").load_catalog()
PE_PART = {"MFG": "TEST", "CAT": "PE-TEST", "FAMILY": "X", "WDBLKNAM": "HT0001", "DESCRIPTION": "TEST 16-PE TERMINAL", "VERIFIED": "Y"}
NO_AUTOCAD = {"side_effect": AssertionError("must not reach AutoCAD")}
SIZE = {"width_mm": 800, "height_mm": 1200, "plate_width_mm": 740, "plate_height_mm": 1140}


def term(number="1", **kw):
    return {"DWGIX": "2", "INST": "=A", "LOC": "+MAIN_PNL", "TAGSTRIP": "X1", "TERM": number, "WIRENO": "0401", "MFG": "PHOENIX CONTACT",
            "CAT": "3044199", "ASSYCODE": "", "BLOCK": "VT0001", "LNUMBER": "", "JUMPER_ID": "", "HDL": "h=1", **kw}


def comp(tag, **kw):
    return {"DWGIX": "2", "PAR1_CHLD2": "1", "TAGNAME": tag, "DESC1": "", "MFG": "SIEMENS", "CAT": "3RT2026-1BB40", "ASSYCODE": "",
            "INST": "=A", "LOC": "+MAIN_PNL", "BLOCK": "VCR1", "CATEGORY": "", "REF": "", "HDL": "h=10", **kw}


def cable_parent(**kw):
    return comp("W1", **{"MFG": "LAPP", "CAT": "1119404", "BLOCK": "VW01", "CATEGORY": "C", "LOC": "", "INST": "", **kw})


def core(wire, name, pin, **kw):
    return {"WIRENO": wire, "NAM1": "X1", "PIN1": pin, "NAM2": "M1", "PIN2": "", "WLAY1": "PWR_L1_BN_2.5", "WLAY2": "", "CBL": "-W1",
            "CBL_WCLR": name, "CBL_HDL": f"h={pin[-1]}A", "CBL_DWGIX": "2", **kw}


# Wire numbers are in another order than the phases, as they were in ACADE.
CORES = [core("0401", "1", "M1.U"), core("0406", "2", "M1.V"), core("0402", "3", "M1.W"), core("PE", "GNYE", "M1.PE")]


class RunnerTests(unittest.TestCase):
    def run_lisp(self, reply):
        calls = []
        with mock.patch.object(M, "_eval_in_acad_lisp", lambda expr, **kw: calls.append(expr) or reply):
            M._run_acade_lisp_checked("(princ)", [])
        return calls[0]

    def test_a_body_that_ends_early_is_rolled_back_and_never_saved(self):
        lisp = self.run_lisp("x.dwg|")
        # The flag is the very last step, and without it the error branch (undo, no save) runs.
        self.assertIn("(setq _agy_ok T))))", lisp)
        self.assertLess(lisp.index("_agy_ok nil"), lisp.index("(setq _agy_ok T)"))
        self.assertIn("(or (vl-catch-all-error-p _agy_inner) (not _agy_ok))", lisp)
        self.assertLess(lisp.index("(not _agy_ok)"), lisp.index("vla-Save"))

    def test_no_result_is_an_error(self):
        for reply in ("", "nil", "x.dwg"):
            with self.subTest(reply=reply), self.assertRaisesRegex(RuntimeError, "STATE UNKNOWN"):
                self.run_lisp(reply)


class ArrowTests(unittest.TestCase):
    def blocks(self, arrow, p2=None):
        wires = [{"p1": arrow["point"], "p2": p2, "layer": "PWR_L1_BN_2.5"}] if p2 else []
        lisp = M._wires_lisp({"wires": wires, "arrows": [{"sigcode": "S1", **arrow}]})
        return [b for b in (f"HA1{k}{n}" for k in "SD" for n in "1234") if f'"{b}"' in lisp]

    def test_block_follows_the_wire(self):
        for kind, letter in (("source", "S"), ("destination", "D")):
            for digit, p2 in ((1, [70, 100]), (2, [100, 70]), (3, [130, 100]), (4, [100, 130])):
                with self.subTest(kind=kind, p2=p2):
                    self.assertEqual(self.blocks({"kind": kind, "point": [100, 100]}, p2), [f"HA1{letter}{digit}"])
        self.assertEqual(self.blocks({"point": [100, 100], "side": "above"}), ["HA1S4"])

    def test_unclear_arrows_are_refused(self):
        cases = (("exactly one", {}, None), ("match its wire", {"side": "right"}, [70, 100]), ("horizontal or vertical", {}, [70, 70]),
                 ("side must be", {"side": "north"}, None), ("from the source", {"kind": "destination", "wireno": "1"}, [70, 100]),
                 ("source or destination", {"kind": "other"}, [70, 100]))
        for text, change, p2 in cases:
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, text):
                self.blocks({"point": [100, 100], **change}, p2)

    def test_every_circuit_has_matching_arrows_and_no_number_on_destinations(self):
        for base in (X.BUS, X.PSU, X.SAFETY):
            drawing = M._expand_circuit(base, 100)
            with self.subTest(circuit=base["circuit_type"]):
                self.assertTrue(M._wires_lisp(drawing))
                self.assertFalse([a for a in drawing["arrows"] if a["kind"] == "destination" and a.get("wireno")])


class CircuitTests(unittest.TestCase):
    def errors(self, **changes):
        return " ".join(M._resolve_circuit_args({**X.DOL, **changes})[1])

    def test_pe_and_0v_are_separate_networks(self):
        link = [s for s in M._expand_circuit(X.PSU, 100)["symbols"] if s["block"] == "VT1001"]
        self.assertEqual(len(link), 1)
        self.assertNotIn("CAT", link[0]["attributes"])  # an engineer must choose the link

    def test_pe_terminals_and_inst_are_never_assumed(self):
        for base in (X.BUS, X.DOL, X.VFD):
            terminals = [s["attributes"] for s in M._expand_circuit(M._resolve_circuit_args(base)[0], 100)["symbols"] if s["block"].upper()[1:] == "T0001"]
            with self.subTest(circuit=base["circuit_type"]):
                self.assertTrue(all(t["INST"] for t in terminals))  # otherwise ACADE reuses the previous one
                self.assertEqual({t["CAT"] for t in terminals if t["TERM01"].endswith("PE")}, {""})
        self.assertIn("not a protective earth terminal", self.errors(pe_terminal_cat="3044199"))

    def test_cable_must_fit_the_calculated_size(self):
        self.assertEqual(self.errors(cable_cat="1119404"), "")
        self.assertIn("motor_cable_mm2 is 2.5", self.errors(cable_cat="1119504"))
        self.assertIn("not in cable_catalog", self.errors(cable_cat="NOPE"))
        marker = next(s for s in M._expand_circuit(M._resolve_circuit_args({**X.DOL, "cable_cat": "1119404"})[0], 100)["symbols"] if s["block"] == "VW01")
        self.assertEqual(marker["attributes"]["MFG"], "LAPP")


class TerminalTests(unittest.TestCase):
    def issues(self, *rows):
        return " ".join(i["issue"] for i in B.terminal_issues(list(rows), CATALOG + [PE_PART])[1])

    def test_good_strips(self):
        pe = term("2", WIRENO="PE", MFG="TEST", CAT="PE-TEST")
        self.assertEqual(self.issues(term(), pe, term("1", INST="=B"), term("1", INST="=C", LNUMBER="1"), term("1", INST="=C", LNUMBER="2")), "")

    def test_wrong_terminals(self):
        cases = (("no terminal number", term("")), ("more than once", term(), term()), ("no part number", term(CAT="")),
                 ("not a terminal", term(CAT="3RT2026-1BB40")), ("MFG is", term(MFG="OTHER")), ("needs HT1001", term(CAT="3004100")),
                 ("no wire number", term(WIRENO="")), ("does not suit", term(WIRENO="PE")), ("does not suit", term(MFG="TEST", CAT="PE-TEST")))
        for text, *rows in cases:
            with self.subTest(text=text):
                self.assertIn(text, self.issues(*rows))
        # A terminal where the wire number changes has a number on each pin instead.
        self.assertEqual(self.issues(term(BLOCK="VT1001", WIRENO="", CAT="")), "no part number")


class CableTests(unittest.TestCase):
    def issues(self, wires=None, parent=None, extra=()):
        issues, review = B.cable_issues([parent or cable_parent(), *extra], CORES if wires is None else wires, B.load_cables())
        return " ".join(i["issue"] for i in issues), " ".join(review)

    def test_good_cable_and_core_proposal(self):
        self.assertEqual(self.issues(), ("", ""))
        part = B.load_cables()[0]
        self.assertEqual(B.propose_cores(CORES, part), {"0401": "1", "0406": "2", "0402": "3", "PE": "GNYE"})
        with self.assertRaisesRegex(ValueError, "only 3 cores"):
            B.propose_cores([core(str(n), "", f"M1.{n}") for n in range(4)], part)
        with self.assertRaisesRegex(ValueError, "its own wire number"):
            B.propose_cores([CORES[0], CORES[0]], part)

    def test_wrong_cables(self):
        def changed(i, **kw):
            return [{**w, **kw} if n == i else w for n, w in enumerate(CORES)]

        cases = (("without a core", changed(0, CBL_WCLR=""), None), ("more than once", changed(0, CBL_WCLR="2"), None),
                 ("only for PE", changed(0, CBL_WCLR="GNYE"), None), ("has no core 9", changed(0, CBL_WCLR="9"), None),
                 ("not connected", changed(0, NAM2=""), None), ("drawn on PWR_L1_BN_4", changed(0, WLAY1="PWR_L1_BN_4"), None),
                 ("no wires", [], None), ("no part number", None, cable_parent(CAT="")), ("not in cable_catalog", None, cable_parent(CAT="NOPE")),
                 ("0 parent markers", None, cable_parent(PAR1_CHLD2="2")))
        for text, wires, parent in cases:
            with self.subTest(text=text):
                self.assertIn(text, self.issues(wires, parent)[0])

    def test_unscreened_cable_behind_a_drive_needs_an_engineer(self):
        feed = {**CORES[0], "NAM1": "U1", "NAM2": "X1", "CBL": "", "CBL_WCLR": ""}
        self.assertIn("no screen", self.issues(CORES + [feed], extra=[comp("U1")])[1])
        self.assertEqual(self.issues(CORES + [feed], extra=[comp("Q1")])[1], "")

    def test_catalog_rows_have_a_source(self):
        for row in B.load_cables():
            self.assertEqual(B.cable_row_errors(row), [], row["CAT"])
        good = B.load_cables()[0]
        for change in ({"SOURCE": ""}, {"SOURCE": "http://x"}, {"CORES": "1;1"}, {"SIZE_MM2": "x"}, {"SCREENED": ""}, {"VERIFIED": ""}, {"CHECKED_ON": ""}):
            with self.subTest(change=change):
                self.assertTrue(B.cable_row_errors({**good, **change}))


class PanelTests(unittest.TestCase):
    def test_panel_matches_the_schematic(self):
        plc = {"TAGNAME": "A1", "MFG": "SIEMENS", "CAT": "6ES7521-1BH00-0AB0", "INST": "=A", "LOC": "+MAIN_PNL"}
        items = B.panel_items([comp("K1"), comp("M1", LOC="+FIELD"), comp("K1", PAR1_CHLD2="2"), cable_parent(LOC="+MAIN_PNL")], [plc, plc])
        self.assertEqual([i["TAGNAME"] for i in items], ["A1", "K1"])
        placed = [{**i, "TAGNAME": f"-{i['TAGNAME']}"} for i in items]
        self.assertEqual(B.panel_issues(items, placed), [])
        for text, rows in (("not on the panel", placed[:1]), ("2 footprints", placed + placed[:1]), ("schematic has", [placed[0], {**placed[1], "CAT": "X"}]),
                           ("not in the schematic", placed + [{**placed[0], "TAGNAME": "Q9"}]), ("not on the panel", [placed[0], {**placed[1], "LOC": "+DOOR"}])):
            with self.subTest(text=text):
                self.assertIn(text, " ".join(B.panel_issues(items, rows)))

    def test_positions(self):
        area = {"+MAIN_PNL": (0.0, 200.0, 0.0, 300.0)}
        box = {"tag": "-K1", "loc": "+MAIN_PNL", "x": 10, "y": 100, "w": 45, "h": 85, "top": 20, "bottom": 20}
        self.assertEqual(B.placement_errors([box, {**box, "tag": "-K2", "x": 60}], area), [])
        for text, other in (("overlap", {"x": 20}), ("closer", {"y": 195}), ("does not fit", {"x": 190}), ("does not fit", {"x": 60, "y": 10})):
            with self.subTest(other=other):
                self.assertIn(text, " ".join(B.placement_errors([box, {**box, "tag": "-K2", **other}], area)))

    def test_no_enclosure_or_part_size_is_assumed(self):
        for bad in (None, {}, {**SIZE, "plate_width_mm": None}, {**SIZE, "plate_width_mm": 900}):
            with self.subTest(size=bad), self.assertRaises(ValueError):
                M._panel_areas(bad)
        areas = M._panel_areas(SIZE)
        with self.assertRaisesRegex(ValueError, "no verified size"):
            M._panel_boxes([comp("K1", CAT="NOPE")], areas, {}, {})

    def test_proposal_avoids_placed_and_given_positions(self):
        areas = M._panel_areas(SIZE)
        items = [comp(f"K{n}") for n in range(1, 15)]
        fixed = {B._key(items[0]): (1300.0, 900.0)}
        boxes = M._panel_boxes(items, areas, {"-K2": [1400, 900]}, fixed)
        self.assertEqual([b["source"] for b in boxes[:3]], ["already placed", "given", "proposed"])
        self.assertEqual(B.placement_errors(boxes, areas), [])
        self.assertGreater(len({b["y"] for b in boxes}), 2)  # more than one proposed row
        with self.assertRaisesRegex(ValueError, "not on the panel"):
            M._panel_boxes(items, areas, {"-Z9": [0, 0]}, {})

    def panel(self, footprints=(), files=None, **args):
        calls = []
        state = {"active_wdp": "C:/p/Demo.wdp", "active_drawing": "C:/p/07_DEMO-EL-LAY-Panel.dwg"}
        tables = {"components": [comp("K1")], "plc": []}
        with mock.patch.object(M, "_active_sheet_data", lambda a, wires: (state, Path("x.mdb"), {"7"})), \
                mock.patch.object(M.acade_db, "table", lambda _m, what: tables[what]), \
                mock.patch.object(M, "_read_panel", lambda: (list(footprints), [])), \
                mock.patch.object(M, "_footprint_file", lambda *a: files), \
                mock.patch.object(M, "_run_acade_lisp_checked", lambda body, *a, **k: calls.append(body) or {}):
            return M.tool_acade_sync_panel_footprints({"enclosure_size": SIZE, **args}), calls

    def test_tool_previews_by_default_and_refuses_missing_files(self):
        with self.assertRaisesRegex(ValueError, "no footprint file"):
            self.panel()
        res, calls = self.panel(files=Path("C:/lib/PNL.dwg"))
        self.assertTrue(res["dry_run"])
        self.assertEqual(([b["tag"] for b in res["to_place"]], calls), (["-K1"], []))
        # The stub never places anything, so the check after placing must fail.
        with self.assertRaisesRegex(RuntimeError, "still differs"):
            self.panel(files=Path("C:/lib/PNL.dwg"), dry_run=False)
        wrong = {"TAGNAME": "-K1", "MFG": "SIEMENS", "CAT": "OTHER", "INST": "=A", "LOC": "+MAIN_PNL", "X": "0", "Y": "0"}
        with self.assertRaisesRegex(ValueError, "schematic has"):
            self.panel([wrong], Path("C:/lib/PNL.dwg"))

    def test_missing_file_never_reaches_the_function_with_a_message_box(self):
        source = inspect.getsource(M.tool_acade_sync_panel_footprints)
        self.assertLess(source.index("(findfile "), source.index("(c:wd_insymp "))


class BomTests(unittest.TestCase):
    def test_every_kind_of_part_is_counted_once(self):
        plc = {"TAGNAME": "A1", "MFG": "SIEMENS", "CAT": "6ES7521-1BH00-0AB0", "INST": "=A", "LOC": "+MAIN_PNL"}
        rows = B.bom_rows([comp("K1", DESC1="PUMP"), comp("K2", ASSYCODE="AUX1"), comp("K1", PAR1_CHLD2="2"), comp("K3", CAT=""), cable_parent()],
                          [term(), term("2"), term("2", LNUMBER="2"), term("3", CAT="")], [plc, plc], CATALOG + B.load_cables())
        found = {(r[1], r[2]): r[3] for r in rows}
        self.assertEqual(found[("3044199", next(r["DESCRIPTION"] for r in CATALOG if r["CAT"] == "3044199"))], "2")
        self.assertEqual([r[3] for r in rows if r[1] == "6ES7521-1BH00-0AB0"], ["1"])
        self.assertEqual(sum(int(r[3]) for r in rows if r[1] == "3RT2026-1BB40"), 2)
        self.assertEqual([r[3] for r in rows if r[1] == "AUX1"], ["1"])
        self.assertIn("length not known", next(r[2] for r in rows if r[1] == "1119404"))
        self.assertFalse(any("PUMP" in r[2] for r in rows))  # one line covers several devices


class ToolTests(unittest.TestCase):
    def run_tool(self, tool, tables, **args):
        calls = []
        with mock.patch.object(M, "_active_sheet_data", lambda a, wires: ({}, Path("x.mdb"), {"2"})), \
                mock.patch.object(M.acade_db, "table", lambda _m, what: tables[what]), \
                mock.patch.object(M, "_run_acade_lisp_checked", lambda body, *a, **k: calls.append(body) or {}):
            return tool(args), calls

    def test_assigning_a_cable(self):
        tables = {"components": [cable_parent(CAT="", MFG="", HDL="h=UA")], "wires": [{**w, "CBL_WCLR": ""} for w in CORES]}
        tables["components"][0]["HDL"] = "h=AA"
        args = {"action": "assign", "cable": "-W1", "cat": "1119404"}
        res, calls = self.run_tool(M.tool_acade_manage_cables, tables, **args)
        self.assertEqual((res["dry_run"], calls), (True, []))
        self.assertEqual({c["wire"]: c["core"] for c in res["cores"]}, {"0401": "1", "0406": "2", "0402": "3", "PE": "GNYE"})
        tables["wires"] = [{**w, "CBL_HDL": h} for w, h in zip(tables["wires"], ("h=AA", "h=B1", "h=B2", "h=B3"))]
        _res, calls = self.run_tool(M.tool_acade_manage_cables, tables, **args, dry_run=False)
        self.assertEqual(calls[0].count('"RATING1"'), 8)  # set and read back on four markers
        for text, change in (("mm2 cores", {"cat": "1119504"}), ("only for PE", {"cores": {"0401": "GNYE", "0406": "2", "0402": "3", "PE": "1"}}),
                             ("exactly the wires", {"cores": {"0401": "1"}}), ("VERIFIED=Y part", {"cat": "NOPE"}), ("0 parent", {"cable": "-W9"})):
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, text):
                self.run_tool(M.tool_acade_manage_cables, tables, **{**args, **change, "dry_run": False})
        tables["wires"][3]["CBL_DWGIX"] = "9"
        with self.assertRaisesRegex(ValueError, "another sheet"):
            self.run_tool(M.tool_acade_manage_cables, tables, **args)

    def test_setting_terminal_parts(self):
        tables = {"terminals": [term("1", CAT="", MFG=""), term("PE", WIRENO="PE", CAT="", MFG=""), term("2", CAT="3036042")]}
        args = {"action": "set_part", "strip": "-X1", "terminals": ["1"], "cat": "3044199"}
        res, calls = self.run_tool(M.tool_acade_manage_terminals, tables, **args)
        self.assertEqual((res["dry_run"], calls), (True, []))
        res, calls = self.run_tool(M.tool_acade_manage_terminals, tables, **args, dry_run=False)
        self.assertEqual((res["changed"], len(calls)), (1, 1))
        for text, change in (("does not suit", {"terminals": ["PE"]}), ("already has 3036042", {"terminals": ["2"]}),
                             ("not on strip", {"terminals": ["9"]}), ("HT1001", {"cat": "3004100"}), ("needs strip", {"strip": ""})):
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, text):
                self.run_tool(M.tool_acade_manage_terminals, tables, **{**args, **change})

    def test_links_managed_by_acade_are_never_written(self):
        with mock.patch.object(M, "_eval_in_acad_lisp", **NO_AUTOCAD):
            good = {"point": [60, 100], "tagstrip": "-X1", "term": "1", "cat": "3044199"}
            for key in ("linkterm", "stripseq", "jumper_id", "lnumber"):
                with self.subTest(key=key), self.assertRaisesRegex(ValueError, "managed by ACADE"):
                    M.tool_acade_insert_cable_and_jumper({"terminals": [{**good, key: "1"}]})
            for text, args in (("needs a tag", {"cables": [{"point": [60, 100]}]}), ("not in cable_catalog", {"cables": [{"point": [60, 100], "tag": "-W1", "cat": "X"}]}),
                               ("tagstrip and term", {"terminals": [{**good, "term": ""}]}), ("nothing to insert", {})):
                with self.subTest(text=text), self.assertRaisesRegex(ValueError, text):
                    M.tool_acade_insert_cable_and_jumper(args)
        source = inspect.getsource(M.tool_acade_insert_cable_and_jumper)
        self.assertNotIn('"LINKTERM"', source)

    def test_new_edit_tools_preview_and_are_guarded(self):
        for name in ("acade_manage_terminals", "acade_manage_cables"):
            self.assertIn(name, M.PROJECT_EDIT_TOOLS)
            self.assertIs(M._tool_schema(name)["properties"]["dry_run"]["default"], True)
        self.assertIs(M._tool_schema("acade_sync_panel_footprints")["properties"]["dry_run"]["default"], True)


class SkillTests(unittest.TestCase):
    """The new skills point to real files and have examples of when to use them."""

    ROOT = M.SKILL_ROOT.parent

    def test_structure_links_and_trigger_examples(self):
        import json
        import re
        for name in ("acade-component-library", "acade-panel-layout", "acade-qa-release"):
            folder = self.ROOT / name
            text = (folder / "SKILL.md").read_text(encoding="utf-8")
            with self.subTest(skill=name):
                head = re.match(r"---\r?\nname: (\S+)\r?\ndescription: (.+)\r?\n---", text)
                self.assertEqual(head.group(1), name)
                self.assertLess(len(head.group(2)), 1024)
                for link in re.findall(r"\]\(([^)#]+)\)", text):
                    if not link.startswith("http"):
                        self.assertTrue((folder / link).resolve().exists(), link)
                cases = json.loads((folder / "evals" / "trigger_cases.json").read_text(encoding="utf-8"))
                self.assertGreaterEqual(min(sum(c["use_skill"] for c in cases), sum(not c["use_skill"] for c in cases)), 4)
                self.assertTrue(all(c["prompt"].strip() for c in cases))
                # The rules stay in one place: no copies of wire layers or zones.
                self.assertNotRegex(text, r"PWR_L1_BN_\d|\[25\.\.405")

    def test_library_check_finds_bad_rows(self):
        path = self.ROOT / "acade-component-library" / "scripts" / "library_check.py"
        mod_spec = importlib.util.spec_from_file_location("library_check", path)
        lib = importlib.util.module_from_spec(mod_spec)
        mod_spec.loader.exec_module(lib)
        errors, _warnings = lib.check(M.SKILL_ROOT)
        self.assertEqual(errors, [])
        with tempfile.TemporaryDirectory() as tmp:
            templates = Path(tmp) / "templates"
            templates.mkdir()
            for f in ("catalog_master_seed.csv", "verified_footprints_catalog.csv", "cable_catalog.csv", "part_sources.csv"):
                (templates / f).write_bytes((M.SKILL_ROOT / "templates" / f).read_bytes())
            with (templates / "cable_catalog.csv").open("a", encoding="utf-8") as f:
                f.write("LAPP,1119404,REPEATED,1;2,2.5,N,1,300V,https://x,2026-01-01,2026-01-01,Y\n")
            with (templates / "part_sources.csv").open("a", encoding="utf-8") as f:
                f.write("SIEMENS,NOPE,https://example.com,,2026-12-01,ORDER\n")
            text = " ".join(lib.check(Path(tmp))[0])
        self.assertIn("1119404 is listed more than once", text)
        self.assertIn("NOPE is not in any catalog", text)


if __name__ == "__main__":
    unittest.main()
