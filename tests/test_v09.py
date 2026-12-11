from collections import defaultdict
from copy import deepcopy
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from jlc_eco_refactor.approval import estimated_diff, sku_bundles
from jlc_eco_refactor.eprj3_parser import (
    ComponentNode, Eprj3ProjectModel, build_llm_topology_digest, prune_llm_topology_digest,
)
from jlc_eco_refactor.llm_router import LlmConfig, LlmRouter, validate_ask_plan
from jlc_eco_refactor.refactor_agent import identify_sensitive_capacitors


def fixture(passives=65):
    def part(ref, pins, names=None, part_class="Basic Part", lcsc="C100", **kwargs):
        return ComponentNode(ref, ref, "Board", "Power", pin_nets=pins, pin_names=names or {},
                             part_class=part_class, supplier_part=lcsc, **kwargs)

    mcu_pins = {str(i): f"DATA_{i}" for i in range(1, 105)}
    mcu_pins.update({"1": "VDD_3V3", "2": "CHIP_PU", "3": "OSC_P", "4": "OSC_N"})
    fpc_pins = {str(i): f"DATA_{i}" for i in range(1, 32)}
    fpc_pins["1"] = "VBUS"
    parts = [
        part("U1", mcu_pins, {"1": "VDD", "2": "CHIP_PU", "3": "XTAL_P", "4": "XTAL_N"}),
        part("U2", {"1": "VIN_AUX", "2": "SW_NODE", "3": "DIVIDER", "4": "GND"},
             {"1": "VIN", "2": "SW", "3": "FB", "4": "GND"}),
        part("U3", {"1": "PWR_IN", "2": "SYS_BUS"}, raw_properties={"Type": "Power Switch"}),
        part("U4", {"1": "SYS_BUS", "2": "ALERT"}, raw_properties={"Type": "Voltage Monitor"}),
        part("X1", {"1": "OSC_P", "2": "OSC_N"}),
        part("J201", fpc_pins),
        part("J1", {"1": "VIN_AUX", "2": "GND"}),
        part("L1", {"1": "SW_NODE", "2": "VDD_3V3"}),
        part("D1", {"1": "PWR_IN", "2": "GND"}),
        part("Q1", {"1": "PWR_IN", "2": "ALERT"}),
        part("R1", {"1": "VDD_3V3", "2": "DIVIDER"}),
        part("R2", {"1": "DIVIDER", "2": "GND"}),
        part("R3", {"1": "CHIP_PU", "2": "VDD_3V3"}),
        part("C1", {"1": "VIN_AUX", "2": "GND"}, value="1uF"),
        part("C2", {"1": "VDD_3V3", "2": "GND"}, value="22uF"),
        part("C3", {"1": "VDD_3V3", "2": "DIVIDER"}, value="22pF", lcsc="C91701", part_class="Extended Part"),
        part("C4", {"1": "CHIP_PU", "2": "GND"}, value="1uF", lcsc="C700", part_class="Extended Part"),
        part("C5", {"1": "PWR_IN", "2": "GND"}, value="1uF", lcsc="C700", part_class="Extended Part"),
    ]
    for i in range(30, 30 + passives):
        parts.append(part(f"R{i}", {"1": f"GPIO_RX_{i}", "2": f"DATA_{i}"}))
    nets = defaultdict(list)
    for c in parts:
        for pin, net in c.pin_nets.items():
            nets[net].append(f"{c.designator}.{pin}")
    return Eprj3ProjectModel(Path("."), Path("board.eprj3"), "fixture", {}, components=parts, nets=dict(nets))


