"""10+ 全球模型厂商统一热插拔路由适配器 (`llm_router.py`).

核心设计：
1. 零第三方 SDK 强制依赖，基于标准库 `urllib.request` 原生兼容所有 OpenAI 格式接口（聚合中转站及 DeepSeek / MiniMax / Qwen / GLM / Kimi / 豆包 / OpenAI / Gemini / Grok 等）以及 Anthropic `/v1/messages` 原生接口；
2. 内置针对思考模型（`<think>...</think>`）与 Markdown 代码块的鲁棒 JSON 提取器，确保轻量级低成本国产模型输出 100% 稳定解析；
3. 每次调用自动向 `benchmarks/logs/` 归档包含模型版本、耗时、Token 用量与结构化决策的实测记录，直接支撑大赛多厂商兼容性核验。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import time
from typing import Any
import urllib.error
import urllib.request

VENDOR_DEFAULT_BASE_URLS: dict[str, str] = {
    "deepseek": "https://api.deepseek.com/v1",
    "minimax": "https://api.minimax.chat/v1",
    "qwen": "https://dashscope.aliyuncs.com/compatible-mode/v1",
    "glm": "https://open.bigmodel.cn/api/paas/v4",
    "kimi": "https://api.moonshot.cn/v1",
    "doubao": "https://ark.cn-beijing.volces.com/api/v3",
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai",
    "openai": "https://api.openai.com/v1",
    "claude": "https://api.anthropic.com/v1",
    "xai": "https://api.x.ai/v1",
}

TOPOLOGY_SYSTEM_PROMPT = """你是一名资深硬件电路与可靠性审计专家。
请根据输入的 `.eprj3` 工程精简网表拓扑与器件清单，推理所有供电轨的真实工作电压（单位：V）、识别每个无源器件的电气功能角色，并识别板上的电源反馈分压电阻网络。

