"""System-library fixtures only. No model calls or running editor required."""
import unittest
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'src'))
from unittest.mock import Mock

from jlc_eco_refactor import pin_to_pin_swap as ptp
from jlc_eco_refactor.approval import group_actions, plan_seal, select_groups
from jlc_eco_refactor.cli_bridge import LCSC_SYS_LIB_UUID, LcedaCliBridge
from jlc_eco_refactor.eco_equivalence import Land, contact
from jlc_eco_refactor.eprj3_parser import ComponentNode
from jlc_eco_refactor.refactor_agent import ChipSwapRequest, EcoRefactorAgent, _frozen_action
from jlc_eco_refactor.workbench import workbench_data


SAMPLES = {
    ptp.ISO: ('ADUM1201', 'SOIC-8', 'VDD1 VOA VIB GND1 GND2 VOB VIA VDD2'),
    ptp.CAN: ('TCAN332', 'SOIC-8', 'TXD GND VCC RXD NC CANL CANH NC'),
    ptp.RS: ('MAX3485', 'SOIC-8', 'R RE# DE D GND A B VCC'),
    ptp.AMP: ('TLV9001', 'SOT-23-5', 'OUT V- IN+ IN- V+'),
    ptp.LDO: ('AP2112K-1.8', 'SOT-25', 'VIN GND EN NC VOUT'),
    ptp.ADC: ('ADS1115', 'VSSOP-10', 'ADDR ALERT/RDY GND AIN0 AIN1 AIN2 AIN3 VDD SDA SCL'),
}


def device(kind, sku):
    mpn, package, pins = SAMPLES[kind]
    attrs = {'Manufacturer Part': mpn, 'Supplier Footprint': package, 'Supplier Part': sku,
             'Footprint': 'footprint', 'Voltage - Supply': '2.7V~3.6V', 'JLCPCB Part Class': 'Extended Part'}
    if kind == ptp.ISO:
        attrs.update({'Voltage - Supply(VCCA)': '2.5V~5.5V', 'Voltage - Supply(VCCB)': '2.5V~5.5V'})
    if kind == ptp.LDO:
        attrs.update({'Output Voltage': '1.8V', 'Output Current': '600mA', 'Output Type': '固定'})
    return dict(libraryUuid=LCSC_SYS_LIB_UUID, name=mpn, symbol=dict(uuid=sku, libraryUuid=LCSC_SYS_LIB_UUID),
                otherProperty=attrs, pins={str(i): v for i, v in enumerate(pins.split(), 1)})


