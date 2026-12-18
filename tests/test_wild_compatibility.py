"""Regression tests for real-world wild board, IC, package, and rail compatibility."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))

from jlc_eco_refactor import pin_to_pin_swap as ptp
from jlc_eco_refactor.electrical_guard import protection_groups
from jlc_eco_refactor.eprj3_parser import ComponentNode
from jlc_eco_refactor.llm_router import infer_net_voltage_from_name
from jlc_eco_refactor.refactor_agent import identify_sensitive_capacitors
from jlc_eco_refactor.studio.parts import keyword_for
from jlc_eco_refactor.studio.planning import check_lock
from jlc_eco_refactor.studio.procurement import normalize_smd_pkg, _voltage


class WildCompatibilityTests(unittest.TestCase):
    def test_wild_mcu_and_peripheral_recognition(self):
        for mpn in ('STC8H8K64U', 'PY32F002AF15P6', 'APM32F103CBT6', 'CH582F', 'CW32F030C8T6', 'ESP32-P4', 'RP2350A', 'ATMEGA328P'):
            self.assertEqual(ptp.category({'Manufacturer Part': mpn}), ptp.MCU, mpn)
        for mpn in ('AT24C02N', 'BMP280', 'SHT30-DIS-B', 'MPU6050', 'INA226', 'HX711', 'DS3231SN', 'W25Q128JVSIQ'):
            self.assertEqual(ptp.category({'Manufacturer Part': mpn}), ptp.ADC, mpn)
        for mpn in ('LM324DR', 'LM393DR', 'SGM8541XN5/TR', 'GS8551-TR', 'TP1561-TR'):
            self.assertEqual(ptp.category({'Manufacturer Part': mpn}), ptp.AMP, mpn)
        for mpn in ('SP3485EN-L/TR', 'MAX485ESA+', 'TP8485E-SR'):
            self.assertEqual(ptp.category({'Manufacturer Part': mpn}), ptp.RS, mpn)
        for mpn in ('TJA1050T/CM', 'TJA1051T/3', 'SIT1050T'):
            self.assertEqual(ptp.category({'Manufacturer Part': mpn}), ptp.CAN, mpn)
        for mpn in ('ISO7721DR', 'CA-IS3721HW'):
            self.assertEqual(ptp.category({'Manufacturer Part': mpn}), ptp.ISO, mpn)

    def test_wild_fixed_ldo_vs_adjustable_ldo(self):
        for mpn in ('AMS1117-3.3', 'AMS1117-5.0', 'L78M05ABDT-TR', 'ME6211C33M5G-N', 'XC6206P332MR', 'RT9013-33GB', 'HT7333-A', 'SGM2019-1.8YN5G/TR'):
            self.assertEqual(ptp.category({'Manufacturer Part': mpn}), ptp.LDO, mpn)
        # Adjustable LDOs must NEVER be classified as fixed LDOs
        self.assertEqual(ptp.category({'Manufacturer Part': 'AMS1117-ADJ', 'Description': 'LDO 线性稳压 可调'}), '')
        self.assertEqual(ptp.category({'Manufacturer Part': 'LM1117IMPX-ADJ', 'Output Type': 'Adjustable'}), '')

    def test_package_aliases_and_ldo_pin_aliases(self):
        self.assertEqual(ptp.package({'Supplier Footprint': 'SOT-223-3'}), 'SOT223')
        self.assertEqual(ptp.package({'Supplier Footprint': 'TO-252-2(DPAK)'}), 'TO252')
        self.assertEqual(ptp.package({'Supplier Footprint': 'TSOT-23-5'}), 'SOT235')
        self.assertEqual(ptp.package({'Supplier Footprint': 'SOT-23-6L'}), 'SOT236')
        self.assertEqual(ptp.pin(ptp.LDO, 'VI'), 'VIN')
        self.assertEqual(ptp.pin(ptp.LDO, 'VO'), 'VOUT')
        self.assertEqual(ptp.pin(ptp.LDO, 'CE'), 'EN')

    def test_wild_smd_passive_package_and_voltage_normalization(self):
        for raw, expected in [
            ('0603', '0603'), ('R0603', '0603'), ('C0402', '0402'), ('0805_L', '0805'),
            ('0603(1608)', '0603'), ('RES-SMD_0603', '0603'), ('CAP-SMD_1206', '1206'),
        ]:
            self.assertEqual(normalize_smd_pkg(raw), expected, raw)
        for bad in ('CASE-C-6032-28(mm)', '0603x4', 'SOT-23-5', 'SMD,7.1x6.6mm', ''):
            self.assertIsNone(normalize_smd_pkg(bad), bad)
        self.assertEqual(
            keyword_for('C', {'Supplier Footprint': 'C0603', 'Value': '100nF', 'Temperature Coefficient': 'X7R'}),
            '0603 100nF X7R',
        )
        self.assertEqual(float(_voltage({'额定电压': '25VDC'})), 25.0)
        self.assertEqual(float(_voltage({'Rated Voltage': '50V'})), 50.0)

    def test_wild_power_and_ground_net_names(self):
        self.assertEqual(infer_net_voltage_from_name('V3P3'), 3.3)
        self.assertEqual(infer_net_voltage_from_name('VDD_3P3'), 3.3)
        self.assertEqual(infer_net_voltage_from_name('1P8V'), 1.8)
        self.assertEqual(infer_net_voltage_from_name('+3P3'), 3.3)
        self.assertEqual(infer_net_voltage_from_name('GND_ISO'), 0.0)
        self.assertEqual(infer_net_voltage_from_name('SGND'), 0.0)
        self.assertEqual(infer_net_voltage_from_name('DGND1'), 0.0)
        self.assertIsNone(infer_net_voltage_from_name('JP1'))
        self.assertIsNone(infer_net_voltage_from_name('SPI3_P1'))

    def test_wild_buck_feedforward_comp_chip_pu_and_esp32_protection(self):
        parts = [
            ComponentNode('U1', 'U1', 'S', 'P', manufacturer_part='ESP32-P4NRW32X', raw_properties={'Manufacturer Part': 'ESP32-P4NRW32X'}),
            ComponentNode('R114', 'R114', 'S', 'P', value='196kΩ', tolerance='±1%', pin_nets={'1': '+3V3', '2': 'BUCK_FB'}),
            ComponentNode('R115', 'R115', 'S', 'P', value='62kΩ', tolerance='±1%', pin_nets={'1': 'BUCK_FB', '2': 'GND'}),
            ComponentNode('C121', 'C121', 'S', 'P', value='100pF', pin_nets={'1': '+3V3', '2': 'BUCK_FB'}),
            ComponentNode('C120', 'C120', 'S', 'P', value='220nF', pin_nets={'1': 'BL_COMP', '2': 'GND'}),
            ComponentNode('C9', 'C9', 'S', 'P', value='1uF', pin_nets={'1': 'CHIP_PU', '2': 'GND'}),
            ComponentNode('R17', 'R17', 'S', 'P', value='5.1MΩ', tolerance='±1%', pin_nets={'1': 'XTAL_32K_P', '2': 'XTAL_32K_N'}),
        ]
        sensitive = identify_sensitive_capacitors(parts)
        self.assertEqual(sensitive['C121']['sensitive_role'], 'feedback_feedforward')
        self.assertEqual(sensitive['C120']['sensitive_role'], 'compensation')
        self.assertEqual(sensitive['C9']['sensitive_role'], 'startup_reset_rc')
        groups = protection_groups(parts, sensitive)
        self.assertIn('U1', groups['主控'])
        self.assertIn('C121', groups['反馈前馈'])
        self.assertIn('C120', groups['环路补偿电容'])
        self.assertIn('R114', groups['反馈分压电阻'])
        self.assertIn('R115', groups['反馈分压电阻'])
        self.assertIn('R17', groups['晶振偏置电阻'])
        self.assertEqual(check_lock(parts[1], {}, None, groups, parts, {}), 'SENSITIVE_RESISTOR_PROTECTED')
        self.assertEqual(check_lock(parts[6], {}, None, groups, parts, {}), 'SENSITIVE_RESISTOR_PROTECTED')
