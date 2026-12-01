"""Tests for the revision comparison and the release package (no AutoCAD needed)."""

import copy
import importlib.util
import json
import os
import sys
import tempfile
import types
import unittest
import zipfile
from datetime import datetime
from pathlib import Path
from unittest import mock
from xml.etree import ElementTree

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
sys.modules.setdefault("pipe_client", types.SimpleNamespace(launch_on_desktop=None, pipe_available=None, pipe_call=None))

spec = importlib.util.spec_from_file_location("autocad_mcp_server_release", HERE.parent / "autocad_mcp_server.py")
M = importlib.util.module_from_spec(spec)
spec.loader.exec_module(M)
R, D, A = M.acade_release, M.acade_db, M.acade_standard
AUDIT = M._skill_module("acade_electrical_audit")

SHEETS = ("04_DEMO-EL-SCH-Power.dwg", "05_DEMO-EL-SCH-Control.dwg")
FIELDS = ("Demo tủ điện", "Client", "MCC1", "400 V", "An Nguyen", "Binh Tran", "Chi Le", "R00", "", "")
PDF = b"%PDF-1.7\n<< /Type /Pages /Count 1 >>\n<< /Type /Page /MediaBox [0 0 1191 842] >>\n%%EOF\r\n"


def tables():
    def comp(tag, hdl, **kw):
        return {"DWGIX": "1", "PAR1_CHLD2": "1", "TAGNAME": tag, "DESC1": "", "MFG": "SIEMENS", "CAT": "3RT2026-1BB40", "ASSYCODE": "",
                "INST": "=A", "LOC": "+MAIN_PNL", "BLOCK": "VCR1", "CATEGORY": "", "REF": "", "HDL": hdl, **kw}

    def wire(number, pin, **kw):
        return {"WIRENO": number, "INST1": "=A", "LOC1": "+MAIN_PNL", "NAM1": "K1", "PIN1": pin, "INST2": "=A", "LOC2": "+MAIN_PNL",
                "NAM2": "X1", "PIN2": pin, "WLAY1": "PWR_L1_BN_2.5", "WLAY2": "PWR_L1_BN_2.5", "CBL": "", "CBL_WCLR": "",
                "CBL_HDL": "", "CBL_DWGIX": "", **kw}

    return {
        "components": [comp("K1", "h=A1"), comp("K2", "h=A2"), comp("K1", "h=A3", PAR1_CHLD2="2", BLOCK="VCR21", DWGIX="2")],
        "pins": [{"DWGIX": "1", "TAGNAME": "K1", "TERM": t, "WIRENO": w, "HDL": "h=A1"} for t, w in (("A1", "0501"), ("A2", "0VDC"))],
        "wires": [wire("0401", "1"), wire("0402", "2", CBL="W1", CBL_WCLR="1")],
        "terminals": [{"DWGIX": "1", "TAGSTRIP": "X1", "TERM": "1", "WIRENO": "0401", "INST": "=A", "LOC": "+MAIN_PNL",
                       "MFG": "PHOENIX CONTACT", "CAT": "3044102", "ASSYCODE": "", "BLOCK": "VT0001", "LNUMBER": "", "JUMPER_ID": "",
                       "REF": "", "HDL": "h=B1"}],
        "plc": [], "panel_terminals": [],
        "panel": [{"DWGIX": "2", "TAGNAME": "K1", "MFG": "SIEMENS", "CAT": "3RT2026-1BB40", "INST": "=A", "LOC": "+MAIN_PNL",
                   "BLOCK": "P", "HDL": "h=C1"}],
        "signals": [{"DWGIX": "1", "SIGCODE": "S1", "TYP": "S", "WIRENO": "0401", "REF": "", "HDL": "h=D1"}],
        "wire_types": [{"DWGIX": "1", "LAYNAME": "PWR_L1_BN_2.5", "WIRECOLOR": "BN", "WIRESIZE": "2.5"},
                       {"DWGIX": "1", "LAYNAME": "NOT_USED", "WIRECOLOR": "", "WIRESIZE": ""}],
    }


def good_audit(**kw):
    counts = {**dict.fromkeys(AUDIT.CHECK_KEYS, 0), "comp_total": 3, "dwgs_expected": len(SHEETS), "dwgs_inspected": len(SHEETS)}
    return {"passed": True, "project_standard": "configured", "engineer_review": ["-W1: check EMC"], "counts": counts, "samples": {}, **kw}