class PinTests(unittest.TestCase):
    def fixture(self, kind):
        self.src, self.dst = device(kind, 'C100'), device(kind, 'C200')
        self.bridge = Mock()
        self.bridge.refresh_planned_library_devices.return_value = {'C100': self.src, 'C200': self.dst}
        self.bridge.get_device_pin_names.side_effect = lambda sid, d: d['pins']
        mpn, pkg, _ = SAMPLES[kind]
        nets = {i: 'GND' if p in ptp.GROUND else 'VDD' if p in ptp.POWER or p == 'EN' else 'SIG'+i
                for i, p in self.src['pins'].items() if p != 'NC'}
        self.ic = ComponentNode('id','U5','S','P',supplier_part='C100',part_class='Extended Part',
                                pin_names=self.src['pins'].copy(), pin_nets=nets, manufacturer_part=mpn, footprint=pkg)
        self.evidence = {'GND': dict(confirmed_upper_v=0), 'VDD': dict(confirmed_upper_v=3.5)}

    def plan(self, error=None):
        actions, risks = [], []
        EcoRefactorAgent(bridge=self.bridge,router=Mock())._plan_chip_swap(
            session_id='s', components=[self.ic], decision={'rail_evidence': self.evidence},
            req=ChipSwapRequest('U5','C200'), planned=actions, risks=risks, divider_logs=[], handled_designators=set())
        if error:
            self.assertFalse(actions)
            self.assertEqual([r.code for r in risks], [error])
            return
        self.assertFalse(risks)
        a, = actions
        self.assertTrue(a.align_pcb_pads and a.review_required)
        self.assertEqual(len(a.review_evidence['pins']), len(self.ic.pin_names))
        return a

    def test_ack_required_for_every_category(self):
        for kind in SAMPLES:
            with self.subTest(kind=kind):
                self.fixture(kind)
                a = self.plan()
                bom = {('S','P','U5'): ('C100','Extended Part')}
                groups = group_actions([_frozen_action(a,self.dst)], [], bom)
                plan = dict(schema_version='1.0', project_manifest='x.eprj3', project_name='x', project_sha256='a'*64,
                            preserve_pours=False, board_bom=list(bom.items()), approval_groups=groups)
                plan['plan_sha256'] = plan_seal(plan)
                self.assertEqual(groups[0]['group_id'], 'chip-U5')
                with self.assertRaisesRegex(ValueError, 'IC_REVIEW_REQUIRED'):
                    select_groups(plan, approve_all=True)
                page = workbench_data(plan)
                self.assertEqual(page['advice']['defaults']['components'], 0)
                badge = page['advice']['groups'][0]['label']
                self.assertIn('寄存器与固件驱动兼容' if kind == ptp.ADC else '硬件直替', badge)
                self.assertEqual(len(page['pin_checks']['U5']), len(self.ic.pin_names))
                groups[0]['actions'][0]['review_required'] = False
                plan['plan_sha256'] = plan_seal(plan)
                with self.assertRaisesRegex(ValueError,'INVALID_APPROVAL_PLAN'):
                    select_groups(plan, approve_all=True)

    def test_compatible_aliases(self):
        for kind, pins in [(ptp.RS,'RO /RE DE DI GND A B VCC'), (ptp.AMP,'OUT -VS +IN -IN +VS'),
                           (ptp.ISO,'VDD1 OUTA INB GND1 GND2 OUTB INA VDD2')]:
            self.fixture(kind)
            self.dst['pins'] = dict(zip(self.dst['pins'], pins.split()))
            self.plan()

    def test_opposite_direction_polarity_and_adc(self):
        for kind, i, j in [(ptp.ISO,'2','7'), (ptp.AMP,'1','3'), (ptp.AMP,'3','4'), (ptp.CAN,'2','3'),
                           (ptp.RS,'6','7'), (ptp.ADC,'9','10'), (ptp.ADC,'1','3')]:
            self.fixture(kind)
            pins = self.dst['pins']
            pins[i], pins[j] = pins[j], pins[i]
            self.plan('PINOUT_INCOMPATIBLE')
        self.fixture(ptp.RS)
        self.dst['pins']['2'] = 'RE'
        self.plan('PINOUT_INCOMPATIBLE')

    def test_missing_duplicate_and_untrusted_symbol(self):
        self.fixture(ptp.ADC)
        self.dst['pins'].pop('10')
        self.plan('PINOUT_INCOMPATIBLE')
        self.dst['symbol']['libraryUuid'] = 'personal'
        self.plan('TARGET_NOT_FOUND')
        self.bridge.invoke_js.return_value = [('1','IN'), ('1','IN')]
        self.assertFalse(LcedaCliBridge.get_device_pin_names(self.bridge,'s',self.src))

    def test_can_and_missing_voltages(self):
        self.fixture(ptp.CAN)
        for value in ['4.5V~5.5V', '5V', '']:
            self.dst['otherProperty']['Voltage - Supply'] = value
            self.plan('SUPPLY_RANGE_INCOMPATIBLE')
        self.fixture(ptp.ISO)
        self.ic.pin_nets['8'] = 'OTHER'
        self.plan('SUPPLY_BOUND_MISSING')

    def test_fixed_ldo(self):
        self.fixture(ptp.LDO)
        d = self.dst['otherProperty']
        d['Supplier Footprint'] = 'SOT-23-5'
        self.plan()
        d['Output Voltage'] = '3.3V'
        self.plan('FIXED_VOUT_MISMATCH')
        d.update({'Output Voltage':'1.8V','Output Current':'300mA'})
        self.plan('OUTPUT_CURRENT_UNVERIFIED')

    def test_mcu_and_cross_class(self):
        self.fixture(ptp.AMP)
        self.ic.manufacturer_part = 'STM32F103C8T6'
        self.plan('MCU_FIRMWARE_COUPLED')
        self.bridge.refresh_planned_library_devices.assert_not_called()
        self.fixture(ptp.RS)
        self.dst.update(device(ptp.CAN,'C200'))
        self.plan('IC_CATEGORY_MISMATCH')

    def test_body_width_and_library_drift(self):
        self.fixture(ptp.ISO)
        action = self.plan()
        self.dst['pins']['3'] = 'OUTB'
        with self.assertRaisesRegex(ValueError, 'PINOUT'):
            ptp.recheck(self.bridge, 's', self.ic, action, self.dst, self.evidence)
        self.fixture(ptp.ISO)
        self.dst['otherProperty']['Supplier Footprint'] = 'SOIC-8W'
        self.plan('PACKAGE_INCOMPATIBLE')
        self.dst['otherProperty'].update({'Supplier Footprint':'SOP-8','Footprint':'other'})
        self.plan('PACKAGE_INCOMPATIBLE')

    def test_oval_and_no_connect(self):
        pad = Land(0,0,20,60,True)
        self.assertLess(pad.margin(9,29), 0)
        self.assertEqual(contact(pad,pad,[],nc=True)['endpoint_margins_mil'], [])
        for points in ([],[(9,29)],[(9.5,0)]):
            with self.assertRaisesRegex(ValueError, 'PAD_CONTACT'):
                contact(pad,pad,points)

    def test_direction_and_untrusted_identity(self):
        self.fixture(ptp.ISO)
        self.dst['pins'].update({'2': 'INA', '7': 'OUTA'})
        self.plan('PINOUT_INCOMPATIBLE')
        self.fixture(ptp.ADC)
        self.dst['otherProperty']['Symbol'] = 'different'
        self.plan('TARGET_NOT_FOUND')
        self.fixture(ptp.ADC)
        self.bridge.refresh_planned_library_devices.return_value = {}
        self.plan('TARGET_NOT_FOUND')

    def test_separate_domains_and_polarity(self):
        with self.assertRaisesRegex(ptp.Rejected, 'SUPPLY_RANGE_INCOMPATIBLE'):
            ptp.voltage_range({'Voltage - Supply': '2V~5V'}, 'VIO', ptp.ADC)
        self.fixture(ptp.LDO)
        self.dst['otherProperty']['Output Configuration'] = '负极'
        self.plan('FIXED_VOUT_MISMATCH')

    def test_family_manual_and_isolator_direction(self):
        specs = {'Supplier Part':'C22365427', 'Manufacturer Part':'AP2112K-3.3TRG1(MS)',
                 'Manufacturer':'MSKSEMI(美森科)', 'Voltage - Supply':'6V',
                 'Output Voltage':'3.3V', 'Output Current':'600mA'}
        self.assertEqual(ptp.voltage_range(specs, 'VIN', ptp.LDO), (1.2,6.0))
        specs['Manufacturer'] = 'other'
        with self.assertRaises(ptp.Rejected):
            ptp.voltage_range(specs, 'VIN', ptp.LDO)
        self.fixture(ptp.ISO)
        self.src['otherProperty']['Number of Reverse Channels'] = '1'
        self.dst['otherProperty']['Number of Reverse Channels'] = '0'
        self.plan('PINOUT_INCOMPATIBLE')
