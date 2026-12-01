---
name: autocad-electrical
description: >-
  Engineering standards, schematic workflow, Icon Menu discipline, IEC 60617 /
  IEC 81346 tagging, wire types, Title Block mapping (WD_TB), panel sizing,
  busbar calculation, and audit checks for AutoCAD Electrical (ACADE) schematic
  and panel layout projects (MSB, DB, MCC/PLC, ATS, PFC, Lighting, PCCC). Use
  when designing, configuring, reviewing, auditing, or documenting electrical
  schematics, control cabinets, power distribution panels, PLC I/O wiring,
  BOMs, or wire lists in AutoCAD Electrical.
---

# AutoCAD Electrical (ACADE) & Control Panel Standards

Skill quy chuẩn toàn diện cho **Thiết kế Sơ đồ Nguyên lý Điện** và **Cấu hình Tủ điện Công nghiệp** trên AutoCAD Electrical. Kết hợp chặt chẽ với **Quy chuẩn Toàn cục (Mục 7 – Khung bản vẽ, Tỷ lệ 1:1 vs Layout & Song ngữ EN/VI)**.

---

## ⛔ 17 RÀNG BUỘC CẤM TUYỆT ĐỐI CHO AGENT (HARD GUARDRAILS — FAIL-CLOSED)