class Project:
    """A project on disk whose database, Gatekeeper and plots are simulated."""

    def __init__(self, tmp):
        self.dir = Path(tmp) / "demo project"
        self.dir.mkdir()
        self.wdp, self.mdb = self.dir / "Demo.wdp", self.dir / "Demo.mdb"
        self.mdb.write_bytes(b"mdb")
        self.data, self.audit, self.info = tables(), good_audit(), {}
        self.fields = list(FIELDS)
        (self.dir / A.FAMILY_FILE).write_text(A.family_file_text(M.STANDARD), encoding="ascii", newline="")
        (self.dir / A.PROJECT_FILE).write_text(json.dumps(A.project_config(M.STANDARD, "DEMO")), encoding="utf-8")
        for name in SHEETS:
            (self.dir / name).write_bytes(b"dwg " + name.encode())
        self.write_wdp()
        self.root = self.dir / R.RELEASE_FOLDER

    def write_wdp(self):
        lines = [ln for ln in M.TEMPLATE_WDP.read_text(encoding="utf-8").splitlines() if not ln.startswith("*[")]
        head = [f"*[{i}]{v}" for i, v in enumerate(self.fields, start=1)]
        sheets = [ln for name in SHEETS for ln in (f"==={name}", "=====SUB=SCH", name)]
        self.wdp.write_text("\n".join(head + lines + sheets), encoding="utf-8")

    def table(self, _mdb, what):
        if what != "drawings":
            return copy.deepcopy(self.data[what])
        rows = []
        for i, name in enumerate(SHEETS, start=1):
            path = self.dir / name
            stamp = datetime.fromtimestamp(int(path.stat().st_mtime)).strftime("%Y%m%d.%H%M%S") if path.exists() else ""
            rows.append({"DWGIX": str(i), "DWGNAME": str(path.resolve()).upper(), "SH": name[:2], "STAMP": stamp, "WSTAMP": stamp})
        return rows

    def plot(self, _accore, drawing, pdf, _work):
        pdf.write_bytes(PDF)
        values = {**M._wdp_fields(self.wdp), "DWG_NO": drawing.stem, "SHEET": drawing.name[:2]}
        info = {"current": "ISO_A3", "layouts": ["Model", "ISO_A3"], "xrefs": [], "title_blocks": [{"space": "ISO_A3", "values": values}],
                "pdf_error": R.pdf_error(pdf)}
        for key, value in self.info.items():
            if key == "values":
                values.update(value)
            else:
                info[key] = value
        return info

    def run(self, tool="issue_package", **args):
        with mock.patch.object(D, "table", side_effect=self.table), \
             mock.patch.object(M, "tool_acade_electrical_audit", side_effect=lambda _a: copy.deepcopy(self.audit)) as audit, \
             mock.patch.object(R, "plot_sheet", side_effect=self.plot):
            out = getattr(M, f"tool_acade_{tool}")({"project_dir": str(self.dir), "mdb_path": str(self.mdb), **args})
        self.audits = audit.call_count
        return out

    def prepare(self, **args):
        out = self.run(action="prepare", **args)
        assert out["allowed"], out
        return out

    def approval(self, prepared, **kw):
        return {"approved_by": "Chi Le", "confirmations": {k: "Chi Le, calculation 12" for k in prepared["confirmations_needed"]}, **kw}

    def issue(self, prepared, **kw):
        return self.run(action="issue", release_id=prepared["release_id"], approval=self.approval(prepared, **kw))

    def files(self):
        return sorted(p.relative_to(self.dir).as_posix() for p in self.dir.rglob("*"))


class ReleaseTestCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.p = Project(tmp.name)


