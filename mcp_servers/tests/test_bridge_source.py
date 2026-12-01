"""The AutoCAD add-in must not load files or change AutoCAD's security settings (source checks, no AutoCAD needed)."""

import re
import unittest
from pathlib import Path

ADDIN = Path(__file__).resolve().parents[2] / "addins" / "autocad" / "Agy.AutoCadBridge"


def code(path):
    """C# source without // comments."""
    return re.sub(r"(?m)(?<![:\"])//.*$", "", path.read_text(encoding="utf-8"))


class BridgeSourceTests(unittest.TestCase):
    def test_no_trusted_path_temp_folder_or_lisp_file(self):
        files = sorted([*ADDIN.glob("*.cs"), *(ADDIN / "Ui").glob("*.cs")])
        self.assertTrue({"LispQueue.cs", "ToolServer.cs", "PanelHost.cs"} <= {p.name for p in files})
        for path in files:
            text = code(path)
            for word in ("TRUSTEDPATHS", "SECURELOAD", "GetTempPath", "WriteAllText", '(load ', ".lsp"):
                with self.subTest(file=path.name, word=word):
                    self.assertNotIn(word, text)

    def test_the_command_sent_to_autocad_is_complete(self):
        text = code(ADDIN / "AutoCadBridgeApp.cs")
        block = text[text.index("string trigger ="):]
        block = block[:block.index(";\n")]
        parts = re.findall(r'\$?"((?:[^"\\]|\\.)*)"', block)
        lisp = "".join(parts).replace('\\"', '"').replace("\\x1b", "").replace("\\n", "\n").replace("{id}", "0" * 32)
        depth = 0
        for ch in re.sub(r'"[^"]*"', '""', lisp):
            depth += (ch == "(") - (ch == ")")
            self.assertGreaterEqual(depth, 0)
        self.assertEqual(depth, 0)
        self.assertTrue(lisp.endswith("\n"))
        self.assertLess(len(lisp), 2000)
        # Nothing is evaluated if AutoCAD got no text for this id.
        self.assertLess(lisp.index("(if (> _agyq_i 0)"), lisp.index("(eval (read"))
        self.assertEqual(lisp.count('"' + "0" * 32 + '"'), 2)


if __name__ == "__main__":
    unittest.main()
