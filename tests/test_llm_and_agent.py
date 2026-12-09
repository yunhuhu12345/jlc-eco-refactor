"""单元测试：验证多模型 JSON 提取容错（含 <think> 块剥离）、电压锚点交叉护栏与芯片平替参数解析."""

from __future__ import annotations

import unittest

from jlc_eco_refactor.llm_router import (
    extract_json_object,
    infer_vendor_from_model_name,
    normalize_topology_decision,
)
from jlc_eco_refactor.refactor_agent import parse_chip_swap_arg


class TestLlmAndAgent(unittest.TestCase):
    def test_extract_json_with_reasoning_think_tags(self) -> None:
        raw = """<think>
让我先分析一下 VIN_24V 和 FB 分压网络...
</think>
```json
{
  "rail_voltages": {"VIN_24V": 24.0, "GND": 0.0},
  "component_roles": {"C1": {"role": "hv_input_filter", "max_voltage_v": 24.0, "reason": "input cap"}},
  "feedback_dividers": []
}
```"""
        parsed = extract_json_object(raw)
        self.assertEqual(parsed["rail_voltages"]["VIN_24V"], 24.0)

    def test_conservative_voltage_safety_guardrail(self) -> None:
        # 即使某个轻量模型误把 VIN_24V 低估成 5.0V，交叉护栏也会依据确定性网络锚点拉回 24.0V！
        digest = {
            "project": "guardrail_test",
            "nets": {"VIN_24V": ["C1.1"], "GND": ["C1.2"]},
            "components": [
                {"designator": "C1", "value": "100nF", "pins": {"1": "VIN_24V", "2": "GND"}}
            ],
        }
        weak_llm_out = {
            "rail_voltages": {"VIN_24V": 5.0, "GND": 0.0},
            "component_roles": {"C1": {"role": "decoupling", "max_voltage_v": 5.0, "reason": "guess"}},
            "feedback_dividers": [],
        }
        merged = normalize_topology_decision(weak_llm_out, digest)
        self.assertEqual(merged["rail_voltages"]["VIN_24V"], 24.0)
        self.assertEqual(merged["component_roles"]["C1"]["max_voltage_v"], 24.0)

    def test_vendor_inference_and_swap_arg_parser(self) -> None:
        self.assertEqual(infer_vendor_from_model_name("grok-3-mini"), "xAI")
        self.assertEqual(infer_vendor_from_model_name("MiniMax-Text-01"), "MiniMax")
        self.assertEqual(infer_vendor_from_model_name("glm-4-flash"), "GLM")

        req = parse_chip_swap_arg("u1:c2837493:vref=0.6,vout=3.3")
        self.assertEqual(req.designator, "U1")
        self.assertEqual(req.target_lcsc_id, "C2837493")
        self.assertAlmostEqual(req.new_vref_v or 0.0, 0.6)
        self.assertAlmostEqual(req.target_vout_v or 0.0, 3.3)


if __name__ == "__main__":
    unittest.main()
