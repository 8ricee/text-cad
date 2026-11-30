# Work Status — `text-cad`

- **Active Branch & Base Tag**: `claude/beautiful-bell-sewkp0` (from `main` `v1.10.0` of `autocad-electrical`); tool optimisation sessions S1–S5
- **Working Directory & Remote**: `F:\Projects\CAD\text-cad` → `https://github.com/8ricee/text-cad.git` (`origin`)
- **Active Scope**: `addins/autocad/Agy.AutoCadBridge/*`, `addins/inventor/Agy.InventorBridge/*`, `mcp_servers/*`, `skills/autocad-electrical/SKILL.md`, `skills/autodesk-inventor-engineering/*`, `README.md`, `CHANGELOG.md`, `docs/work-status.md`
- **Protected Scope**: Other 13 CAD/DFM/Robotics skills under `skills/*` and ACADE templates/catalogs
- **Last Change**: Tool optimisation S1–S5: `acade_sheet_state`, `acade_select_devices`, `acade_execute_plan`, auto placement + field terminals/cable markers in circuit macros, secured add-in pipes, `build_bundle.ps1`, tool profile, 26 unit tests.
- **Last Live Test (2026-12-01, ACADE 2027)**: see "Windows test results" below; fixes for rollback, wire cutting, placement, project switching, schema format and bundle location.
- **Next Step**: (1) Hide or shorten repeated visible `LOC`/`INST`/`DESC1` texts inside one circuit (43 overlapping text pairs on the test sheet). (2) Make `_build_symbol_lisp` fail when `wd_insym2` returns nil (it only prints a message today, so a plan can still report `ok`). (3) Run the whole `acade_project_init` and the Gatekeeper on a test project. (4) Build and test the Inventor add-in on Windows (not done).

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

Test data / Dữ liệu thử: a copy of the MultiPlc project, only sheet 08 was drawn. The original project files did not change. / Bản sao dự án MultiPlc, chỉ vẽ trên sheet 08. Các file của dự án gốc không đổi. ACADE's scratch `.mdb` for the original project (in AppData) was written around the first AutoCAD start and differs from the 2026-11-30 copy; its contents were not compared. / `.mdb` tạm của dự án gốc (trong AppData) đã được ghi quanh lúc mở AutoCAD lần đầu và khác bản 30/11; chưa so nội dung.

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