class BlockedReleaseTests(ReleaseTestCase):
    """Every deliberately wrong project is refused and nothing is written."""

    def assertBlocked(self, text):
        before = self.p.files()
        for action in ("check", "prepare"):
            out = self.p.run(action=action)
            self.assertFalse(out["allowed"], text)
            self.assertIn(text, " | ".join(out["blockers"]))
        self.assertEqual(self.p.files(), before)

    def test_every_gatekeeper_check_blocks_even_if_passed_is_true(self):
        for key in AUDIT.CHECK_KEYS:
            for value in (1, None, "0", False):
                with self.subTest(key=key, value=value):
                    self.p.audit = good_audit()
                    self.p.audit["counts"][key] = value
                    self.assertBlocked(key)
            self.p.audit = good_audit()
            del self.p.audit["counts"][key]
            self.assertBlocked(key)

    def test_other_gatekeeper_results_block(self):
        for change, text in (({"passed": False}, "passed is not true"), ({"passed": "true"}, "passed is not true"),
                             ({"error": "no database"}, "no database"), ({"project_standard": "legacy"}, "not locked"),
                             ({"engineer_review": None}, "engineer_review")):
            with self.subTest(change=change):
                self.p.audit = good_audit(**change)
                self.assertBlocked(text)
        for key in ("dwgs_inspected", "dwgs_expected"):
            self.p.audit = good_audit()
            self.p.audit["counts"][key] = 1
            self.assertBlocked("inspected")

    def test_title_block_data_and_revision(self):
        for idx, name in enumerate(R.REQUIRED_FIELDS):
            for value in ("", name):  # empty or still the template text
                with self.subTest(field=name, value=value):
                    self.p.fields = list(FIELDS)
                    self.p.fields[idx] = value
                    self.p.write_wdp()
                    self.assertBlocked(f"{name} is missing")
        for value in ("A", "R1", "r00", "R001", "../R00"):
            self.p.fields = [*FIELDS[:7], value, "", ""]
            self.p.write_wdp()
            self.assertBlocked("use R00")
        self.p.fields = [*FIELDS[:7], "R02", "", ""]
        self.p.write_wdp()
        self.assertBlocked("why the first one is R02")

    def test_files_and_database(self):
        sheet = self.p.dir / SHEETS[0]
        lock = sheet.with_suffix(".dwl2")
        lock.write_bytes(b"")
        self.assertBlocked("lock file")
        lock.unlink()
        for path, text in ((self.p.dir / "Other.wdp", "exactly one .wdp"), (self.p.dir / "01_Drawings", "next to the .wdp")):
            if path.suffix:
                path.write_text("", encoding="utf-8")
                out = None
                with self.assertRaisesRegex(ValueError, "exactly one"):
                    out = self.p.run()
                self.assertIsNone(out)
                self.assertIn(text, " ".join(R.project_errors(self.p.wdp, [sheet], M._wdp_fields(self.p.wdp))))
                path.unlink()
            else:
                path.mkdir()
                self.assertBlocked(text)
                path.rmdir()
        with mock.patch.object(D, "stale_drawings", return_value=["04: old"]):
            self.assertBlocked("out of date")
        sheet.unlink()
        self.assertBlocked("is missing")

    def test_standard_lock(self):
        path = self.p.dir / A.PROJECT_FILE
        path.write_text(json.dumps({**A.project_config(M.STANDARD, "DEMO"), "standard_version": "1.0.0"}), encoding="utf-8")
        self.assertBlocked("1.0.0")
        path.unlink()
        self.assertBlocked("not locked")

    def test_sheets_that_do_not_match_leave_no_draft(self):
        before = self.p.files()
        cases = (({"values": {"REVISION": "R01"}}, "REVISION"), ({"values": {"APPROVED_BY": ""}}, "APPROVED_BY"),
                 ({"values": {"SHEET": "99"}}, "SHEET"), ({"values": {"DWG_NO": "X"}}, "DWG_NO"),
                 ({"layouts": ["Model", "ISO_A3", "Extra"]}, "only the layout"), ({"current": "Model"}, "only the layout"),
                 ({"xrefs": ["REF"]}, "external references"), ({"title_blocks": []}, "exactly one title block"),
                 ({"pdf_error": "no PDF was made"}, "no PDF"))
        for info, text in cases:
            with self.subTest(info=info):
                self.p.info = info
                with self.assertRaisesRegex(R.ReleaseError, text):
                    self.p.run(action="prepare")
                self.assertEqual(self.p.files(), before)

    def test_a_change_while_preparing_leaves_no_draft(self):
        before, plot = self.p.files(), self.p.plot

        def changing(*args):
            self.p.data["wires"][0]["WIRENO"] = "0499"
            return plot(*args)

        self.p.plot = changing
        with self.assertRaisesRegex(R.ReleaseError, "changed while the package"):
            self.p.run(action="prepare")
        self.assertEqual(self.p.files(), before)


