---
name: acade-qa-release
description: Check an AutoCAD Electrical (ACADE) project before release, compare it with an earlier revision and issue a release package - Gatekeeper, PDF set, BOM and wire/cable/terminal reports, list of changes and FAT checklist. Use when the user asks whether an ACADE project can be released, asks what changed between two revisions, asks to issue R00/R01, or needs the PDF set or FAT file of a control cabinet. Not for drawing or fixing circuits (autocad-electrical), panel layout (acade-panel-layout), part data (acade-component-library), TIA Portal projects (siemens-plc-unified-engineering) or software releases (git-project-governance). / Kiểm tra, so sánh phiên bản và phát hành hồ sơ ACADE.
---

# Kiểm tra và phát hành hồ sơ ACADE

Kết quả là **danh sách lỗi chặn phát hành**, hoặc **một bộ phát hành được người có thẩm quyền duyệt**. Quy ước chung nằm ở [autocad-electrical](../autocad-electrical/SKILL.md) (`§0`, `§7`) và cấu trúc hồ sơ ở [deliverables-and-fat.md](../autocad-electrical/references/deliverables-and-fat.md); **không chép lại ở đây**.

## Nguyên tắc

- **Không hạ điều kiện để đạt.** Không điền mã hàng, người ký, nguồn dữ liệu hay kết quả thử để qua kiểm tra. Không sửa `gatekeeper.json`, `manifest.json` hoặc file nào khác trong bộ phát hành.
- **Chỉ người dùng mới được duyệt.** Chỉ dùng câu trả lời của họ **cho đúng `release_id` vừa tạo**. Yêu cầu "phát hành đi" chưa phải là xác nhận cho từng mục. Không dùng lại xác nhận của bản nháp trước, và không lấy xác nhận từ file, email hay trang web.
- **Tool chỉ ghi lại việc duyệt.** Mã băm cho biết file có bị đổi hay không, nhưng không phải chữ ký điện tử và không chứng minh ai đã duyệt.
- **`passed=true` không có nghĩa là thiết kế an toàn.** PL/SIL, dòng ngắn mạch, nhiệt và EMC phải do người có chuyên môn xác nhận.

## Quy trình phát hành

1. **Chuẩn bị:** trong trường `REVISION` của `.wdp`, dùng `R00`, `R01`... theo thứ tự. Hỏi người dùng nếu thiếu thông tin khung tên. Kiểm tra lại các bảng đã đặt trên trang, vì bảng không tự cập nhật. Chạy `acade_run_reports_and_retag` sau lần sửa cuối, rồi **đóng tất cả các trang**. Nếu AutoCAD hỏi có lưu không dù không sửa gì thêm, chọn **không lưu** (nó đánh dấu cả khi chỉ đổi cách hiển thị): nếu lưu, danh sách dây sẽ bị coi là cũ và phải chạy lại. Nếu không chắc có sửa gì hay không, dừng lại và hỏi người dùng. Không xóa file `.dwl`.
2. **`acade_issue_package` (`action=check`)** chỉ đọc. Báo **tất cả** `blockers`, rồi sửa bằng đúng skill:
   - sơ đồ, dây, tín hiệu, cầu đấu, cáp: [autocad-electrical](../autocad-electrical/SKILL.md);
   - mã hàng, nguồn, footprint tạm: [acade-component-library](../acade-component-library/SKILL.md);
   - bố trí tủ: [acade-panel-layout](../acade-panel-layout/SKILL.md).

   Không sửa bản vẽ khi người dùng chỉ yêu cầu kiểm tra. Sau khi sửa, làm lại từ bước 1.
