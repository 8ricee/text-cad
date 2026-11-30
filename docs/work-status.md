# Work Status — `text-cad`

- **Active Branch & Base Tag**: `claude/beautiful-bell-sewkp0` (from `main` `v1.10.0` of `autocad-electrical`); tool optimisation sessions S1–S5
- **Working Directory & Remote**: `F:\Projects\CAD\text-cad` → `https://github.com/8ricee/text-cad.git` (`origin`)
- **Active Scope**: `addins/autocad/Agy.AutoCadBridge/*`, `addins/inventor/Agy.InventorBridge/*`, `mcp_servers/*`, `skills/autocad-electrical/SKILL.md`, `skills/autodesk-inventor-engineering/*`, `README.md`, `CHANGELOG.md`, `docs/work-status.md`
- **Protected Scope**: Other 13 CAD/DFM/Robotics skills under `skills/*` and ACADE templates/catalogs
- **Last Change**: Tool optimisation S1–S5: `acade_sheet_state`, `acade_select_devices`, `acade_execute_plan`, auto placement + field terminals/cable markers in circuit macros, secured add-in pipes, `build_bundle.ps1`, tool profile, 26 unit tests.
- **Last Live Test (2026-12-01, ACADE 2027)**: see "Windows test results" below; fixes for rollback, wire cutting, placement, project switching, schema format and bundle location.
- **Second session (2026-12-01)**: `acade_active_project` and the active-project check, fail-closed insertion, per-tool rollback, no component renaming by default, title block order, reports without invented data, fewer text overlaps, `acade_project_init` with several sheets, Inventor `--dump-schemas` + `build_addin.ps1`, 50 unit tests.
- **ACADE roadmap / Lộ trình ACADE (approved / đã duyệt 2026-12-01)**: 1. stop wrong data (code done, 74 unit tests, not run in ACADE) → 2. one standard source → 3. base and editing tools, circuits as data files, calculated wire sizes → 4. terminals, cables, panel → 5. QA and release (`passed=true` on a complete sample project).
- **Approved conventions / Quy ước đã duyệt (apply in phase 2 / áp dụng ở giai đoạn 2)**: tag `-%F%N` (test live first: it must not produce `--K1`); one-letter family codes (find where ACADE gets `KF`); sheet number = unique file prefix; ACADE projects in `CAD\AutoCAD-Electrical`, files named `[Sheet]_[Project]-EL-[Type]-[Description].dwg`. Do not move or delete existing projects. Ask before changing the protected `.dwt` templates.
- **Planned skills / Skill dự kiến**: `acade-component-library`, then `acade-qa-release`, then `acade-panel-layout`. PLC stays in `autocad-electrical`.
- **Check earlier output / Kiểm tra sản phẩm cũ**: drawings from `acade_build_plc_from_csv` (E-stop parts, fuse terminals, F-DI wiring), VFD input protection and cables, `2.5 mm²` power wires, title block names.
- **Next Step**: (1) Start phase 2. (2) Install the new Inventor add-in and test its tools live (only built so far). (3) Verify or replace `2313915-120R`; confirm the `RXM4AB2BD` dimensions from the manufacturer drawing. (4) Build the `VMO1_YD6` block, then unlock `STAR_DELTA_3P`. (5) Run the Gatekeeper on a complete project (panel, cable catalog numbers, destination arrows) until it passes. (6) Test the PLC, PSU, SAFETY, panel and report-table tools live.

## Windows test results / Kết quả thử trên Windows (2026-12-01)

| Step / Bước | Result / Kết quả |
|---|---|
| 1. Tests, `check_conventions` | PASS: 26/26 before the fixes, 29/29 after; 0 errors, 2 warnings |
| 2. Build + install | Build PASS (0 warnings). From `%ProgramData%` the bundle was not loaded; from `%ProgramFiles%` it was → script fixed |
| 3. Backup + deploy | PASS. Old schemas use `parameters`, not `inputSchema` → stopped, fixed after approval, 19 schemas written |
| 4. Pipe + `autocad_status` | PASS with the locked-down ACL, two consecutive connections |
| 5a. `sheet_state`, dry run, bad MPCB | PASS: `3RV2021-4AA10` rejected, sheet still has 0 objects |
| 5b. BUS + DOL + VFD | One save confirmed on disk; `VW01/VW02` on the wires. FAIL → fixed: 0.5 mm gap at `vt0001`, VFD text over the DOL cable marker. Retest with two more circuits: gap 0 mm, no new overlap between circuits |
| 5c. Runtime failure | FAIL → fixed: 11 objects were left after `UNDO Back`. Retest: 0 differences, file not saved |
| 6. Project check (session 2) | PASS: a single tool call on an unsaved drawing was refused. With the test project set in `LastProj.fil` before AutoCAD started, the original project's `.mdb` did not change |
| 7. Missing block (session 2) | PASS: no dialog; a single tool and a 3-step plan both rolled back with 0 differences, file not saved |
| 8. Text overlaps (session 2) | 43 → 1 pair; a VFD drawn after the breaker moved up added none. Vertical pins of the checked devices: 0 mm gap |
| 9. `acade_project_init` (session 2) | FAIL ("Drawing is busy") → fixed; completed on a 2-sheet project, correct project active and its own `.mdb` created |
| 10. Reports (session 2) | FAIL → fixed: coil `-K1` renamed to `02KF1`, `DWG_NO` emptied. Retest: `-K1` kept, `orphaned_child_contacts` 3 → 0, `unupdated_titleblocks` 2 → 0 |
| 11. Gatekeeper (session 2) | Ran on 2/2 sheets. `passed=false`: no panel, no cable catalog numbers, no destination arrows, unconnected coils. `wire_errors=1` appeared after a loose test wire was added (not examined). It also rejects an empty database |
| 12. Open UNDO group (session 2) | Flag 96 of `wd_retag_update_noprompts` waits for input. Cancelling it left an UNDO group open, which blocked `Back`; closing the group first worked. The shared function does this now, but was only unit-tested for it |
| 13. Inventor add-in (session 2) | Build PASS (0 warnings), not installed or run |

Test data / Dữ liệu thử: a copy of the MultiPlc project (sheet 08, then sheet 09 in session 2) and `_TEST_ProjectInit_20261201` (session 2). The original project files did not change. / Bản sao dự án MultiPlc (sheet 08, phiên 2 thêm sheet 09) và `_TEST_ProjectInit_20261201` (phiên 2). Các file của dự án gốc không đổi. ACADE's scratch `.mdb` for the original project (in AppData) was written around the first AutoCAD start and differs from the 2026-11-30 copy; its contents were not compared. / `.mdb` tạm của dự án gốc (trong AppData) đã được ghi quanh lúc mở AutoCAD lần đầu và khác bản 30/11; chưa so nội dung.

## Commit Convention / Quy ước commit (bắt buộc / mandatory)

Every editing session ends with a git commit (and push to the working branch). The message body is bilingual and states WHAT changed and WHERE.
Mỗi phiên chỉnh sửa/bổ sung đều kết thúc bằng một commit git (và push lên nhánh làm việc). Nội dung commit song ngữ, ghi rõ SỬA/BỔ SUNG GÌ và Ở ĐÂU.

```
<type>(<scope>): <short English summary>

[EN] WHAT:
- ...
[EN] WHERE:
- path/to/file — what changed there

[VI] SỬA / BỔ SUNG GÌ:
- ...
[VI] Ở ĐÂU:
- đường/dẫn/file — thay đổi tại đó

[EN] TESTS / [VI] KIỂM TRA:
- command run and result / lệnh đã chạy và kết quả
```

