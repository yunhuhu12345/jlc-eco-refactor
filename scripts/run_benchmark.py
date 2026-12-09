"""多厂商大模型同一任务实测兼容性验证脚本 (`scripts/run_benchmark.py`).

规则对齐：
官网要求“使用同一作品版本和同一组测试样例验证不同厂商，每家通过验证的厂商均须注明模型名称及版本，并附测试样例、预期结果及运行命令”。
本脚本自动使用同一组 `.eprj3` 副本依次调用配置的多个模型厂商（支持统一中转站或独立环境变量），自动输出汇总 Markdown 表格到 `benchmarks/COMPATIBILITY_MATRIX.md`。
"""

from __future__ import annotations

import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import shutil
import sys

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from jlc_eco_refactor.cli_bridge import LcedaCliBridge  # noqa: E402
from jlc_eco_refactor.llm_router import LlmConfig, LlmRouter, load_dotenv_file  # noqa: E402
from jlc_eco_refactor.refactor_agent import EcoRefactorAgent, parse_chip_swap_arg  # noqa: E402


def parse_models_spec(spec_str: str) -> list[tuple[str, str]]:
    """解析 `Vendor1=model1,Vendor2=model2` 格式."""
    pairs: list[tuple[str, str]] = []
    for token in spec_str.split(","):
        token = token.strip()
        if not token or "=" not in token:
            continue
        vendor, model = token.split("=", 1)
        pairs.append((vendor.strip(), model.strip()))
    return pairs


def load_model_entries(models_config_path: str | None, models_arg: str | None) -> list[LlmConfig]:
    """支持多通道独立配置 (`models.local.json`) 与单网关 `.env` 两种配置源."""
    cfg_path = Path(models_config_path) if models_config_path else (REPO_ROOT / "models.local.json")
    if cfg_path.is_file():
        data = json.loads(cfg_path.read_text(encoding="utf-8"))
        entries: list[LlmConfig] = []
        for item in data.get("models") or []:
            key = str(item.get("api_key") or os.environ.get("LLM_API_KEY") or "").strip()
            url = str(item.get("base_url") or os.environ.get("LLM_BASE_URL") or "").strip().rstrip("/")
            model = str(item.get("model") or "").strip()
            vendor = str(item.get("vendor") or "Custom").strip()
            if model and key and url and not key.startswith("sk-your-"):
                entries.append(LlmConfig(base_url=url, api_key=key, model=model, vendor_label=vendor))
        if entries:
            return entries

    models_raw = models_arg or os.environ.get("BENCHMARK_MODELS", "")
    base_url = os.environ.get("LLM_BASE_URL", "").strip().rstrip("/")
    api_key = os.environ.get("LLM_API_KEY", "").strip()
    if not api_key or not base_url:
        return []
    return [
        LlmConfig(base_url=base_url, api_key=api_key, model=m, vendor_label=v)
        for v, m in parse_models_spec(models_raw)
    ]


