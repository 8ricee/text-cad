# Work Status — `text-cad`

- **Active Branch & Base Tag**: `claude/beautiful-bell-sewkp0` (from `main` `v1.10.0` of `autocad-electrical`); tool optimisation sessions S1–S5
- **Working Directory & Remote**: `F:\Projects\CAD\text-cad` → `https://github.com/8ricee/text-cad.git` (`origin`)
- **Active Scope**: `addins/autocad/Agy.AutoCadBridge/*`, `addins/inventor/Agy.InventorBridge/*`, `mcp_servers/*`, `skills/autocad-electrical/SKILL.md`, `skills/autodesk-inventor-engineering/*`, `README.md`, `CHANGELOG.md`, `docs/work-status.md`
- **Protected Scope**: Other 13 CAD/DFM/Robotics skills under `skills/*` and ACADE templates/catalogs
- **Last Change**: Tool optimisation S1–S5: `acade_sheet_state`, `acade_select_devices`, `acade_execute_plan`, auto placement + field terminals/cable markers in circuit macros, secured add-in pipes, `build_bundle.ps1`, tool profile, 26 unit tests.
- **Last Live Test (2026-12-01, ACADE 2027)**: see "Windows test results" below; fixes for rollback, wire cutting, placement, project switching, schema format and bundle location.
- **Second session (2026-12-01)**: `acade_active_project` and the active-project check, fail-closed insertion, per-tool rollback, no component renaming by default, title block order, reports without invented data, fewer text overlaps, `acade_project_init` with several sheets, Inventor `--dump-schemas` + `build_addin.ps1`, 50 unit tests.
- **ACADE roadmap / Lộ trình ACADE (approved / đã duyệt 2026-12-01)**: 1. stop wrong data (done; BUS/DOL/VFD run live, PLC and PSU not) → 2. one standard source (done and tested live, 103 unit tests) → 3. base and editing tools, circuits as data files, calculated wire sizes (done, 141 unit tests; main functions tested live, see "Not tested live" in the skill's `CHANGELOG.md`) → 4. terminals, cables, panel (tools and the two skills done, 170 unit tests, sample project tested live; parts of the PE terminals and the 0V-PE link still open) → 5. QA and release (`passed=true` on a complete sample project).
- **Conventions / Quy ước (applied in `standards/acade_standard.json` / đã áp dụng)**: tag `-%F%N`; one-letter family codes through `wd_fam.dat`; sheet number = unique file prefix; ACADE projects in `CAD\AutoCAD-Electrical`, files named `[Sheet]_[Project]-EL-[Type]-[Description].dwg`. Existing projects are not moved, deleted or converted. The user approved the `TAGFMT` change in both protected `.dwt` templates; ask again before any other change.
- **Skills**: `acade-component-library` and `acade-panel-layout` are written (phase 4); `acade-qa-release` is planned for phase 5. / Đã viết hai skill đầu; `acade-qa-release` ở giai đoạn 5. PLC stays in `autocad-electrical`.
- **Check earlier output / Kiểm tra sản phẩm cũ**: drawings from `acade_build_plc_from_csv` (E-stop parts, fuse terminals, F-DI wiring), VFD input protection and cables, `2.5 mm²` power wires, title block names. Phase 3 found more: wire numbers not linked to wires, missing wire colour and size, repeated or old rows in wire reports, and Gatekeeper results (duplicate pins, contact quota, database signals and sheet count were not checked). / Giai đoạn 3 thấy thêm: số dây không gắn với dây, thiếu màu và tiết diện, dòng dây lặp hoặc cũ, và kết quả Gatekeeper cũ (chưa kiểm tra chân trùng, số tiếp điểm, tín hiệu trong CSDL và số trang). Phase 4 found more, see the skill's `CHANGELOG.md`: half-finished drawings that may have been saved, PE networks renamed to `0VDC`, wires cut by arrows, missing numbers on pins and destinations, feed-through parts on PE terminals, erased terminal links, and BOM/cable reports. / Giai đoạn 4 thấy thêm (xem `CHANGELOG.md` của skill): có thể đã lưu bản vẽ dở, mạng PE bị đổi thành `0VDC`, mũi tên cắt mất dây, chân và đích thiếu số dây, cầu đấu PE dùng mã thường, liên kết cầu đấu bị xóa, và báo cáo BOM/cáp.
- **TRUSTEDPATHS (fixed / đã sửa 2026-12-01, add-in 1.1.0)**: add-in 1.0.0 wrote each command to `%TEMP%\_agy_acade_rpc.lsp` and added the whole temp folder to `TRUSTEDPATHS`; AutoCAD had saved this in the `<<ACADE>>` profile. Now AutoCAD fetches each command from the add-in's memory (`LispQueue.cs`): no file is written or loaded, and `TRUSTEDPATHS` is never read or changed. Each request has its own id, so a late result cannot reach another request, and a command that timed out before it started never runs. If it had started, the error says `STATE UNKNOWN`: check the drawing before saving. `autocad_status` returns `bridgeVersion`. **Do not go back to 1.0.0**: it adds the temp folder again on its first command. On any other computer that ran 1.0.0, also remove the temp folder from `TRUSTEDPATHS` by hand; the update does not do that. / Bản 1.0.0 ghi lệnh vào thư mục tạm và thêm cả thư mục đó vào `TRUSTEDPATHS`; AutoCAD đã lưu lại trong hồ sơ `<<ACADE>>`. Bản 1.1.0 để AutoCAD lấy lệnh từ bộ nhớ của add-in: không ghi hay nạp file, không đọc hay đổi `TRUSTEDPATHS`. Mỗi lệnh có mã riêng, nên kết quả đến muộn không lẫn sang lệnh khác và lệnh hết giờ trước khi chạy sẽ không chạy nữa. Nếu lệnh đã chạy, lỗi ghi `STATE UNKNOWN`: phải kiểm tra bản vẽ trước khi lưu. **Không cài lại 1.0.0**: bản này sẽ thêm lại thư mục tạm. Trên máy khác từng chạy 1.0.0, phải tự xóa thư mục tạm khỏi `TRUSTEDPATHS`.
- **Engineer decisions / Cần kỹ sư quyết định**: MPCB symbol `VCB11Q13` or `VMS1NA21F`; E-stop symbol `VPB12` or `HSW12`; the PE wire of VFDs; the 0.75 mm² 24 VDC outputs of the PSU circuit; the part of the 0V-PE link and its bonding conductor; the part of the PE terminals (a Phoenix datasheet is needed); unscreened or screened cable behind a VFD; whether to add the PLC modules to the shared `ace_plc.mdb`.
- **Wire data facts / Dữ kiện về dây (ACADE 2027)**: wire type data is the XRECORD `ACADE_WIRETYPE` in the layer's extension dictionary; write it only with `c:ace_new_wiretype` (new layer) or `c:ace_mod_wiretype` (existing layer) and the keys `COLOR` and `SIZE`. `FILETIME.STAMP` is the sheet's save time, `WSTAMP` the same for the from/to list (`???` = old).
- **MultiPlc**: values equal to the old defaults were found in its scratch database (52 terminals `3004100`, sensors, valves, contactors `K1`–`K5`, `Q6` 7–10 A before VFD `U1`). An engineer must check them; nothing was changed. / Cần kỹ sư kiểm tra, chưa sửa gì.
- **Next Step**: (1) Phase 3 (`2371224`) is deployed (2026-12-01, server 3.1.0, 27 tools): no local changes before, verified backup `before_phase3`, 48 skill and 4 MCP files equal the commit, schemas match. Restart the MCP client to load it. Only two test projects are locked to 1.0.0 and no real project is (nothing was changed): `TEST_Standard_Final` can be locked again; `TEST_Standard` cannot (old tag format, no `wd_fam.dat`). / Đã deploy giai đoạn 3; cần khởi động lại ứng dụng MCP. Chỉ có hai dự án thử khóa 1.0.0, không có dự án thật; chưa thay đổi gì. Phase 4 (`9355dfc`) is deployed (2026-12-01, server 3.2.0, 29 tools): no local changes before, verified backup `before_phase4`, 51 + 3 + 2 skill files and 4 MCP files equal the commit, schemas match (2 new, 6 with new content; the other 21 only have other line breaks). Restart the MCP client to load it. The installed copy was not used to draw in AutoCAD. / Đã deploy giai đoạn 4; cần khởi động lại ứng dụng MCP; chưa vẽ thử bằng bản đã cài. Next: start phase 5; decide what `SHEET_TOTAL` should show with prefix numbers. (2) Install the new Inventor add-in and test its tools live (only built so far). (3) Verify or replace `2313915-120R`; confirm the `RXM4AB2BD` dimensions from the manufacturer drawing. (4) Build the `VMO1_YD6` block, then unlock `STAR_DELTA_3P`. (5) Run the Gatekeeper on a complete project (panel, cable catalog numbers, destination arrows) until it passes. (6) Test the PLC, PSU, SAFETY, panel and report-table tools live.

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
| 26. Cables (phase 4) | PASS: `RATING1` is read as the core (`U`=1, `V`=2, `W`=3, `PE`=GNYE). Refused: wrong size, a numbered core for PE, old data |
| 27. Terminals (phase 4) | FAIL → fixed: an empty pin on a numbered network, reused `INST`, a loose bus wire. Four part numbers stay open. Refused: feed-through part for PE, unknown terminal |
| 28. Arrows and signals (phase 4) | FAIL → fixed: arrows cut wires, and ACADE refuses numbers on destination networks. 3 + 6 destination wires now get the source number; `PE` and `0VDC` on one network are refused and the arrow texts restored |
| 29. 0V-PE link (phase 4) | FAIL (`PE` became `0VDC`) → fixed: the `VT1001` pins have `PE` and `0VDC` |
| 30. Panel (phase 4) | FAIL: after an insertion error, a half-finished sheet was saved → fixed: rolled back, 2 → 2 objects. 11/11 devices match; a second run adds nothing. A missing file is refused without a message box, and new positions stay below the placed ones |
| 31. Rebuild and reports (phase 4) | FAIL: the tool reported a rebuild, but one sheet was still out of date → now checked. BOM 15 rows, cable list 8 rows (one per core) |
| 32. PLC, PSU and safety circuits (phase 4) | Drawn and numbered. ACADE reads the PLC modules as components and `PLCIO` stays empty |
| 33. Gatekeeper v3.7 (phase 4) | `cable_issues=0`, `panel_issues=0`, up to date. `passed=false`: 4 terminal parts, 6 signals without a destination, 1 placeholder |
| 34. Add-in 1.1.0 installed (TRUSTEDPATHS) | PASS: verified backup `before_trustedpaths` (old bundle and registry value); the temp folder, the only entry, was removed from the `<<ACADE>>` profile; installed through UAC, 5/5 files equal the build |
| 35. Commands without a file (TRUSTEDPATHS) | PASS: expressions up to 267,849 characters, a result of 40,000 characters, Vietnamese text, quotes, line breaks, several expressions, a comment at the end, an AutoLISP error. BUS + DOL drawn with 27 wires numbered, a wrong block rolled back, everything undone, no drawing saved |
| 36. Timeouts (TRUSTEDPATHS) | PASS: a running command gave `STATE UNKNOWN` and finished later; a command waiting behind it was cancelled and never ran; the next one got its own result. The 8 queue tests include 300 races between starting and timing out |
| 37. After closing AutoCAD (TRUSTEDPATHS) | PASS: `TRUSTEDPATHS` is empty in both profiles and `SECURELOAD=1` in `<<ACADE>>`; the old `_agy_acade_rpc.lsp` was not written again (not deleted). `LastProj.fil` and the original project did not change. Not tested: a real dialog during a command, and calls through an MCP client |

In phase 4, the first backup folder was named `ive5` instead of the approved `live5` (a `sed` mistake, run before its output was reviewed). After checking that this session had just created it and that it only held the two backup files, it was renamed; the hashes did not change. In a test with a missing file on purpose, ACADE opened a "File not found" message box; the assistant did not press it, and it was closed later. The stop script again stopped twice on a drawing without a name; each time a read-only check found only sample sheets open. / Ở giai đoạn 4, thư mục sao lưu đầu tiên bị đặt tên `ive5` thay vì `live5` đã duyệt (lỗi `sed`, chạy trước khi xem kết quả). Sau khi kiểm tra thư mục vừa được phiên này tạo và chỉ chứa hai file sao lưu, nó được đổi tên; hash không đổi. Khi cố ý thử file không tồn tại, ACADE mở hộp thoại "File not found"; trợ lý không bấm vào và hộp thoại được đóng sau đó. Script đóng cũng tự dừng hai lần vì đọc được bản vẽ không có tên; mỗi lần, kiểm tra chỉ đọc chỉ thấy các trang mẫu đang mở.

In phase 3, the stop script once read the open sheet 05 without a name and stopped. A read-only check showed only two test sheets open, and running the unchanged script again closed AutoCAD normally. / Ở giai đoạn 3, script đóng AutoCAD có một lần đọc trang 05 đang mở mà không có tên nên tự dừng. Kiểm tra chỉ đọc cho thấy chỉ có hai trang thử đang mở; chạy lại đúng script đó thì AutoCAD đóng bình thường.

Test data / Dữ liệu thử: a copy of the MultiPlc project (sheet 08, then sheet 09 in session 2) `_TEST_ProjectInit_20261201` (session 2), `_TEST_Standard_20261201` (phase 2), `_TEST_Phase3_20261201` (phase 3) and `_TEST_Phase4_20261201` (phase 4, with one placeholder footprint in its `Libs_Custom`). The original project files did not change. / Bản sao dự án MultiPlc (sheet 08, phiên 2 thêm sheet 09) `_TEST_ProjectInit_20261201` (phiên 2) và `_TEST_Standard_20261201` (giai đoạn 2). Các file của dự án gốc không đổi. ACADE's scratch `.mdb` for the original project (in AppData) was written around the first AutoCAD start and differs from the 2026-11-30 copy; its contents were not compared. / `.mdb` tạm của dự án gốc (trong AppData) đã được ghi quanh lúc mở AutoCAD lần đầu và khác bản 30/11; chưa so nội dung.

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

