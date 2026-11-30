# Work Status — `text-cad`

- **Active Branch & Base Tag**: `claude/beautiful-bell-sewkp0` (from `main` `v1.10.0` of `autocad-electrical`); tool optimisation sessions S1–S5
- **Working Directory & Remote**: `F:\Projects\CAD\text-cad` → `https://github.com/8ricee/text-cad.git` (`origin`)
- **Active Scope**: `addins/autocad/Agy.AutoCadBridge/*`, `addins/inventor/Agy.InventorBridge/*`, `mcp_servers/*`, `skills/autocad-electrical/SKILL.md`, `skills/autodesk-inventor-engineering/*`, `README.md`, `CHANGELOG.md`, `docs/work-status.md`
- **Protected Scope**: Other 13 CAD/DFM/Robotics skills under `skills/*` and ACADE templates/catalogs
- **Last Change**: Built and deployed `.NET 10` in-process Add-ins (`Agy.AutoCadBridge.dll` & `Agy.InventorBridge.dll`) and upgraded `autocad-direct` (`v3.0.0`) and `inventor-direct` (`v2.0.0`) to pure Named Pipe JSON-RPC with atomic `Transaction` rollback and zero PowerShell COM dependencies.
- **Next Step**: Verify end-to-end Named Pipe + `Transaction` commit/rollback tests on live AutoCAD 2027 & Inventor 2027, commit atomically, merge to `main`, and push to `origin`.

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

