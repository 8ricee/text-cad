# text-cad

Unified repository for **AutoCAD Electrical (ACADE)**, **Autodesk Inventor**, **Parametric CAD / 2D DXF**, **DFM / DfAM**, **G-code / 3D Printing**, and **Robot Description (URDF / SRDF / SDF)** engineering skills and in-process `.NET 10` Named Pipe MCP servers.

## Repository Structure

- `skills/` — 17 CAD, Inventor, Manufacturing, and Robotics engineering skills:
  - `autocad-electrical/` — Native ACADE 2027 standards (single source: `standards/acade_standard.json`; deploy together with `mcp_servers/`), `TEMPLATE_IEC_A3.dwt`, `TEMPLATE_PROJECT.wdp`, `.rgf`, ODBC `.mdb` seeder, Scratch DB Gatekeeper, and TIA Portal sync.
  - `acade-component-library/` — verified ACADE parts, cables and footprints with their manufacturer sources (`scripts/library_check.py`).
  - `acade-panel-layout/` — panel layout that matches the schematic and the BOM, with the points an engineer must confirm.
  - `acade-qa-release/` — release checks, comparison of revisions and release packages (PDF, reports, FAT checklist) that the user approves.
  - `autodesk-inventor-engineering/` — Inventor Professional 2027 `.NET 10` API & iLogic workflow (Master Skeleton, Sheet Metal, Weldment, Flat Pattern DXF).
  - `cad-project-naming/` — Strict ASCII semantic naming and folder standards for AutoCAD & Inventor.
  - `cad/`, `dxf/`, `engineering-drawing/`, `step-parts/` — Parametric CAD, 2D DXF generation, ISO engineering drawings, and standard parts lookup.
  - `dfm/`, `dfam-check/`, `sendcutsend/`, `gcode/`, `bambu-labs/` — Design for Manufacturing / Additive Manufacturing, slicing, and 3D printing.
  - `urdf/`, `srdf/`, `sdf/` — Robot & simulation model authoring and validation.
- `addins/` — In-process `.NET 10` (`net10.0-windows`) CAD Add-ins with Named Pipe JSON-RPC & atomic `Transaction` rollback:
  - `autocad/Agy.AutoCadBridge/` — AutoCAD / ACADE 2027 `IExtensionApplication` (`\\.\pipe\agy-autocad-direct`, current-user only, network denied). Command `AGYPANEL` and ribbon tab "Agy ACADE" open a Vietnamese tool panel that uses the same Python server (3.4.0 or later). AutoLISP is passed in memory: no file is loaded and `TRUSTEDPATHS` is not changed. Build + install: `addins/autocad/build_bundle.ps1 -Install`. Queue and panel tests: `dotnet run --project addins/autocad/Agy.AutoCadBridge.Tests -c Release`.
  - `inventor/Agy.InventorBridge/` — Inventor 2027 `ApplicationAddInServer` (`\\.\pipe\agy-inventor-direct`, current-user only, network denied). Build: `addins/inventor/build_addin.ps1` (`-Install -BackupDir <new folder>` to replace an installed version).
- `mcp_servers/` — Zero-dependency Stdio → Named Pipe MCP servers:
  - `pipe_client.py` — Win32 `kernel32` Named Pipe JSON-RPC client.
  - `autocad_mcp_server.py` (`autocad-direct` v3.4.0 — AutoCAD `.NET` Transactions + ACADE `c:wd_*` API + `odbc32.dll` `.mdb` queries).
    - `acade_active_project` reads or switches the active `.wdp`; drawing tools refuse drawings outside it.
    - High-level tools: `acade_execute_plan` (validated batch, one save per sheet, UNDO rollback), `acade_sheet_state` (free columns / tags), `acade_select_devices` (catalog-driven MPCB, contactor, VFD, cable). Layout logic in `acade_layout.py`; unit tests: `python -m unittest discover -s mcp_servers/tests`.
    - Project tools: `acade_preflight`, `acade_query_project`, `acade_drawing_properties` (read-only), and `acade_project_standard`, `acade_edit_component`, `acade_manage_wire_types`, `acade_sync_signals`, `acade_manage_terminals`, `acade_manage_cables`, `acade_sync_panel_footprints` (changes are only previewed by default). Release tools: `acade_compare_revision` and `acade_issue_package` (check, draft, approved issue; logic in `acade_release.py`). Circuits are data files in `skills/autocad-electrical/circuits`.
    - `ACADE_MCP_PROFILE=electrical` hides free-form drawing tools and limits `autocad_run_command`; `--dump-schemas <dir>` exports tool JSON schemas.
  - `inventor_mcp_server.py` (`inventor-direct` v2.0.0 — Inventor `.NET` Transactions + in-process iLogic execution).
- `docs/work-status.md` — Cross-session Git and scope continuity record.