1. **Cấm đặt Khung tên / Viền A3 trong `Model Space`:** `TITLE_BLOCK_A3_BILINGUAL` và viền ISO 5457 bắt buộc nằm 100% ở `Paper Space Layout ISO_A3` (`$TILEMODE=0`).
2. **Cấm cắt thiếu pha 3P+N+PE:** Mọi động cơ/biến tần 3 pha bắt buộc dùng `poles=3` (kèm nét đứt cơ khí `LINK`) hoặc `acade_insert_verified_circuit`; cấm lắp CB 1 cực trên `L1`.
3. **Cấm nối tắt AC ↔ DC hoặc chạm đất PE:** Tuyệt đối cách ly `L/N` với `+24VDC/0VDC` (chỉ qua PSU); chỉ điểm `0VDC` PELV được nối đất `PE` đúng 1 điểm.
4. **Cấm điền sai họ Block ACADE (`Family`):** `U/G/A` (VFD, PSU, PLC/Transmitter) chỉ dùng `VU1_VFD_3P` / `VG1_PSU_24V` / `VA1_*` / `HP1*`, cấm dùng `VCR1`/`HCR1`.
5. **Cấm dùng `Child` thay `Parent`:** Thiết bị độc lập bắt buộc dùng `V*1*`/`H*1*` (Parent `PAR1_CHLD2=1`), cấm dùng `V*2*`/`H*2*` nếu không có Parent cùng `TAG1`.
6. **Cấm để hở tải 1 chân hoặc đâm dây xuyên ký hiệu:** Luôn vẽ dây trước, chèn ký hiệu sau để ACADE tự cắt dây; tải `DO`/cuộn hút phải khép kín về `0VDC` (`CTRL_0VDC_BUWH_0.75`).
7. **Cấm dùng `ezdxf` vẽ Sơ đồ nguyên lý hoặc gõ cứng `BOM`/`Wire List`:** `ezdxf` chỉ dùng cho CAM Busbar DXF (`08_busbar_fabrication`); bảng biểu phải sinh từ `.mdb`. Ngoại lệ duy nhất là khối **PLACEHOLDER** theo Ràng buộc 12.
8. **Cấm bịa kích thước Footprint hoặc để trống `MFG`/`CAT`:** Block Footprint phải tồn tại trong `<project>\Libs_Custom\panel\CUSTOM` (hoặc `Libs\panel\CUSTOM` dùng chung, chỉ đọc) và kích thước trong `verified_footprints_catalog.csv` phải lấy từ datasheet (Fail-Closed).
9. **Cấm bỏ qua `SPARE` / Dự phòng (20–30%):** Mọi tủ PLC bắt buộc chừa tối thiểu 20% kênh `SPARE` kéo sẵn ra cầu đấu dự phòng, và 1–2 nhánh MCB/feeder dự phòng trên Sơ đồ động lực.
10. **Cấm xuất bản nếu Gatekeeper `v3.8` (`acade_electrical_audit`) trả về bất kỳ lỗi nào (`passed = false`) hoặc còn điểm `engineer_review` chưa được kỹ sư xác nhận:** Bắt buộc sửa sạch mọi chỉ số (gồm `standard_mismatches`, `stale_database`, `wire_type_issues`, `part_issues`, `terminal_issues`, `cable_issues`, `panel_issues`) về `0` **và** `dwgs_inspected == dwgs_expected` (số sheet trong `.wdp`) trước khi bàn giao. Gatekeeper không tìm thấy `accoreconsole.exe` hoặc không mở được sheet nào = **FAIL**, không phải "bỏ qua".
11. **Cấm tự định nghĩa lại quy ước dự án:** Định dạng Tag, số dây, vùng Khung tên, Safe Zone, Profile màu tên Layer, mã họ, số trang và tên file **chỉ được lấy từ [standards/acade_standard.json](standards/acade_standard.json)** (hiển thị ở §0). Khác biệt của riêng dự án phải ghi trong `acade_project.json`, kèm lý do và người duyệt. Chạy [scripts/check_conventions.py](scripts/check_conventions.py) (exit `0`) **trước** khi dựng mạch và **trước** Gatekeeper.
12. **Hình học sinh bằng `ezdxf` chỉ là PLACEHOLDER:** Symbol, Footprint, Panel Layout do script sinh ra chỉ được tạo khi chạy với cờ `--placeholder` (`seed_acade_databases.py`, `demo_conveyor_weighing_station.py`) hoặc `allow_placeholder=true` (`acade_sync_panel_footprints`). Block mang thuộc tính ẩn `PLACEHOLDER=1`, chỉ được ghi vào `<project>\Libs_Custom\` (thư mục này đứng **đầu** `+[1]` / `+[3]` của `.wdp`), **cấm** ghi vào `Libs\iec-60617` hay `Libs\panel` gốc của Autodesk. Gatekeeper báo `placeholder_blocks > 0` cho tới khi block được mở bằng `AESYMBUILDER`, kiểm tra, xóa attribute `PLACEHOLDER` và lưu lại.
13. **Cấm ghi vào CSDL dùng chung toàn máy:** Không upsert vào `AeData\Catalogs\default_cat.mdb` / `footprint_lookup.mdb`. Dữ liệu dự án nằm trong **catalog riêng của dự án** `<project>\<tên .wdp>_cat.mdb` và `<project>\<tên .wdp>_footprint_lookup.mdb`; mọi lần ghi phải qua bản sao + backup (`seed_acade_databases.py` đã làm việc này).
14. **Cấm sửa tay Scratch Database `<project>.mdb`:** Đây là CSDL tạm ACADE tự sinh; chỉ đọc (`acade_query_project`, Gatekeeper) hoặc để ACADE tạo lại bằng `acade_run_reports_and_retag`. Khi lưu, ACADE cập nhật bảng thiết bị nhưng **không** cập nhật danh sách đấu dây `WFRM2ALL` (`FILETIME.WSTAMP` thành `???`); chỉ chạy `AEREBUILDDB` **không** tạo được danh sách này.
15. **Cấm thao tác trên bản vẽ không thuộc `.wdp` đang Active:** Mở/tạo sheet qua Project Manager (hoặc `acade_project_init`); file `.dwg` ngoài dự án không có trong Scratch DB nên mọi tag, cross-reference và báo cáo đều sai. Gọi **`acade_active_project`** trước khi vẽ; các tool vẽ và `acade_execute_plan` **từ chối** khi bản vẽ không thuộc project active (so theo đường dẫn đầy đủ). Chỉ dùng `allow_outside_project=true` khi người dùng yêu cầu rõ. Mở một file `.dwg` **không** làm project chứa nó thành active.
16. **Cấm `EXPLODE`/`BURST` mọi block ACADE:** Áp dụng cho symbol, **footprint**, **title block** và `WD_M`. Cấm sửa `WD_M` bằng `ATTEDIT`/`-ATTEDIT` thường; chỉ sửa qua *Drawing Properties*. Sau khi đổi *Project Properties*, cập nhật lại toàn bộ sheet bằng `AEPROJUPDATE` (mục *Drawing Properties* + *Title Block*).
17. **Cấm tự "lùi" sang `ezdxf` khi MCP `autocad-direct` không phản hồi:** Nếu không gọi được tool MCP (AutoCAD chưa chạy, Add-in `Agy.AutoCadBridge` chưa nạp, Named Pipe lỗi), Agent phải **dừng và báo** người dùng, không tự vẽ thay bằng script.

---

## 0. QUY ƯỚC DỰ ÁN — NGUỒN SỰ THẬT DUY NHẤT (PROJECT CONVENTIONS)

**Nguồn duy nhất là [standards/acade_standard.json](standards/acade_standard.json).** Khối dưới đây được **sinh tự động**: không sửa tay; sửa file JSON, tăng `version`, rồi chạy `python scripts/acade_standard.py --write`. MCP, phần bố trí mạch và Gatekeeper đọc file JSON lúc khởi động và **dừng nếu file thiếu hoặc sai**. `check_conventions.py` đối chiếu chuẩn với §0, `.wdp`, catalog, CSV PLC, tài liệu layer, skill `cad-project-naming` và code. Bộ kiểm tra này không đọc được `.dwt`; Gatekeeper kiểm tra `WD_M` trên từng bản vẽ.

- **Dự án mới:** `acade_project_init` tạo `acade_project.json` (ghi phiên bản chuẩn và mã dự án) và `wd_fam.dat` cạnh file `.wdp`. Tool vẽ và Gatekeeper **từ chối** dự án khi cấu hình sai, khác phiên bản chuẩn hoặc lệch chuẩn. Chỉ các khóa trong `overridable` được phép khác.
- **Dự án cũ (không có `acade_project.json`):** chỉ **báo khác biệt**, giữ cách đánh số trang theo thứ tự, **không tự chuyển đổi**. Chỉ chuyển khi người dùng yêu cầu, sau khi xem trước và sao lưu.

```conventions
STANDARD            = ACADE-IEC-A3 1.1.0
TAG_FORMAT          = -%F%N
WIRE_FORMAT         = %S%N
SHEET_NUMBER        = file_prefix
XZONES              = 0,1,2,3,4,5,6,7,8,9
WD_M                = DATUMX=20 DATUMY=287 DISTH=39.5
FRAME_ZONE          = 20,415,5,287
SAFE_ZONE           = 25,405,12,276
TITLEBLOCK_ZONE     = 235,415,5,45
COLOR_PROFILE       = A
WIRE_LAYERS         = PWR_L1_BN_2.5,PWR_L2_BK_2.5,PWR_L3_GY_2.5,PWR_N_BU_2.5,PWR_PE_GNYE_2.5,PWR_STAR_BK_2.5,CTRL_220AC_RD_1.0,CTRL_220AC_WH_1.0,CTRL_24VDC_DBU_0.75,CTRL_0VDC_BUWH_0.75,SIG_PLC_DBU_0.5,SAFE_24VDC_YE_0.75
PHASE_LAYERS        = PWR_L1_BN_2.5,PWR_L2_BK_2.5,PWR_L3_GY_2.5,PWR_N_BU_2.5,PWR_PE_GNYE_2.5
POWER_SIZES_MM2     = 2.5,4,6,10,16
LAYER_LINK          = LINK
LAYER_LOCBOX        = LOCBOX
NEUTRAL_ONLY_COLORS = BU,LBU
FAMILIES            = Q,F,K,S,B,M,T,G,A,U,X,H,Y,W,R
FAMILY_MAP          = KF>K,QA>Q,QB>Q,FA>F,FC>F,SF>S,EA>H,QM>Y,MA>M,-U1>U,-G1>G,-K_SAF1>K,-A2>A,-A3>A
LOCATIONS           = +MAIN_PNL,+DOOR,+FIELD
SPARE_MIN_RATIO     = 0.2
```

| Khóa | Ý nghĩa | Nơi áp dụng |
| :--- | :--- | :--- |
| `TAG_FORMAT = -%F%N` | Tag **không** kèm số trang (`-Q1`, `-K1`, `-M1`). Đã thử trên ACADE 2027: cho `-K1` và `=PLC1+MAIN_PNL-U1`, không thừa dấu `--`. | `.wdp ?[5]`, `WD_M.TAGFMT` của mọi sheet và hai file `.dwt` |
| `WIRE_FORMAT = %S%N` | Số dây = số trang + thứ tự (`0401`). Không dùng `%S.%N`. Tool đánh số dây dừng nếu chuẩn dùng định dạng khác. | `.wdp ?[9]`, `WD_M.WIREFMT` |
| `SHEET_NUMBER = file_prefix` | Số trang là tiền tố **không trùng** của tên file (`04_…` → `04`, trang chèn thêm `06B_…` → `06B`). | `WD_M.SHEET`, khung tên, số dây |
| `FAMILIES`, `FAMILY_MAP` | Mã họ một chữ. ACADE lấy `%F` từ **giá trị mặc định của `TAG1` trong block**; thư viện IEC phần lớn dùng mã hai chữ (`KF`, `QA`, `SF`…), còn một số block riêng lưu cả tag (`-U1`). `wd_fam.dat` đổi các giá trị này mà không sửa thư viện. Trên ACADE 2027, mỗi dòng có dạng `cũ,mới`: dò theo `TAG1` (không theo `FAMILY`), chỉ nhận dấu phẩy, và chỉ có hiệu lực **sau khi kích hoạt lại project**. File cùng tên trong thư mục `Support\User` của ACADE được ưu tiên. Block mới có mã khác: đọc `TAG1` mặc định rồi bổ sung `family_map`. | `wd_fam.dat`, Gatekeeper |
| `WIRE_LAYERS` | Layer dây chuẩn. Tool vẽ dây từ chối layer không khớp mẫu `WIRELAYS`. | Code, CSV PLC, tài liệu layer |
| `LOCATIONS` | Mã vị trí cho phép; dự án có thể bổ sung qua `acade_project.json`. | CSV PLC |
| `TITLEBLOCK_ZONE` | Vùng Khung tên `X[235..415] Y[5..45]` (Paper Space A3). | Gatekeeper `TITLEBLOCK_ZONE`, guard MCP |
| `SAFE_ZONE` | Linh kiện/chữ trong Model Space: `X[25..405] Y[12..276]`. | guard MCP `acade_insert_schematic_symbol` |
| `COLOR_PROFILE = A` | IEC 60445 (`L1 BN`, `L2 BK`, `L3 GY`, `N BU`). Profile B (TCVN) chỉ dùng khi hợp đồng yêu cầu, và đổi đồng bộ Layer dây pha + `PNL_BUSBAR_*`. | [references/cad-layers-and-colors.md](references/cad-layers-and-colors.md) |
| `NEUTRAL_ONLY_COLORS` | `BU`/`LBU` chỉ dành cho dây `N` (IEC 60204-1 §13.2.3). Điều khiển/tín hiệu DC dùng `DBU`. | Layer `SIG_*`, `CTRL_*` |
| `SPARE_MIN_RATIO` | Mỗi module PLC: số dòng `SPARE` / tổng dòng ≥ 20 %. | `plc_io_import_template.csv` |

### Phụ thuộc bắt buộc (Dependencies)

| Thành phần | Phiên bản / Vị trí | Cách cấu hình |
| :--- | :--- | :--- |
| AutoCAD Electrical | 2027 (đã thử); các bản 2024+ cùng API `c:wd_*` | `accoreconsole.exe` tự dò trong `Program Files\Autodesk\AutoCAD 20xx`, ghi đè bằng `ACCORE_PATH` |
| MCP `autocad-direct` | `mcp_servers/autocad_mcp_server.py` **+ `mcp_servers/acade_layout.py`** (phải triển khai cùng nhau **và cùng với Skill**: server cần `standards/acade_standard.json`, `scripts/acade_standard.py`, `scripts/design_checks.py`, `scripts/select_devices.py`, `scripts/acade_circuits.py`, `scripts/acade_db.py`, `scripts/acade_build.py` và `circuits/*.json`) | Tự tìm Skill tại `../skills/autocad-electrical`; ghi đè bằng `ACADE_SKILL_ROOT`. Đặt `ACADE_MCP_PROFILE=electrical` khi làm sơ đồ điện: ẩn `autocad_draw_entities` và `autocad_reload_file`, đồng thời giới hạn `autocad_run_command`. Xuất lại JSON schema cho client: `python autocad_mcp_server.py --dump-schemas <thư mục>` (xuất theo profile đang đặt). Test: `python -m unittest discover -s mcp_servers/tests` |
| Add-in `Agy.AutoCadBridge` | `addins/autocad/` (.NET 10, Named Pipe chỉ cho tài khoản Windows hiện tại, từ chối kết nối qua mạng) | Build + cài bundle Autoloader: `powershell -ExecutionPolicy Bypass -File addins\autocad\build_bundle.ps1 -Install` (đóng AutoCAD trước) |
| Python | 3.10+; `ezdxf` chỉ cần cho busbar CAM và chế độ `--placeholder` | — |

---

## 🧭 Tài liệu Chuyên sâu theo Nhiệm vụ (References)

Khi thực hiện thiết kế, tính toán hoặc kiểm tra từng loại tủ điện cụ thể, **đọc thêm tài liệu tương ứng** dưới đây:

| Khi làm việc với... | Đọc tài liệu tham khảo |
| :--- | :--- |
| **Tính dòng, chọn ACB/MCCB/MCB, cáp điện, Busbar, tụ bù, khởi động động cơ** | [references/electrical-calculations.md](references/electrical-calculations.md) |
| **Tính kích thước vỏ tủ, tấm lắp, Busbar đồng, CT, Sứ đỡ, tản nhiệt, Mica IP2X** | [references/panel-sizing-and-busbar.md](references/panel-sizing-and-busbar.md) |
| **Gia công Kim loại tấm (`K-Factor`, `Corner Relief`, `Door Gap`) & Kết cấu Hàn (`ISO 2553`, `ISO 273`)** | [references/sheet-metal-and-weldment-dfm.md](references/sheet-metal-and-weldment-dfm.md) |
| **Quy chuẩn Đồ họa CAD (Layer, Màu sắc Line, Nét in `.ctb`, Cỡ chữ)** | [references/cad-layers-and-colors.md](references/cad-layers-and-colors.md) |
| **Quy chuẩn 12 Bảng Chú thích, Danh mục & Lệnh Xuất Báo cáo Tự động (`Put on Drawing`)** | [references/legends-and-schedules.md](references/legends-and-schedules.md) |
| **Quản lý Vòng đời Dự án (`.dwt`/ECO/Retag), CSDL (`Catalog`/`Pin List`), Đồng bộ PLC 2 chiều (TIA Portal) & Liên kết 3D Inventor** | [references/project-lifecycle-plc-and-3d-sync.md](references/project-lifecycle-plc-and-3d-sync.md) |
| **Khai thác Block Chính hãng, `FLATSHOT` từ `.stp` sang 2D & Ánh xạ `footprint_lookup.mdb`** | [references/manufacturer-blocks-and-flatshot.md](references/manufacturer-blocks-and-flatshot.md) |
| **Cấu trúc Bộ hồ sơ hoàn chỉnh & Checklist Nghiệm thu xuất xưởng (FAT)** | [references/deliverables-and-fat.md](references/deliverables-and-fat.md) |
| **Tủ phân phối tổng (MSB), Tủ nhánh (DB/SDB), Tủ tổng hợp** | [references/power-distribution-panels.md](references/power-distribution-panels.md) |
| **Tủ điều khiển trung tâm & động cơ (MCC/PLC), Tủ chiếu sáng (LP)** | [references/control-and-lighting-panels.md](references/control-and-lighting-panels.md) |
| **Tủ chuyển nguồn tự động (ATS), Tủ tụ bù (PFC)** | [references/ats-and-pfc-panels.md](references/ats-and-pfc-panels.md) |
| **Tủ phòng cháy chữa cháy (PCCC / Fire Pump)** | [references/fire-fighting-pccc-panels.md](references/fire-fighting-pccc-panels.md) |
| **Tên lệnh `AE*` đã xác minh với Autodesk Help (bắt buộc tra trước khi viết lệnh vào tài liệu/script)** | [references/acade-command-reference.md](references/acade-command-reference.md) |

---

## 1. Cấu trúc Dự án, Tham chiếu Vị trí & Quản lý Trang (Project Manager)

1. **Nguyên tắc `1 Sheet = 1 File .dwg` & Dự án Mẫu (`Copy Project`)**: Quản lý tập trung qua file `.wdp` trong **Project Manager**; khởi tạo dự án mới bằng **`Copy Project` (`AECOPYPROJECT`)** từ dự án mẫu chuẩn và bản vẽ mẫu `.dwt` theo [references/project-lifecycle-plc-and-3d-sync.md](references/project-lifecycle-plc-and-3d-sync.md).
2. **Đặt tên file `.dwg` chuẩn ASCII (đồng bộ 100% với danh mục hồ sơ & `cad-project-naming`):** Không gắn hậu tố `_R00` lên file đang làm việc; **bắt buộc** dùng `[SheetNo]_[ProjectCode]-EL-[DocType]-[Description].dwg` (VD: `07_BW500-EL-LAY-MainControlPanel.dwg`) trong `F:\Projects\CAD\AutoCAD-Electrical\[ProjectFolder]`. `ProjectCode` phải hỏi người dùng. Không di chuyển, đổi tên hay xóa dự án cũ khi chưa được yêu cầu. Chỉ gắn `_R[XX]` lên bản phát hành tĩnh trong `03_Issued_PDF/`.
3. **Hệ thống Tham chiếu Vị trí (`X-Zones` chuẩn IEC) & Quản lý Thay đổi (`ECO / Mark-Verify / Retag`)**:
   - Trong *Drawing Properties → Drawing Format*, chọn **X-Zones** (chia cột `0..9` hoặc `1..8` theo chiều ngang chuẩn IEC) để **Cross-Reference** hiển thị chuẩn `/Trang.Cột` (VD: `/04.3`).
   - Khi thay đổi thiết kế hoặc thêm/xóa trang, bắt buộc tuân thủ quy trình **`Mark/Verify DWGs` → `Project-wide Update/Retag` (`AEPROJUPDATE`) → `Title Block Update` (`AEUPDATETITLEBLOCK`)** theo [references/project-lifecycle-plc-and-3d-sync.md](references/project-lifecycle-plc-and-3d-sync.md).

---

## 2. Tiêu chuẩn Thư viện & Icon Menu (IEC 60617)

1. **Thống nhất chuẩn ký hiệu**: Dùng duy nhất **1 hệ tiêu chuẩn** cho toàn dự án (mặc định **IEC-60617** hoặc **IEC** theo chiều dọc). Cấm trộn lẫn JIC và IEC.
2. **Tuân thủ Block từ Icon Menu, API `c:wd_*` & Cấm Tuyệt đối Giả lập bằng `ezdxf`:**
   - 100% thiết bị sơ đồ nguyên lý phải chèn từ thư viện thật **`Libs\iec-60617\*.dwg`** qua **Icon Menu** (`AECOMPONENT`) hoặc API AutoLISP **`(c:wd_insym2)`** (`acade_insert_schematic_symbol`). **Cấm `EXPLODE`** block thiết bị và **cấm tuyệt đối** dùng `ezdxf` / `autocad_draw_entities` vẽ hình chữ nhật giả lập (`ACADE_DEV_*`), vẽ `CIRCLE` trần làm Motor/Đèn/Cầu đấu, hoặc gộp 2 thiết bị (`-Q2` & `-K1`) vào chung 1 block (`1 Thiết bị = 1 Tag` chuẩn IEC 81346).
   - **Tự động hóa dựng mạch & sửa hàng loạt:** Sử dụng **`Circuit Builder` (`AECIRCBUILDER`)**, **5 cụm mạch mẫu `User Circuits`** (`DOL`, `Y-Δ`, `VFD`, `24VDC PELV`, `Safety 3SK1`), **`Copy Circuit` (`AECOPYCIRCUIT`)**, **`Scoot` (`AESCOOT`)**, **`Swap/Update Block` (`AESWAPBLOCK`)** và chu trình **`Export / Update from Spreadsheet` (*Export to Spreadsheet* / `AEIMPORTSS`)** theo [references/project-lifecycle-plc-and-3d-sync.md](references/project-lifecycle-plc-and-3d-sync.md).
   - Liên kết chặt chẽ cặp **Parent (`TAG1`) ↔ Child (`TAG2`)** giữa cuộn dây và tiếp điểm phụ; kiểm tra số lượng tiếp điểm thực tế qua `_PINLIST` và hiển thị tự động bảng **`Graphical Cross-Reference`** (`AEXREF`) ngay dưới cuộn dây (cấm kẻ bảng Cross-Ref giả bằng `TEXT` cứng).
   - **Tách bạch Mạch Động lực (3P), Mạch Điều khiển (`Parent/Child` — Ký tự thứ 4 `1` vs `2`) & Cấm mượn Cuộn Rơ-le `VCR1`/`HCR1` sai họ thiết bị:**
     - **Ký tự thứ 4 của tên Block ACADE quyết định `Parent` (`1` -> `TAG1`) hay `Child` (`2` -> `TAG2`):** Cấm tuyệt đối truyền `TAG1` vào block `Child` (VD: cấm dùng `VMS2NA13F` cho MPCB chính vì ký tự thứ 4 là `2`; bắt buộc dùng `Parent` như `VCB11Q13` hoặc `VMS1NA21F`).
     - **Cấm tuyệt đối dùng cuộn rơ-le `VCR1`/`HCR1` để giả làm Biến tần (`-U*`), Bộ nguồn (`-G*`) hoặc PLC/Switch/HMI (`-A*`):** Bắt buộc dùng symbol chuyên dụng đúng họ IEC 60617 đã biên dịch sẵn trong `Libs\iec-60617\`: **`VU1_VFD_3P`** cho Biến tần (`-U*`), **`VG1_PSU_24V`** cho Bộ nguồn 24VDC (`-G*`), **`VA4_NET_BOX`** cho Switch PROFINET / HMI (`-A*`), **`VA1_WEIGH_TRANS`** cho bộ cân Load cell, và **`HP1W--L` / `HP1WA-D`** cho PLC I/O.
     - **Tách bạch Mạch Động lực Đa cực (`2P / 3P / 4P` — Cắt đủ mọi dây pha!) & Mạch Điều khiển (`Parent/Child`):**
       - **Cấm tuyệt đối vẽ MPCB/MCCB/MCB/Cầu chì/Contactor 3 pha chỉ gắn vào 1 dây pha `L1` rồi để `L2, L3` nối thẳng tắt từ lưới xuống động cơ!** Khi dùng `acade_insert_schematic_symbol`, bắt buộc truyền **`poles=3, pole_spacing=10.0`** cho thiết bị 3 pha (`VCB11Q13` -> tự ghép 3 cực `VCB11Q13 + 2×VCB21Q13` kèm nét đứt cơ khí `LINK` cắt đứt cả 3 dây `L1, L2, L3`; `VCR21` -> tự ghép 3 cực động lực; `VFU1` -> tự ghép `VFU1 + 2×VFU2`), và **`poles=2`** cho MCB 2P bảo vệ nguồn `L+N` (`-Q3`). Khuyến nghị ưu tiên gọi **`acade_insert_verified_circuit`** (`BUS_3PH_N_PE`, `DOL_3P`, `VFD_3P`, `PSU_24VDC_PELV`) để dựng mạch chuẩn không thể sai nguyên lý.
       - **Đấu nối đúng chân Động cơ 3 pha (`VMO13`) & Nguồn `24VDC PELV` (`VG1_PSU_24V`):**
         - `VMO13` có 3 chân pha ở phía trên (`(-6.4, +3.9)`, `(0, +7.5)`, `(+6.4, +3.9)`) và **chân thứ 4 ở đáy `(0, -7.5)` (`X8TERM04`) là chân tiếp địa vỏ `PE`!** Cấm tuyệt đối đặt cầu đấu hay đấu dây `PE` chạm vào đường dây pha `L3`!
         - **Động cơ 6 đầu dây cho Sao–Tam giác (`VMO1_YD6`, chưa có trong thư viện — dựng bằng `AESYMBUILDER` vào `<project>\Libs_Custom\iec-60617`):** ký hiệu đầu dây theo IEC 60034-8. Hàng trên `U1` / `V1` / `W1` = `X2TERM01..03` tại `(-10, +7.5)`, `(0, +7.5)`, `(+10, +7.5)`; hàng dưới `W2` / `U2` / `V2` = `X8TERM04..06` tại `(-10, -7.5)`, `(0, -7.5)`, `(+10, -7.5)`; `PE` = `X1TERM07` tại `(+14, 0)`. Đấu Tam giác: `U1–W2`, `V1–U2`, `W1–V2` (qua `-K*D`); điểm Sao: nối tắt `U2–V2–W2` (qua `-K*S`). Có block này rồi mới viết lại phần nối dây của `STAR_DELTA_3P` và bỏ khóa trong MCP.
         - Bộ nguồn `24VDC` (`VG1_PSU_24V`) bắt buộc nhận `L1 + N` qua `MCB 2P` ở chân trên (`L1, N`) + `PE`, và xuất `+24VDC` / `0VDC` cách ly hoàn toàn ở chân dưới, kèm cầu nối đất bảo vệ **`0VDC -> PE` (`Grounded PELV` theo IEC 60204-1)**. **Cấm tuyệt đối kéo thẳng dây Trung tính xoay chiều `N (PWR_N_*)` sang làm dây `0VDC (CTRL_0VDC_*)`!**

---

## 3. Quy chuẩn Đặt tên & Phân cấp Vị trí Thiết bị (Cấu trúc IEC 81346 `=INST +LOC -TAG`, mã chữ cái kiểu IEC 61346 legacy)

1. **Tag Format (`-TAG`):** Theo `§0 TAG_FORMAT` (`-%F%N`, VD: `-Q1`, `-K1`), cấu hình trong *Project Properties → Components* (`.wdp ?[5]`). Ký tự `:` và khoảng trắng bị cấm trong Tag.
2. **Mã chữ cái:** Bảng dưới đây là **mã 1 chữ kiểu IEC 61346-2 (2000) / DIN 40719 (legacy)**, là chuẩn của Skill. Thư viện IEC của ACADE phần lớn dùng mã 2 chữ; `wd_fam.dat` của dự án đổi chúng thành mã 1 chữ (`§0 FAMILY_MAP`). Đây **không phải** mã 2 chữ của IEC 81346-2:2019 (`QA`, `FC`, `KF`, `MA`, `SF`, `BG`, `PF`, `TA`, `XD`). Chỉ chuyển sang IEC 81346-2:2019 khi hợp đồng yêu cầu, và chuyển **toàn bộ** dự án (cấu hình `%F` 2 ký tự). Cấm trộn mã kiểu GB (`-KA1`, `-SQ1`) với mã IEC; các ví dụ cũ dùng `-SQ1` cần đổi sang `-B1` (cảm biến) khi tạo dự án mới.
3. **Mã lắp đặt (`=INST`) & Mã vị trí (`+LOC`):** Bắt buộc gắn thuộc tính `LOC` cho mọi thiết bị để ACADE tự động phân tách dây đi qua Cầu đấu (`-X`) và tự động lọc thiết bị hiện trường khỏi Panel Layout Footprint:
   - `+MAIN_PNL`: Thiết bị lắp trên tấm lắp bên trong tủ.
   - `+DOOR`: Thiết bị gắn trên mặt cánh tủ (HMI, nút nhấn, đèn báo, đồng hồ).
   - `+FIELD`: Thiết bị ngoài hiện trường (Motor, Cảm biến, Van điện từ, Công tắc hành trình).

| Tiền tố (`FAMILY`) | Nhóm thiết bị | Ví dụ |
| :--- | :--- | :--- |
| **`Q`** | Thiết bị đóng cắt mạch động lực | MCB, MCCB, ACB, Dao cách ly (`-Q1`) |
| **`F`** | Thiết bị bảo vệ | Cầu chì, Rơ-le nhiệt, SPD (`-F1`) |
| **`K`** | Rơ-le, Contactor | Contactor, Rơ-le trung gian, Timer (`-K1`, `-K2`) |
| **`S`** | Chuyển mạch điều khiển bằng tay | Nút nhấn, Công tắc xoay, E-Stop (`-S1`) |
| **`B`** | Cảm biến | Cảm biến tiệm cận, hành trình, áp suất (`-B1`) |
| **`M`** | Động cơ điện | Motor 3 pha, Servo motor, Quạt làm mát (`-M1`) |
| **`T` / `G`** | Biến áp / Bộ nguồn | Biến áp cách ly (`-T1`), Nguồn 24VDC (`-G1`) |
| **`A` / `U`** | Cụm điều khiển / Biến đổi | PLC, Module I/O, Biến tần VFD, HMI (`-A1`, `-U1`) |
| **`X`** | Cầu đấu dây / Ổ cắm | Terminal Strip (`-X1`, `-X2`) |
| **`H`** | Thiết bị báo hiệu | Đèn báo, Còi báo (`-H1`) |
| **`Y`** | Cơ cấu chấp hành điện từ | Van điện từ (Solenoid Valve), Phanh từ (`-Y1`) |

---

## 4. Quy chuẩn Vẽ dây, Cáp nhiều lõi, Tín hiệu Xuyên trang & PLC I/O

1. **Lệnh Wire (`AEWIRE` / `c:wd_wire_quik`) & Đăng ký Wire Type (`AEWIRETYPE`)**: Bắt buộc vẽ dây qua lệnh/API dây của ACADE trên Layer đã khai báo trong `WD_M` (`WIRELAYS=PWR_*,CTRL_*,SIG_*,SAFE_*`, đủ **`Color`** + **`Size`**, VD: `PWR_L1_BN_2.5`, `CTRL_24VDC_DBU_0.75` — tên Layer dây pha theo `§0 PHASE_LAYERS`; dây `PE` vẽ nét liền `CONTINUOUS`) theo [references/cad-layers-and-colors.md](references/cad-layers-and-colors.md). **Cấm dùng `LINE`/`LWPOLYLINE` thường, và cấm vẽ dây đâm xuyên thủng qua cầu chì/thiết bị mà không ngắt tại chân `X?TERM??` (`Break Wire` / `c:wd_trimwire`).**
2. **Định dạng Đánh số dây (`AEWIRENO` / Block `WD_WN*`) & Điểm nối nhánh (`WD_DOT`)**:
   - Đánh số dây tự động bằng lệnh **`AEWIRENO`** (sinh block `WD_WN*`, **cấm gõ số dây bằng `TEXT` tĩnh**) theo `§0 WIRE_FORMAT` (`%S%N`, VD: `0401`, `0402`).
   - Dùng **Fixed Wire Numbers** cho các thanh nguồn chung xuyên trang (`L1`, `L2`, `L3`, `N`, `PE`, `+24VDC`, `0VDC`, `L_220VAC`, `N_220VAC`). Mọi ngã ba đấu nối bắt buộc chèn block **`WD_DOT`** hoặc **Angled Tee**.
3. **Cáp nhiều lõi & Giáp chống nhiễu (`Cable Markers` – `AECABLEMARKER` & `AESHIELD`)**:
   - Gắn Cable Marker (`-W1`, `-W2`) cho cáp động lực và cáp điều khiển đi từ cầu đấu tủ ra thiết bị ngoài hiện trường (`+FIELD`) để xuất **Cable From/To Report**.
   - Dùng ký hiệu **Shield (`AESHIELD`)** cho cáp bọc giáp; tuân thủ nghiêm ngặt quy tắc **nối đất giáp 2 đầu $360^\circ$ cho cáp động cơ VFD** vs **nối đất giáp 1 đầu duy nhất tại tủ cho cáp Analog `4–20mA` / Load cell / RS-485** (tránh Ground Loop) theo [references/control-and-lighting-panels.md](references/control-and-lighting-panels.md).
4. **Liên kết xuyên trang**: Bắt buộc chèn cặp **Source Arrow (`HA1S1` / `AESOURCE`)** và **Destination Arrow (`HA1D3` / `AEDESTINATION`)** khớp `SIGCODE` (cấm vẽ thanh nguồn cụt 2 đầu chỉ ghi `TEXT`).
5. **PLC I/O, Tín hiệu Tinh xảo (Load cell, Encoder, 4–20mA) & Mạng Truyền thông (`PROFINET`, `Modbus RTU`)**:
   - Với S7-1500: `Slot 0` = PS, `Slot 1` = CPU, module I/O bắt đầu từ **`Slot 2`**; mã module phải tồn tại trong **`ace_plc.mdb`** (nạp trước bằng [scripts/seed_acade_databases.py](scripts/seed_acade_databases.py)). Mạch dừng khẩn `E-STOP` 2 kênh qua **Safety Relay** hoặc module **F-DI (`PROFIsafe` dùng nguồn xung kiểm tra `VS0/VS1`)** theo [templates/plc_io_import_template.csv](templates/plc_io_import_template.csv).
   - Trong file CSV của **`Spreadsheet to PLC I/O Utility`** (`AESS2PLC` / `acade_build_plc_from_csv`), vì các nhánh dây PLC I/O nằm ngang (`Horizontal Rungs`), linh kiện ngoại vi trên nhánh ngang dùng họ **`H*` ngang** (`HPB11`, `HSW11`, `HSW12`, `HPX1`, `HCR1`, `HLT1A`, `HSV1`; công cụ MCP tự động ánh xạ `V* -> H*`), bắt buộc đi qua cầu đấu trung gian `ht0001` (`-X2`/`-X3`) và **khép kín mạch 100% về thanh nguồn chung bên trái** (`+24VDC` cho ngõ vào `DI`, **`0VDC` `CTRL_0VDC_BUWH_0.75` kèm mũi tên `HA1D3`** cho ngõ ra `DO` nuôi tải 2 đầu dây) — **tuyệt đối không để hở 1 chân tải hoặc điền tên giả `PLC_DI_16` vào cột `BLOCK`**. Tiếp điểm phụ của thiết bị đã có Parent (VD: rơ-le an toàn `-K_SAF1` = `VK1_SAFE`) dùng block **Child** (`VCR21`, `VPB22`; ký tự thứ 4 = `2`) và được gán vào `TAG2`. Kênh dự phòng ghi `TAG = SPARE`, để trống `BLOCK` (MCP tự kéo ra cầu đấu dự phòng); mỗi module phải đạt `§0 SPARE_MIN_RATIO`.
   - Thiết kế mạch Analog `4–20mA` (2-wire/4-wire), Load cell (6 dây có `SENSE+/S-`), Encoder vi sai và mạng `PROFINET` / `Modbus RTU RS-485` (Daisy-chain, điện trở đầu cuối `120 Ω` ở 2 đầu mút) theo [references/control-and-lighting-panels.md](references/control-and-lighting-panels.md).
   - Đồng bộ 2 chiều qua bảng `I/O Assignment` dùng chung (`AESS2PLC` / `acade_build_plc_from_csv`) theo [references/project-lifecycle-plc-and-3d-sync.md](references/project-lifecycle-plc-and-3d-sync.md).

---

## 5. Xử lý Thiết bị Ngoài Thư viện (`Custom Symbols`, `X?TERM??` & `ASSYCODE`)

**Cấm tuyệt đối** vẽ chay bằng `LINE`/`RECTANGLE`/`TEXT` thường. Chọn 1 trong 3 cách chuẩn:
1. **`PLC Parametric` / `Black Box` (`AEPLCDB`)**: Nhanh nhất cho Biến tần, Servo, Nguồn, Đồng hồ nhiệt, Bộ cân Load cell.
2. **`Symbol Builder` (`AESYMBUILDER` – Chuẩn Chân đấu nối `X?TERM??` & Tên file IEC)**:
   - Gắn đủ Attributes bắt buộc (`TAG1`/`TAG2`, `DESC1-3`, `MFG`, `CAT`, `FAMILY`) và các chân hiển thị số cực `TERM01`, `TERM02`...
   - **Bắt buộc gán đúng hướng điểm bắt dây (`Wire Connection Direction` – `X?TERM??`)** để khi chèn symbol vào dây `AEWIRE`, phần mềm tự động cắt dây và bắt đúng hướng:
     - `X1TERMxx`: Dây đi vào từ **Bên Phải (`0°`)**
     - `X2TERMxx`: Dây đi vào từ **Phía Trên (`90°`)**
     - `X4TERMxx`: Dây đi vào từ **Bên Trái (`180°`)**
     - `X8TERMxx`: Dây đi vào từ **Phía Dưới (`270°`)**
   - Đặt tên file block theo quy ước chuẩn ACADE: `[V(Dọc)/H(Ngang)] + [FAMILY 1–2 ký tự] + [1(Parent)/2(Child)] + _<mo_ta>.dwg` (VD: `VK1_SAFETY_RELAY_3SK1.dwg`, `VQ1_MPCB_3RV2.dwg`) và đưa vào menu qua `AEMENUWIZ`.
3. **Thư viện hãng & Phụ kiện Ghép (`Manufacturer Content` & `ASSYCODE` / `Multiple Catalog`)**:
   - Ưu tiên dùng gói **Manufacturer Content** (`Libs\panel\...`) hoặc tải `.dwg`/`.dxf`/`.stp` từ cổng chính hãng (**Siemens SiePortal**, **Schneider**, **ABB**, **Rittal**, **Phoenix Contact**, **TraceParts**); chuẩn hóa qua `OVERKILL` + `AESYMBUILDER` + `footprint_lookup.mdb` theo [references/manufacturer-blocks-and-flatshot.md](references/manufacturer-blocks-and-flatshot.md).
   - Dùng `ASSYCODE` hoặc `Multiple Catalog` để gán các phụ kiện ghép kèm (tiếp điểm phụ, đế rơ-le, bộ dập xung) vào thiết bị chính theo [references/project-lifecycle-plc-and-3d-sync.md](references/project-lifecycle-plc-and-3d-sync.md).

---

## 6. Cầu đấu, Panel Layout, Tích hợp 3D Inventor, Gia công Busbar & Xuất PDF

1. **Cầu đấu (`AETSE`)**: Chèn cầu đấu bằng block chuẩn **`HT0*` (không đổi số dây)** hoặc **`HT1*` / `VT1*` (cầu chì/dao cách ly có đổi số dây)** với thuộc tính `TAGSTRIP` + `TERM01` (**cấm vẽ vòng tròn `CIRCLE` + `TEXT` giả cầu đấu**); quản lý trong **Terminal Strip Editor** (`AETSE`), gộp tầng `Associate Terminals`, thiết lập Jumper/End Clamp và xuất **Terminal Plan** (`AESCHEMATICREPORT` → *Terminal Plan*) và bảng cầu đấu dạng Table (`AETSEGENERATOR`).
2. **Panel Layout (`AEFOOTPRINTSCH`), Liên kết Schematic List, Liên kết 3D Inventor & Gia công Busbar**:
   - **Đồng bộ bắt buộc từ `Schematic List` (`AEFOOTPRINTSCH` / `acade_sync_panel_footprints`):** Mọi thiết bị có `LOC = +MAIN_PNL` và `+DOOR` trong Scratch Database `.mdb` của dự án phải được chèn Footprint 1:1 lên trang `07_[ProjectCode]-EL-LAY-PanelLayout.dwg` qua ánh xạ `footprint_lookup.mdb` (mang thuộc tính `P_TAG1` liên kết trực tiếp với `TAG1` sơ đồ nguyên lý) và gắn **`AEBALLOON`** động (đảm bảo `Schematic vs Panel Discrepancy = 0`).
   - **Không vẽ hình chữ nhật trống rỗng đại khái làm Footprint thiết bị:** Bắt buộc lấy block/model thật `1:1 mm` của hãng theo [references/manufacturer-blocks-and-flatshot.md](references/manufacturer-blocks-and-flatshot.md):
     - **Dự án vẽ 2D trên ACADE:** Dùng `.dwg`/`.dxf` hãng (`Libs\panel\...` hoặc làm sạch bằng `OVERKILL`/`PURGE`) hoặc **`IMPORT` file `.stp`/`.step` → `FLATSHOT` (tắt nét khuất) → xóa khối 3D gốc → `OVERKILL` → `AESYMBUILDER` (*Panel Footprint*) → ánh xạ `footprint_lookup.mdb`**.
     - **Dự án hỗ trợ kiểm tra va chạm 3D (`Scene3D`):** Dùng kích thước thật từ `verified_footprints_catalog.csv` / `.step` để kiểm tra `3D Z-Clearance` và `AABB Clash`, nhưng bản vẽ `.dwg` phát hành vẫn phải chèn block Panel Footprint mang `P_TAG1`/`MFG`/`CAT` cho ACADE quản lý BOM.
   - **Quy chuẩn Bắt buộc Tách biệt `Model Space` vs `Paper Space Layout (ISO_A3)` cho TOÀN BỘ Bản vẽ (`01..09` — Cấm đặt Khung tên trong Model Space!):**
     - **Model Space (`1:1 mm` sạch tuyệt đối):** Trên **tất cả mọi bản vẽ** (kể cả Sơ đồ nguyên lý `01..06`, `09` lẫn Panel Layout `07` và Busbar `08`), `Model Space` **chỉ chứa mạch điện / hình học thiết kế tỷ lệ thật `1:1 mm`** (`$INSUNITS = 4`) cùng duy nhất block cấu hình ẩn **`WD_M`** (`DATUMX=20, DATUMY=287, DISTH=39.5`). **TUYỆT ĐỐI CẤM vẽ Khung viền A3 hoặc chèn Khung tên `TITLE_BLOCK_A3_BILINGUAL` vào `Model Space`!**
     - **Paper Space (`Layout ISO_A3`, `420 × 297 mm`, `$TILEMODE = 0`):** **100% Khung viền ISO 5457 (`20 mm` lề trái, `5 mm` 3 lề còn lại), Thanh chia cột `X-Zones (0..9)`, Bảng biểu và Khung tên `TITLE_BLOCK_A3_BILINGUAL` (`WD_TB`) phải đặt trong tab `Layout ISO_A3`**, đi kèm cửa sổ **`VIEWPORT` đã khóa cứng (`Display Locked = ON`)**:
       - **Trang Sơ đồ nguyên lý, SLD, PLC I/O & Terminal (`01..06`, `09` — [templates/TEMPLATE_IEC_A3.dwt](templates/TEMPLATE_IEC_A3.dwt)):** `VIEWPORT` khóa cứng tỷ lệ **`1:1`** khớp tọa độ `(20..415, 5..287)` giữa Paper Space và Model Space (vừa giữ nguyên chuẩn Layout chuyên nghiệp, vừa khớp chính xác tuyệt đối 100% cột tham chiếu `/Trang.Cột` với `WD_M`!). Mọi linh kiện và chữ trong Model Space bắt buộc nằm gọn trong **Safe Zone `X ∈ [25..405]`, `Y ∈ [12..276]`** (và tránh vùng Khung tên `§0 TITLEBLOCK_ZONE` `[235..415, 5..45]`).
       - **Trang Bố trí Mặt tủ & Gia công Thanh cái (`07_[ProjectCode]-EL-LAY-PanelLayout`, `08_busbar_fabrication` — [templates/TEMPLATE_PANEL_LAYOUT_A3.dwt](templates/TEMPLATE_PANEL_LAYOUT_A3.dwt)):** `Model Space` dựng hình học cơ khí `1:1 mm` kèm thực thể **`DIMENSION` gốc AutoCAD** (`dimlfac = 1.0`, cấm vẽ tay `LINE` + `TEXT`); `Layout ISO_A3` chứa Khung tên và `VIEWPORT` khóa đúng tỷ lệ chuẩn ISO 5455 (`1:10`, `1:20`, `1:2.5`).
   - **Ký hiệu Đánh dấu Chuẩn Quốc tế (ISO 128 / ISO 6433 / ISO 5456-2):** Balloon dùng `ACI 7` kèm **chấm tròn đặc (`•`)** hoặc **mũi tên (`→`)**; hình cắt (`A-A`, `B-B`) có **Cutting Plane Line + mũi tên hướng nhìn**; chi tiết trích (`DETAIL A..D`) có **vòng tròn khoanh vùng**; Khung tên có **biểu tượng Góc chiếu (`ISO 5456-2`)**.
   - **Quy chuẩn Thực chiến Tủ điều khiển & Tấm lắp (`panel-sizing-and-busbar.md`):**
     - **Đủ mạch `3P+N+PE`, Cầu chì báo pha 3P (`-F1`, `2A`) & MCB 2P (`-Q3` cấp nguồn 230VAC cho bộ nguồn 24VDC/quạt):** Không bỏ quên dây `N` hoặc đấu đèn báo pha không qua cầu chì.
     - **Tủ nhỏ ($\le 63\text{A}–100\text{A}$) dùng Cầu đấu động lực / Domino (`-X0: L1, L2, L3, N, PE`) + 1 thanh đồng `PE` nhỏ:** Không lắp hệ thanh cái đồng 3 pha + sứ đỡ cồng kềnh cho tủ điều khiển nhỏ.
     - **Tách biệt Thiết bị Gài Ray (`DIN Rail TS35`) vs Thiết bị Bắt Vít vào Tấm lắp (`Base-Mounted`):** Không vẽ thanh DIN Rail `TS35` chạy xuyên dưới đáy MCCB khối, Biến tần VFD hay PLC S7-1500 (dùng ray nhôm S7-1500 riêng).
     - **Máng cáp nhựa (`Wire Duct`) ghép chữ T sát mép (`Butt-Joint`):** Máng ngang cắt dừng ở mép trong máng dọc.
   - **Liên kết Cơ–Điện 3D (`Autodesk Inventor Electromechanical Link` - `.emx`):** Khi dự án kết nối Inventor, khởi tạo file `.emx` thật bằng lệnh **`AEINVLINKSETUP`** của ACADE nối `.wdp` ↔ `.iam` (`RefDes ↔ TAG`, `Harness Pin ↔ TERMxx`). **Cấm tuyệt đối tự chế thẻ XML `.emx` giả lập bằng Python `ElementTree`.**
   - **Giới hạn đúng vai trò của `ezdxf` ([scripts/generate_busbar_dxf.py](scripts/generate_busbar_dxf.py)):** Chỉ dùng `ezdxf` cho **bản vẽ gia công cơ khí thanh cái 2D CAM (`08_busbar_fabrication`)** (tính `Bend Allowance` + lỗ `DIN 43673`), **tuyệt đối không bao giờ dùng `ezdxf` để dựng Sơ đồ nguyên lý (`01..06`, `09`) hay gõ cứng bảng `BOM` / `Wire List` / `Cross-Ref`.**
3. **Tự động hóa Native ACADE qua MCP `autocad-direct` (`v3.3.0` — Named Pipe → In-Process `.NET 10` Add-in `Agy.AutoCadBridge` + `c:wd_*` AutoLISP API), Chống lỗi Font `?` Tiếng Việt & Xuất PDF**:
   - **Khởi tạo & Dựng mạch 100% Native Database (`.wdp` + `.dwg` + Scratch `.mdb`):**
     - Mọi bản vẽ điện quản lý bằng định dạng **`.dwg`** nằm trong file dự án **`.wdp`** (copy từ [templates/TEMPLATE_IEC_A3.dwt](templates/TEMPLATE_IEC_A3.dwt) đã nhúng sẵn `WD_M` và `TITLE_BLOCK_A3_BILINGUAL`).
     - Sử dụng trực tiếp bộ tool chuyên biệt của MCP **`autocad-direct`** gọi thẳng AutoLISP API gốc của AutoCAD Electrical (nạp qua `wdload.lsp` → `(c:wd_load)`):
       0000. **`acade_active_project`** (gọi **đầu tiên** trong mọi phiên vẽ): trả về `active_wdp`, `active_drawing`, `drawing_in_project`, `sheet_count`, `project_standard` (`configured`/`legacy`/`invalid`/`none`) và `standard_errors`. Truyền `wdp_path` để chuyển project; tool đọc lại từ ACADE và báo lỗi nếu chưa chuyển đúng. Khi thử nghiệm, sao chép dự án, **đổi tên `.wdp`** (Scratch DB đặt theo tên `.wdp`), sửa đường dẫn tuyệt đối trong `.wdp`/`.aepx`, rồi chuyển sang bản sao trước khi vẽ. Việc mở AutoCAD cũng có thể ghi Scratch DB của project đang active.
       - **Xử lý lỗi chung của tool vẽ:** nếu ACADE không chèn được block hoặc LISP báo lỗi, tool hoàn tác về mốc riêng và trả về lý do kèm `[rolled back]`. Nếu ACADE dừng giữa chừng mà không báo lỗi, tool cũng hoàn tác và không lưu. Nếu thấy `[ROLLBACK INCOMPLETE: do not save this drawing]`, `[STATE UNKNOWN: ...]` hoặc `rolled_back_current_sheet=false` sau khi đã vẽ, phải **dừng, không lưu bản vẽ** và báo người dùng.
       - **Tool AutoCAD nền:** `autocad_status` (trạng thái, chỉ đọc), `autocad_open_or_new` (mở/tạo bản vẽ), `autocad_audit_and_inspect` (kiểm tra bản vẽ), `autocad_reload_file` (nạp lại file), `autocad_run_command` (lệnh tự do, **không** được dùng trong `acade_execute_plan`; chỉ dùng khi không có tool chuyên biệt; với `ACADE_MCP_PROFILE=electrical` chỉ chạy được `ZOOM E`, `REGEN`, `REGENALL`, `QSAVE`, `AEREBUILDDB`). `autocad_draw_entities` không dùng cho sơ đồ nguyên lý (Ràng buộc 7).
       1. **`acade_project_init`**: Bắt buộc có `project_code` (hỏi người dùng); chạy `dry_run: true` và cho người dùng xem danh sách file **trước khi tạo**. Tool không ghi đè `.wdp` đã có nội dung khác, mỗi thư mục chỉ chứa một dự án. Sinh `.wdp` chuẩn IEC-60617, khởi tạo toàn bộ `.dwg` với `$TILEMODE=0` (Khung viền + `TITLE_BLOCK_A3_BILINGUAL` nằm 100% bên `Layout ISO_A3`, `Model Space` chỉ chứa `WD_M`: dùng `TEMPLATE_IEC_A3.dwt` `Viewport 1:1` cho trang nguyên lý và `TEMPLATE_PANEL_LAYOUT_A3.dwt` `Viewport 1:10` cho trang Panel Layout), ghi ngay `WD_M.SHEET` (`01..N`) + thuộc tính Khung tên và chạy `_AEREBUILDDB`.
       2. **`acade_insert_schematic_symbol`**: Hỗ trợ **`poles=1|2|3|4`** + `pole_spacing` (ghép tự động cực 1 `Parent` + cực 2..N `Child` kèm nét đứt cơ khí `LINK` cắt đủ cả 3 dây pha `L1,L2,L3`), kiểm tra **Safe Zone `[25..405, 12..276]`** chống tràn chữ, chặn `Child/Parent` & cấm `VCR1`/`HCR1` cho họ `U/G/A`, và tự cắt dây đâm xuyên linh kiện. Trên cực 2..N, `TAG2`/`LOC`/`INST` được **ẩn** để chữ không đè lên cực bên cạnh; giá trị thuộc tính vẫn còn để ACADE và báo cáo sử dụng.
       000. **`acade_execute_plan`** (cách gọi **mặc định** khi có từ 2 bước vẽ trở lên): gửi cả danh sách bước `{tool, args}` trong **một** lần gọi. Tool kiểm tra toàn bộ kế hoạch trước (tool hợp lệ, tham số bắt buộc, trùng tag Parent, MPCB khớp động cơ, mã hàng khớp ký hiệu, tiết diện, giới hạn khung và khung tên, macro bị khóa) — sai một bước thì **không vẽ gì**; sau đó chạy với `auto_save` tắt, lưu **một lần mỗi sheet**, và nếu lỗi giữa chừng thì hoàn tác sheet đang vẽ về mốc `UNDO` của kế hoạch (hoặc về lần lưu gần nhất, nếu kế hoạch đã lưu giữa chừng). `dry_run: true` không vẽ mà trả về `preview` của từng bước: đúng dây, ký hiệu, mã hàng và vị trí. Nếu mạch không có `origin_x`, tọa độ X chỉ là ví dụ; với bước phụ thuộc CSV, CSDL hoặc trang đang mở, chỉ hiện dữ liệu đầu vào. Chỉ gọi tool lẻ khi cần đọc kết quả để quyết định bước tiếp theo.
       00. **`acade_select_devices`** (gọi **trước** khi dựng mạch động lực, không cần AutoCAD): từ mã động cơ (hoặc `in_a` / `power_kw`) trả về MPCB có dải chỉnh chứa `I_n`, contactor AC-3, hoặc biến tần + thiết bị bảo vệ đầu vào, và tiết diện cáp động cơ (dòng cho phép × `k_corr`, sụt áp ≤ 5 %). Nếu `ok = false` thì **dừng và bổ sung dòng catalog đã xác minh**, không tự đặt mã. Bản CLI: [scripts/select_devices.py](scripts/select_devices.py). Khi gọi `DOL_3P` chỉ với `motor_cat`, MPCB được chọn tự động theo cùng logic.
       0. **`acade_sheet_state`** (gọi **trước** mọi lần chèn mạch trên một trang): trả về Y của thanh cái, tag Parent/Child đã có, Child chưa có Parent trên trang, các cột X đã chiếm / còn trống, và `suggested_origin_x` khi truyền `circuit_type`. **Không tự nhớ hay tự tính tọa độ.**
       3. **`acade_insert_verified_circuit`**: **Bỏ trống `origin_x`** (hoặc `"auto"`) để tool tự đặt mạch vào cột trống đầu tiên; nếu truyền `origin_x` cụ thể, tool kiểm tra chồng lấn và từ chối (Fail-Closed) khi đè lên nội dung có sẵn. `DOL_3P` / `VFD_3P` tự chèn cầu đấu `vt0001` trên dải `-X1` (`TERM01 = M<n>.U/V/W/PE`) và cable marker `-W<n>` (`VW01` + `VW02`) cho động cơ `+FIELD`; truyền `pe_terminal_cat`, `cable_cat`, `cable_desc` (lấy từ `acade_select_devices`) để không còn cảnh báo. Kết quả trả về `pending_parents` (tiếp điểm Child chưa có cuộn hút Parent; truyền `mdb_path` để tra cả các trang khác) và `warnings` — **phải xử lý hết trước khi sang mạch tiếp theo**. Dựng sẵn các cụm mạch công nghiệp chuẩn 100% DRC (`BUS_3PH_N_PE`, `DOL_3P`, `VFD_3P`, `PSU_24VDC_PELV`, `SAFETY_3SK1_2CH`). **Không có mã hàng hay tiết diện mặc định:** mạch `BUS`/`DOL`/`VFD`/`PSU` bắt buộc có `panel_wire_mm2` và `panel_wire_source` (bảng tính xác nhận), và tiết diện phải là **2,5 / 4 / 6 / 10 / 16 mm²** (`§0 POWER_SIZES_MM2`; N và PE lấy cùng tiết diện); giá trị khác bị từ chối. Dây được vẽ đúng loại của tiết diện đó (`PWR_L1_BN_4`…); với `DOL`/`VFD`, đoạn **dưới cầu đấu dùng `motor_cable_mm2`**. Mạch nằm trong file có phiên bản `circuits/*.json` (`scripts/acade_circuits.py` đọc và kiểm tra); `dry_run: true` trả về đúng dây, mã hàng, tag và vị trí sẽ vẽ. Cần thêm — `BUS`: `upstream_protection_a`, `terminal_cat`; `PSU`: `psu_cat`; `DOL`/`VFD`: `motor_cat`, `terminal_cat`, `motor_cable_mm2`, `motor_cable_length_m`; riêng `VFD`: `vfd_cat`, `mpcb_cat`, `vfd_input_a`, `vfd_max_protection_a`, `vfd_data_source` (lấy từ datasheet). Thiếu giá trị thì **hỏi người dùng, cấm tự điền**. Phép so sánh với bảng cáp chỉ để loại dây rõ ràng quá nhỏ, không thay cho bảng tính dây tủ. Mã `VERIFIED=N`, sai họ hoặc cần block khác đều bị từ chối. `DOL_3P` cũng bị từ chối nếu dải chỉnh MPCB (`IR_RANGE_A`) không chứa `I_n` động cơ. `acade_execute_plan` với `dry_run` kiểm tra cùng các điều kiện này. Cầu đấu PE để trống mã nếu chưa có `pe_terminal_cat` (phải là loại PE); `cable_cat` phải có trong `cable_catalog.csv`, đúng tiết diện. Mạch PSU nối 0 V với PE qua cầu `VT1001` để hai mạng giữ số dây riêng. Cảnh báo về cầu nối này, dây PE của biến tần, dây ra 24 VDC và chức năng an toàn phải được kỹ sư xử lý. **`STAR_DELTA_3P` đang bị khóa** cho tới khi có block động cơ 6 đầu dây `VMO1_YD6` (`U1 V1 W1 U2 V2 W2 + PE`, dựng bằng `AESYMBUILDER` vào `Libs_Custom` của dự án): `VMO13` chỉ có `U1/V1/W1 + PE` nên không đấu được cuộn dây thứ hai.
       4. **`acade_draw_smart_wires_and_arrows`**: Vẽ dây thông minh qua `(c:wd_wire_quik)`, chống trùng `WDDOT` và chèn `Source/Destination Signal Arrows`. Chữ số cuối của block (`HA1S*`/`HA1D*`) là phía nối dây: `1` trái, `2` dưới, `3` phải, `4` trên; sai phía thì ACADE **cắt mất dây**. Tool chọn theo dây kết thúc tại mũi tên; với dây có sẵn phải truyền `side`. Mũi tên **đích** không có `wireno`, vì số dây lấy từ nguồn. Màu và tiết diện lấy từ tên layer (`..._MÀU_TIẾTDIỆN`) và được ghi bằng `c:ace_new_wiretype` / `c:ace_mod_wiretype`; XDATA của layer không có tác dụng. Tool từ chối điểm nằm ngoài khung hoặc trong khung tên, và từ chối loại dây đã có dữ liệu khác tên layer.
       5. **`acade_build_plc_from_csv`**: Chèn block `PLCIO` thật (`HP1W--L` + `HP1WA-D`, phân trang tự động 2 cột/trang qua `page_index` / `slot_filter` tại `my=256` không tràn khung A3, trả về `has_more_pages`), đổi `V* -> H*` cho nhánh ngang, thêm `ht0001` và khép kín mạch `+24VDC`/`0VDC`. Bắt buộc có `terminal_cat` dùng block `HT0001` (cầu chì như `3004100` dùng `HT1001` nên bị từ chối). Trong CSV, mỗi thiết bị Parent phải có `MFG` + `CAT` khớp catalog và đúng họ với tag; thiết bị Child để trống `CAT`. **Kênh an toàn bị từ chối** (module F, dây `SAFE_*`, xung `VS0`/`VS1`) vì tool này nối ngõ vào với `+24VDC` chung: vẽ theo thiết kế an toàn đã duyệt và chỉ chọn các slot khác bằng `slot_filter` (số SLOT, không phải thứ tự module). Mọi trang đều được kiểm tra trước khi vẽ trang đầu tiên. ACADE đọc các module này như **thiết bị** (`COMP`), nên bảng và báo cáo `PLCIO` vẫn trống. Muốn ACADE nhận là PLC thì module phải có trong `ace_plc.mdb` dùng chung.
       6. **`acade_sync_panel_footprints`** (trang `-EL-LAY-`): thêm các footprint **còn thiếu** của thiết bị và module PLC trong `+MAIN_PNL` và `+DOOR` bằng `c:wd_insymp`, ghi và đọc lại tag, mã hàng, rồi đối chiếu với sơ đồ. Bắt buộc có đủ 4 kích thước trong `enclosure_size` (không có mặc định). **Mặc định chỉ xem trước.** Quy trình và các điểm kỹ sư phải xác nhận nằm trong skill [acade-panel-layout](../acade-panel-layout/SKILL.md).
       7. **`acade_run_reports_and_retag`**: Đánh số từng mạng dây `%S%N` **bằng hàm của ACADE** (`c:wd_putwnf` cho mạng có mũi tên **nguồn**, `c:wd_putwn` cho mạng còn lại, từ trái sang phải; giữ số đã có và ghi lại vào các chân thêm sau; mạng có mũi tên **đích** nhận số từ nguồn sau khi lưu; từ chối hai tín hiệu khác số trên cùng một mạng), đồng bộ `WD_M.SHEET` + `TITLE_BLOCK_A3_BILINGUAL` trong `PaperSpace` trên các trang truyền vào `sheet_paths` (không truyền thì dùng trang đang mở), lưu, rồi chạy `_AEREBUILDDB` và `c:ace_update_WFRM2ALL` để tạo danh sách đấu dây. **Không lưu trang nào sau bước này:** mỗi lần lưu làm danh sách đấu dây cũ đi. Tool dừng nếu còn dây chưa có số, hoặc có số dây không gắn với dây nào (phiên bản cũ của tool tạo ra loại này); chỉ dùng `replace_unlinked_numbers=true` khi người dùng đồng ý, vì số đã in có thể đổi. Mặc định **không đổi tag thiết bị**. `retag_components=true` để ACADE đổi tên mọi thiết bị không khóa tag trên sheet đang mở (đã thử: `-K7` → `-02KF1`), làm tiếp điểm Child mất cuộn hút Parent; chỉ dùng khi người dùng yêu cầu. Khung tên chỉ lấy dữ liệu dự án từ `.wdp`: trường thiếu hoặc còn chữ mẫu được để trống và báo trong `warnings`, **cấm tự điền người thiết kế/kiểm tra/duyệt**. Nếu không tìm thấy `.wdp`, tool không tự điền các trường dự án và báo trong `warnings`.
       8. **`acade_place_db_reports_on_drawing`**: Truy vấn Scratch `.mdb` đặt bảng `AcDbTable` động trực tiếp lên `PaperSpace` (`TILEMODE=0`). Lỗi truy vấn được báo ra. Khi không có dữ liệu, tool trả về `placed=false` kèm `warnings`, **không** lấy dữ liệu bảng khác thay thế và **không** tự điền màu hay tiết diện dây. `BOM` gồm thiết bị, module PLC, cầu đấu và cáp (chưa có chiều dài cáp); `CABLE_SUMMARY` có một dòng cho mỗi lõi. Tool từ chối khi CSDL cũ hơn bản vẽ; riêng bảng dây và cáp còn kiểm tra danh sách đấu dây. Đặt nhiều bảng trong **một** `acade_execute_plan`. Bảng dài được chia thành nhiều bảng từ trái sang phải. Nếu không đủ chỗ cho mọi dòng, hoặc bảng đè khung tên hay bảng khác, tool **từ chối và không vẽ gì**: dùng `first_row`/`last_row` để đặt phần còn lại ở trang khác. Bảng đã đặt **không tự cập nhật**: xóa bảng cũ rồi đặt lại khi dữ liệu thay đổi.
       9. **`acade_insert_cable_and_jumper`**: Chèn `Cable Marker` (`VW01`/`VW02`, phải nằm trên dây) và cầu đấu `ht0001`/`vt0001` có mã hàng. **Không ghi** `LINKTERM`, `STRIPSEQ` hay cầu nối: ACADE tự quản lý, ghi đè sẽ làm hỏng liên kết cầu đấu. Dùng `AETSE`.
       10. **`acade_electrical_audit`**: Thực thi **Gatekeeper v3.8 (Electrical Netlist DRC + Motor PE + PINLIST Quota & Dup Pins + Cross-Sheet SIGCODE Domain DRC + Terminal + Layout Gatekeeper + loại dây, mã hàng/ký hiệu, cầu đấu, cáp và lõi, sơ đồ so với tủ, dữ liệu cũ)** kiểm toán đồng thời `.mdb` và **mọi** `.dwg` trong `.wdp` (`project_dir` bắt buộc). `passed=true` **không** duyệt các điểm trong `engineer_review`: kỹ sư vẫn phải xác nhận.
       - **Kiểm tra và tra cứu (chỉ đọc):** **`acade_preflight`** (trước khi vẽ: chuẩn, trang, template, file khóa, CSDL; khi AutoCAD đang mở thì thêm project active và ký hiệu; **chỉ vẽ khi `ready=true`**); **`acade_query_project`** (thiết bị, chân, dây, cáp, cầu đấu, PLC, tín hiệu; xem `stale` trước khi dùng kết quả); **`acade_drawing_properties`** (so `WD_M` mọi trang với chuẩn, kèm các bước sửa tay; tool **không** ghi `WD_M` vì tài liệu ACADE không có hàm nào để ghi).
       - **Phát hành:** **`acade_compare_revision`** (so với bộ phát hành hoặc dữ liệu đã lưu) và **`acade_issue_package`** (`check`, `prepare`, `issue`). Dùng theo skill [acade-qa-release](../acade-qa-release/SKILL.md); **không tự điền phần duyệt**.
       - **`acade_project_standard`**: `check` xem dự án khóa phiên bản chuẩn nào; `lock` khóa vào phiên bản đang cài (sao lưu `acade_project.json` trước; từ chối dự án lệch chuẩn; dự án cũ cần `project_code` từ người dùng).
       - **Tool chỉnh sửa (trang đang mở, thuộc project active):** **`acade_edit_component`** (sửa theo handle; từ chối đổi `TAG`/`INST`/`LOC` khi còn ký hiệu cùng tag, và từ chối mã hàng không khớp ký hiệu); **`acade_manage_wire_types`** (`list`; `fill` điền màu/tiết diện còn thiếu; `move` đổi tiết diện theo số dây trên cùng dây dẫn và màu, bắt buộc có `size_source`); **`acade_sync_signals`** (tìm mũi tên thiếu mã, nguồn hoặc đích; chỉ cập nhật mã có **đúng một** nguồn đã có số dây, không tự đặt `SIGCODE`); **`acade_manage_terminals`** (`check` mọi dải cầu đấu; `set_part` gán mã, dây PE chỉ nhận cầu đấu PE; đánh lại số, cầu nối và dự phòng làm trong `AETSE`); **`acade_manage_cables`** (`check` mã, lõi, tiết diện và hai đầu của mọi cáp; `assign` gán mã cáp và lõi theo thứ tự chân U, V, W, với `GNYE` cho PE).
       - **Mọi tool ghi ở hai mục trên mặc định chỉ xem trước** (`dry_run=true`). Cho người dùng xem kết quả rồi mới gọi lại với `dry_run=false`. Các tool chỉnh sửa hoàn tác khi lỗi, và sau khi sửa phải chạy lại `acade_run_reports_and_retag`.
   - **Bắt buộc cấu hình Font TrueType Unicode (`arial.ttf`, `isocpeur.ttf` hoặc `tahoma.ttf`) trên chuẩn `R2018 (UTF-8)`** cho Textstyle `Standard` / `WD_IEC` / `VN_ARIAL` (cấm để `txt.shx` gây lỗi `?` Tiếng Việt).
   - Ánh xạ Title Block bằng mẫu [templates/default_iec_bilingual.wdt](templates/default_iec_bilingual.wdt), chạy **`Title Block Update` (`AEUPDATETITLEBLOCK`)** đồng bộ toàn dự án và xuất gộp bằng **Publish → Plot Project to PDF**.

---

## 7. Checklist Chốt chặn Kiểm toán Điện (`Database Gatekeeper`) & Tài nguyên Thực thi

**Trình tự phát hành bắt buộc (không đảo thứ tự, mỗi bước phải đạt rồi mới sang bước sau):**

| # | Bước | Lệnh / Công cụ | Tiêu chí đạt |
| :---: | :--- | :--- | :--- |
| 1 | Kiểm tra quy ước | `scripts/check_conventions.py --wdp <project>.wdp --plc-csv <io>.csv` | `exit 0` |
| 2 | Cập nhật toàn dự án | `AEPROJUPDATE` (Component Retag, Wire Numbers, Cross-Ref, Drawing Properties) → `AEUPDATETITLEBLOCK` | Không còn tag/số dây `?` |
| 3 | Kiểm tra gốc ACADE | `AEXREFCHECK`, `AEAUDIT` (Project), `AEAUDITDWG` | 0 lỗi |
| 4 | Thiếu dữ liệu catalog | `AESCHEMATICREPORT` → *Missing Catalog Data* (cả cầu đấu) | 0 dòng |
| 5 | Đồng bộ Panel | `AEFOOTPRINTSCH` (Schematic List) không còn mục chưa chèn; *Resequence Item Numbers* cho Balloon | 0 khác biệt |
| 6 | Dự phòng PLC | `check_conventions.py` (tỷ lệ `SPARE` ≥ `§0 SPARE_MIN_RATIO` mỗi module) | 0 lỗi |
| 7 | Gatekeeper | `acade_electrical_audit --mdb … --project-dir …` | `passed = true`, `dwgs_inspected == dwgs_expected`, `placeholder_blocks = 0` |
| 8 | Báo cáo & Xuất bản | Skill [acade-qa-release](../acade-qa-release/SKILL.md): `acade_issue_package` (`check` → `prepare` → người dùng duyệt → `issue`) | Bộ hồ sơ đủ theo [references/deliverables-and-fat.md](references/deliverables-and-fat.md) |

0. **Kiểm tra quy ước trước khi làm bất cứ việc gì:** `python scripts/check_conventions.py [--wdp <project>.wdp] [--plc-csv <io>.csv]` phải trả về `exit 0` (đối chiếu `§0` với `.wdp`, catalog, footprint, CSV PLC, nameplate và hằng số Gatekeeper; kiểm tra dải chỉnh MPCB, `COILPINS`/`ASSYCODE`, tag hợp lệ, màu dây và tỷ lệ `SPARE`).
1. **Quản trị & Nạp tự động Cơ sở dữ liệu (`seed_acade_databases.py` & `AECATALOGOPEN`)**:
   - Trước khi dựng mạch, chạy `python scripts/seed_acade_databases.py --project-dir <thư mục .wdp> [--placeholder]` để nạp `MFG` (IN HOA), `CAT`, `_PINLIST`, `ASSYCODE` vào **catalog riêng của dự án** `<project>\<tên .wdp>_cat.mdb` (ACADE dùng file này trước `default_cat.mdb`), ánh xạ Footprint vào `<project>\<tên .wdp>_footprint_lookup.mdb`, và kiểm tra (chỉ đọc) mã module S7-1500/S7-1200 trong `ace_plc.mdb`. Mỗi lần ghi chạy trên bản sao rồi mới thay thế (lỗi giữa chừng không làm hỏng file), kèm backup `*.bak.mdb` có dấu thời gian. Phụ kiện ghép (`catalog_accessories.csv`) gán qua *Multiple Catalog* trong `AECATALOGOPEN`.
   - Theo Autodesk Help (*About the Footprint Lookup File*), ACADE tìm footprint theo thứ tự: `<project>_footprint_lookup.mdb` trong thư mục `.wdp` → `footprint_lookup.mdb` trong thư mục dự án → thư mục user → `Libs\panel`. Catalog riêng của dự án đặt tại *Project Properties → Project Settings → Catalog Lookup File Preference*.
2. **Gatekeeper Kiểm toán Điện & Bố cục v3.8 Bắt buộc (`acade_electrical_audit` — Fail-Closed nếu vi phạm)**:
   - **Fail-Closed v3.3+:** thiếu `accoreconsole.exe` (đặt `ACCORE_PATH` nếu cài ngoài `Program Files\Autodesk\AutoCAD 20xx`), thiếu `--project-dir`, không tìm thấy `.dwg` nào, hoặc số `.dwg` tìm thấy ít hơn số dòng `[FILETIME]` của Scratch DB, hoặc **bất kỳ truy vấn nào lỗi** → `passed = false`. Sheet nào không mở được được ghi vào **`dwg_not_inspected`**.
   - Cuối mọi dự án, bắt buộc chạy `acade_electrical_audit` kèm `project_dir` (hoặc [scripts/acade_electrical_audit.py](scripts/acade_electrical_audit.py) `--mdb ... --project-dir ...`) truy vấn đồng thời **Scratch Database (`<project>.mdb`)** và dựng **Đồ thị Mạng điện (`Electrical Netlist DRC`)** trên từng file `.dwg` qua `accoreconsole.exe`, chặn cứng xuất bản (`exit 2`) nếu bất kỳ chỉ số nào `> 0`:
     - **`standard_mismatches > 0`** (dự án có `acade_project.json`): `.wdp`, `wd_fam.dat`, tên/số trang hoặc `WD_M` (`TAGFMT`, `WIREFMT`, `SHEET`) khác chuẩn, tag có mã họ ngoài chuẩn (`-KF1`) hoặc chứa `--`. Dự án cũ chỉ liệt kê trong `legacy_standard_differences`.
     - **`modelspace_titleblock_violations > 0`**: Đặt nhầm `TITLE_BLOCK_A3_BILINGUAL` trong `Model Space` hoặc lưu file ở `TILEMODE=1` thay vì tab `Layout ISO_A3` (`TILEMODE=0`).
     - **`short_circuit_nets > 0`**: Ngắn mạch chạm đất **`PE` chạm vào Pha `L1/L2/L3` / `N` / `+24VDC`**, chạm chập giữa các pha xoay chiều, hoặc **vi phạm cách ly nối thẳng `AC (L/N)` sang `DC (+24V/0VDC)`** không qua bộ nguồn!
     - **`unprotected_3phase_poles > 0`**: Động cơ 3 pha (`VMO13`) hoặc Biến tần (`VU1_VFD_3P`) có bất kỳ pha nào (`L1, L2, L3`) nối thẳng về thanh cái nguồn tổng mà không đi qua cực thiết bị đóng cắt bảo vệ (chặn lỗi chỉ lắp CB 1 cực trên `L1`).
     - **`text_or_attr_overflows > 0`**: Chữ hoặc thuộc tính tràn ra ngoài `§0 FRAME_ZONE` `[20..415, 5..287]` hoặc đè vào `§0 TITLEBLOCK_ZONE` `[235..415, 5..45]`.
     - **`dwg_not_inspected > 0`**: Có sheet trong `.wdp` không tồn tại trên đĩa, hoặc `accoreconsole` treo/không xuất kết quả.
     - **`motor_pe_violations > 0`**: Chân `PE` (`X8TERM04`) của `VMO13` không nối dây, hoặc nối vào dây không phải `PWR_PE_*`.
     - **`placeholder_blocks > 0`**: Còn block mang `PLACEHOLDER=1` (Ràng buộc 12).
     - **`family_block_misuse > 0`**, **`unupdated_titleblocks > 0`**, **`wires_piercing_symbols > 0`**, **`open_circuit_loads > 0`**, **`panel_layout_violations > 0`**, **`pinlist_overuse_or_dup_pins > 0`**, **`cross_sheet_sigcode_mismatch > 0`**, **`duplicate_terminal_numbers > 0`**, **`missing_catalog > 0`**, **`duplicate_tags > 0`**, **`orphaned_child_contacts > 0`**, **`wire_errors > 0`**, **`schematic_vs_panel_discrepancy > 0`**.
3. **Đầy đủ 12 Bảng Chú thích & Báo cáo Tự động qua `.rgf` (`AEAUTOREPORT` -> `Put on Drawing`)**:
   - Sinh tự động từ Database qua [templates/project_master_reports.rgf](templates/project_master_reports.rgf) và `AESCHEMATICREPORT` (**cấm tuyệt đối** kẻ bảng `draw_grid_table()` gõ mảng chuỗi cứng cho BOM/Device Schedule/Wire List/Terminal Plan) theo [references/legends-and-schedules.md](references/legends-and-schedules.md) và [references/deliverables-and-fat.md](references/deliverables-and-fat.md).
4. **Tài nguyên Mẫu & Script Tự động hóa (`templates/` & `scripts/`):**
   - Cặp bản vẽ mẫu `.dwt` chuẩn **100% Paper Space `Layout ISO_A3` (`$TILEMODE=0`, `Model Space` sạch chỉ chứa `WD_M`, `VIEWPORT` khóa cứng)**: [templates/TEMPLATE_IEC_A3.dwt](templates/TEMPLATE_IEC_A3.dwt) (`1:1` cho Sơ đồ nguyên lý) & [templates/TEMPLATE_PANEL_LAYOUT_A3.dwt](templates/TEMPLATE_PANEL_LAYOUT_A3.dwt) (`1:10` cho Panel Layout)
   - Khung dự án mẫu `.wdp` chuẩn ACADE: [templates/TEMPLATE_PROJECT.wdp](templates/TEMPLATE_PROJECT.wdp)
   - Nhóm báo cáo tự động `.rgf` (`Automatic Reports`): [templates/project_master_reports.rgf](templates/project_master_reports.rgf)
   - Ánh xạ khung tên song ngữ: [templates/default_iec_bilingual.wdt](templates/default_iec_bilingual.wdt)
   - Định dạng cột báo cáo Panel BOM song ngữ: [templates/panel_bom_bilingual.set](templates/panel_bom_bilingual.set)
   - Danh mục chữ viết tắt chuẩn EN/VI: [templates/abbreviations_bilingual.csv](templates/abbreviations_bilingual.csv)
   - Dữ liệu gốc Catalog & Footprint chuẩn hãng: [templates/catalog_master_seed.csv](templates/catalog_master_seed.csv), [templates/cable_catalog.csv](templates/cable_catalog.csv), [templates/verified_footprints_catalog.csv](templates/verified_footprints_catalog.csv) và nguồn của từng mã trong [templates/part_sources.csv](templates/part_sources.csv). Thêm hoặc xác minh linh kiện bằng skill [acade-component-library](../acade-component-library/SKILL.md).
   - Bảng biển tên khắc Laser (`Nameplate Schedule`): [templates/nameplate_schedule.csv](templates/nameplate_schedule.csv)
   - Cấu hình ánh xạ cột PLC I/O (`.wdi`) & CSV mẫu (cột `BLOCK` dùng symbol ngoại vi thật `VSW11`, `VLT1A`, `VCR1`...): [templates/default_plc_io.wdi](templates/default_plc_io.wdi) & [templates/plc_io_import_template.csv](templates/plc_io_import_template.csv)
   - Nạp tự động Catalog, Footprint & PLC S7-1500 vào Access `.mdb` của ACADE qua ODBC: [scripts/seed_acade_databases.py](scripts/seed_acade_databases.py)
   - Kiểm toán điện trực tiếp trên Project Scratch Database `<project>.mdb` (`Database Gatekeeper`): [scripts/acade_electrical_audit.py](scripts/acade_electrical_audit.py)
   - Kiểm tra quy ước §0 trên template/dự án (chạy được trên mọi OS, không cần AutoCAD): [scripts/check_conventions.py](scripts/check_conventions.py)
   - Phụ kiện ghép (`Multiple Catalog`) tách khỏi `ASSYCODE`: [templates/catalog_accessories.csv](templates/catalog_accessories.csv)
   - Đồng bộ 2 chiều ACADE ↔ TIA Portal PLC Tags & xuất `AutomationML (.aml)`: [scripts/sync_tia_tags.py](scripts/sync_tia_tags.py)
   - Tự động sinh bản vẽ gia công cơ khí Busbar 2D CAM DXF (`1:1`, lỗ `DIN 43673`, `--from-csv`): [scripts/generate_busbar_dxf.py](scripts/generate_busbar_dxf.py)
   - Orchestrator khởi tạo dự án `.wdp`/`.dwg` thực trên AutoCAD Electrical 2027 qua Named Pipe In-Process `.NET 10` Add-in (`Agy.AutoCadBridge` + `c:wd_*`, hỗ trợ `Transaction` / `UndoMark` rollback nguyên tử) + kiểm tra va chạm 3D tủ điện: [scripts/demo_conveyor_weighing_station.py](scripts/demo_conveyor_weighing_station.py) (**chỉ là dự án DEMO**, cố định vỏ tủ 800×1200 và danh sách sheet; hình học `ezdxf` chỉ sinh với `--placeholder`) & MCP **`autocad-direct`** (`<config>/mcp_servers/autocad_mcp_server.py`; tự tìm Skill tại `<config>/skills/autocad-electrical`, ghi đè bằng biến môi trường `ACADE_SKILL_ROOT`)