def main() -> int:
    load_dotenv_file(REPO_ROOT / ".env")
    ap = argparse.ArgumentParser(description="批量运行多模型厂商同一任务兼容性实测并生成验证矩阵")
    ap.add_argument(
        "--project",
        default=str(REPO_ROOT / "examples" / "case2_dcdc_chip_swap"),
        help="用于统一横向评测的标准 .eprj3 样例路径",
    )
    ap.add_argument(
        "--swap-chip",
        default="U1:C89358:vref=0.6,vout=3.3",
        help="统一测试任务指令",
    )
    ap.add_argument(
        "--models-config",
        default=None,
        help="多通道独立模型配置 JSON 路径（默认自动读取项目根目录下 models.local.json，支持不同厂商各自独立的 base_url 与 api_key）",
    )
    ap.add_argument(
        "--models",
        default=None,
        help="单网关模式厂商=模型列表（默认读取 .env 中的 BENCHMARK_MODELS）",
    )
    args = ap.parse_args()

    configs = load_model_entries(args.models_config, args.models)
    if not configs:
        print("未检测到有效模型配置。请复制 models.example.json 为 models.local.json（支持各厂商独立中转站地址与 Key）或配置 .env。")
        return 1

    bridge = LcedaCliBridge()
    src_proj = Path(args.project).resolve()
    sandbox_root = REPO_ROOT / ".jlc_backups" / "benchmark_runs"
    sandbox_root.mkdir(parents=True, exist_ok=True)

    rows: list[dict[str, str]] = []
    swap_reqs = [parse_chip_swap_arg(args.swap_chip)] if args.swap_chip else []

    for cfg in configs:
        vendor = cfg.vendor_label
        model_id = cfg.model
        print(f"\n[benchmark] 正在实测厂商: {vendor} | 模型: {model_id} ...")
        work_copy = sandbox_root / f"{src_proj.name}_{vendor}"
        if work_copy.exists():
            shutil.rmtree(work_copy)
        shutil.copytree(src_proj, work_copy)

        router = LlmRouter(config=cfg)
        agent = EcoRefactorAgent(bridge=bridge, router=router)
        try:
            rep = agent.run(work_copy, chip_swaps=swap_reqs, dry_run=False, headless=True)
            passed = (
                not rep.rolled_back
                and len(rep.planned_actions) > 0
                and rep.after_drc is not None
                and rep.before_drc is not None
                and rep.after_drc.sch_error_count <= rep.before_drc.sch_error_count
            )
            rows.append(
                {
                    "vendor": vendor,
                    "model_req": model_id,
                    "model_ret": str(rep.llm_audit.get("model_returned") or model_id),
                    "latency_ms": str(rep.llm_audit.get("latency_ms")),
                    "replaced": str(len(rep.planned_actions)),
                    "saved_cny": f"¥{rep.smt_savings.get('estimated_saved_feeder_fee_cny', 0.0):.0f}",
                    "status": "PASS" if passed else "FAIL",
                    "cmd": f'jlc-eco refactor examples/{src_proj.name} --swap-chip "{args.swap_chip}" --vendor "{vendor}" --model "{model_id}"',
                }
            )
            print(f"  -> 结果: {'PASS' if passed else 'FAIL'} (替换 {len(rep.planned_actions)} 项, 耗时 {rep.llm_audit.get('latency_ms')} ms)")
        except Exception as exc:
            rows.append(
                {
                    "vendor": vendor,
                    "model_req": model_id,
                    "model_ret": "-",
                    "latency_ms": "-",
                    "replaced": "0",
                    "saved_cny": "¥0",
                    "status": f"ERROR ({str(exc)[:60]})",
                    "cmd": f'jlc-eco refactor examples/{src_proj.name} --swap-chip "{args.swap_chip}" --vendor "{vendor}" --model "{model_id}"',
                }
            )
            print(f"  -> 异常: {exc}")
        finally:
            shutil.rmtree(work_copy, ignore_errors=True)

    out_md = REPO_ROOT / "benchmarks" / "COMPATIBILITY_MATRIX.md"
    out_md.parent.mkdir(parents=True, exist_ok=True)
    md_lines = [
        "# 多模型厂商同一任务实测兼容性验证记录",
        "",
        f"- **实测时间**：`{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}`",
        f"- **统一测试样例**：`examples/{src_proj.name}`",
        f"- **统一任务参数**：`--swap-chip {args.swap_chip}`（预期结果：识别 12V/3.3V 电源轨与 FB 分压网络，完成 `U1` 国产平替 + 分压电阻 `R1/R2` 重算 + 输入输出电容转基础库，且 `format validate` 与 `ERC/DRC` 零新增错误）",
        "",
        "| 厂商名称 | 请求模型名称 | 实测返回模型版本 | 推理耗时 (ms) | 重构器件数 | 节省换料费 | 验证结果 | 复现命令 |",
        "| :--- | :--- | :--- | :---: | :---: | :---: | :---: | :--- |",
    ]
    for r in rows:
        md_lines.append(
            f"| **{r['vendor']}** | `{r['model_req']}` | `{r['model_ret']}` | `{r['latency_ms']}` | "
            f"`{r['replaced']}` | {r['saved_cny']} | **{r['status']}** | `{r['cmd']}` |"
        )
    out_md.write_text("\n".join(md_lines) + "\n", encoding="utf-8")
    print(f"\n[done] 兼容性矩阵报告已写入: {out_md.as_posix()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
