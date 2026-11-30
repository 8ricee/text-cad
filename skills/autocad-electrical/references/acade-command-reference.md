# Bảng Tên Lệnh AutoCAD Electrical đã Xác minh (Command Reference)

Mọi tên lệnh `AE*` trong Skill phải lấy từ bảng này. Cột **Nguồn** trỏ tới trang Help chính thức của Autodesk (`help.autodesk.com/cloudhelp/<năm>/ENU/AutoCAD-Electrical/...`). Tên trong cột **Tên sai đã loại bỏ** bị `scripts/check_conventions.py` chặn (exit `1`) nếu xuất hiện lại trong Skill.

> Xác minh ngày 2026-11-30 qua kết quả tìm kiếm trên Autodesk Help (bản 2015–2027). Lệnh đánh dấu ★ chưa tìm thấy trang Help riêng; trước khi dùng trong script tự động, gõ thử tại dòng lệnh ACADE của phiên bản đang dùng.

## 1. Lệnh đã xác minh

| Chức năng | Lệnh đúng | Tên sai đã loại bỏ | Nguồn (Autodesk Help) |
| :--- | :--- | :--- | :--- |
| Chèn linh kiện (Icon Menu) | `AECOMPONENT` | `AEINSERTCOMPONENT` | [Insert Component](https://help.autodesk.com/cloudhelp/2025/ENU/AutoCAD-Electrical/files/GUID-F43540FA-20DD-464F-B658-E986A09211B0.htm) |
| Mũi tên tín hiệu nguồn / đích | `AESOURCE` / `AEDESTINATION` | `AESRCARROW` / `AEDESTARROW` | [Signal - Source Code](https://help.autodesk.com/cloudhelp/2025/ENU/AutoCAD-Electrical/files/GUID-D1D4F8FF-06CF-4CEB-AB80-7FFE3E3078DB.htm) |
| Spreadsheet → PLC I/O | `AESS2PLC` | `AEPLCIO` | [Spreadsheet to PLC I/O Utility](https://help.autodesk.com/cloudhelp/2025/ENU/AutoCAD-Electrical/files/GUID-6C873C2B-E65C-4B8F-8ECA-2104825B3694.htm) |
| Trình sửa CSDL PLC (`ace_plc.mdb`) | `AEPLCDB` | — | [PLC Database File Editor](https://help.autodesk.com/cloudhelp/2025/ENU/AutoCAD-Electrical/files/GUID-A6061601-074A-4388-AEE1-09E56D662882.htm) |
| Liên kết Cơ–Điện Inventor (`.emx`) | `AEINVLINKSETUP` | `AEEMLINK` | [Electromechanical Link Setup](https://help.autodesk.com/cloudhelp/2025/ENU/AutoCAD-Electrical/files/GUID-2474FCC8-0183-44F1-8920-E37747BAB17B.htm) |
| Circuit Builder | `AECIRCBUILDER` | `AECIRCUITBUILDER` | [Circuit Selection](https://help.autodesk.com/cloudhelp/2025/ENU/AutoCAD-Electrical/files/GUID-EC029553-9978-4513-8FEF-41CCA3246078.htm) |
| Cable Marker | `AECABLEMARKER` | `AEMARKER` | [Insert/Edit Cable Marker](https://help.autodesk.com/cloudhelp/2025/ENU/AutoCAD-Electrical/files/GUID-18D588BF-9A97-4FB5-9F85-98BE37340AFB.htm) |
| Báo cáo sơ đồ (BOM, From/To, Terminal Plan, Missing Catalog…) | `AESCHEMATICREPORT` | `AEREPORT` | [Schematic Reports](https://help.autodesk.com/cloudhelp/2025/ENU/AutoCAD-Electrical/files/GUID-CB4711E5-17A1-47AF-9489-4C4DF85CE303.htm) |
| Báo cáo tự động theo nhóm `.rgf` | `AEAUTOREPORT` | `AEREPORTGROUP` | [Automatic Report Selection](https://help.autodesk.com/cloudhelp/2025/ENU/AutoCAD-Electrical/files/GUID-90CC3903-7145-4611-B348-3667C43FFE35.htm) |
| Thiết lập Format File báo cáo (`.set`) | `AEFORMATFILE` | `AEREPORTFORMAT` | [Reports tab – Miscellaneous](https://help.autodesk.com/cloudhelp/2027/ENU/AutoCAD-Electrical/files/GUID-A8DE8B63-948F-4978-9F1D-37AF2A8943C0.htm) |
| Terminal Strip Editor | `AETSE` | — | [Terminal Strip Table Generator](https://help.autodesk.com/cloudhelp/2025/ENU/AutoCAD-Electrical/files/GUID-6644E8A0-F5F8-496C-8165-731C0A287AD0.htm) |
| Bảng cầu đấu dạng Table | `AETSEGENERATOR` | `AETSP` | như trên |
| Project-Wide Update / Retag | `AEPROJUPDATE` | `AERETAG` | [Project-Wide Update or Retag](https://help.autodesk.com/cloudhelp/2025/ENU/AutoCAD-Electrical/files/GUID-29DC2F26-82C9-44C0-8376-E0E2636ABD48.htm) |
| Mark / Verify DWGs | `AEMARKVERIFY` | `AEMARK`, `AEVERIFY` | [Mark and Verify](https://help.autodesk.com/cloudhelp/2015/ENU/AutoCAD-Electrical/files/GUID-E480EEBE-D8CA-4993-A6B0-5D88A3747BE6.htm) |
| Catalog Browser | `AECATALOGOPEN` | `AECATALOG` | [Catalog Browser](https://help.autodesk.com/cloudhelp/2025/ENU/AutoCAD-Electrical/files/GUID-3CB94487-CF38-4F0A-ACAA-A0E8438DA009.htm) |
| Electrical Audit | `AEAUDIT` | — | [Electrical Audit](https://help.autodesk.com/cloudhelp/2025/ENU/AutoCAD-Electrical/files/GUID-7CA879C4-035D-4475-9BD9-2299F1A11F98.htm) |
| Drawing Audit (dây, số dây) | `AEAUDITDWG` | `AEDWGAUDIT` (tên cũ) | [Drawing Audit](https://help.autodesk.com/cloudhelp/2025/ENU/AutoCAD-Electrical/files/GUID-28F7243A-59DB-4A53-BB83-9729E7F590E2.htm) |
| Cross-Reference Check | `AEXREFCHECK` | — | [Cross-Reference Check](https://help.autodesk.com/cloudhelp/2023/ENU/AutoCAD-Electrical/files/GUID-7E43D968-ADBB-46CF-A4EE-4F9BA9E68528.htm) |
| Cập nhật Cross-Reference | `AEXREF` | `AECROSSREF` | như trên |
| Title Block Update / Setup | `AEUPDATETITLEBLOCK` / `AESETUPTITLEBLOCK` | — | [Title Block Update](https://help.autodesk.com/cloudhelp/2027/ENU/AutoCAD-Electrical/files/GUID-6D920D0D-A334-4889-88D8-A99750CCD25B.htm) |
| Wire Type | `AEWIRETYPE` (đổi loại: `AECONVERTWIRETYPE`) | `AECREATEWIRETYPE` | [Create/Edit Wire Type](https://help.autodesk.com/cloudhelp/2025/ENU/AutoCAD-Electrical/files/GUID-2343FAB6-7D7F-439E-A45F-CB1E9DE8719D.htm) |
| Bus nhiều dây | `AEMULTIBUS` | `AEMULTIWIRE` | [Multiple Wire Bus](https://help.autodesk.com/cloudhelp/2015/ENU/AutoCAD-Electrical/files/GUID-B1217EA1-EC46-40BE-859B-004C4DB05023.htm) |
| Số dây 3 pha | `AE3PHASEWIRENO` | — | [3 Phase Wire Numbering](https://help.autodesk.com/cloudhelp/2025/ENU/AutoCAD-Electrical/files/GUID-08D9CF91-AE96-45D1-8302-78C1EDC57688.htm) |
| Layer cho Fan In/Out | `AEFANIN` | `AEFANOUT` | [AutoCAD Electrical Toolset Commands](https://help.autodesk.com/cloudhelp/2025/ENU/AutoCAD-Electrical/files/GUID-33E21585-A333-42FF-AC86-9EE541B7FB77.htm) |
| Footprint từ Schematic List | `AEFOOTPRINTSCH` | `AEFOOTPRINT` *(khi nói về Schematic List)* | [Insert Component Footprints panel](https://help.autodesk.com/cloudhelp/2027/ENU/AutoCAD-Electrical/files/GUID-84E283DE-5C34-4506-9C44-9C7550007F98.htm) |
| Footprint từ Icon Menu | `AEFOOTPRINT` | — | như trên |
| Update from Spreadsheet | `AEIMPORTSS` | `AEIMPORT` | [Update Drawings per Spreadsheet Data](https://help.autodesk.com/cloudhelp/2025/ENU/AutoCAD-Electrical/files/GUID-21AFAD00-A87F-46A7-96C7-C4993EE34079.htm) |
| Export to Spreadsheet | *Import/Export Data tab → Export → To Spreadsheet* ★ | `AEEXPORT` | [Export to Spreadsheet](https://help.autodesk.com/cloudhelp/2025/ENU/AutoCAD-Electrical/files/GUID-89F4039D-2864-45E8-9B87-B98ED6F00B65.htm) |
| Publish / Plot dự án ra PDF | `AEPUBLISH` | `AEPUBLISHPDF`, `AEPLOTPROJECT` | [Publish Setup](https://help.autodesk.com/cloudhelp/2025/ENU/AutoCAD-Electrical/files/GUID-D9787806-3F97-418C-9255-ABEDE41046F0.htm) |
| Copy Project | `AECOPYPROJECT` | — | [Toolset Commands](https://help.autodesk.com/cloudhelp/2022/ENU/AutoCAD-Electrical/files/GUID-7F05B6F2-A4FE-4EE2-95C8-459BE857E4EB.htm) |
| Rebuild / Freshen Scratch DB | `AEREBUILDDB` | — | như trên |
| Swap/Update Block | `AESWAPBLOCK` | — | như trên |
| Symbol Builder | `AESYMBUILDER` | — | [Toolset Commands](https://help.autodesk.com/cloudhelp/2025/ENU/AutoCAD-Electrical/files/GUID-33E21585-A333-42FF-AC86-9EE541B7FB77.htm) |
| Icon Menu Wizard | `AEMENUWIZ` | — | như trên |
| Scoot / Copy Circuit | `AESCOOT` / `AECOPYCIRCUIT` | — | như trên (chỉ có tên trong danh sách) |

## 2. Chưa xác minh (★) — không gọi tự động từ script

| Lệnh đang dùng trong Skill | Chức năng | Ghi chú |
| :--- | :--- | :--- |
| `AESHIELD` | Ký hiệu giáp cáp | Ribbon: *Schematic → Insert Wires/Wire Numbers → Cable Markers → Shield*. |
| `AEBALLOON` | Balloon Panel | Danh sách lệnh 2015 chỉ có mục *Insert Balloon*. |
| `AEWIRESEQ` | Edit Wire Sequence | Danh sách 2023 có *Edit Wire Sequence*, chưa thấy mã lệnh. |
| *Delete Component* | Xóa linh kiện | Dùng ribbon *Schematic → Edit Components → Delete Component*. |