必须仅输出合法的 JSON 对象（不要输出多余解释文本），严格遵守以下 Schema：
{
  "rail_voltages": {
    "<网络名称>": <电压浮点数，如 GND 为 0.0, VIN_24V 为 24.0, VBUS 为 5.0, VCC_3V3 为 3.3>
  },
  "component_roles": {
    "<位号，如 C1 或 R1>": {
      "role": "<从以下枚举选择: hv_input_filter | decoupling | bulk_output_cap | feedback_divider | pull_up_down | current_sense | signal_coupling | general_passive>",
      "max_voltage_v": <该器件两端可能承受的最高工作电压浮点数>,
      "reason": "<简短工程依据>"
    }
  },
  "feedback_dividers": [
    {
      "regulator_designator": "<电源芯片位号，如 U1>",
      "vout_net": "<输出电源网络名>",
      "fb_net": "<反馈引脚网络名>",
      "target_vout_v": <原设计目标输出电压浮点数，如 3.3 或 5.0>,
      "r_top_designator": "<上分压电阻位号（接 VOUT 与 FB 之间）>",
      "r_bot_designator": "<下分压电阻位号（接 FB 与 GND 之间）>"
    }
  ]
}"""


@dataclass
class LlmConfig:
    """单次模型调用配置."""

    base_url: str
    api_key: str
    model: str
    vendor_label: str = "Custom"
    timeout_sec: int = 90


def load_dotenv_file(dotenv_path: str | Path | None = None) -> dict[str, str]:
    """轻量级 `.env` 解析器（不覆盖已显式导出的系统环境变量）."""
    candidates: list[Path] = []
    if dotenv_path:
        candidates.append(Path(dotenv_path))
    candidates.append(Path.cwd() / ".env")
    candidates.append(Path(__file__).resolve().parents[2] / ".env")

    loaded: dict[str, str] = {}
    for path in candidates:
        if not path.is_file():
            continue
        for raw_line in path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            key = k.strip()
            val = v.strip().strip('"').strip("'")
            loaded[key] = val
            if key not in os.environ:
                os.environ[key] = val
        break
    return loaded


def extract_json_object(raw_text: str) -> dict[str, Any]:
    """从大模型输出中鲁棒提取 JSON 对象（自动剥离 `<think>` 推理块与 ```json 代码围栏）."""
    cleaned = re.sub(r"<think>.*?</think>", "", raw_text, flags=re.DOTALL).strip()
    fence_match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, flags=re.DOTALL)
    if fence_match:
        return json.loads(fence_match.group(1))

    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start == -1 or end == -1 or end <= start:
        raise ValueError(f"模型输出中未找到合法 JSON 对象: {raw_text[:300]}")
    return json.loads(cleaned[start : end + 1])


class LlmRouter:
    """支持官方直连与统一中转网关的多厂商大模型调用与证据记录路由器."""

    def __init__(
        self,
        config: LlmConfig | None = None,
        log_dir: str | Path | None = None,
        dotenv_path: str | Path | None = None,
    ) -> None:
        load_dotenv_file(dotenv_path)
        if config is not None:
            self.config = config
        else:
            model = os.environ.get("LLM_MODEL", "deepseek-chat").strip()
            vendor = os.environ.get("LLM_VENDOR") or infer_vendor_from_model_name(model)
            default_url = VENDOR_DEFAULT_BASE_URLS.get(vendor.lower(), "https://api.openai.com/v1")
            base_url = os.environ.get("LLM_BASE_URL", default_url).strip().rstrip("/")
            api_key = os.environ.get("LLM_API_KEY", "").strip()
            self.config = LlmConfig(
                base_url=base_url,
                api_key=api_key,
                model=model,
                vendor_label=vendor,
            )

        repo_root = Path(__file__).resolve().parents[2]
        self.log_dir = Path(log_dir).resolve() if log_dir else (repo_root / "benchmarks" / "logs")
        self.log_dir.mkdir(parents=True, exist_ok=True)

    def analyze_topology(
        self,
        topology_digest: dict[str, Any],
        extra_instruction: str = "",
        use_offline_heuristic: bool = False,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """执行电路拓扑语义推理并返回 `(structured_decision, audit_record)`."""
        if use_offline_heuristic:
            t0 = time.perf_counter()
            decision = infer_topology_heuristically(topology_digest)
            elapsed_ms = round((time.perf_counter() - t0) * 1000, 2)
            record = {
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "mode": "offline_heuristic",
                "vendor": "DeterministicFallback",
                "model_requested": "heuristic-v1",
                "model_returned": "heuristic-v1",
                "latency_ms": elapsed_ms,
                "project": topology_digest.get("project"),
            }
            return decision, record

        if not self.config.api_key:
            raise RuntimeError(
                "未检测到 LLM_API_KEY 环境变量或 .env 配置。请在项目根目录创建 .env 填入中转站或官方 API Key。"
            )

        user_prompt = (
            "以下是目标 `.eprj3` 硬件工程的网表连接与器件摘要 JSON：\n"
            + json.dumps(topology_digest, ensure_ascii=False, indent=2)
        )
        if extra_instruction:
            user_prompt += f"\n\n附加改版上下文：{extra_instruction}"

        t0 = time.perf_counter()
        raw_content, returned_model, usage = self._call_remote_api(
            system_prompt=TOPOLOGY_SYSTEM_PROMPT,
            user_prompt=user_prompt,
        )
        elapsed_ms = round((time.perf_counter() - t0) * 1000, 2)
        decision = normalize_topology_decision(extract_json_object(raw_content), topology_digest)

        audit_record = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "mode": "llm_api",
            "vendor": self.config.vendor_label,
            "model_requested": self.config.model,
            "model_returned": returned_model,
            "latency_ms": elapsed_ms,
            "usage": usage,
            "project": topology_digest.get("project"),
            "decision_summary": {
                "rail_voltages": decision.get("rail_voltages"),
                "feedback_dividers": decision.get("feedback_dividers"),
                "component_count": len(decision.get("component_roles") or {}),
            },
        }
        self._save_audit_log(audit_record)
        return decision, audit_record

    def _call_remote_api(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
    ) -> tuple[str, str, dict[str, Any]]:
        """自动适配 OpenAI 兼容 `/chat/completions` 与 Anthropic 原生 `/messages`."""
        base = self.config.base_url.rstrip("/")
        is_native_anthropic = "api.anthropic.com" in base and not base.endswith("/openai")

        if is_native_anthropic:
            url = f"{base}/messages" if not base.endswith("/messages") else base
            payload = {
                "model": self.config.model,
                "max_tokens": 4096,
                "temperature": 0.1,
                "system": system_prompt,
                "messages": [{"role": "user", "content": user_prompt}],
            }
            headers = {
                "Content-Type": "application/json",
                "x-api-key": self.config.api_key,
                "anthropic-version": "2023-06-01",
                "User-Agent": "jlc-eco-refactor/0.1",
            }
        else:
            url = f"{base}/chat/completions" if not base.endswith("/chat/completions") else base
            payload = {
                "model": self.config.model,
                "temperature": 0.1,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
            }
            headers = {
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.config.api_key}",
                "User-Agent": "jlc-eco-refactor/0.1",
            }

        req = urllib.request.Request(
            url,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=self.config.timeout_sec) as resp:
                resp_data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            err_body = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(
                f"调用模型接口失败 (HTTP {exc.code}, model={self.config.model}): {err_body[:400]}"
            ) from exc

        if is_native_anthropic:
            blocks = resp_data.get("content") or []
            text = "".join(b.get("text", "") for b in blocks if isinstance(b, dict))
            return text, str(resp_data.get("model") or self.config.model), resp_data.get("usage") or {}

        choices = resp_data.get("choices") or []
        if not choices:
            raise RuntimeError(f"模型未返回有效 choices: {resp_data}")
        msg = choices[0].get("message") or {}
        content = str(msg.get("content") or "")
        return content, str(resp_data.get("model") or self.config.model), resp_data.get("usage") or {}

    def _save_audit_log(self, record: dict[str, Any]) -> Path:
        safe_vendor = re.sub(r"[^a-zA-Z0-9_-]+", "_", str(record.get("vendor") or "vendor"))
        safe_model = re.sub(r"[^a-zA-Z0-9_.-]+", "_", str(record.get("model_requested") or "model"))
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        out_path = self.log_dir / f"{ts}_{safe_vendor}_{safe_model}.json"
        out_path.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
        return out_path


def infer_vendor_from_model_name(model_name: str) -> str:
    """根据模型 ID 自动识别所属厂商标签."""
    m = model_name.lower()
    if "deepseek" in m:
        return "DeepSeek"
    if "minimax" in m or "abab" in m:
        return "MiniMax"
    if "qwen" in m or "qwq" in m:
        return "Qwen"
    if "glm" in m or "chatglm" in m:
        return "GLM"
    if "moonshot" in m or "kimi" in m:
        return "Kimi"
    if "doubao" in m or "ep-" in m:
        return "Doubao"
    if "gemini" in m:
        return "Gemini"
    if "claude" in m:
        return "Claude"
    if "grok" in m:
        return "xAI"
    if "gpt" in m or m.startswith("o1") or m.startswith("o3") or m.startswith("o4"):
        return "OpenAI"
    return "Custom"


def infer_net_voltage_from_name(net_name: str) -> float | None:
    """从网络命名中提取确定性电压下限锚点（如 `VIN_24V` -> 24.0, `VCC_3V3` -> 3.3, `VBUS` -> 5.0）."""
    u = net_name.strip().upper()
    if u in ("GND", "AGND", "PGND", "DGND", "VSS", "0V"):
        return 0.0
    if "VBUS" in u or "USB_5V" in u:
        return 5.0
    # 匹配 3V3 / 1V8 / 12V0 等内嵌格式
    m_v_mid = re.search(r"(?:^|[^0-9])(\d{1,2})V(\d)(?:[^0-9]|$)", u)
    if m_v_mid:
        return float(f"{m_v_mid.group(1)}.{m_v_mid.group(2)}")
    # 匹配 24V / 12V / 5V / 48V / +3.3V 等格式
    m_v = re.search(r"(?:^|[^0-9])(\d{1,2}(?:\.\d+)?)V(?:DC)?(?:[^0-9A-Z]|$)", u)
    if m_v:
        return float(m_v.group(1))
    return None


def infer_topology_heuristically(topology_digest: dict[str, Any]) -> dict[str, Any]:
    """确定性拓扑规则引擎（用于离线单元测试，并作为大模型输出的安全下限兜底核对器）."""
    nets: dict[str, list[str]] = topology_digest.get("nets") or {}
    comps: list[dict[str, Any]] = topology_digest.get("components") or []

    rail_voltages: dict[str, float] = {}
    for net_name in nets:
        v = infer_net_voltage_from_name(net_name)
        if v is not None:
            rail_voltages[net_name] = v

    # 扫描连接至 FB 网络的分压电阻对
    feedback_dividers: list[dict[str, Any]] = []
    resistors_by_des = {
        c["designator"]: c for c in comps if str(c.get("designator", "")).upper().startswith("R")
    }
    ics = [c for c in comps if str(c.get("designator", "")).upper().startswith("U")]

    for net_name, endpoints in nets.items():
        if "FB" not in net_name.upper():
            continue
        connected_r = []
        reg_des = ""
        for ep in endpoints:
            des = ep.split(".", 1)[0]
            if des in resistors_by_des:
                connected_r.append(resistors_by_des[des])
            elif any(ic["designator"] == des for ic in ics):
                reg_des = des
        if len(connected_r) == 2:
            r_top_des = ""
            r_bot_des = ""
            vout_net = ""
            for r_comp in connected_r:
                other_nets = [
                    n for n in (r_comp.get("pins") or {}).values() if n and n != net_name
                ]
                other_net = other_nets[0] if other_nets else ""
                if rail_voltages.get(other_net, -1.0) == 0.0 or other_net.upper() in ("GND", "AGND", "PGND"):
                    r_bot_des = r_comp["designator"]
                else:
                    r_top_des = r_comp["designator"]
                    vout_net = other_net
            if r_top_des and r_bot_des:
                target_v = rail_voltages.get(vout_net) or infer_net_voltage_from_name(vout_net) or 3.3
                feedback_dividers.append(
                    {
                        "regulator_designator": reg_des or (ics[0]["designator"] if ics else "U1"),
                        "vout_net": vout_net,
                        "fb_net": net_name,
                        "target_vout_v": target_v,
                        "r_top_designator": r_top_des,
                        "r_bot_designator": r_bot_des,
                    }
                )

    divider_r_set = {
        d["r_top_designator"] for d in feedback_dividers
    } | {d["r_bot_designator"] for d in feedback_dividers}

    component_roles: dict[str, dict[str, Any]] = {}
    for c in comps:
        des = str(c["designator"])
        pin_nets = list((c.get("pins") or {}).values())
        known_v = [rail_voltages[n] for n in pin_nets if n in rail_voltages]
        max_v = max(known_v) if known_v else 5.0
        if des in divider_r_set:
            role = "feedback_divider"
        elif des.upper().startswith("C"):
            role = "hv_input_filter" if max_v >= 12.0 else "decoupling"
        elif des.upper().startswith("R"):
            role = "pull_up_down"
        else:
            role = "active_ic"
        component_roles[des] = {
            "role": role,
            "max_voltage_v": max_v,
            "reason": f"Connected to nets {pin_nets}",
        }

    return {
        "rail_voltages": rail_voltages,
        "component_roles": component_roles,
        "feedback_dividers": feedback_dividers,
    }


def normalize_topology_decision(
    llm_decision: dict[str, Any],
    topology_digest: dict[str, Any],
) -> dict[str, Any]:
    """将大模型输出的推理结果与确定性电压锚点交叉合并，防止弱模型遗漏明显高压标签（双保险护栏）."""
    baseline = infer_topology_heuristically(topology_digest)

    merged_rails = dict(baseline["rail_voltages"])
    for net, val in (llm_decision.get("rail_voltages") or {}).items():
        try:
            v_llm = float(val)
            # 若网络名明确带有 24V 等硬锚点，取二者较高值做保守安全降额，绝不低估高压风险
            merged_rails[str(net)] = max(v_llm, merged_rails.get(str(net), 0.0))
        except (TypeError, ValueError):
            continue

    merged_roles = dict(baseline["component_roles"])
    for des, info in (llm_decision.get("component_roles") or {}).items():
        if not isinstance(info, dict):
            continue
        base_info = merged_roles.get(str(des), {"role": "general_passive", "max_voltage_v": 5.0, "reason": ""})
        try:
            v_llm = float(info.get("max_voltage_v", base_info["max_voltage_v"]))
        except (TypeError, ValueError):
            v_llm = float(base_info["max_voltage_v"])
        role_str = str(info.get("role") or base_info["role"])
        if base_info["role"] == "feedback_divider":
            role_str = "feedback_divider"
        merged_roles[str(des)] = {
            "role": role_str,
            "max_voltage_v": max(v_llm, float(base_info["max_voltage_v"])),
            "reason": str(info.get("reason") or base_info["reason"]),
        }

    dividers = llm_decision.get("feedback_dividers")
    if not isinstance(dividers, list) or not dividers:
        dividers = baseline["feedback_dividers"]

    return {
        "rail_voltages": merged_rails,
        "component_roles": merged_roles,
        "feedback_dividers": dividers,
    }
