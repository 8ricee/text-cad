# Changelog

## [Unreleased] - 2026-12-01

### Added
- `inventor_mcp_server.py --dump-schemas <dir>` (`{name, description, parameters}`) and unit tests.
- `addins/inventor/build_addin.ps1`: builds the add-in; `-Install` requires `-BackupDir` when a version is already installed. The build was tested; `-Install` and the add-in itself were not.

### Changed
- `SKILL.md` no longer contains a personal user path.

## [1.0.0] - 2026-11-26

### Added
- Initial release of `autodesk-inventor-engineering` skill (`SKILL.md`).
- `scripts/create_inventor_ipj.py` for XML `.ipj` project generation.
- `templates/export_sheet_metal_and_idw.iLogicVb` for Flat Pattern DXF and IDW PDF automation.
- Integrated with `inventor-direct` MCP server (`inventor_mcp_server.py`).