class SubgraphTests(unittest.TestCase):
    def test_small_board_unchanged_including_threshold(self):
        for passives in (0, 12):
            model = fixture(passives)
            digest = build_llm_topology_digest(model)
            self.assertIs(prune_llm_topology_digest(model, digest), digest)
            self.assertNotIn("subgraph_pruning", digest)

    def test_large_board_preserves_power_candidates_and_reduces_gpio(self):
        model = fixture()
        full = build_llm_topology_digest(model)
        snapshot = deepcopy(full)
        projected = prune_llm_topology_digest(model, full, rail_limits={"VBUS": 5.25})
        by_ref = {c["designator"]: c for c in projected["components"]}
        self.assertTrue({"U1", "U2", "U3", "U4", "C1", "C2", "C3", "C4", "C5", "L1", "D1", "Q1",
                         "J1", "J201", "X1", "R1", "R2", "R3"} <= by_ref.keys())
        self.assertEqual(set(by_ref["U1"]["pins"].values()), {"VDD_3V3", "CHIP_PU", "OSC_P", "OSC_N"})
        self.assertEqual(by_ref["U1"]["omitted_pin_count"], 100)
        self.assertEqual(by_ref["J201"]["pins"], {"1": "VBUS"})
        self.assertEqual(by_ref["J201"]["omitted_pin_count"], 30)
        self.assertIn("VIN_AUX", projected["external_supply_without_declared_limit"])
        self.assertNotIn("VBUS", projected["external_supply_without_declared_limit"])
        for ref in ("C3", "C4", "C5"):
            self.assertEqual(by_ref[ref]["pins"], next(c.pin_nets for c in model.components if c.designator == ref))
        metrics = projected["subgraph_pruning"]
        self.assertEqual(metrics["full_component_count"], 83)
        self.assertEqual(metrics["omitted_basic_passive_count"], 65)
        self.assertGreater(metrics["omitted_signal_net_count"], 0)
        self.assertGreater(metrics["digest_reduction_pct"], 50)
        self.assertEqual(full, snapshot)

    def test_shared_passive_specs_keep_instance_conflicts_inline(self):
        model = fixture()
        by_ref = {c.designator: c for c in model.components}
        for ref, sku, rated in (("R1","C301","50V"), ("R2","C301","50V"),
                                ("R3","C302","50V"), ("C1","C302","25V")):
            comp = by_ref[ref]
            comp.supplier_part, comp.voltage_rating, comp.footprint = sku, rated, "0603"
        full = build_llm_topology_digest(model)
        projected = prune_llm_topology_digest(model, full)
        parts = {c["designator"]: c for c in projected["components"]}
        self.assertEqual(projected["shared_basic_passive_specs"]["C301"]["rated_v"], "50V")
        self.assertNotIn("rated_v", parts["R2"])
        self.assertNotIn("C302", projected["shared_basic_passive_specs"])
        self.assertEqual((parts["R3"]["rated_v"],parts["C1"]["rated_v"]), ("50V","25V"))

    def test_explicit_targets_retain_full_pins_and_one_hop(self):
        model = fixture()
        model.components.append(ComponentNode("near", "R25", "Board", "Power", part_class="Basic Part",
                                               pin_nets={"1": "GPIO_RX_30", "2": "LOCAL"}))
        model.nets["GPIO_RX_30"].append("R25.1")
        model.nets["LOCAL"] = ["R25.2"]
        full = build_llm_topology_digest(model)
        pruned = prune_llm_topology_digest(model, full, target_designators={"r30"})
        refs = {c["designator"]: c for c in pruned["components"]}
        self.assertEqual(refs["R30"]["pins"], {"1":"GPIO_RX_30", "2":"DATA_30"})
        self.assertIn("R25", refs)
        self.assertIn("R25.1", pruned["nets"]["GPIO_RX_30"])

    def test_sparse_cloud_decision_normalizes_against_full_topology(self):
        model = fixture()
        full = build_llm_topology_digest(model)
        pruned = prune_llm_topology_digest(model, full, rail_limits={"VIN_AUX": 12.6})
        decision = {"rail_voltages":{"VDD_3V3":3.3}, "unknown_supply_nets":["PWR_IN"], "chip_swaps":[],
                    "run_basic_costdown":True, "component_roles":{"C4":{"role":"decoupling"}},
                    "feedback_dividers":[], "explanation_zh":"供电受限的器件暂缓"}
        self.assertEqual(validate_ask_plan(decision), decision)
        with TemporaryDirectory() as directory:
            router = LlmRouter(LlmConfig("https://gateway.test/v1", "fixture-api", "test-model"), log_dir=directory)
            with patch.object(router, "_call_remote_api", return_value=(json.dumps(decision), "test-model", {})) as call:
                result, audit = router.plan_ask(full,"全板降本",{},request_digest=pruned)
            data = call.call_args.kwargs
            self.assertNotIn("DATA_104", data["messages"][0]["content"])
            self.assertIn("只输出保留摘要", data["system_prompt"])
            self.assertIn("R94", result["component_roles"])
            self.assertEqual(audit["model_fields"], decision)
            self.assertEqual(audit["subgraph_pruning"], pruned["subgraph_pruning"])
        sensitive = identify_sensitive_capacitors(model.components)
        self.assertEqual(sensitive["C3"]["sensitive_role"], "feedback_feedforward")
        self.assertEqual(sensitive["C4"]["sensitive_role"], "startup_reset_rc")
        bom = {(c.schematic_name, c.page_name, c.designator): (c.supplier_part, c.part_class)
               for c in model.components}
        selected = {"schematic_name":"Board","page_name":"Power","designator":"C4","old_part_class":"Extended Part",
                    "old_supplier_part":"C700","target_lcsc_id":"C101","target_part_class":"Basic Part"}
        self.assertEqual(estimated_diff(bom,[selected])["estimated_saved_feeder_fee_cny"], 0)
        group = {"kind":"basic_costdown","group_id":"basic-C4","actions":[selected]}
        self.assertEqual(sku_bundles([group],bom,[],sensitive)["C700"]["total_instances"], 2)


