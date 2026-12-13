"""单元测试：验证确定性电气降额门禁、单位解析、跨 Vref 分压电阻精确求解与换料费核算."""

from __future__ import annotations

import unittest

from jlc_eco_refactor.electrical_solver import (
    CHIP_KNOWLEDGE,
    estimate_ldo_dissipation_w,
    find_chip_pin_overvoltages,
    compute_required_capacitor_voltage,
    estimate_smt_fee_savings,
    parse_capacitance_farads,
    parse_resistance_ohms,
    solve_feedback_divider,
    verify_candidate_safety,
)


class TestElectricalSolver(unittest.TestCase):
    def test_chip_input_distinguishes_operating_and_absolute_limits(self) -> None:
        mp1584 = CHIP_KNOWLEDGE["C454188"]
        self.assertAlmostEqual(mp1584.vref_v, 0.8)
        safe = find_chip_pin_overvoltages(mp1584, {"7": "PWR_IN"}, {"PWR_IN": 28.0})
        self.assertEqual(safe, [])
        operating, = find_chip_pin_overvoltages(mp1584, {"7": "PWR_IN"}, {"PWR_IN": 29.0})
        self.assertFalse(operating.absolute_limit)
        self.assertEqual(operating.maximum_v, 28.0)
        absolute, = find_chip_pin_overvoltages(mp1584, {"7": "PWR_IN"}, {"PWR_IN": 31.0})
        self.assertTrue(absolute.absolute_limit)
        self.assertEqual(absolute.maximum_v, 30.0)

    def test_ldo_dissipation(self) -> None:
        self.assertAlmostEqual(estimate_ldo_dissipation_w(5.0, 3.3, 0.1), 0.17)
        self.assertEqual(estimate_ldo_dissipation_w(5.0, 3.3, 0.0), 0.0)
        with self.assertRaises(ValueError):
            estimate_ldo_dissipation_w(3.0, 3.3, 0.1)

    def test_unit_parsers(self) -> None:
        self.assertAlmostEqual(parse_resistance_ohms("4k7") or 0.0, 4700.0)
        self.assertAlmostEqual(parse_resistance_ohms("2R2") or 0.0, 2.2)
        self.assertAlmostEqual(parse_resistance_ohms("49.9kΩ") or 0.0, 49900.0)
        self.assertAlmostEqual(parse_capacitance_farads("100nF") or 0.0, 1e-7)
        self.assertAlmostEqual(parse_capacitance_farads("4u7") or 0.0, 4.7e-6)
        self.assertAlmostEqual(parse_capacitance_farads("10μF") or 0.0, 1e-5)

    def test_capacitor_voltage_derating_gate(self) -> None:
        # 24V 工业供电轨要求电容额定耐压 >= 43.2V，16V/25V 必须被拦截，50V 基础库放行
        self.assertGreaterEqual(compute_required_capacitor_voltage(24.0), 43.2)

        unsafe_16v = verify_candidate_safety(
            component_kind="capacitor",
            role="hv_input_filter",
            rail_voltage_v=24.0,
            expected_footprint="0603",
            expected_value_str="100nF",
            candidate_props={
                "JLCPCB Part Class": "Basic Part",
                "Supplier Footprint": "0603",
                "Voltage Rating": "16V",
                "Value": "100nF",
            },
        )
        self.assertFalse(unsafe_16v.passed)
        self.assertIn("耐压降额不足", unsafe_16v.reason)

        safe_50v = verify_candidate_safety(
            component_kind="capacitor",
            role="hv_input_filter",
            rail_voltage_v=24.0,
            expected_footprint="0603",
            expected_value_str="100nF",
            candidate_props={
                "JLCPCB Part Class": "Basic Part",
                "Supplier Footprint": "0603",
                "Voltage Rating": "50V",
                "Value": "100nF",
            },
        )
        self.assertTrue(safe_50v.passed)

    def test_class_one_capacitor_rejects_lower_dielectrics(self) -> None:
        fields = ("Temperature Coefficient", "Description", "LCSC Part Name", "Manufacturer Part")
        for field, code in zip(fields, ("X7R", "X5R", "Y5V", "C0603X7R151K500NT")):
            with self.subTest(field=field):
                result = self._check_150pf(
                    {"Manufacturer Part": "CGA0603C0G151J500JT"},
                    {field: code},
                    role="decoupling",
                )
                self.assertFalse(result.passed)
                self.assertEqual(result.code, "DIELECTRIC_DOWNGRADE_BLOCKED")

    def test_class_one_capacitor_accepts_same_dielectric_class(self) -> None:
        for field, code in (
            ("Temperature Coefficient", "C0G"),
            ("Description", "MLCC C0G"),
            ("LCSC Part Name", "150pF 50V NP0"),
            ("Manufacturer Part", "CGA0603C0G151J500JT"),
        ):
            with self.subTest(field=field):
                result = self._check_150pf(
                    {field: code, "Tolerance": "±5%"},
                    {"Temperature Coefficient": "C0G", "Tolerance": "±5%"},
                )
                self.assertTrue(result.passed)

    def test_precision_capacitor_rejects_looser_tolerance(self) -> None:
        for role in ("signal_coupling", "compensation", "crystal_load"):
            for tolerance in ("±10%", "±20%"):
                with self.subTest(role=role, tolerance=tolerance):
                    result = self._check_150pf(
                        {"Tolerance": "±5%", "Description":"C0G"},
                        {"Tolerance": tolerance, "Description":"C0G"},
                        role=role,
                    )
                    self.assertFalse(result.passed)
                    self.assertEqual(result.code, "CAPACITOR_TOLERANCE_DOWNGRADE_BLOCKED")

    def _check_150pf(self, original, candidate, role="compensation"):
        return verify_candidate_safety(
            component_kind="capacitor",
            role=role,
            rail_voltage_v=3.3,
            expected_footprint="0603",
            expected_value_str="150pF",
            original_props=original,
            candidate_props={
                "JLCPCB Part Class": "Basic Part",
                "Supplier Footprint": "0603",
                "Voltage Rating": "50V",
                "Value": "150pF",
                **candidate,
            },
        )

    def test_feedback_divider_precision_gate_and_solver(self) -> None:
        # 精密反馈分压电阻若候选为 ±5% 必须拦截
        bad_tol = verify_candidate_safety(
            component_kind="resistor",
            role="feedback_divider",
            rail_voltage_v=3.3,
            expected_footprint="0603",
            expected_value_str="10k",
            candidate_props={
                "JLCPCB Part Class": "Basic Part",
                "Supplier Footprint": "0603",
                "Value": "10kΩ",
                "Tolerance": "±5%",
            },
        )
        self.assertFalse(bad_tol.passed)

        # 0Ω 电阻绝不可误匹配 10k 期望阻值 (防止 Python 0.0 布尔假值漏洞)
        zero_ohm = verify_candidate_safety(
            component_kind="resistor",
            role="pull_up_down",
            rail_voltage_v=3.3,
            expected_footprint="0603",
            expected_value_str="10k",
            candidate_props={
                "JLCPCB Part Class": "Basic Part",
                "Supplier Footprint": "0603",
                "Value": "0Ω",
                "Tolerance": "±1%",
            },
        )
        self.assertFalse(zero_ohm.passed)

        # DCDC 芯片从 Vref=0.8V 平替为国产 Vref=0.6V，目标输出 3.3V，误差须 < 1.0%
        sol_3v3 = solve_feedback_divider(v_target=3.3, v_ref_new=0.6)
        self.assertLess(sol_3v3.error_pct, 1.0)
        self.assertAlmostEqual(sol_3v3.v_actual, 3.3, delta=0.035)

        # 目标输出 5.0V，Vref=0.6V
        sol_5v = solve_feedback_divider(v_target=5.0, v_ref_new=0.6)
        self.assertLess(sol_5v.error_pct, 1.0)

    def test_smt_fee_savings_by_unique_sku(self) -> None:
        # 3 个器件位号但属于 2 种不同扩展库 C 编号 -> 应按 2 种扩展库计算节省 40 元（不虚报！）
        res = estimate_smt_fee_savings(
            [
                {"designator": "C1", "old_part_class": "Extended Part", "new_part_class": "Basic Part", "old_supplier_part": "C56174830"},
                {"designator": "C2", "old_part_class": "Extended Part", "new_part_class": "Basic Part", "old_supplier_part": "C56174830"},
                {"designator": "R1", "old_part_class": "Extended Part", "new_part_class": "Basic Part", "old_supplier_part": "C991234"},
            ]
        )
        self.assertEqual(res["replaced_component_instances"], 3)
        self.assertEqual(res["eliminated_extended_sku_types"], 2)
        self.assertEqual(res["estimated_saved_feeder_fee_cny"], 40.0)


if __name__ == "__main__":
    unittest.main()
