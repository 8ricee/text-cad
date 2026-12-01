# Changelog

## AutoCAD add-in 1.2.2, server 3.4.0 — 2026-12-01
- **Panel / Bảng điều khiển**: command `AGYPANEL` and ribbon tab "Agy ACADE" with five groups. Changes need a preview and a confirmation, or only a confirmation if there is no preview. Release approvals must be typed by a person. In ACADE, one writing action (a component description) was tested; the others and the ribbon buttons were not. / Lệnh `AGYPANEL` và tab ribbon "Agy ACADE" có năm nhóm. Thao tác có ghi phải xem trước rồi xác nhận; nếu không có bản xem trước thì chỉ xác nhận. Phần duyệt phát hành phải do người tự nhập. Trong ACADE mới thử một thao tác ghi (sửa mô tả thiết bị); chưa thử các thao tác ghi khác và nút ribbon.
- **Server 3.4.0**: one tool at a time across all server processes. Report tables can be previewed. The audit and report tables can use the active project, and `acade_run_reports_and_retag` has `all_sheets`. / Mỗi lúc chỉ chạy một tool. Bảng báo cáo có bản xem trước. Gatekeeper và bảng báo cáo dùng được dự án đang mở; có thêm `all_sheets`.
- **1.2.1**: after 1.2.0 was tried in ACADE: missing data is now shown as a warning, names keep their `_`, and the palette opens larger (checked in ACADE). / Sau khi thử 1.2.0 trong ACADE: thiếu dữ liệu sẽ hiện cảnh báo, tên giữ đúng dấu `_`, bảng mở lớn hơn (đã kiểm tra trong ACADE).
- **1.2.2** (built, not installed / đã build, chưa cài): an old message disappears after a symbol is taken from the drawing; ribbon buttons accept both kinds of parameter. / Thông báo cũ biến mất sau khi lấy thiết bị từ bản vẽ; nút ribbon nhận được cả hai kiểu tham số.

## AutoCAD add-in 1.1.0 — 2026-12-01
- **Security / Bảo mật**: the add-in no longer adds the temp folder to `TRUSTEDPATHS` and no longer writes or loads a LISP file. AutoCAD fetches each command from memory. The update does not remove an entry that 1.0.0 already saved: check `TRUSTEDPATHS` on every computer that used it. / Add-in không còn thêm thư mục tạm vào `TRUSTEDPATHS`, không ghi hay nạp file LISP. Bản cập nhật không xóa mục mà 1.0.0 đã lưu: hãy kiểm tra `TRUSTEDPATHS` trên từng máy đã dùng.
- **Timeouts / Hết giờ**: each request has its own id. Late results cannot reach another request, a command that timed out before it started never runs, and one that had started reports `STATE UNKNOWN`. `autocad_status` returns `bridgeVersion`. / Mỗi lệnh có mã riêng: kết quả đến muộn không lẫn sang lệnh khác, lệnh hết giờ trước khi chạy sẽ không chạy nữa, lệnh đã chạy thì báo `STATE UNKNOWN`.

## v2.0.0 — 2026-11-27
- **In-Process `.NET 10` Add-ins + Named Pipe Architecture (`Agy.AutoCadBridge` & `Agy.InventorBridge`)**: Replaced 100% of out-of-process PowerShell COM (`GetActiveObject`) and `WM_COPYDATA` bridges with in-process `.NET 10` Add-ins (`addins/autocad/Agy.AutoCadBridge`, `addins/inventor/Agy.InventorBridge`) communicating over Windows Named Pipes (`\\.\pipe\agy-autocad-direct`, `\\.\pipe\agy-inventor-direct`) via zero-dependency `mcp_servers/pipe_client.py`.
- **Atomic Transactions & Automatic Rollback**: `autocad_draw_entities` runs inside `Database.TransactionManager.StartTransaction()` (`tr.Abort()` on error), ACADE `c:wd_*` LISP operations wrap `vla-StartUndoMark` / `vla-EndUndoMark` rollback, and Inventor mutations (`inventor_run_script` via native `IiLogicAutomation`, `inventor_update_parameters`) run inside `Inventor.Transaction` (`txn.Abort()` on error).
- **Direct Win32 `odbc32.dll` Access `.mdb` Reader**: Replaced PowerShell ODBC queries in `autocad_mcp_server.py` (`v3.0.0`) with an in-process `ctypes.WinDLL("odbc32")` reader.

## v1.7.0 — 2026-11-27
- **100% Paper Space Layout (`ISO_A3`, `$TILEMODE=0`) across ALL drawings (`01..09`)**: Removed all borders and Title Blocks from `Model Space` in `TEMPLATE_IEC_A3.dwt` and `TEMPLATE_PANEL_LAYOUT_A3.dwt` (`MODEL_TB = 0`, `PAPER_TB = 1`, Display-Locked `1:1` and `1:10` `VIEWPORT`s, ISO 5456-2 projection symbol).
- **Multi-Pole Switching (`poles=2|3|4`) & Verified Industrial Circuit Macros (`acade_insert_verified_circuit`)**: Added linked multi-pole insertion (`VCB11Q13 + VCB21Q13`, `VFU1 + VFU2`, `VCR21`, `VDS11 + VDS21` with mechanical `LINK` line cutting all phase wires), Safe Zone guard (`[25..405, 12..276]`), 2-column A3 PLC sheet overflow guard (`my=256`), and pre-verified circuit macros (`BUS_3PH_N_PE`, `DOL_3P`, `VFD_3P`, `PSU_24VDC_PELV`).
- **Gatekeeper v3.0 (`Electrical Netlist DRC` + `Layout Gatekeeper`)**: Added graph-based netlist verification in `acade_electrical_audit.py` to block `modelspace_titleblock_violations`, `short_circuit_nets` (`PE` shorted to live phase or `AC_N` shorted to `DC_0V`), `unprotected_3phase_poles` (single-pole CB leaving `L2/L3` live), and `text_or_attr_overflows`.

## v1.6.0 — 2026-11-27
- Patched `skills/autocad-electrical` and `mcp_servers/autocad_mcp_server.py` with Parent/Child & IEC 60617 family guards, 3 custom `.dwg` schematic blocks (`VG1_PSU_24V`, `VU1_VFD_3P`, `VA4_NET_BOX`), 24 verified footprints, auto wire-splitting, `WDDOT` deduplication, and horizontal closed-circuit PLC I/O rungs.

## v1.0.0 — 2026-11-26
- Initialized unified `text-cad` repository combining 15 CAD / Inventor / Manufacturing / Robotics skills and 2 direct COM MCP servers (`autocad_mcp_server.py`, `inventor_mcp_server.py`).
