"""Offline electrical topology checks for the reproducible Case 9 recipe."""

from collections import defaultdict
from pathlib import Path
import sys
import unittest

from jlc_eco_refactor.electrical_solver import verify_candidate_safety
from jlc_eco_refactor.eprj3_parser import (
    ComponentNode,
    Eprj3ProjectModel,
    build_llm_topology_digest,
    prune_llm_topology_digest,
)
from jlc_eco_refactor.refactor_agent import identify_sensitive_capacitors

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from case9_stm32_design import (  # noqa: E402
    ANALOG,
    BUS,
    COSTDOWN_SKUS,
    FB,
    GROUND,
    MCU,
    NAME,
    NC,
    PAGES,
    PARTS,
    POWER,
    PRIMARY,
    RAIL_LIMITS,
    REVIEW_SKU,
    VIN,
)


def manifest_model():
    """Use manifest wiring with the small amount of metadata the role rules need."""
    values = {
        "C9": "22uF", "C10": "22uF", "C13": "22pF",
        "C17": "18pF", "C18": "18pF", "C19": "100nF",
    }
    pin_names = {
        "U1": {"3": "FB", "4": "EN", "5": "VIN", "6": "SW"},
        "U3": {"5": "PD0-OSC_IN", "6": "PD1-OSC_OUT", "7": "NRST", "8": "VSSA", "9": "VDDA"},
    }
    # These are the connector pin IDs for the merged-pad representation. Omit
    # alternate identifiers of the same physical pad from the offline model.
    usb_pins = {
        "A1B12", "B1A12", "A4B9", "B4A9", "A5", "B5", "A6", "B6",
        "A7", "B7", "A8", "B8", "S1", "S2", "S3", "S4",
    }
    components = []
    nets = defaultdict(list)
    for page, ref, part, _, _, mapping in PARTS:
        connected = {
            pin: net for pin, net in mapping.items()
            if net != NC and (ref != "J2" or pin in usb_pins)
        }
        components.append(ComponentNode(
            ref, ref, "Schematic1", page, value=values.get(ref, ""), supplier_part=part,
            part_class="Extended Part" if part in (*COSTDOWN_SKUS, REVIEW_SKU) else "Basic Part",
            pin_nets=connected, pin_names=pin_names.get(ref, {}),
        ))
        for pin, net in connected.items():
            nets[net].append(f"{ref}.{pin}")
    return Eprj3ProjectModel(
        Path("."), Path(NAME + ".eprj3"), NAME, {}, components=components, nets=dict(nets),
    )


