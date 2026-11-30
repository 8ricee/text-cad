# Work Status — `text-cad`

- **Active Branch & Base Tag**: `claude/beautiful-bell-sewkp0` (from `main` `v1.10.0` of `autocad-electrical`); tool optimisation sessions S1–S5
- **Working Directory & Remote**: `F:\Projects\CAD\text-cad` → `https://github.com/8ricee/text-cad.git` (`origin`)
- **Active Scope**: `addins/autocad/Agy.AutoCadBridge/*`, `addins/inventor/Agy.InventorBridge/*`, `mcp_servers/*`, `skills/autocad-electrical/SKILL.md`, `skills/autodesk-inventor-engineering/*`, `README.md`, `CHANGELOG.md`, `docs/work-status.md`
- **Protected Scope**: Other 13 CAD/DFM/Robotics skills under `skills/*` and ACADE templates/catalogs
- **Last Change**: Tool optimisation S1–S5: `acade_sheet_state`, `acade_select_devices`, `acade_execute_plan`, auto placement + field terminals/cable markers in circuit macros, secured add-in pipes, `build_bundle.ps1`, tool profile, 26 unit tests.
- **Next Step**: Build + install add-ins on Windows (`build_bundle.ps1 -Install`), deploy `autocad_mcp_server.py` + `acade_layout.py`, regenerate schemas (`--dump-schemas`), then try `acade_execute_plan` on the demo project with live AutoCAD (UNDO Mark/Back, `vt0001`, `VW01/VW02`).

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