class IssueTests(ReleaseTestCase):
    def test_check_writes_nothing(self):
        before = self.p.files()
        out = self.p.run()
        self.assertTrue(out["allowed"], out)
        self.assertIn("review:-W1: check EMC", out["confirmations_needed"])
        self.assertIn("source:SIEMENS 3RT2026-1BB40", out["confirmations_needed"])
        self.assertTrue(all(f"manual:{k}" in out["confirmations_needed"] for k in R.MANUAL_CHECKS))
        self.assertFalse([k for k in out["confirmations_needed"] if k.startswith("pin:")])
        self.p.data["wires"][0]["PIN1"] = ""
        self.assertIn("pin:=A+MAIN_PNL-K1", self.p.run()["confirmations_needed"])
        self.assertEqual(self.p.files(), before)

    def test_draft_then_issue(self):
        prepared = self.p.prepare()
        draft = Path(prepared["draft"])
        self.assertTrue(draft.name.startswith("_DRAFT_DEMO_R00_"))
        self.assertFalse((draft / R.APPROVAL).exists())
        self.assertEqual([p.name for p in self.p.root.iterdir()], [draft.name])
        with zipfile.ZipFile(draft / "DEMO_R00_source.zip") as z:
            self.assertTrue({"Demo.wdp", A.PROJECT_FILE, A.FAMILY_FILE, *SHEETS} <= set(z.namelist()))
        out = self.p.issue(prepared)
        final = Path(out["issued"])
        self.assertEqual((final, self.p.audits), (self.p.root.resolve() / "DEMO_R00", 1))
        self.assertFalse(draft.exists())
        self.assertEqual(R.verify_package(final, issued=True)[1], prepared["release_id"])
        approval = json.loads((final / R.APPROVAL).read_text(encoding="utf-8"))
        self.assertEqual(approval["approved_by"], "Chi Le")
        self.assertIn("not an electronic signature", approval["note"])

    def test_approval_must_be_complete(self):
        prepared = self.p.prepare()
        needed = prepared["confirmations_needed"]
        full = self.p.approval(prepared)["confirmations"]
        bad = [None, {}, {"approved_by": "Chi Le"}, self.p.approval(prepared, approved_by="An Nguyen"),
               self.p.approval(prepared, approved_by=""), self.p.approval(prepared, confirmations=True),
               self.p.approval(prepared, confirmations={**full, "manual:other": "checked by me"})]
        for key in needed:
            bad += [self.p.approval(prepared, confirmations={k: v for k, v in full.items() if k != key}),
                    self.p.approval(prepared, confirmations={**full, key: " ok "}),
                    self.p.approval(prepared, confirmations={**full, key: True})]
        for approval in bad:
            with self.subTest(approval=approval):
                out = self.p.run(action="issue", release_id=prepared["release_id"], approval=approval)
                self.assertFalse(out["allowed"])
                self.assertNotIn("issued", out)
        self.assertFalse((self.p.root / "DEMO_R00").exists())
        self.assertFalse((Path(prepared["draft"]) / R.APPROVAL).exists())

    def test_only_the_approved_draft_is_issued(self):
        prepared = self.p.prepare()
        for release_id in ("", prepared["release_id"][:12], "0" * 64, prepared["release_id"][:12] + "0" * 52, "../x"):
            out = self.p.run(action="issue", release_id=release_id, approval=self.p.approval(prepared))
            self.assertFalse(out["allowed"], release_id)
        draft = Path(prepared["draft"])
        pdf = next((draft / "pdf").iterdir())
        original = pdf.read_bytes()
        for change in (lambda: pdf.write_bytes(original + b" "), lambda: (draft / "extra.txt").write_text("x"), pdf.unlink):
            change()
            out = self.p.issue(prepared)
            self.assertFalse(out["allowed"])
            self.assertIn("was changed", " ".join(out["blockers"]))
            (draft / "extra.txt").unlink(missing_ok=True)
            pdf.write_bytes(original)
        # A new manifest for changed files has another release id.
        pdf.write_bytes(original + b" ")
        manifest = json.loads((draft / R.MANIFEST).read_text(encoding="utf-8"))
        manifest["files"][f"pdf/{pdf.name}"] = R.sha256(pdf.read_bytes())
        (draft / R.MANIFEST).write_bytes(R.canonical(manifest))
        self.assertIn("not the one that was approved", " ".join(self.p.issue(prepared)["blockers"]))
        self.assertFalse((self.p.root / "DEMO_R00").exists())

    def test_changes_after_the_draft_block_the_issue(self):
        prepared = self.p.prepare()

        def refused(text):
            with self.assertRaisesRegex(R.ReleaseError, text):
                self.p.issue(prepared)
            self.assertFalse((self.p.root / "DEMO_R00").exists())

        sheet = self.p.dir / SHEETS[0]
        original = sheet.read_bytes()
        sheet.write_bytes(b"other")
        refused("project was changed")
        sheet.write_bytes(original)
        self.p.data["components"][0]["CAT"] = "3RT2027-1BB40"
        refused("project was changed")
        self.p.data = tables()
        self.p.audit = good_audit(engineer_review=["-W1: check EMC", "new point"])
        refused("rules or part data")
        self.p.audit = good_audit()
        with mock.patch.object(R, "rule_hashes", return_value={}):
            refused("rules or part data")
        self.p.audit["counts"]["terminal_issues"] = 1
        self.assertIn("terminal_issues", " ".join(self.p.issue(prepared)["blockers"]))
        self.p.audit = good_audit()
        self.assertIn("issued", self.p.issue(prepared))

    def test_a_failed_rename_leaves_an_unapproved_draft(self):
        prepared = self.p.prepare()
        real = os.rename
        with mock.patch.object(R.os, "rename", side_effect=PermissionError("in use")), self.assertRaises(PermissionError):
            self.p.issue(prepared)
        self.assertIs(os.rename, real)
        self.assertFalse((Path(prepared["draft"]) / R.APPROVAL).exists())
        self.assertIn("issued", self.p.issue(prepared))

    def test_revisions_follow_each_other_and_are_never_replaced(self):
        first = self.p.prepare()
        second_draft = self.p.prepare(change_note="prepared again after a review")
        self.assertNotEqual(first["release_id"], second_draft["release_id"])
        self.p.issue(first)
        package = {f: f.read_bytes() for f in (self.p.root / "DEMO_R00").rglob("*") if f.is_file()}
        self.assertIn("use R01", " ".join(self.p.issue(second_draft)["blockers"]))
        self.assertIn("use R01", " ".join(self.p.run(change_note="again")["blockers"]))
        for revision, note, text in (("R02", "reason", "use R01"), ("R01", "", "change_note is missing")):
            self.p.fields[7] = revision
            self.p.write_wdp()
            self.assertIn(text, " ".join(self.p.run(change_note=note)["blockers"]))
        self.p.data["components"][1]["CAT"] = "3RT2027-1BB40"
        prepared = self.p.prepare(change_note="Larger contactor -K2")
        changes = json.loads((Path(prepared["draft"]) / "changes.json").read_text(encoding="utf-8"))
        self.assertEqual(changes["revisions"], ["R00", "R01"])
        self.assertEqual(changes["changes"]["components"]["changed"][0]["changes"], {"CAT": ["3RT2026-1BB40", "3RT2027-1BB40"]})
        self.p.issue(prepared)
        self.assertEqual(package, {f: f.read_bytes() for f in package})
        next(f for f in package if f.suffix == ".pdf").write_bytes(b"changed")
        self.p.fields[7] = "R02"
        self.p.write_wdp()
        self.assertIn("DEMO_R00 was changed", " ".join(self.p.run(change_note="x")["blockers"]))

    def test_an_equal_draft_is_never_replaced(self):
        with mock.patch.object(M.time, "strftime", return_value="now"), mock.patch.object(R.zipfile.time, "localtime", return_value=(2026, 12, 1, 8, 0, 0)):
            draft = Path(self.p.prepare()["draft"])
            before = self.p.files()
            with self.assertRaisesRegex(R.ReleaseError, "same content"):
                self.p.run(action="prepare")
        self.assertEqual(self.p.files(), before)
        R.verify_package(draft, issued=False)

    def test_an_existing_folder_is_never_replaced(self):
        prepared = self.p.prepare()
        final = self.p.root / "DEMO_R00"
        final.mkdir()
        self.assertFalse(self.p.issue(prepared)["allowed"])
        with self.assertRaisesRegex(R.ReleaseError, "never replaced"):
            R.issue_draft(Path(prepared["draft"]), "DEMO_R00", {})
        self.assertEqual(list(final.iterdir()), [])


