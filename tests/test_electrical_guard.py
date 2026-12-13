import unittest
from unittest.mock import Mock

from jlc_eco_refactor.datasheet_extractor import DatasheetFacts, _extract_text
from jlc_eco_refactor.electrical_guard import authorize, divider_target, voltage_span
from jlc_eco_refactor.electrical_solver import (
    CHIP_KNOWLEDGE, find_chip_pin_overvoltages, verify_candidate_safety, verify_resistor_stress,
)
from jlc_eco_refactor.eprj3_parser import ComponentNode
from jlc_eco_refactor.llm_router import infer_net_voltage_from_name
from jlc_eco_refactor.refactor_agent import (
    EcoRefactorAgent, ChipSwapRequest, identify_sensitive_capacitors, qualify_rail_limits,
)


def part(ref, value, *nets):
    return ComponentNode(ref, ref, 'S', 'P', value=value, footprint='0603',
                         pin_nets={str(i): n for i, n in enumerate(nets, 1)})


class PhysicalFeedback(unittest.TestCase):
    def setUp(self):
        self.ic = part('U1', '', 'BOOT', 'GND', 'FB', 'EN', 'VIN', 'SW')
        self.ic.supplier_part = 'C49375221'
        self.top = part('R1', '31.6k', 'SYS_3V3', 'FB')
        self.bottom = part('R2', '10k', 'FB', 'VSS')
        self.parts = [self.ic, self.top, self.bottom, part('L1', '4.7uH', 'SW', 'SYS_3V3'),
                      part('C13', '22pF', 'SYS_3V3', 'FB')]

    def target(self, proposal=3.3, evidence=None):
        return divider_target(self.ic, self.top, self.bottom, self.parts, 'FB', 'SYS_3V3',
                              None, proposal, evidence or {})

    def test_c13_rejected_before_library_search(self):
        agent = EcoRefactorAgent(Mock(), Mock())
        risks = []
        row = dict(regulator_designator='U1', r_top_designator='C13', r_bot_designator='R2',
                   fb_net='FB', vout_net='SYS_3V3', target_vout_v=3.3)
        result = agent._plan_feedback_swap('s', self.ic, ChipSwapRequest('U1','C89358'),
                    {c.designator:c for c in self.parts}, {'feedback_dividers':[row]}, .6, risks, set(),
                    target_pins={'3':'FB'})
        self.assertIsNone(result)
        self.assertEqual(risks[0].code, 'DIVIDER_TOPOLOGY_UNVERIFIED')
        agent.bridge.search_basic_library_candidates.assert_not_called()

    def test_parallel_or_active_injection(self):
        self.assertEqual(self.target(), 3.3)
        for ref in ('R3', 'RV1', 'U2', 'D1'):
            self.parts.append(part(ref, '100k', 'SYS_3V3', 'FB'))
            with self.assertRaisesRegex(ValueError, 'TOPOLOGY'):
                self.target()
            self.parts.pop()

    def test_wrong_inductor_path(self):
        self.parts[3].pin_nets['1'] = 'SW_OTHER'
        with self.assertRaisesRegex(ValueError, 'TOPOLOGY'):
            self.target()

    def test_non_resistor_and_unknown_package(self):
        for value, pkg, kind in [('0R','0603',''),('31.6k','',''),('31.6k','0603','Ferrite Bead')]:
            self.top.value, self.top.footprint = value, pkg
            self.top.raw_properties['Description'] = kind
            with self.assertRaisesRegex(ValueError, 'TOPOLOGY'):
                self.target()

    def test_model_cannot_retarget(self):
        with self.assertRaisesRegex(ValueError, 'TARGET_VOUT_CONFLICT'):
            self.target(5)

    def test_rail_ceiling(self):
        with self.assertRaisesRegex(ValueError, 'OUTPUT_RAIL_LIMIT_EXCEEDED'):
            self.target(5, {'SYS_3V3':{'confirmed_upper_v':3.5}})

    def test_unknown_original_has_no_default(self):
        self.ic.supplier_part = ''
        self.ic.pin_names = {'3':'FB','6':'SW'}
        with self.assertRaisesRegex(ValueError, 'ORIGINAL_VOUT_UNVERIFIED'):
            self.target()


