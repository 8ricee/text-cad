"""Tool profile tests (ACADE_MCP_PROFILE)."""

import os
import sys
import types
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.modules.setdefault("pipe_client", types.SimpleNamespace(launch_on_desktop=None, pipe_available=None, pipe_call=None))

import autocad_mcp_server as M  # noqa: E402


class ProfileTests(unittest.TestCase):
    def tearDown(self):
        os.environ.pop("ACADE_MCP_PROFILE", None)

    def test_full_profile_lists_everything(self):
        self.assertEqual(len(M._active_tools()), len(M.TOOLS))

    def test_electrical_profile_hides_freeform_tools(self):
        os.environ["ACADE_MCP_PROFILE"] = "electrical"
        names = {t["name"] for t in M._active_tools()}
        self.assertNotIn("autocad_draw_entities", names)
        self.assertIn("acade_execute_plan", names)

    def test_every_tool_has_a_handler(self):
        self.assertEqual({t["name"] for t in M.TOOLS}, set(M.HANDLERS))


if __name__ == "__main__":
    unittest.main()