class TruncationTests(unittest.TestCase):
    def test_sse_finish_reason_is_preserved(self):
        output = LlmRouter._parse_openai_sse_lines([
            b'data: {"choices":[{"delta":{"content":"{}"},"finish_reason":"length"}]}',
            b'data: [DONE]',
        ])
        self.assertEqual(output["choices"][0]["finish_reason"], "length")
        output = LlmRouter._parse_openai_sse_lines([
            b'data: {"choices":[{"delta":{"content":"{}"}}]}',
        ])
        self.assertEqual(output["choices"][0]["finish_reason"], "incomplete_stream")

    def test_valid_json_with_length_finish_is_retried_and_audited(self):
        data = {"rail_voltages":{}, "component_roles":{}}
        with TemporaryDirectory() as directory:
            router = LlmRouter(LlmConfig("https://gateway.test/v1", "fixture-api", "mock"), log_dir=directory)
            with patch.object(router, "_call_remote_api", side_effect=[
                (json.dumps(data), "mock", {"finish_reason":"length"}),
                (json.dumps(data), "mock", {"finish_reason":"stop"}),
            ]) as remote:
                _, audit = router.analyze_topology({"components": [], "nets": {}})
            self.assertEqual(remote.call_count, 2)
            self.assertEqual((audit["truncated_attempts"], audit["correction_requests"]), (1, 1))
            self.assertTrue(audit["attempts"][0]["truncated"])

    def test_native_anthropic_token_cap_falls_back_on_provider_limit(self):
        class Reply(io.BytesIO):
            headers = {"Content-Type": "application/json"}

        response = Reply(json.dumps({"model":"claude-fixture","content":[{"type":"text", "text":"{}"}],
                                     "stop_reason":"end_turn"}).encode())
        error = HTTPError("https://api.anthropic.com/v1/messages", 400, "bad request", {},
                          io.BytesIO(b'{"error":{"message":"max_tokens exceeds maximum of 4096"}}'))
        with TemporaryDirectory() as directory:
            router = LlmRouter(LlmConfig("https://api.anthropic.com/v1", "fixture-api", "claude-fixture"), log_dir=directory)
            with patch("urllib.request.build_opener") as factory:
                factory.return_value.open.side_effect = [error, response]
                _, _, usage = router._call_remote_api(system_prompt="test", messages=[])
            self.assertEqual([json.loads(c.args[0].data)["max_tokens"] for c in factory.return_value.open.call_args_list],
                             [8192, 4096])
            self.assertTrue(usage["output_limit_fallback"])
            self.assertEqual(usage["finish_reason"], "end_turn")
