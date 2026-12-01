---
name: acade-panel-layout
description: Arrange and check the panel layout sheet of an AutoCAD Electrical (ACADE) control cabinet - door and mounting plate, 1:1 footprints, clearances, terminals, wire ducts, heat and busbars - so that it matches the schematic and the BOM. Use when placing or moving devices on a mounting plate or door, when footprints are missing, overlap or do not match the schematic, or when checking a panel layout before release. Not for drawing circuits (autocad-electrical), adding part data (acade-component-library) or sheet metal and 3D models (autodesk-inventor-engineering). / Bố trí tủ điện trên ACADE khớp với sơ đồ và BOM.
---

# Bố trí tủ điện trên ACADE

Kết quả của skill này là **trang bố trí tủ khớp với sơ đồ và BOM**, kèm danh sách các điểm kỹ sư phải xác nhận. Quy ước chung nằm ở [autocad-electrical](../autocad-electrical/SKILL.md) (`§0`) và layer tủ ở [cad-layers-and-colors.md](../autocad-electrical/references/cad-layers-and-colors.md); **không chép lại ở đây**.

## Dữ liệu cần có trước

Thiếu mục nào thì **hỏi người dùng, không tự điền**:

- **Kích thước tủ và tấm lắp** (`width_mm`, `height_mm`, `plate_width_mm`, `plate_height_mm`) từ datasheet của tủ. Không có giá trị mặc định.
- Vị trí các thiết bị đã được quyết định (nếu có) và yêu cầu riêng: lối cáp vào, khoảng mở cửa, vùng cấm đặt thiết bị.
- Mã hàng của mọi thiết bị trong `+MAIN_PNL` và `+DOOR`. Nếu thiếu mã, kích thước hoặc footprint, dùng skill [acade-component-library](../acade-component-library/SKILL.md).

## Quy trình

1. **`acade_preflight`** phải có `ready=true`. Nếu sơ đồ vừa thay đổi, chạy `acade_run_reports_and_retag` trước.
2. Mở trang có tên chứa `-EL-LAY-`.
3. **Xem trước** với **`acade_sync_panel_footprints`** (mặc định `dry_run=true`). Tool chỉ thêm footprint **còn thiếu** và từ chối:
   - mã chưa có kích thước đã xác minh hoặc chưa có file footprint;
   - vị trí nằm ngoài cửa/tấm lắp, chồng lên nhau hoặc gần hơn khoảng hở trong catalog;
   - footprint sai mã, trùng tag hoặc không có trong sơ đồ; khung tủ khác kích thước đã cho.
4. **Cho người dùng xem** danh sách vị trí, mã hàng và file footprint. Truyền `placements` (góc dưới bên trái) cho các thiết bị đã có vị trí. Vị trí tool tự đề xuất **chỉ giữ khoảng hở trong catalog**, chưa phải thiết kế hoàn chỉnh.
5. Khi người dùng đồng ý, gọi lại với `dry_run=false`. Nếu thấy `[rolled back]`, bản vẽ đã trở lại trước khi chèn. Nếu thấy `ROLLBACK INCOMPLETE` hoặc `STATE UNKNOWN`, **dừng, không lưu**, và báo người dùng. Lỗi "still differs from the schematic" xuất hiện **sau khi đã chèn và có thể đã lưu**: kiểm tra trang trước khi làm tiếp.
6. Chạy `acade_run_reports_and_retag`, rồi đối chiếu:
   - **`acade_electrical_audit`**: `panel_issues`, `placeholder_blocks`, `terminal_issues` và `cable_issues` phải bằng 0.
   - **`acade_manage_terminals`** và **`acade_manage_cables`** (`action=check`).
   - Báo cáo `BOM` gồm thiết bị, module PLC, cầu đấu và cáp. Chiều dài cáp không có trong CSDL, phải nhập riêng.

## Kỹ sư phải xác nhận

Tool **không** kiểm tra các mục dưới đây. Ghi rõ từng mục là đã hay chưa được xác nhận:

- **Nhiệt:** tổn hao của thiết bị và cách tản nhiệt. Xem [electrical-calculations.md](../autocad-electrical/references/electrical-calculations.md) và [panel-sizing-and-busbar.md](../autocad-electrical/references/panel-sizing-and-busbar.md).
- **Khoảng hở hai bên**, chiều sâu và khoảng hở theo tài liệu mới nhất của từng thiết bị (catalog chỉ có khoảng hở trên và dưới).
- **Thanh DIN và máng dây**, chỗ đấu dây và uốn cáp. Tool không vẽ các phần này.
- **Cầu đấu trên tủ:** dùng Terminal Strip Editor (`AETSE`) của ACADE. Tool không đặt cầu đấu, không tạo cầu nối và không đánh lại số.
- **Thanh cái, nối PE**, bảo vệ chống chạm và khoảng cách cách điện.
- **EMC:** vị trí biến tần, cáp chống nhiễu và cách nối màn chắn.
- **An toàn:** skill này không xác nhận chức năng an toàn. Vị trí và tầm với của nút dừng khẩn phải do người có chuyên môn xác nhận.

## Giới hạn

- `allow_placeholder=true` tạo footprint tạm trong `Libs_Custom` của dự án. Chỉ dùng cho bản nháp khi người dùng yêu cầu; Gatekeeper không cho phát hành.
- Không sửa thư viện dùng chung, và không sửa trực tiếp CSDL `.mdb` của dự án.
- Phần cơ khí của tủ và mô hình 3D dùng skill [autodesk-inventor-engineering](../autodesk-inventor-engineering/SKILL.md).

Bài thử chọn skill: [evals/trigger_cases.json](evals/trigger_cases.json).
