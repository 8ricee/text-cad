# Work Status — `autocad-electrical`

- **Active Branch & Base Tag**: `claude/beautiful-bell-sewkp0` (từ `main` `v1.10.0`); thay đổi mới nhất: mục *Unreleased* trong `CHANGELOG.md`
- **Working Directory & Remote**: repo `https://github.com/8ricee/text-cad.git` → `skills/autocad-electrical` + `mcp_servers/autocad_mcp_server.py` (deploy to `<config>/skills` and `<config>/mcp_servers`).
- **Active Scope**: `SKILL.md`, `references/*.md`, `templates/*.csv`, `templates/TEMPLATE_PROJECT.wdp`, `scripts/*.py`, `mcp_servers/autocad_mcp_server.py`.
- **Protected Scope**: `templates/TEMPLATE_IEC_A3.dwt`, `templates/TEMPLATE_PANEL_LAYOUT_A3.dwt`, `templates/*.wdt`, `templates/*.wdi`, `templates/*.set`, `scripts/generate_busbar_dxf.py`
- **Last Change**: **`v1.10.0`** — tên lệnh ACADE đã xác minh (R4), đường Placeholder + Gatekeeper v3.4 `placeholder_blocks` (R3), checklist phát hành 8 bước (R5), catalog/footprint riêng của dự án + ghi giao dịch (R8), Ràng buộc 12–17 (R10), `--dump-schemas` cho MCP.
- **Next Step**: (1) Đối chiếu bản vẽ kích thước Schneider cho `RXM4AB2BD` + `RXZE2M114M` rồi đổi `VERIFIED=Y`. (2) Xác minh hoặc thay `2313915-120R` (không tìm thấy mã này trên Phoenix). (3) Dựng block `VMO1_YD6` theo đặc tả §2 rồi viết lại nối dây `STAR_DELTA_3P`. (4) Giai đoạn 2: thử định dạng tag đã chọn `-%F%N` trên ACADE rồi đồng bộ §0, `.wdp` và template (lộ trình trong `docs/work-status.md` ở gốc repo). (5) Gõ thử các lệnh ★ trong `references/acade-command-reference.md`.
