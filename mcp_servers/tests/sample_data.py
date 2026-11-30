"""Complete circuit inputs for tests. The VFD limits and calculation names are test values, not datasheet data."""

WIRES = {"panel_wire_mm2": 2.5, "panel_wire_source": "TEST-CALC-01", "terminal_cat": "3044199"}
MOTOR = {**WIRES, "motor_cat": "1LE1001-1BB22", "motor_cable_mm2": 2.5, "motor_cable_length_m": 20}

BUS = {**WIRES, "circuit_type": "BUS_3PH_N_PE", "upstream_protection_a": 16}
DOL = {**MOTOR, "circuit_type": "DOL_3P"}
VFD = {
    **MOTOR, "circuit_type": "VFD_3P", "vfd_cat": "6SL3210-1KE18-8UF2", "mpcb_cat": "3RV2021-4AA10",
    "vfd_input_a": 12, "vfd_max_protection_a": 20, "vfd_data_source": "TEST-DATASHEET",
}
PSU = {**WIRES, "circuit_type": "PSU_24VDC_PELV", "psu_cat": "6EP1334-2BA20"}
SAFETY = {"circuit_type": "SAFETY_3SK1_2CH"}
