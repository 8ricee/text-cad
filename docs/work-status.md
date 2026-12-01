# Work Status — `text-cad`

- **Active Branch & Base Tag**: `claude/beautiful-bell-sewkp0` (from `main` `v1.10.0` of `autocad-electrical`); tool optimisation sessions S1–S5
- **Working Directory & Remote**: `F:\Projects\CAD\text-cad` → `https://github.com/8ricee/text-cad.git` (`origin`)
- **Active Scope**: `addins/autocad/Agy.AutoCadBridge/*`, `addins/inventor/Agy.InventorBridge/*`, `mcp_servers/*`, `skills/autocad-electrical/SKILL.md`, `skills/autodesk-inventor-engineering/*`, `README.md`, `CHANGELOG.md`, `docs/work-status.md`
- **Protected Scope**: Other 13 CAD/DFM/Robotics skills under `skills/*` and ACADE templates/catalogs
- **Last Change**: Tool optimisation S1–S5: `acade_sheet_state`, `acade_select_devices`, `acade_execute_plan`, auto placement + field terminals/cable markers in circuit macros, secured add-in pipes, `build_bundle.ps1`, tool profile, 26 unit tests.
- **Last Live Test (2026-12-01, ACADE 2027)**: see "Windows test results" below; fixes for rollback, wire cutting, placement, project switching, schema format and bundle location.
- **Second session (2026-12-01)**: `acade_active_project` and the active-project check, fail-closed insertion, per-tool rollback, no component renaming by default, title block order, reports without invented data, fewer text overlaps, `acade_project_init` with several sheets, Inventor `--dump-schemas` + `build_addin.ps1`, 50 unit tests.
- **ACADE roadmap / Lộ trình ACADE (approved / đã duyệt 2026-12-01)**: 1. stop wrong data (done; BUS/DOL/VFD run live, PLC and PSU not) → 2. one standard source (done and tested live, 103 unit tests) → 3. base and editing tools, circuits as data files, calculated wire sizes (done, 141 unit tests; main functions tested live, see "Not tested live" in the skill's `CHANGELOG.md`) → 4. terminals, cables, panel → 5. QA and release (`passed=true` on a complete sample project).
- **Conventions / Quy ước (applied in `standards/acade_standard.json` / đã áp dụng)**: tag `-%F%N`; one-letter family codes through `wd_fam.dat`; sheet number = unique file prefix; ACADE projects in `CAD\AutoCAD-Electrical`, files named `[Sheet]_[Project]-EL-[Type]-[Description].dwg`. Existing projects are not moved, deleted or converted. The user approved the `TAGFMT` change in both protected `.dwt` templates; ask again before any other change.
- **Planned skills / Skill dự kiến**: `acade-component-library`, then `acade-qa-release`, then `acade-panel-layout`. PLC stays in `autocad-electrical`.
- **Check earlier output / Kiểm tra sản phẩm cũ**: drawings from `acade_build_plc_from_csv` (E-stop parts, fuse terminals, F-DI wiring), VFD input protection and cables, `2.5 mm²` power wires, title block names. Phase 3 found more: wire numbers not linked to wires, missing wire colour and size, repeated or old rows in wire reports, and Gatekeeper results (duplicate pins, contact quota, database signals and sheet count were not checked). / Giai đoạn 3 thấy thêm: số dây không gắn với dây, thiếu màu và tiết diện, dòng dây lặp hoặc cũ, và kết quả Gatekeeper cũ (chưa kiểm tra chân trùng, số tiếp điểm, tín hiệu trong CSDL và số trang).
- **Engineer decisions / Cần kỹ sư quyết định**: MPCB symbol `VCB11Q13` or `VMS1NA21F`; E-stop symbol `VPB12` or `HSW12`; the PE wire of VFDs; the 0.75 mm² 24 VDC outputs of the PSU circuit.
- **Wire data facts / Dữ kiện về dây (ACADE 2027)**: wire type data is the XRECORD `ACADE_WIRETYPE` in the layer's extension dictionary; write it only with `c:ace_new_wiretype` (new layer) or `c:ace_mod_wiretype` (existing layer) and the keys `COLOR` and `SIZE`. `FILETIME.STAMP` is the sheet's save time, `WSTAMP` the same for the from/to list (`???` = old).
- **MultiPlc**: values equal to the old defaults were found in its scratch database (52 terminals `3004100`, sensors, valves, contactors `K1`–`K5`, `Q6` 7–10 A before VFD `U1`). An engineer must check them; nothing was changed. / Cần kỹ sư kiểm tra, chưa sửa gì.
- **Next Step**: (1) Phase 3 (`2371224`) is deployed (2026-12-01, server 3.1.0, 27 tools): no local changes before, verified backup `before_phase3`, 48 skill and 4 MCP files equal the commit, schemas match. Restart the MCP client to load it. Only two test projects are locked to 1.0.0 and no real project is (nothing was changed): `TEST_Standard_Final` can be locked again; `TEST_Standard` cannot (old tag format, no `wd_fam.dat`). / Đã deploy giai đoạn 3; cần khởi động lại ứng dụng MCP. Chỉ có hai dự án thử khóa 1.0.0, không có dự án thật; chưa thay đổi gì. Next: start phase 4; decide what `SHEET_TOTAL` should show with prefix numbers. (2) Install the new Inventor add-in and test its tools live (only built so far). (3) Verify or replace `2313915-120R`; confirm the `RXM4AB2BD` dimensions from the manufacturer drawing. (4) Build the `VMO1_YD6` block, then unlock `STAR_DELTA_3P`. (5) Run the Gatekeeper on a complete project (panel, cable catalog numbers, destination arrows) until it passes. (6) Test the PLC, PSU, SAFETY, panel and report-table tools live.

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
| 14. Tag format (phase 2) | `WD_M.TAGFMT` alone had no effect until ACADE read the drawing settings again. With `-%F%N`: `-KF1` before the family mapping, never `--` for library blocks |
| 15. `wd_fam.dat` (phase 2) | `KF,K` (TAG1 default, comma) works after project activation; `CR,K` and `CR:K` do not. `-U1,U` fixes `--U11` of the custom blocks |
| 16. New project from the changed templates (phase 2) | PASS with real settings: `-K1`, `-Q1`, `-M1`, `-S1`, `-H1`, `-Y1`, `-F1`, `-B1`; custom blocks `U1`, `G1`, `K1`. BUS + DOL + VFD + coil drawn; the wire numbers that were read (`0424`–`0435`) start with the sheet prefix |
| 17. Gatekeeper (phase 2) | 4/4 sheets, `standard_mismatches=0`; `passed=false` (no panel, cable parts or destination arrows; open coil). It reported the old `TAGFMT` on both checked drawings made from the original template |
| 18. Wire numbers and types (phase 3) | FAIL before (0/27 wires numbered, no colour or size) → fixed: 74/74 on sheet 04, every used wire type matches its layer name |
| 19. Calculated sizes (phase 3) | PASS: VFD `-U1`/`-M2` 4 mm² in the panel and 6 mm² on `-W2`; DOL `-M3` 4/4, in the drawing and in the from/to list |
| 20. Failed plan (phase 3) | PASS: a missing block in step 2 after a VFD in step 1: 72 objects before and after, no new layer left, not saved |
| 21. Old data (phase 3) | `STAMP` is updated on save, the from/to list is not (`WSTAMP=???`). An old wire report was refused; after the rebuild it had 45 rows (the old query gave 67) |
| 22. Edit tools (phase 3) | PASS: previews change nothing; wrong tag, part, attribute, handle, conductor and missing calculation refused; a forced failure after an edit was rolled back; one wire moved from 2.5 to 4 mm² and kept its number; the arrow on sheet 05 got `L1` and `/04.9/A`; sheets 01 and 04 were not saved |
| 23. Unlinked wire numbers (phase 3) | PASS: refused by default; replaced on request, then undone |
| 24. Standard lock and preflight (phase 3) | PASS: 1.0.0 → 1.1.0 with a backup. Preflight first reported symbols as missing that ACADE could insert → fixed with the project's library folders; `ready=true` |
| 25. Gatekeeper v3.6 (phase 3) | 3/3 sheets, the three new checks are 0. `passed=false`: no panel, cable parts or `-K3` coil, open ends, unpaired signals (one added on purpose) |

In phase 3, the stop script once read the open sheet 05 without a name and stopped. A read-only check showed only two test sheets open, and running the unchanged script again closed AutoCAD normally. / Ở giai đoạn 3, script đóng AutoCAD có một lần đọc trang 05 đang mở mà không có tên nên tự dừng. Kiểm tra chỉ đọc cho thấy chỉ có hai trang thử đang mở; chạy lại đúng script đó thì AutoCAD đóng bình thường.

Test data / Dữ liệu thử: a copy of the MultiPlc project (sheet 08, then sheet 09 in session 2) `_TEST_ProjectInit_20261201` (session 2), `_TEST_Standard_20261201` (phase 2) and `_TEST_Phase3_20261201` (phase 3). The original project files did not change. / Bản sao dự án MultiPlc (sheet 08, phiên 2 thêm sheet 09) `_TEST_ProjectInit_20261201` (phiên 2) và `_TEST_Standard_20261201` (giai đoạn 2). Các file của dự án gốc không đổi. ACADE's scratch `.mdb` for the original project (in AppData) was written around the first AutoCAD start and differs from the 2026-11-30 copy; its contents were not compared. / `.mdb` tạm của dự án gốc (trong AppData) đã được ghi quanh lúc mở AutoCAD lần đầu và khác bản 30/11; chưa so nội dung.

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

