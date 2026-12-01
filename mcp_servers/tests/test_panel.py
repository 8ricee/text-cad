"""Tests for what the panel in AutoCAD uses: its list of actions, the tool lock and the new tool options."""

import importlib.util
import json
import subprocess
import sys
import tempfile
import types
import unittest
import uuid
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
sys.modules.setdefault("pipe_client", types.SimpleNamespace(launch_on_desktop=None, pipe_available=None, pipe_call=None))

import sample_data as X  # noqa: E402
import tool_lock  # noqa: E402

spec = importlib.util.spec_from_file_location("autocad_mcp_server_panel", HERE.parent / "autocad_mcp_server.py")
M = importlib.util.module_from_spec(spec)
spec.loader.exec_module(M)

ACTIONS = HERE.parents[1] / "addins" / "autocad" / "Agy.AutoCadBridge" / "Ui" / "actions.json"
JSON_TYPES = {"text": "string", "handle": "string", "number": "number", "integer": "integer", "check": "boolean", "list": "array", "point": "array"}
# Tools that can change a drawing, a project or a file, with the argument values that only read.
READ_ONLY = {
    "acade_active_project": {}, "acade_preflight": {}, "acade_query_project": {}, "acade_drawing_properties": {},
    "acade_project_standard": {"action": "check"}, "acade_sheet_state": {}, "acade_select_devices": {},
    "acade_manage_wire_types": {"action": "list"}, "acade_manage_terminals": {"action": "check"},
    "acade_manage_cables": {"action": "check"}, "acade_electrical_audit": {},
    "acade_compare_revision": {"action": "compare"}, "acade_issue_package": {"action": "check"},
}


