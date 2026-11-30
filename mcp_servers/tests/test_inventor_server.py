"""Tests for inventor_mcp_server (no Inventor needed)."""

import json
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.modules.setdefault("pipe_client", types.SimpleNamespace(launch_on_desktop=None, pipe_available=None, pipe_call=None))

import inventor_mcp_server as I  # noqa: E402


class InventorServerTests(unittest.TestCase):
    def test_every_tool_has_a_handler(self):
        self.assertEqual({t["name"] for t in I.TOOLS}, set(I.HANDLERS))

    def test_dump_schemas_uses_antigravity_parameters_key(self):
        by_name = {t["name"]: t for t in I.TOOLS}
        with tempfile.TemporaryDirectory() as tmp:
            paths = I.dump_schemas(Path(tmp))
            self.assertEqual({p.stem for p in paths}, set(by_name))
            for path in paths:
                data = json.loads(path.read_text(encoding="utf-8"))
                self.assertEqual(list(data), ["name", "description", "parameters"])
                self.assertEqual(data["parameters"], by_name[path.stem]["inputSchema"])

    def test_status_does_not_launch_inventor(self):
        with mock.patch.object(I, "pipe_available", lambda *a, **kw: False), \
                mock.patch.object(I, "launch_on_desktop", side_effect=AssertionError("must not launch")):
            self.assertFalse(I.tool_inventor_status({})["running"])

    def test_empty_script_is_rejected(self):
        with self.assertRaises(ValueError):
            I.tool_inventor_run_script({"ilogic_script": "  "})


if __name__ == "__main__":
    unittest.main()
