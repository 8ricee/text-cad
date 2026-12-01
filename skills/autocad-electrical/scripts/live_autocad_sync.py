"""Save a generated DXF without touching drawings that are open in AutoCAD.

Older versions sent AutoLISP to the AutoCAD window, closed the open drawing without saving it (even if its backup
failed), deleted the target file and avoided the SECURELOAD prompt. That went around every check of the MCP server,
so it was removed. To show a new version in AutoCAD, close the drawing there, or use the autocad_reload_file tool,
which backs up unsaved changes first.
"""

from __future__ import annotations

from pathlib import Path


def save_dxf_zero_touch_in_place(doc, out_path: Path) -> Path:
    """Save to out_path, or to a new file next to it if out_path is locked. Returns the file that was written."""
    out_path = Path(out_path)
    if out_path.suffix.lower() != ".dxf":
        raise ValueError(f"only .dxf files can be saved here, not {out_path.name}")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        doc.saveas(out_path)
        return out_path
    except PermissionError:
        n = 1
        while (new_path := out_path.with_name(f"{out_path.stem}_new{n}.dxf")).exists():
            n += 1
        doc.saveas(new_path)
        print(f"{out_path.name} is locked (open in AutoCAD?), so it was not changed. The new version is {new_path.name}.")
        return new_path