class CompareTests(ReleaseTestCase):
    def compare(self, change):
        """Counts and changes after change(tables)."""
        with mock.patch.object(D, "table", side_effect=self.p.table):
            args = (self.p.wdp, M._wdp_sheet_paths(self.p.wdp), self.p.mdb)
            old = M._release_snapshot(*args)[1]
            change(self.p.data)
            return R.compare(old, M._release_snapshot(*args)[1])

    def test_no_change_and_rebuilt_database(self):
        def rebuild(data):
            for rows in data.values():
                rows.reverse()
            w = data["wires"][0]  # the same wire listed from its other end
            for n in ("INST", "LOC", "NAM", "PIN", "WLAY"):
                w[f"{n}1"], w[f"{n}2"] = w[f"{n}2"], w[f"{n}1"]
            w["CBL_DWGIX"] = "7"
            data["wire_types"].append({"DWGIX": "2", "LAYNAME": "ALSO_NOT_USED", "WIRECOLOR": "", "WIRESIZE": ""})

        out = self.compare(rebuild)
        self.assertEqual((out["data_changed"], out["files_changed"], out["counts"]), (False, False, {}))

    def test_each_kind_of_change_is_found(self):
        cases = {
            "components": lambda d: d["components"][0].update(CAT="OTHER"),
            "child_symbols": lambda d: d["components"].append(dict(d["components"][2], HDL="h=A9")),
            "pins": lambda d: d["pins"][0].update(WIRENO="0599"),
            "wires": lambda d: d["wires"][1].update(CBL_WCLR="2"),
            "terminals": lambda d: d["terminals"][0].update(JUMPER_ID="1"),
            "plc": lambda d: d["plc"].append({"DWGIX": "1", "TAGNAME": "A1", "ADDR": "I0.0", "TERM": "1", "DESCA": "", "DESCB": "",
                                              "WIRENO": "", "MFG": "SIEMENS", "CAT": "X", "INST": "=A", "LOC": "+MAIN_PNL", "HDL": "h=E1"}),
            "panel": lambda d: d["panel"].clear(),
            "panel_terminals": lambda d: d["panel_terminals"].append({"DWGIX": "2", "TAGSTRIP": "X1", "TERM": "1", "MFG": "", "CAT": "",
                                                                      "INST": "", "LOC": "", "HDL": "h=F1"}),
            "signals": lambda d: d["signals"][0].update(WIRENO="0402"),
            "wire_types": lambda d: d["wire_types"][0].update(WIRESIZE="4"),
            "bom": lambda d: d["terminals"].append(dict(d["terminals"][0], TERM="2", HDL="h=B2")),
        }
        for kind, change in cases.items():
            with self.subTest(kind=kind):
                self.p.data = tables()
                out = self.compare(change)
                self.assertIn(kind, out["counts"])
                self.assertTrue(out["data_changed"])
        self.assertEqual(set(cases) | {"project"}, set(R._items({"fields": {}, "standard": "", "bom": [], "data": dict.fromkeys(R.DATA_TABLES, [])})))

    def test_renamed_and_repeated_items(self):
        out = self.compare(lambda d: d["components"][1].update(TAGNAME="K7"))
        self.assertEqual(out["changes"]["components"], {"renamed": [
            {"from": ["=A", "+MAIN_PNL", "K2"], "to": ["=A", "+MAIN_PNL", "K7"], "changes": {}}]})
        self.p.data = tables()
        out = self.compare(lambda d: d["wires"].append(dict(d["wires"][0])))  # one more equal wire
        self.assertEqual(out["counts"]["wires"], {"added": 1})

    def test_files_fields_and_other_projects(self):
        sheet = self.p.dir / SHEETS[1]

        def change(_data):
            sheet.write_bytes(b"moved text only")
            self.p.fields[2] = "MCC2"
            self.p.write_wdp()

        out = self.compare(change)
        self.assertEqual(out["compare_by_eye"], [SHEETS[1]])
        self.assertEqual(out["changes"]["project"]["changed"], [{"item": ["PANEL_NAME"], "changes": {"value": ["MCC1", "MCC2"]}}])
        with self.assertRaisesRegex(R.ReleaseError, "Different projects"):
            R.compare({"project_code": "A"}, {"project_code": "B"})

    def test_tool_saves_and_checks_snapshots(self):
        with self.assertRaisesRegex(ValueError, "no issued package"):
            self.p.run("compare_revision")
        with self.assertRaisesRegex(ValueError, "save_to"):
            self.p.run("compare_revision", action="save")
        path = self.p.dir / "before.json"
        self.p.run("compare_revision", action="save", save_to=str(path))
        saved = path.read_bytes()
        with self.assertRaises(FileExistsError):
            self.p.run("compare_revision", action="save", save_to=str(path))
        self.assertEqual(path.read_bytes(), saved)
        for wire in self.p.data["wires"]:
            wire["WIRENO"] += "X"
        out = self.p.run("compare_revision", baseline=str(path), limit=1)
        self.assertEqual((out["counts"]["wires"], len(out["changes"]["wires"]["changed"]), out["shortened"]), ({"changed": 2}, 1, ["wires"]))
        path.write_bytes(saved.replace(b"0401", b"0409"))
        with self.assertRaisesRegex(R.ReleaseError, "was changed"):
            self.p.run("compare_revision", baseline=str(path))
        with mock.patch.object(D, "stale_drawings", return_value=["old"]), self.assertRaisesRegex(R.ReleaseError, "out of date"):
            self.p.run("compare_revision", baseline=str(path))