class AuthorizationTests(unittest.TestCase):
    digest = {'components':[{'designator':r} for r in ('U1','U2','C1','C2A')]}

    def test_unknown_ref(self):
        for q in ('把 R99 换成基础库', 'only replace R99', '只优化 C9999'):
            with self.assertRaises(ValueError):
                authorize(q, self.digest)

    def test_exclusions(self):
        for q in ('do not replace C1', '全板降本，保留 C1', 'replace all except C1'):
            auth = authorize(q, self.digest)
            self.assertIn('C1', auth.excluded_designators)
            with self.assertRaises(ValueError):
                auth.check('C1')
        auth.check('C2A')

    def test_swapped_targets(self):
        auth = authorize('replace U1→C111, U2→C222', self.digest)
        auth.check('U1','C111')
        for ref, cid in [('U1','C222'),('U2','C111')]:
            with self.assertRaisesRegex(ValueError, 'CHIP_TARGET_MISMATCH'):
                auth.check(ref, cid)

    def test_ambiguous_protection_is_preview(self):
        for q in ('全板降本，保留敏感件','only replace capacitors','只替换电阻','replace U1-U2'):
            self.assertFalse(authorize(q, self.digest).write_intent)


class EvidenceTests(unittest.TestCase):
    def test_shunt_without_current(self):
        self.assertFalse(verify_resistor_stress(.01, None, {}).passed)

    def test_jumper_without_rating(self):
        self.assertFalse(verify_resistor_stress(0, 0, {}).passed)

    def test_unknown_delta(self):
        self.assertFalse(verify_resistor_stress(10000, None, {}).passed)

    def test_minimum_resistance(self):
        props = {'Power':'100mW','Voltage Rating':'50V','Tolerance':'5%'}
        self.assertEqual(verify_resistor_stress(1000, 7, props).code, 'RESISTOR_POWER_EXCEEDED')

    def test_bipolar(self):
        nets = ['+12V','-12V']
        bounds = {n:{'confirmed_upper_v':infer_net_voltage_from_name(n)} for n in nets}
        self.assertEqual(voltage_span(nets, bounds), 24)

    def test_internal_high_voltage(self):
        model = Mock(components=[], nets={'HV_INTERNAL':[], 'GND':[]})
        decision = {'rail_voltages':{'HV_INTERNAL':3.3}}
        qualify_rail_limits(model,decision,None,None)
        self.assertIsNone(voltage_span(model.nets,decision['rail_evidence']))

    def test_conflicting_manual(self):
        for other in (.8,1.1):
            for gap in ('\n', ', '):
                with self.assertRaisesRegex(ValueError, 'VREF_CONFLICT'):
                    _extract_text(f'Vref 0.6 V{gap}Example Vref {other} V', DatasheetFacts())

    def test_c89358_wj202107_page_two(self):
        chip = CHIP_KNOWLEDGE['C89358']
        self.assertEqual({p.name:p.absolute_max_v for p in chip.pin_limits}, {'EN':17,'VIN':17,'FB':6})
        self.assertFalse(find_chip_pin_overvoltages(chip,{'4':'EN'},{'EN':12}))
        self.assertTrue(find_chip_pin_overvoltages(chip,{'4':'EN'},{'EN':18})[0].absolute_limit)

    def test_capacitor_unknowns_and_drift(self):
        for coeff, package, value in [('Y5V','0603','1uF'), ('X5R','0603','1uF'), ('','0603','1uF'),
                                      ('X7R','','1uF'),('X7R','0603','1.01uF')]:
            props = {'Temperature Coefficient':coeff,'Supplier Footprint':package,'Voltage Rating':'50V',
                     'Value':value,'JLCPCB Part Class':'Basic Part'}
            self.assertFalse(verify_candidate_safety(component_kind='capacitor',role='decoupling',
                rail_voltage_v=3.3,expected_footprint='0603',expected_value_str='1uF',
                original_props={'Description':'X7R'},candidate_props=props).passed)

    def test_small_ldo_output_and_ground_aliases(self):
        ic = part('U1', '', 'OUT')
        ic.pin_names = {'1':'VOUT'}
        ic.raw_properties['Description'] = 'LDO'
        for ground in ('AGND','DGND','PGND','GND','VSS'):
            self.assertIn('C2A', identify_sensitive_capacitors([ic,part('C2A','1uF','OUT',ground)]))
