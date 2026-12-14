"""`jlc-eco` 命令行工具入口 (`cli.py`)."""

from __future__ import annotations

import argparse
from dataclasses import replace
import json
from pathlib import Path
import os
import shutil
import sys
from subprocess import TimeoutExpired

from jlc_eco_refactor.cli_bridge import expected_validation_files, format_validation_summary, LcedaCliBridge, LcedaCliError
from jlc_eco_refactor.eprj3_parser import resolve_eprj3_dir
from jlc_eco_refactor.html_report import render_approval_preview
from jlc_eco_refactor.llm_router import (
    LlmRouter, infer_vendor_from_model_name, load_dotenv_file, load_model_configs, usable_api_key,
)
from jlc_eco_refactor.refactor_agent import EcoRefactorAgent, parse_chip_swap_arg, render_markdown_report, result_summary
from jlc_eco_refactor.report_export import (
    OUTPUT_FIELDS, export_reports, read_receipt, recovery_receipt, save_receipt,
    validate_output_paths, write_artifact,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="jlc-eco",
        description="拓扑感知嘉立创 SMT 基础库降本与国产芯片平替重构 Agent (#嘉立创EDA AI生态热身赛)",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    # 1. doctor: 检查嘉立创EDA桥接与半离线模式状态
    doctor = sub.add_parser("doctor", help="检查 Python、嘉立创 EDA 客户端和模型配置")
    doctor.add_argument("--models-config", type=Path, help="检查指定的 JSON，默认查找 models.local.json")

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
    p_ask.add_argument("question", help="自然语言工程需求，例如 只检查 R12、只替换 R12 或 全板降本")
    p_ask.add_argument("--plan-file", type=Path, help="宿主生成的执行计划 JSON")

    p_plan = sub.add_parser("plan", help="只读选料并冻结待审批的 ECO 计划")
    p_plan.add_argument("project")
    p_plan.add_argument("question", nargs="?")
    p_plan.add_argument("--out", type=Path, required=True, help="冻结审批单 JSON")
    source = p_plan.add_mutually_exclusive_group()
    source.add_argument("--plan-file", type=Path, help="宿主生成的意图 JSON")
    source.add_argument("--decision-file", type=Path, help="宿主直驱拓扑决策 JSON")
    source.add_argument("--offline-heuristic", action="store_true", help="采用内置规则规划")
    p_plan.add_argument("--swap-chip", action="append", default=[])

    review = sub.add_parser("review", help="离线勾选原子组和完整 SKU 包，生成独立选择单")
    review.add_argument("--approval-file", type=Path, required=True)
    review.add_argument("--out", type=Path, required=True)
    for flag in ("--select-group", "--select-sku", "--ack-review"):
        review.add_argument(flag, action="append", default=[])

    p_apply = sub.add_parser("apply", help="仅写入冻结单中的已批准审批组")
    p_apply.add_argument("project")
    p_apply.add_argument("--selection-file", type=Path)
    p_apply.add_argument("--approval-file", type=Path, required=True)
    p_apply.add_argument("--approve-group", action="append", default=[], metavar="ID")
    p_apply.add_argument("--approve-all", action="store_true")
    p_apply.add_argument("--only-group", action="append", default=[], metavar="ID",
                         help="仅批准本次指定的组，可重复，忽略文件中的旧批准")
    p_apply.add_argument("--only-sku", action="append", default=[], metavar="C编号",
                         help="仅批准指定原扩展料号的完整换料包，可重复，忽略旧批准")
    p_apply.add_argument("--ack-review", action="append", default=[], metavar="位号",
                         help="逐个确认已人工复核的敏感位号，可重复")
    workbench = sub.add_parser("workbench", help="将冻结审批单生成离线图形工作台")
    workbench.add_argument("--approval-file", type=Path, required=True)
    workbench.add_argument("--project", type=Path, help="可选，提供匹配的原始工程以显示 PCB 布局")
    workbench.add_argument("--after-project", type=Path, help="可选，实改后已保存的单板工程副本，需同时提供原工程和回执")
    workbench.add_argument("--receipt", type=Path, help="同一冻结计划的历史实改回执")
    workbench.add_argument("--out", type=Path, required=True, help="新建的独立 HTML 文件")
    p_export = sub.add_parser("export", help="按执行回执离线重导出报告")
    p_export.add_argument("--receipt", type=Path, required=True)
    for action in (p_ref, p_ask, p_apply):
        for option in ("--receipt-out", "--bom-diff-out"):
            action.add_argument(option, type=Path)
    for option in ("--report-out", "--html-out", "--json-out"):
        p_apply.add_argument(option, type=Path)
    for option in ("--report-out", "--html-out", "--bom-diff-out"):
        p_export.add_argument(option, type=Path)

    for action in (p_ref, p_ask, p_plan):
        action.add_argument("--rail-max", action="append", default=[], metavar="NET=V", help="可信外部供电上界，可重复")
        action.add_argument("--preserve-pours", action="store_true",
                            help="阻容换料时保留原铺铜并严格复核保存后的铜区、走线和过孔")
        action.add_argument("--datasheet", type=Path, help="目标芯片的本地 PDF、文本或 Markdown 手册")
        action.add_argument("--fetch-datasheet", action="store_true", help="允许读取立创系统库给出的公开 PDF 直链")
        action.add_argument("--model", help="覆盖 .env 中的模型名称")
        action.add_argument("--base-url", help="覆盖 .env 中的 LLM_BASE_URL")
        action.add_argument("--api-key", help="覆盖 .env 中的 LLM_API_KEY")
        action.add_argument("--vendor", help="显式标记模型厂商名（用于写入实测验证日志）")
        action.add_argument("--html-out", type=Path, help="保存 UTF-8 离线 HTML 报告")
    for action in (p_ref, p_ask):
        action.add_argument("--dry-run", action="store_true", help="仅推理规划并输出报告")
        action.add_argument("--report-out", type=Path, help="保存 Markdown 审计报告的文件路径")
        action.add_argument("--json-out", type=Path, help="保存完整 JSON 结果的文件路径")

    return parser


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            reconfigure(encoding="utf-8", errors="replace")

    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "workbench":
        from jlc_eco_refactor.workbench import generate
        try:
            generate(args.approval_file, args.project, args.out, args.receipt, args.after_project)
        except (ValueError, OSError, KeyError, TypeError, AttributeError, IndexError) as exc:
            print(f"工作台生成失败 {exc}", file=sys.stderr)
            return 1
        print(f"离线改版工作台已生成 {args.out}")
        return 0
    if args.command == "review":
        from jlc_eco_refactor.review import run_review
        try:
            run_review(args, sys.stdin, sys.stdout)
        except (ValueError, OSError, KeyError, TypeError, AttributeError, IndexError) as exc:
            print(f"审批失败 {exc}", file=sys.stderr)
            return 1
        return 0
    if args.command == "apply":
        if args.selection_file and any((args.only_group, args.only_sku, args.approve_group,
                                        args.approve_all, args.ack_review)):
            parser.error("--selection-file 与其他选组方式和 --ack-review 互斥")
        if ((args.only_group and args.only_sku)
            or ((args.only_group or args.only_sku) and (args.approve_group or args.approve_all))):
            parser.error("--only-group / --only-sku 与其他选组方式互斥")
    if args.command == "export":
        if not any(getattr(args, key, None) for key in OUTPUT_FIELDS):
            parser.error("export 需要指定至少一个输出文件")
        try:
            report, query = read_receipt(args.receipt)
            validate_output_paths(report.project_dir, _output_paths(args), inputs=(args.receipt,))
            export_reports(report, args, user_query=query)
        except (ValueError, OSError) as exc:
            print(str(exc), file=sys.stderr)
            return 1
        return 0

    load_dotenv_file()
    if args.command == "doctor":
        return run_doctor(args.models_config)

    bridge = LcedaCliBridge()

    if args.command == "validate":
        expected = []
        try:
            directory, _ = resolve_eprj3_dir(args.project)
            expected = expected_validation_files(directory)
            reports = bridge.validate_eprj3_sources(args.project)
            result = {**format_validation_summary(reports, expected), "files": reports}
        except (OSError, RuntimeError, ValueError) as exc:
            result = {"ok": False, "error": str(exc), "expected_files": expected,
                      "validated_files": [], "files": []}
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result["ok"] else 1

    if args.command == "inspect":
        if args.out:
            directory, _ = resolve_eprj3_dir(args.project)
            validate_output_paths(directory, [Path(args.out)])
        agent = EcoRefactorAgent(bridge=bridge, router=LlmRouter())
        digest = agent.inspect_only(args.project)
        text = json.dumps(digest, ensure_ascii=False, indent=2)
        if args.out:
            out_p = Path(args.out)
            out_p.parent.mkdir(parents=True, exist_ok=True)
            out_p.write_text(text, encoding="utf-8")
        print(text)
        return 0

    if args.command in ("plan", "apply"):
        return run_approval_command(args, bridge)

    if args.command in ("refactor", "ask"):
        agent = EcoRefactorAgent(bridge=bridge, router=_build_router_from_args(args))
        try:
            directory, _ = resolve_eprj3_dir(args.project)
            validate_output_paths(directory, _output_paths(args),
                                  inputs=(getattr(args, "plan_file", None), getattr(args, "decision_file", None), args.datasheet))
            limits = {net: float(value) for net, value in (s.split("=", 1) for s in args.rail_max)}
            if args.command == "ask":
                report = agent.ask(
                    args.project, args.question, plan_file=args.plan_file, dry_run=args.dry_run,
                    datasheet=args.datasheet, fetch_datasheet=args.fetch_datasheet, rail_limits=limits, preserve_pours=args.preserve_pours,
                )
            else:
                report = agent.run(
                    args.project,
                    chip_swaps=[parse_chip_swap_arg(spec) for spec in args.swap_chip],
                    dry_run=args.dry_run, use_offline_heuristic=args.offline_heuristic,
                    decision_file=args.decision_file, datasheet=args.datasheet, fetch_datasheet=args.fetch_datasheet, rail_limits=limits, preserve_pours=args.preserve_pours,
                )
        except (RuntimeError, OSError, TimeoutExpired, ValueError) as exc:
            print(agent.router.redact(str(exc)), file=sys.stderr)
            return 1
        return _finish_run(report, args, agent.router, user_query=getattr(args, "question", ""))

    return 0


def _output_paths(args):
    return [getattr(args, key, None) for key in OUTPUT_FIELDS]


def _finish_run(report, args, router, *, user_query=""):
    completed = []
    try:
        if args.receipt_out:
            save_receipt(args.receipt_out, report, user_query)
        export_reports(report, args, user_query=user_query, completed=completed)
    except (OSError, ValueError) as exc:
        if result_summary(report)["status"] != "committed":
            print(router.redact(str(exc)), file=sys.stderr)
            return 1
        report.export_failed = True
        receipt = recovery_receipt(report, args, user_query)
        for field in completed:
            try:
                export_reports(report, argparse.Namespace(**{field: getattr(args, field)}), user_query=user_query)
            except (OSError, ValueError):
                pass
        print(f"COMMITTED_REPORT_EXPORT_FAILED：工程已提交。{router.redact(str(exc))}", file=sys.stderr)
        if receipt:
            quoted = str(receipt.resolve()).replace("'", "''")
            print(f"jlc-eco export --receipt '{quoted}' --report-out eco-report.md", file=sys.stderr)
        else:
            print("回执保存失败。工程写入已提交，请核对存储权限。", file=sys.stderr)
        return 2
    print(render_markdown_report(report))
    return int(report.rolled_back)


def run_approval_command(args: argparse.Namespace, bridge: LcedaCliBridge) -> int:
    router = _build_router_from_args(args) if args.command == "plan" else LlmRouter()
    agent = EcoRefactorAgent(bridge=bridge, router=router)
    try:
        directory, _ = resolve_eprj3_dir(args.project)
        validate_output_paths(
            directory, [getattr(args, "out", None), *_output_paths(args)],
            inputs=tuple(getattr(args, key, None) for key in ("approval_file", "selection_file", "plan_file", "decision_file", "datasheet")),
        )
        if args.command == "plan":
            limits = {net: float(value) for net, value in (item.split("=", 1) for item in args.rail_max)}
            question = args.question or ("全板基础库降本" if args.plan_file else None)
            approval = agent.plan(
                args.project, question=question, plan_file=args.plan_file,
                decision_file=args.decision_file, use_offline_heuristic=args.offline_heuristic,
                chip_swaps=[parse_chip_swap_arg(spec) for spec in args.swap_chip],
                datasheet=args.datasheet, fetch_datasheet=args.fetch_datasheet, rail_limits=limits,
                preserve_pours=args.preserve_pours,
            )
            outputs = [(args.out, json.dumps(approval, ensure_ascii=False, indent=2) + "\n")]
            if args.html_out:
                outputs.append((args.html_out, render_approval_preview(
                    approval, project=args.project, approval_file=str(args.out),
                )))
            for path, content in outputs:
                write_artifact(path, content)
            print(f"冻结审批组 {len(approval['approval_groups'])} 个，工程写入 0 件。")
            return 0

        result = agent.apply(args.project, args.approval_file,
                             approve_groups=args.approve_group, approve_all=args.approve_all,
                             only_groups=args.only_group, only_skus=args.only_sku, ack_reviews=args.ack_review,
                             selection_file=args.selection_file)
        return _finish_run(result, args, router)
    except (RuntimeError, OSError, TimeoutExpired, ValueError) as exc:
        print(router.redact(str(exc)), file=sys.stderr)
        return 1


def run_doctor(models_config: Path | None) -> int:
    python_ok = sys.version_info >= (3, 10)
    bridge = LcedaCliBridge()
    executable = shutil.which(bridge.executable)
    edi = {"status": "missing", "hint": "安装 lceda-pro，并加入 PATH 或设置 LCEDA_PRO_BIN"}
    mode = None
    if executable:
        try:
            info = bridge.doctor()
        except (OSError, LcedaCliError, TimeoutExpired):
            edi = {"status": "unavailable", "hint": "启动嘉立创 EDA 专业版并启用半离线模式"}
        else:
            try:
                mode = bridge.ensure_half_offline_mode()
            except (OSError, LcedaCliError, TimeoutExpired):
                edi = {"status": "mode_unsupported", "hint": "切换为半离线模式后重试"}
            else:
                if info.get("versionMatch") is False:
                    edi = {"status": "version_mismatch", "hint": "更新 lceda-pro，使它与客户端版本一致"}
                else:
                    edi = {"status": "ready"}
                    if mode.upper() == "OFFLINE":
                        edi["hint"] = "本地格式校验可用。实时系统库换料请切换为半离线模式"
    models = {"status": "optional", "hint": "宿主计划无需云端 Key。云端可复制 models.example.json 或使用 .env"}
    candidates = (Path.cwd() / "models.local.json", Path(__file__).resolve().parents[2] / "models.local.json")
    config = models_config or next((p for p in candidates if p.is_file()), None)
    if config is not None:
        try:
            entries = load_model_configs(config)
        except ValueError as exc:
            models = {"status": "invalid", "hint": str(exc)}
        else:
            configured = sum(usable_api_key(e.api_key) for e in entries)
            models = {"status": "valid", "entries": len(entries), "credentials_configured": configured}
    elif usable_api_key(os.environ.get("LLM_API_KEY", "").strip()):
        models = {"status": "environment", "credentials_configured": 1}

    ok = python_ok and edi["status"] == "ready" and models["status"] != "invalid"
    print(json.dumps({
        "ok": ok, "python": {"version": ".".join(map(str, sys.version_info[:3])), "required": ">=3.10"},
        "lceda_pro": executable, "doctor": edi, "mode": mode, "models": models,
    }, ensure_ascii=False, indent=2))
    return 0 if ok else 1


def _build_router_from_args(args: argparse.Namespace) -> LlmRouter:
    base_router = LlmRouter()
    cfg = base_router.config
    host_plan = bool(getattr(args, "plan_file", None) or getattr(args, "decision_file", None))
    model = args.model or ("未指定模型" if host_plan else cfg.model)
    vendor = args.vendor or (
        infer_vendor_from_model_name(model) if args.model else "AgentHost" if host_plan else cfg.vendor_label
    )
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