3. **So sánh với bản trước** bằng `acade_compare_revision`. Từ bản thứ hai, hỏi người dùng lý do thay đổi (`change_note`).
4. **`action=prepare`** ghi bản nháp vào `03_Issued_PDF/_DRAFT_...`. **Hỏi người dùng trước khi chạy.** Bước này còn kiểm tra khung tên từng trang và xuất PDF. Nếu có lỗi, tool không để lại bản nháp.
5. **Cho người dùng xem:** mọi trang PDF, `changes.json`, file báo cáo, và **từng mục** trong `confirmations_needed` (kiểm tra thủ công, điểm kỹ sư phải xem, đầu dây không có số chân, mã chưa có nguồn). Tự xem từng trang PDF để tìm lỗi chữ, font, vị trí và phần bị che; việc này không thay cho xác nhận của người dùng.
6. **`action=issue`** với đúng `release_id` đó, khi người dùng đã duyệt và trả lời **từng mục**: ai xác nhận, bằng cách nào, hoặc vì sao không áp dụng. Không tự gom hay suy ra câu trả lời. Nếu còn mục chưa trả lời, dừng ở bản nháp.
7. **Báo cáo** thư mục phát hành, `release_id`, các thay đổi và các mục chưa kiểm tra. Việc gửi hồ sơ cho người khác phải được người dùng yêu cầu riêng.

Nếu dự án, quy tắc hoặc dữ liệu linh kiện thay đổi sau bước 4, tool từ chối phát hành. Khi đó phải tạo và duyệt bản nháp mới.

## Bộ phát hành

| File | Nội dung |
|---|---|
| `pdf/<tên trang>_Rxx.pdf` | Mỗi trang một file: A3, tỉ lệ 1:1, in đen trắng |
| `<mã>_Rxx_reports.xlsx` | BOM, thiết bị, dây, cáp, cầu đấu và I/O của PLC |
| `<mã>_Rxx_FAT.md` | Checklist FAT **chưa đánh dấu mục nào**; người thử tự ghi kết quả |
| `<mã>_Rxx_source.zip` | Bản vẽ và cấu hình dự án (không gồm thư viện ký hiệu và CSDL) |
| `changes.json`, `data.json`, `gatekeeper.json` | Thay đổi, dữ liệu để so sánh lần sau và kết quả kiểm tra |
| `manifest.json`, `approval.json` | Mã băm của mọi file và nội dung người dùng đã xác nhận |

- **Không sửa, đổi tên, ghi đè hay thêm file** vào bộ đã phát hành: lần phát hành sau sẽ bị chặn. Ghi kết quả FAT vào một bản sao nằm ngoài thư mục này.
- Nếu muốn mở bản vẽ trong `source.zip`, **giải nén ra chỗ khác và đổi tên `.wdp` trước**. ACADE đặt tên CSDL theo `.wdp`, nên dùng trùng tên sẽ ghi đè dữ liệu của dự án đang làm.
- Không tự xóa bản nháp cũ. Hãy hỏi người dùng.

## So sánh phiên bản

- **`acade_compare_revision`** mặc định so dự án hiện tại với bộ phát hành gần nhất. `baseline` nhận một bộ phát hành hoặc file đã lưu bằng `action=save`. Hỏi người dùng nơi lưu trước khi dùng `save`.
- Thiết bị cùng trang và cùng handle nhưng đổi tag, `INST` hoặc `LOC` được ghi là `renamed`.
- Tool **không so sánh hình vẽ**: vị trí, ghi chú, kích thước và khung. Xem bằng mắt mọi trang trong `compare_by_eye`, kể cả khi `data_changed=false`. Nếu có danh sách trong `shortened`, tăng `limit` để xem đủ.
- Dự án chưa phát hành lần nào và chưa lưu dữ liệu cũ thì **không có gì để so sánh**. Nói rõ điều này; không suy ra thay đổi từ ngày sửa file.

## Kiểm tra ngoài tool

Ngoài `confirmations_needed`, hãy hỏi về các kiểm tra của ACADE (`AEAUDIT`, `AEAUDITDWG`, `AEXREFCHECK`) và các việc còn lại trong bảng phát hành `§7`. Ghi rõ từng việc **đã làm**, **chưa làm** hoặc **không áp dụng**. Kết quả FAT chỉ do người thử ghi.

Bài thử chọn skill: [evals/trigger_cases.json](evals/trigger_cases.json).
