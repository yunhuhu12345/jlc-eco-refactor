"""`jlc-eco` 命令行工具入口 (`cli.py`)."""

from __future__ import annotations

import argparse
from dataclasses import asdict, replace
import json
from pathlib import Path
import sys

from jlc_eco_refactor.cli_bridge import LcedaCliBridge
from jlc_eco_refactor.html_report import render_html_report
from jlc_eco_refactor.llm_router import LlmRouter, infer_vendor_from_model_name, load_dotenv_file
from jlc_eco_refactor.refactor_agent import EcoRefactorAgent, parse_chip_swap_arg, render_markdown_report


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="jlc-eco",
        description="拓扑感知嘉立创 SMT 基础库降本与国产芯片平替重构 Agent (#嘉立创EDA AI生态热身赛)",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    # 1. doctor: 检查嘉立创EDA桥接与半离线模式状态
    sub.add_parser("doctor", help="检查嘉立创EDA专业版 CLI 桥接连通性与半离线模式状态")

    # 2. validate: 校验 .eprj3 源文件格式完整性
    p_val = sub.add_parser("validate", help="调用 lceda-pro format validate 校验 .eprj3 工程源文件")
    p_val.add_argument("project", help="目标 .eprj3 工程目录或索引文件路径")

    # 3. inspect: 提取极简电路拓扑 JSON（供 Agent 宿主免外部 API Key 直驱推理）
    p_ins = sub.add_parser("inspect", help="提取 .eprj3 精简拓扑摘要 JSON 供 Agent 宿主模型直接推理")
    p_ins.add_argument("project", help="目标 .eprj3 工程目录或索引文件路径")
    p_ins.add_argument("--out", default=None, help="将拓扑摘要 JSON 保存至指定文件")

    # 4. refactor: 执行拓扑感知降本与芯片平替重构
    p_ref = sub.add_parser("refactor", help="对目标 .eprj3 工程执行拓扑感知基础库降本与芯片平替闭环重构")
    p_ref.add_argument("project", help="目标 .eprj3 工程目录或索引文件路径")
    p_ref.add_argument(
        "--swap-chip",
        action="append",
        default=[],
        help="芯片国产平替指令（可多次传入），格式如 U1:C123456:vref=0.6 或 U1:C123456:vref=0.6,vout=3.3",
    )
    p_ref.add_argument("--decision-file", type=Path, help="宿主直驱拓扑决策 JSON")
    p_ref.add_argument(
        "--offline-heuristic", action="store_true",
        help="仅使用内置确定性拓扑规则引擎（用于无 API Key 环境下的离线自检）",
    )
    p_ask = sub.add_parser("ask", help="根据自然语言需求规划并执行工程降本与芯片平替")
    p_ask.add_argument("project", help="目标 .eprj3 工程目录或索引文件路径")
    p_ask.add_argument("question", help="自然语言工程需求")
    p_ask.add_argument("--plan-file", type=Path, help="宿主生成的执行计划 JSON")

    for action in (p_ref, p_ask):
        action.add_argument("--dry-run", action="store_true", help="仅推理规划并输出报告")
        action.add_argument("--datasheet", type=Path, help="目标芯片的本地 PDF、文本或 Markdown 手册")
        action.add_argument("--fetch-datasheet", action="store_true", help="允许读取立创系统库给出的公开 PDF 直链")
        action.add_argument("--model", help="覆盖 .env 中的模型名称")
        action.add_argument("--base-url", help="覆盖 .env 中的 LLM_BASE_URL")
        action.add_argument("--api-key", help="覆盖 .env 中的 LLM_API_KEY")
        action.add_argument("--vendor", help="显式标记模型厂商名（用于写入实测验证日志）")
        action.add_argument("--report-out", type=Path, help="保存 Markdown 审计报告的文件路径")
        action.add_argument("--html-out", type=Path, help="保存 UTF-8 离线 HTML 审计报告")
        action.add_argument("--json-out", type=Path, help="保存完整 JSON 结果的文件路径")

    return parser


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            reconfigure(encoding="utf-8", errors="replace")

    load_dotenv_file()
    parser = build_parser()
    args = parser.parse_args(argv)
    bridge = LcedaCliBridge()

    if args.command == "doctor":
        doc = bridge.doctor()
        mode = bridge.ensure_half_offline_mode()
        print(json.dumps({"ok": True, "doctor": doc, "mode": mode}, ensure_ascii=False, indent=2))
        return 0

    if args.command == "validate":
        reports = bridge.validate_eprj3_sources(args.project)
        print(json.dumps({"ok": True, "files": reports}, ensure_ascii=False, indent=2))
        return 0

    if args.command == "inspect":
        agent = EcoRefactorAgent(bridge=bridge, router=LlmRouter())
        digest = agent.inspect_only(args.project)
        text = json.dumps(digest, ensure_ascii=False, indent=2)
        if args.out:
            out_p = Path(args.out)
            out_p.parent.mkdir(parents=True, exist_ok=True)
            out_p.write_text(text, encoding="utf-8")
        print(text)
        return 0

    if args.command in ("refactor", "ask"):
        agent = EcoRefactorAgent(bridge=bridge, router=_build_router_from_args(args))
        try:
            if args.command == "ask":
                report = agent.ask(
                    args.project, args.question, plan_file=args.plan_file, dry_run=args.dry_run,
                    datasheet=args.datasheet, fetch_datasheet=args.fetch_datasheet,
                )
            else:
                report = agent.run(
                    args.project,
                    chip_swaps=[parse_chip_swap_arg(spec) for spec in args.swap_chip],
                    dry_run=args.dry_run, use_offline_heuristic=args.offline_heuristic,
                    decision_file=args.decision_file, datasheet=args.datasheet, fetch_datasheet=args.fetch_datasheet,
                )
        except ValueError as exc:
            parser.error(str(exc))
        md = render_markdown_report(report)
        if args.report_out:
            out_md = Path(args.report_out)
            out_md.parent.mkdir(parents=True, exist_ok=True)
            out_md.write_text(md, encoding="utf-8")
        if args.json_out:
            out_js = Path(args.json_out)
            out_js.parent.mkdir(parents=True, exist_ok=True)
            out_js.write_text(json.dumps(asdict(report), ensure_ascii=False, indent=2), encoding="utf-8")
        if args.html_out:
            args.html_out.parent.mkdir(parents=True, exist_ok=True)
            user_query = args.question if args.command == "ask" else ""
            args.html_out.write_text(render_html_report(report, user_query=user_query), encoding="utf-8")
        print(md)
        return 1 if report.rolled_back else 0

    return 0


def _build_router_from_args(args: argparse.Namespace) -> LlmRouter:
    base_router = LlmRouter()
    cfg = base_router.config
    model = args.model or cfg.model
    vendor = args.vendor or (infer_vendor_from_model_name(model) if args.model else cfg.vendor_label)
    new_cfg = replace(
        cfg,
        base_url=(args.base_url or cfg.base_url).rstrip("/"),
        api_key=args.api_key or cfg.api_key,
        model=model,
        vendor_label=vendor,
    )
    return LlmRouter(config=new_cfg)


if __name__ == "__main__":
    sys.exit(main())
