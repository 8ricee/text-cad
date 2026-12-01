---
name: acade-component-library
description: Add, verify or review parts in the AutoCAD Electrical (ACADE) component library - catalog numbers, ratings, pins, schematic symbols, panel footprints, terminals and cables with their cores - each with a manufacturer source and a check date. Use when a tool refuses a part as missing or VERIFIED=N, when a new device, terminal or cable is needed, or when checking catalog or footprint data. Not for drawing circuits (autocad-electrical) or arranging a cabinet (acade-panel-layout). / Thêm, xác minh hoặc rà soát linh kiện, cầu đấu, cáp và footprint cho AutoCAD Electrical.
---

# Thư viện linh kiện ACADE

Kết quả của skill này là **dữ liệu linh kiện đã được xác minh**, để các tool trong [autocad-electrical](../autocad-electrical/SKILL.md) được phép sử dụng. Quy ước chung (mã họ, vị trí, layer, tiết diện) nằm ở `§0` của skill đó và [acade_standard.json](../autocad-electrical/standards/acade_standard.json); **không chép lại ở đây**.

## Nguyên tắc

1. **Không tự đặt mã, thông số, chân hay kích thước.** Chỉ dùng tài liệu của hãng (datasheet, bản vẽ kích thước, trang sản phẩm chính thức). Kết quả tìm kiếm, trang đại lý và trí nhớ chỉ giúp tìm tài liệu, **không phải nguồn xác minh**.
2. **Không vượt chặn** (403, CAPTCHA, đăng nhập). Nếu trang của hãng không đọc được, hãy xin người dùng file datasheet và để dữ liệu ở trạng thái chưa xác minh.
3. Mã chưa xác minh đủ phải là `VERIFIED=N`: chỉ dùng cho bản nháp, Gatekeeper chặn phát hành.
4. Nếu nguồn thiếu hoặc mâu thuẫn, **báo người dùng**; không tự chọn một giá trị.
5. Skill này **không** xác nhận chức năng an toàn (PL/SIL), không chọn thiết bị bảo vệ thay kỹ sư, và không đổi quyết định ký hiệu trong `engineer_review`.

## Dữ liệu

| File | Nội dung |
| :--- | :--- |
| [catalog_master_seed.csv](../autocad-electrical/templates/catalog_master_seed.csv) | Thiết bị và cầu đấu: mã, hãng, họ, chân (`COILPINS`, `PINLIST`), ký hiệu (`WDBLKNAM`), thông số, `VERIFIED` |
| [cable_catalog.csv](../autocad-electrical/templates/cable_catalog.csv) | Cáp: lõi (`CORES`, ví dụ `1;2;3;GNYE`), tiết diện, có chống nhiễu không, nguồn, ngày tài liệu, ngày kiểm tra |
| [verified_footprints_catalog.csv](../autocad-electrical/templates/verified_footprints_catalog.csv) | Kích thước thật, kiểu lắp và khoảng hở trên/dưới |
| [part_sources.csv](../autocad-electrical/templates/part_sources.csv) | Nguồn của từng mã. `CHECKED` ghi phần nguồn đó xác nhận: `ORDER` (mã), `DATA` (thông số), `PINS` (chân), `DIMENSIONS` (kích thước), ngăn cách bằng `;` |

## Quy trình thêm một linh kiện

1. **Kiểm tra trước:** mã đã có trong các file trên chưa? Tìm đúng mã đặt hàng đầy đủ, không dùng mã gần giống.
2. **Đọc tài liệu của hãng.** Ghi đường dẫn `https`, ngày hoặc bản sửa đổi của tài liệu (nếu có) và ngày kiểm tra. Với tài liệu chung cho nhiều mã, đối chiếu **đúng dòng** của mã cần dùng.
3. **Chọn ký hiệu:** block phải có đủ chân của thiết bị và tồn tại trong thư viện của ACADE. Nếu không có block phù hợp, dừng lại; không gán một block gần giống.
   - Cầu đấu thường dùng `HT0001`. Cầu đấu đổi số dây (cầu chì, cầu ngắt) dùng `HT1*`/`VT1*`.
   - **Cầu đấu PE** phải có từ `PE` trong `DESCRIPTION` (theo tên của hãng): dây PE chỉ nhận loại này, dây khác thì không.
4. **Cáp:** ghi lõi đúng như hãng in trên cáp; lõi PE luôn là `GNYE`. Ghi `SCREENED` đúng theo tài liệu. Cáp không chống nhiễu nối với biến tần sẽ được đưa vào `engineer_review`.
5. **Footprint:** kích thước lấy từ bản vẽ kích thước của hãng. Tool ưu tiên file trong `Libs_Custom` của dự án, sau đó tra thư viện ACADE. Footprint tạm (`PLACEHOLDER=1`) chỉ dùng cho bản nháp. Xem [manufacturer-blocks-and-flatshot.md](../autocad-electrical/references/manufacturer-blocks-and-flatshot.md).
6. **Cho người dùng xem** các dòng sẽ thêm hoặc sửa, kèm nguồn cho từng giá trị, rồi mới ghi.
7. Chỉ đặt `VERIFIED=Y` cho một dòng catalog khi `ORDER`, `DATA` và `PINS` đều có nguồn; với footprint thì cần `DIMENSIONS`.
8. **Chạy kiểm tra:**

   ```
   python skills/acade-component-library/scripts/library_check.py
   python skills/autocad-electrical/scripts/check_conventions.py
   ```

   Lỗi phải bằng 0. Cảnh báo là việc còn mở, phải báo người dùng. `library_check.py` **không** kiểm tra giá trị có đúng với tài liệu của hãng hay không; việc đó làm ở bước 2.

## Giới hạn

- **Không sửa** thư viện và CSDL dùng chung của ACADE (`default_cat.mdb`, `footprint_lookup.mdb`, `ace_plc.mdb`, `Libs`), trừ khi người dùng yêu cầu rõ, đã xem trước và đã sao lưu.
- Module PLC không có trong `ace_plc.mdb` được vẽ như linh kiện thường, nên báo cáo `PLCIO` của ACADE sẽ trống.
- Dữ liệu có sẵn với `VERIFIED=Y` nhưng chưa có dòng trong `part_sources.csv` là dữ liệu **chưa lưu nguồn**. Phải bổ sung nguồn trước khi phát hành, không được coi là đã xác minh lại.

Bài thử chọn skill: [evals/trigger_cases.json](evals/trigger_cases.json).