class ReportTableTests(unittest.TestCase):
    HEADERS = ["MFG", "CATALOG NO.", "DESCRIPTION", "QTY", "LOC"]

    def rows(self, count, text="CONTACTOR"):
        return [["SIEMENS", f"3RT{i:04d}", text, "1", "+MAIN_PNL"] for i in range(count)]

    def test_all_columns_and_rows_stay_inside_the_sheet(self):
        for count in (1, 15, 60, 110):
            for x in (25.0, 120.0):
                for text in ("SHORT", "LONG DESCRIPTION WITH MANY WORDS " * 4, "X" * 150):
                    rows = self.rows(count, text)
                    with self.subTest(count=count, x=x, text=text[:5]):
                        tables, fits = M.acade_layout.table_layout("BOM", self.HEADERS, rows, x, 276.0, wrap=2)
                        placed = [row for t in tables for row in t["cells"][2:]]
                        self.assertEqual(placed, rows[:fits])
                        for t in tables:
                            self.assertEqual(t["cells"][:2], [["BOM", "", "", "", ""], self.HEADERS])
                            self.assertEqual((len(t["cells"]), len(t["widths"])), (len(t["heights"]), 5))
                            box = (t["x"], t["y"] - sum(t["heights"]), t["x"] + sum(t["widths"]), t["y"])
                            self.assertFalse(AUDIT.outside_sheet(*box), box)
                        for a, b in zip(tables, tables[1:]):
                            self.assertGreaterEqual(b["x"], a["x"] + sum(a["widths"]))
        self.assertEqual(M.acade_layout.table_layout("BOM", self.HEADERS, self.rows(15), 25.0, 276.0, wrap=2)[1], 15)

    def test_tables_that_do_not_fit_are_refused(self):
        for x, y in ((24.0, 276.0), (25.0, 287.0), (405.0, 200.0), (25.0, 12.0)):
            with self.assertRaisesRegex(ValueError, "outside the drawing zone"):
                M.acade_layout.table_layout("BOM", self.HEADERS, self.rows(1), x, y)
        for wrap in (None, 2):
            with self.assertRaisesRegex(ValueError, "further left"):
                M.acade_layout.table_layout("BOM", self.HEADERS, self.rows(1), 360.0, 276.0, wrap=wrap)
        tables, fits = M.acade_layout.table_layout("BOM", self.HEADERS, self.rows(500), 25.0, 276.0, wrap=2)
        self.assertLess(fits, 500)
        self.assertEqual(sum(len(t["cells"]) - 2 for t in tables), fits)

    def place(self, rows, **args):
        drawn = []
        with tempfile.TemporaryDirectory() as tmp:
            mdb = Path(tmp) / "p.mdb"
            mdb.write_bytes(b"")
            with mock.patch.object(D, "table", return_value=[]), mock.patch.object(M.acade_build, "bom_rows", return_value=rows), \
                 mock.patch.object(M, "_run_acade_lisp_checked", side_effect=lambda body, fns, **kw: drawn.append(body) or {}):
                out = M.tool_acade_place_db_reports_on_drawing({"mdb_path": str(mdb), "space": "PaperSpace", **args})
        return out, "".join(drawn)

    def test_a_cut_off_report_is_never_placed(self):
        with self.assertRaisesRegex(ValueError, "rows fit here"):
            self.place(self.rows(500))
        for bad in ({"first_row": 4}, {"last_row": 4}, {"first_row": 3, "last_row": 2}, {"first_row": -1}):
            with self.assertRaisesRegex(ValueError, "between 1 and 3"):
                self.place(self.rows(3), **bad)
        out, lisp = self.place(self.rows(3), first_row=2)
        self.assertEqual((out["placed_rows"], out["rows"]), ([2, 3], 3))
        self.assertIn('"BOM 2-3/3"', lisp)
        self.assertNotIn("3RT0000", lisp)

    def test_drawing_is_checked_and_balanced(self):
        _out, lisp = self.place(self.rows(2, 'A "B" (C)'))
        for text in ('"MFG" "CATALOG NO." "DESCRIPTION" "QTY" "LOC"', "vla-GetText", "vla-get-Height", "cover another table", "vla-get-PaperSpace"):
            self.assertIn(text, lisp)
        depth, quoted, escaped = 0, False, False
        for ch in lisp:
            if escaped:
                escaped = False
            elif ch == "\\" and quoted:
                escaped = True
            elif ch == '"':
                quoted = not quoted
            elif not quoted:
                depth += (ch == "(") - (ch == ")")
                self.assertGreaterEqual(depth, 0)
        self.assertEqual((depth, quoted), (0, False))

    def test_tags_are_not_read_as_formulas(self):
        self.assertEqual([M._table_text(v) for v in ("=PLC1", " =PLC1 ", "+DOOR", "-K1", "0401", "a\n b")],
                         [" =PLC1", " =PLC1", "+DOOR", "-K1", "0401", "a b"])
        rows = self.rows(1)
        rows[0][4] = "=PLC1"
        self.assertIn('" =PLC1"', self.place(rows)[1])

    def test_gatekeeper_checks_the_whole_text_and_table(self):
        good = ((25, 12, 200, 276), (20, 5, 234, 40), (236, 46, 415, 287))
        bad = ((374, 236, 421, 239), (220, 132, 428, 280), (25, -628, 155, 280), (19, 100, 50, 110), (200, 30, 260, 60), (25, 280, 60, 288))
        self.assertEqual([AUDIT.outside_sheet(*b) for b in good + bad], [False] * len(good) + [True] * len(bad))