class ActionTests(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(ACTIONS.read_text(encoding="utf-8"))
        self.schemas = {t["name"]: t["inputSchema"] for t in M.TOOLS}

    def test_ids_and_groups(self):
        ids = [a["id"] for a in self.data["actions"]]
        self.assertEqual(len(ids), len(set(ids)))
        groups = [g["id"] for g in self.data["groups"]]
        self.assertEqual({a["group"] for a in self.data["actions"]}, set(groups))
        self.assertEqual([a["id"] for a in self.data["actions"] if a["kind"] == "approve"], ["release_issue"])

    def test_every_argument_exists_and_has_the_right_type(self):
        for action in self.data["actions"]:
            schema = self.schemas[action["tool"]]
            for source in ("args", "preview", "apply"):
                for key, value in action.get(source, {}).items():
                    with self.subTest(action=action["id"], arg=key):
                        prop = schema["properties"][key]
                        self.assertEqual({str: "string", bool: "boolean"}[type(value)], prop["type"])
                        self.assertIn(value, prop.get("enum", [value]))
            for field in action.get("fields", []):
                with self.subTest(action=action["id"], field=field["name"]):
                    name, _, inner = field["name"].partition(".")
                    self.assertNotIn(name, action.get("args", {}))
                    prop = schema["properties"][name]
                    if inner:
                        self.assertEqual(prop["type"], "object")
                        prop = prop.get("properties", {}).get(inner, {"type": "string"})
                    kinds = prop["type"] if isinstance(prop["type"], list) else [prop["type"]]
                    if field["type"] == "choice":
                        self.assertIn("number" if field.get("number") else "string", kinds)
                        values = [o[0] for o in field["options"]]
                        self.assertTrue(set(values) <= set(prop.get("enum", values)))
                        self.assertIn(field.get("default", values[0]), values)
                    else:
                        self.assertIn(JSON_TYPES[field["type"]], kinds)
            for name in schema.get("required", []):
                have = {f["name"].partition(".")[0] for f in action.get("fields", []) if f.get("required")} | set(action.get("args", {}))
                if action["tool"] != "acade_edit_component" or name != "attributes":  # checked by the form itself
                    self.assertIn(name, have, action["id"])

    def test_read_actions_cannot_write(self):
        for action in self.data["actions"]:
            with self.subTest(action=action["id"]):
                if action["kind"] == "read":
                    self.assertIn(action["tool"], READ_ONLY)
                    self.assertEqual(action.get("args", {}), READ_ONLY[action["tool"]])
                    self.assertFalse({"action", "wdp_path", "path", "save_to"} & {f["name"] for f in action.get("fields", [])})
                    self.assertNotIn("apply", action)
                elif action["kind"] == "preview":
                    self.assertEqual((action["preview"], action["apply"]), ({"dry_run": True}, {"dry_run": False}))
                else:
                    self.assertIn(action["kind"], ("confirm", "approve"))
                    self.assertGreater(len(action["confirm"]), 30)

    def test_free_form_tools_are_not_in_the_panel(self):
        tools = {a["tool"] for a in self.data["actions"]}
        self.assertFalse({t for t in tools if t.startswith("autocad_")} | (tools & {"acade_execute_plan"}))
        names = {f["name"] for a in self.data["actions"] for f in a.get("fields", [])}
        self.assertFalse(names & {"allow_placeholder", "skip_layout_check", "retag_components", "replace_unlinked_numbers", "approval", "release_id"})

    def test_circuit_forms_ask_for_everything_the_circuit_needs(self):
        samples = {"bus": X.BUS, "dol": X.DOL, "vfd": X.VFD, "psu": X.PSU, "safety": X.SAFETY}
        for action in (a for a in self.data["actions"] if a["tool"] == "acade_insert_verified_circuit"):
            sample = samples.pop(action["id"])
            required = {f["name"] for f in action["fields"] if f.get("required")}
            with self.subTest(action=action["id"]):
                self.assertEqual(M._resolve_circuit_args(sample)[1], [])
                self.assertEqual(action["args"], {"circuit_type": sample["circuit_type"]})
                for name in set(sample) - {"circuit_type"}:
                    without = {k: v for k, v in sample.items() if k != name}
                    if M._resolve_circuit_args(without)[1]:
                        self.assertIn(name, required)
                self.assertTrue("origin_x" in action["pin"] if sample["circuit_type"] in M.acade_layout.MACRO_EXTENTS else True)
        self.assertEqual(samples, {})


class LockTests(unittest.TestCase):
    HOLD = ("import sys; sys.path.insert(0, sys.argv[1]); import tool_lock\n"
            "with tool_lock.exclusive(5, sys.argv[2]):\n"
            "    print('held', flush=True); sys.stdin.readline()\n")

    def test_another_process_must_wait_and_a_killed_one_releases_the_lock(self):
        name = "Local\\agy-test-" + uuid.uuid4().hex
        for kill in (False, True):
            with self.subTest(kill=kill):
                other = subprocess.Popen([sys.executable, "-B", "-c", self.HOLD, str(HERE.parent), name],
                                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
                try:
                    self.assertEqual(other.stdout.readline().strip(), "held")
                    with self.assertRaisesRegex(tool_lock.ToolBusy, "Nothing was done"), tool_lock.exclusive(0.2, name):
                        self.fail("the lock was given twice")
                    if kill:
                        other.kill()
                    else:
                        other.stdin.write("\n")
                        other.stdin.flush()
                    other.wait(10)
                    with tool_lock.exclusive(5, name):
                        pass
                finally:
                    other.kill()
                    other.wait()
                    other.stdin.close()
                    other.stdout.close()

    def test_an_error_releases_the_lock(self):
        name = "Local\\agy-test-" + uuid.uuid4().hex
        with self.assertRaises(KeyError), tool_lock.exclusive(1, name):
            raise KeyError
        with tool_lock.exclusive(0, name):
            pass

    def test_every_tool_call_uses_the_lock(self):
        requests = [{"id": 1, "method": "tools/call", "params": {"name": "acade_select_devices", "arguments": {}}}]
        sent = []
        with mock.patch.object(M.sys, "argv", ["server"]), mock.patch.object(M.sys, "stdin", [json.dumps(r) for r in requests]), \
             mock.patch.object(M, "_send", sent.append), mock.patch.dict(M.HANDLERS, acade_select_devices=mock.Mock(side_effect=AssertionError)), \
             mock.patch.object(M.tool_lock, "exclusive", side_effect=tool_lock.ToolBusy("busy")):
            M.main()
        self.assertEqual(sent[0]["result"], {"content": [{"type": "text", "text": "Error: busy"}], "isError": True})


class ServerOptionTests(unittest.TestCase):
    def test_audit_uses_both_paths_or_the_active_project(self):
        for args in ({"mdb_path": "a.mdb"}, {"project_dir": "p"}):
            with self.assertRaisesRegex(ValueError, "pass both"):
                M.tool_acade_electrical_audit(args)
        done = mock.Mock(returncode=0, stdout='{"passed": false}')
        with tempfile.TemporaryDirectory() as tmp:
            wdp = Path(tmp) / "P.wdp"
            with mock.patch.object(M, "_project_files", return_value=(wdp, [])), \
                 mock.patch.object(M, "_project_mdb", return_value=Path(tmp) / "P.mdb"), \
                 mock.patch.object(M.subprocess, "run", return_value=done) as run:
                M.tool_acade_electrical_audit({})
            command = run.call_args.args[0]
            self.assertEqual(Path(command[command.index("--mdb") + 1]), (Path(tmp) / "P.mdb").resolve())
            self.assertEqual(Path(command[command.index("--project-dir") + 1]), Path(tmp).resolve())

    def test_report_preview_draws_nothing(self):
        rows = [["SIEMENS", "X", "CONTACTOR", "1", "+DOOR"]] * 3
        with tempfile.TemporaryDirectory() as tmp:
            mdb = Path(tmp) / "p.mdb"
            mdb.write_bytes(b"")
            with mock.patch.object(M.acade_db, "table", return_value=[]), mock.patch.object(M.acade_build, "bom_rows", return_value=rows), \
                 mock.patch.object(M, "_project_files", return_value=(Path(tmp) / "P.wdp", [])), mock.patch.object(M, "_project_mdb", return_value=mdb), \
                 mock.patch.object(M, "_run_acade_lisp_checked", side_effect=AssertionError("must not draw")):
                out = M.tool_acade_place_db_reports_on_drawing({"space": "PaperSpace", "dry_run": True})
        self.assertEqual((out["dry_run"], out["rows"], out["tables"][0]["rows"]), (True, 3, 3))
        self.assertNotIn("placed", out)

    def test_all_sheets_comes_from_the_active_project(self):
        run = M.tool_acade_run_reports_and_retag
        for extra in ({"sheet_paths": ["a.dwg"]}, {"wdp_path": "a.wdp"}):
            with self.assertRaisesRegex(ValueError, "all_sheets"):
                run({"all_sheets": True, **extra})
        with tempfile.TemporaryDirectory() as tmp:
            wdp, sheet = Path(tmp) / "P.wdp", Path(tmp) / "04_DEMO-EL-SCH-Power.dwg"
            for sheets in ([], [sheet]):  # nothing listed, or a listed sheet does not exist
                with mock.patch.object(M, "_project_files", return_value=(wdp, sheets)), \
                     mock.patch.object(M, "_run_acade_lisp_checked", side_effect=AssertionError("must not draw")), \
                     self.assertRaisesRegex(FileNotFoundError, "Nothing was changed"):
                    run({"all_sheets": True})
            sheet.write_bytes(b"")
            wdp.write_text(sheet.name, encoding="utf-8")
            opened = []
            with mock.patch.object(M, "_project_files", return_value=(wdp, [sheet])), \
                 mock.patch.object(M, "tool_autocad_open_or_new", side_effect=lambda a: opened.append(Path(a["path"]).name)), \
                 mock.patch.object(M, "_run_acade_lisp_checked", return_value={"output": "ok", "document": sheet.name}), \
                 mock.patch.object(M, "_rebuild_project_db"), mock.patch.object(M, "_update_destinations", return_value=({}, [])):
                out = run({"all_sheets": True})
        self.assertEqual((opened, list(out["wire_numbers"])), ([sheet.name], [sheet.name]))


if __name__ == "__main__":
    unittest.main()