class Case9TopologyTests(unittest.TestCase):
    def setUp(self):
        self.model = manifest_model()
        self.by_ref = {row.designator: row for row in self.model.components}

    def test_70_unique_parts_and_two_complete_skus_span_all_pages(self):
        self.assertGreaterEqual(len(self.model.components), 64)
        self.assertLessEqual(len(self.model.components), 70)
        self.assertEqual(len(self.by_ref), len(self.model.components))
        self.assertEqual({row.page_name for row in self.model.components}, set(PAGES))
        self.assertTrue(all(len(items) >= 2 for items in self.model.nets.values()))
        for sku in COSTDOWN_SKUS:
            rows = [row for row in self.model.components if row.supplier_part == sku]
            self.assertEqual({row.page_name for row in rows}, {POWER, MCU, BUS})

    def test_sensitive_roles_follow_manifest_physical_connections(self):
        roles = identify_sensitive_capacitors(self.model.components)
        expected = {
            "C9": "regulator_output_bulk", "C10": "regulator_output_bulk",
            "C13": "feedback_feedforward", "C17": "crystal_load",
            "C18": "crystal_load", "C19": "startup_reset_rc",
        }
        for ref, role in expected.items():
            self.assertEqual(roles[ref]["sensitive_role"], role)
            self.assertTrue(roles[ref]["review_required"])
        self.assertEqual(set(self.by_ref["C13"].pin_nets.values()), {FB, PRIMARY})
        for cap, pin, crystal_pin in (("C17", "5", "1"), ("C18", "6", "3")):
            net = self.by_ref["U3"].pin_nets[pin]
            self.assertEqual(self.by_ref["Y1"].pin_nets[crystal_pin], net)
            self.assertEqual(set(self.by_ref[cap].pin_nets.values()), {net, GROUND})
        self.assertEqual(set(self.by_ref["R7"].pin_nets.values()), {"NRST", PRIMARY})
        self.assertEqual(set(self.by_ref["C19"].pin_nets.values()), {"NRST", GROUND})

    def test_large_board_pruning_retains_physical_anchors(self):
        roles = identify_sensitive_capacitors(self.model.components)
        full = build_llm_topology_digest(self.model)
        projected = prune_llm_topology_digest(
            self.model, full, rail_limits=RAIL_LIMITS,
            target_designators={"U1"}, sensitive_designators=set(roles),
        )
        retained = {item["designator"]: item["pins"] for item in projected["components"]}
        for net in (VIN, ANALOG, FB, "OSC_IN", "OSC_OUT", "NRST"):
            self.assertIn(net, projected["nets"])
        self.assertEqual(retained["U1"], self.by_ref["U1"].pin_nets)
        self.assertEqual({retained["U3"][pin] for pin in ("5", "6", "7", "9")},
                         {"OSC_IN", "OSC_OUT", "NRST", ANALOG})
        self.assertTrue(set(roles) <= retained.keys())
        metrics = projected["subgraph_pruning"]
        self.assertEqual(metrics["full_component_count"], len(full["components"]))
        self.assertLess(metrics["pruned_digest_bytes"], metrics["full_digest_bytes"])

    def test_five_intrinsic_protections_with_offline_candidate_fixtures(self):
        # These candidates are deliberately unsafe test records, not live SKU claims.
        voltage_by_net = {**RAIL_LIMITS, "ADC_DIV": 2.52}
        cases = (
            ("C3", "capacitor", "150pF", "0603", "ADC_DIV", "C0G", {"Temperature Coefficient": "X7R"},
             "DIELECTRIC_DOWNGRADE_BLOCKED"),
            ("C9", "capacitor", "22uF", "1206", PRIMARY, "X7R", {"Temperature Coefficient": "X5R"},
             "DIELECTRIC_DOWNGRADE_BLOCKED"),
            ("C10", "capacitor", "22uF", "CASE-C", PRIMARY, "Tantalum", {"Temperature Coefficient": "X7R"},
             "POLARIZED_CAP_PROTECTED"),
            ("R15", "resistor", "10k", "0603", "ADC_IN", "±0.05%", {"Tolerance": "±1%"},
             "TOLERANCE_DOWNGRADE_BLOCKED"),
            ("C1", "capacitor", "100nF", "0603", VIN, "X7R",
             {"Temperature Coefficient": "X7R", "Voltage Rating": "16V"}, None),
        )
        for ref, kind, value, footprint, rail, source, candidate, expected_code in cases:
            with self.subTest(ref=ref):
                self.assertIn(rail, self.by_ref[ref].pin_nets.values())
                result = verify_candidate_safety(
                    component_kind=kind, role="industrial_protection",
                    rail_voltage_v=voltage_by_net[rail], expected_footprint=footprint, expected_value_str=value,
                    original_props={"Description": source, "Tolerance": source},
                    candidate_props={
                        "JLCPCB Part Class": "Basic Part", "Supplier Footprint": footprint,
                        "Value": value, "Voltage Rating": "50V", **candidate,
                    },
                )
                self.assertFalse(result.passed)
                if expected_code is None:
                    self.assertIn("22.68V", result.reason)
                    self.assertIn("16V", result.reason)
                else:
                    self.assertEqual(result.code, expected_code)

    def test_usb_uart_and_can_have_separate_physical_paths(self):
        expected = {
            "U4": {"5": "USB_DP", "6": "USB_DM", "16": "USB_3V3"},
            "U5": {"1": "USB_3V3", "6": "USART1_RX", "7": "USART1_TX", "8": PRIMARY},
            "U3": {"30": "USART1_TX", "31": "USART1_RX", "32": "CAN_RX", "33": "CAN_TX"},
            "U8": {"1": "CAN_TX", "4": "CAN_RX", "6": "CANL", "7": "CANH"},
        }
        for ref, pins in expected.items():
            self.assertEqual({pin: self.by_ref[ref].pin_nets[pin] for pin in pins}, pins)
        for net in ("USB_DP", "USB_DM"):
            self.assertFalse(any(endpoint.startswith("U3.") for endpoint in self.model.nets[net]))


if __name__ == "__main__":
    unittest.main()
