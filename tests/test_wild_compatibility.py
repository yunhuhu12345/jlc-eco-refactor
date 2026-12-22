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

    def test_expanded_verified_buck_knowledge_and_packages(self):
        from jlc_eco_refactor.electrical_solver import CHIP_KNOWLEDGE
        from jlc_eco_refactor.refactor_agent import _normalize_ic_package

        self.assertGreaterEqual(len(CHIP_KNOWLEDGE), 14)
        # SOT-23-5 5V Buck family share exact pinout & 0.6V Vref
        for sku in ('C141836', 'C479074', 'C79313', 'C83223', 'C883494'):
            self.assertEqual(CHIP_KNOWLEDGE[sku].pin_functions, ('EN', 'GND', 'SW', 'VIN', 'FB'))
            self.assertEqual(CHIP_KNOWLEDGE[sku].vref_v, 0.6)
        # SOT-23-6 Type-B cross-Vref pair: TPS563201 (0.768V) <-> MSTPS563201 (0.8V)
        self.assertEqual(CHIP_KNOWLEDGE['C116592'].pin_functions, CHIP_KNOWLEDGE['C49208507'].pin_functions)
        self.assertAlmostEqual(CHIP_KNOWLEDGE['C116592'].vref_v, 0.768)
        self.assertAlmostEqual(CHIP_KNOWLEDGE['C49208507'].vref_v, 0.8)
        # SOT-23-6 Type-A family: MT2492 / MSEUP3458 / MP2359 / JW5026
        for sku in ('C89358', 'C49375221', 'C14259', 'C185109'):
            self.assertEqual(CHIP_KNOWLEDGE[sku].pin_functions, ('BST', 'GND', 'FB', 'EN', 'VIN', 'SW'))
        # Package equivalence across thin/TSOT variants
        self.assertEqual(ptp.package({'Supplier Footprint': 'SOT-23-THIN-6'}), 'SOT236')
        self.assertEqual(_normalize_ic_package('SOT-23-THIN-6'), 'SOT-23-6')
        self.assertEqual(_normalize_ic_package('TSOT-23-5'), 'SOT-23-5')

    def test_power_switch_usb_uart_pmic_and_ams1117_pins(self):
        self.assertEqual(ptp.category({'Manufacturer Part': 'SY6280AAC', 'Description': '高侧开关 2A'}), ptp.SW)
        self.assertEqual(ptp.category({'Manufacturer Part': 'MT9700', 'Description': '高侧开关 2A'}), ptp.SW)
        self.assertEqual(ptp.category({'Manufacturer Part': 'TPS2553DBVR'}), ptp.SW)
        self.assertEqual(ptp.category({'Manufacturer Part': 'TPS22919DCKR'}), ptp.SW)
        # SY6280AAC <-> MT9700 pin-to-pin equivalence
        rows = ptp.pin_table(
            ptp.SW,
            {'1': 'OUT', '2': 'GND', '3': 'ISET', '4': 'EN', '5': 'IN'},
            {'1': 'OUT', '2': 'GND', '3': 'ISET', '4': 'EN', '5': 'IN'},
            {'1': 'VOUT', '2': 'GND', '3': 'SET', '4': 'EN', '5': 'VIN'},
        )
        self.assertEqual([r['function'] for r in rows], ['VOUT', 'GND', 'ILIM', 'EN', 'VIN'])
        # AMS1117 official C6186 <-> C347222 pin aliases
        ldo_rows = ptp.pin_table(
            ptp.LDO,
            {'1': 'GND', '2': 'VOUT', '3': 'VIN', '4': 'VOUT'},
            {'1': 'GND', '2': 'VOUT', '3': 'VIN', '4': 'VOUT'},
            {'1': 'ADJ(GND)', '2': 'VOUT(TAB)', '3': 'VIN', '4': 'TAB'},
        )
        self.assertEqual([r['function'] for r in ldo_rows], ['GND', 'VOUT', 'VIN', 'VOUT'])
        # USB-UART and specialized PMIC/PD protection labels
        parts = [
            ComponentNode('U4', 'U4', 'S', 'P', manufacturer_part='CH340C', raw_properties={'Manufacturer Part': 'CH340C'}),
            ComponentNode('U102', 'U102', 'S', 'P', manufacturer_part='TUSB320LIRWBR', raw_properties={'Manufacturer Part': 'TUSB320LIRWBR'}),
            ComponentNode('U104', 'U104', 'S', 'P', manufacturer_part='LM66200DRLR', raw_properties={'Manufacturer Part': 'LM66200DRLR'}),
        ]
        groups = protection_groups(parts, {})
        self.assertIn('U4', groups['USB转串口'])
        self.assertIn('U102', groups['专用协议/电源管理'])
        self.assertIn('U104', groups['专用协议/电源管理'])

    def test_serial_flash_is_not_labelled_as_a_converter(self):
        from types import SimpleNamespace
        from jlc_eco_refactor.studio.agent_desk import large_parts
        job = SimpleNamespace(properties={
            'U2': {'Supplier Part': 'C97522', 'Manufacturer Part': 'W25Q256JVEIQ'},
            'U8': {'Supplier Part': 'C700177', 'Description': 'ADC'},
        })
        flash, adc = large_parts(job)
        self.assertEqual(flash['label'], '串行闪存')
        self.assertEqual(adc['label'], '转换器 / 传感器')

    def test_saved_power_protection_matches_chip_guard(self):
        # Pix U109 is excluded from Buck swaps. Case 4 U4 is a dedicated eFuse.
        parts = [
            ComponentNode('U109', 'U109', 'S', 'P', supplier_part='C58756',
                          manufacturer_part='TPS61165DBVR'),
            ComponentNode('U4', 'U4', 'S', 'P', supplier_part='C544399',
                          raw_properties={'LCSC Part Name': '60-V, 2-A工业电子保险丝，集成反向输入极性保护'}),
        ]
        groups = protection_groups(parts, {})
        self.assertIn('U109', groups.get('恒流 LED 驱动', set()))
        self.assertIn('U4', groups.get('专用协议/电源管理', set()))

    def test_3d_summary_shows_each_known_delta_without_inventing_missing_height(self):
        old = {'3D Model Title': 'SOT-23-5_L2.9-W1.6-H1.1-LS2.8-P0.95'}
        new = {'3D Model Title': 'TSOT-23-5_L2.9-W1.6-H1.00-LS2.8-P0.95'}
        text = ptp.compare_3d_dimensions(old, new)['summary']
        for delta in ('ΔL +0.00 mm', 'ΔW +0.00 mm', 'ΔH -0.10 mm'):
            self.assertIn(delta, text)
        partial = ptp.compare_3d_dimensions(old, {'3D Model Title': 'SOT-23-5_L2.9-W1.6'})['summary']
        self.assertIn('ΔW', partial)
        self.assertNotIn('ΔH', partial)
        self.assertIn('缺少高度', partial)

    def test_power_switch_en_polarity_and_3d_dimensions(self):
        from jlc_eco_refactor.cli_bridge import LCSC_SYS_LIB_UUID

        class FakeBridge:
            def __init__(self, new_desc):
                self.new_desc = new_desc
            def refresh_planned_library_devices(self, sid, skus):
                return {
                    'C55136': {
                        'name': 'SY6280AAC', 'libraryUuid': LCSC_SYS_LIB_UUID,
                        'description': '类型:高侧开关;输入控制逻辑:高电平有效;最大连续电流:2A;',
                        'symbol': {'libraryUuid': LCSC_SYS_LIB_UUID, 'uuid': 's1'},
                        'otherProperty': {
                            'Supplier Part': 'C55136', 'Manufacturer Part': 'SY6280AAC',
                            'Footprint': 'fp1', 'Supplier Footprint': 'SOT-23-5',
                            'JLCPCB Part Class': 'Extended Part', 'Voltage - Supply': '2.4V~5.5V',
                            '3D Model Title': 'SOT-23-5_L2.9-W1.6-H1.1-LS2.8-P0.95',
                        },
                    },
                    'C89855': {
                        'name': 'MT9700', 'libraryUuid': LCSC_SYS_LIB_UUID,
                        'description': self.new_desc,
                        'symbol': {'libraryUuid': LCSC_SYS_LIB_UUID, 'uuid': 's2'},
                        'otherProperty': {
                            'Supplier Part': 'C89855', 'Manufacturer Part': 'MT9700',
                            'Footprint': 'fp2', 'Supplier Footprint': 'SOT-23-5',
                            'JLCPCB Part Class': 'Extended Part', 'Voltage - Supply': '2.4V~5.5V',
                            '3D Model Title': 'TSOT-23-5_L2.9-W1.6-H1.00-LS2.8-P0.95',
                        },
                    },
                }
            def get_device_pin_names(self, sid, dev):
                if dev['name'] == 'SY6280AAC':
                    return {'1': 'OUT', '2': 'GND', '3': 'ISET', '4': 'EN', '5': 'IN'}
                return {'1': 'VOUT', '2': 'GND', '3': 'SET', '4': 'EN', '5': 'VIN'}

        ic = ComponentNode(
            'U10', 'U10', 'S', 'P', supplier_part='C55136', manufacturer_part='SY6280AAC',
            footprint='SOT-23-5',
            pin_names={'1': 'OUT', '2': 'GND', '3': 'ISET', '4': 'EN', '5': 'IN'},
            pin_nets={'1': 'USB_5V', '2': 'GND', '3': 'RSET', '4': 'EN_USB', '5': '5V_IN'},
            raw_properties={'Manufacturer Part': 'SY6280AAC', 'Description': '高侧开关', 'Supplier Footprint': 'SOT-23-5'},
        )
        ev = {'5V_IN': {'confirmed_upper_v': 5.25}, 'GND': {'confirmed_upper_v': 0.0}}
        # Matching active-HIGH polarity passes & produces 3D dimension delta
        _, proof = ptp.verify(FakeBridge('类型:高侧开关;输入控制逻辑:高电平有效;最大连续电流:2A;'), 's', ic, 'C89855', ev)
        self.assertEqual(proof['category'], ptp.SW)
        self.assertEqual(proof['dimensions_3d']['delta_mm']['H'], -0.1)
        self.assertEqual(proof['dimensions_3d']['warnings'], [])
        # Mismatched active-LOW polarity must be rejected
        with self.assertRaises(ptp.Rejected) as ctx:
            ptp.verify(FakeBridge('类型:高侧开关;输入控制逻辑:低电平有效;最大连续电流:2A;'), 's', ic, 'C89855', ev)
        self.assertEqual(ctx.exception.code, 'PINOUT_INCOMPATIBLE')
        # Height increase > 0.1 mm triggers 3D clearance warning
        tall = ptp.compare_3d_dimensions(
            {'3D Model Title': 'TSOT-23-5_L2.9-W1.6-H1.00-LS2.8-P0.95'},
            {'3D Model Title': 'SOT-23-5_L2.9-W1.6-H1.45-LS2.8-P0.95'},
        )
        self.assertAlmostEqual(tall['delta_mm']['H'], 0.45)
        self.assertTrue(any('高度增加' in w for w in tall['warnings']))