class OutputTests(unittest.TestCase):
    def test_xlsx_keeps_tags_as_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "r.xlsx"
            values = ["-K1", "+DOOR", "=PLC1", "@x", "Tủ <điện> & \"A\"", "bad\x00char", 12]
            R.write_xlsx(path, {"BOM": [["h"] * 28, values], "PLC IO": []})
            ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
            with zipfile.ZipFile(path) as z:
                for name in z.namelist():
                    ElementTree.fromstring(z.read(name))
                cells = ElementTree.fromstring(z.read("xl/worksheets/sheet1.xml")).findall(f".//{ns}c")
            self.assertEqual([c.get("r") for c in cells][25:29], ["Z1", "AA1", "AB1", "A2"])
            self.assertFalse(any(c.find(f"{ns}f") is not None for c in cells))
            self.assertEqual([c.findtext(f".//{ns}t") for c in cells[28:34]], [*values[:5], "badchar"])
            self.assertEqual(cells[34].findtext(f"{ns}v"), "12")
            with self.assertRaises(FileExistsError):
                R.write_xlsx(path, {})

    def test_pdf_must_be_one_complete_a3_page(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "a.pdf"
            self.assertIn("no PDF", R.pdf_error(path))
            page = b"<< /Type /Page /MediaBox [0 0 1191 842] >>"
            for raw, good in ((PDF, True), (PDF[:-8], False), (PDF.replace(b"1191 842", b"842 595"), False),
                              (PDF.replace(page, page * 2), False), (b"x" + PDF, False)):
                path.write_bytes(raw)
                self.assertEqual(R.pdf_error(path) == "", good, raw)

    def test_fat_checklist_is_never_ticked(self):
        text = R.fat_checklist("DEMO_R00")
        self.assertGreater(text.count("- [ ]"), 10)
        self.assertNotRegex(text, r"- \[[xX]\]")
        with tempfile.TemporaryDirectory() as tmp:
            for body in ("## 2. FAT\n- [x] done\n- [ ] open\n", "nothing"):
                path = Path(tmp) / "f.md"
                path.write_text(body, encoding="utf-8")
                with self.assertRaises(R.ReleaseError):
                    R.fat_checklist("X", path)

    def test_console_paths_must_be_safe(self):
        with self.assertRaisesRegex(R.ReleaseError, "ASCII"):
            R.plot_sheet(Path("x"), Path("a.dwg"), Path("Bản vẽ.pdf"), Path("work"))

    def test_the_tools_are_not_part_of_plans(self):
        for name in ("acade_issue_package", "acade_compare_revision"):
            self.assertNotIn(name, M.PLAN_TOOLS)
        self.assertEqual(M._tool_schema("acade_issue_package")["properties"]["action"]["default"], "check")


if __name__ == "__main__":
    unittest.main()
