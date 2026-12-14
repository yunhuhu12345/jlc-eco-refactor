"""Run one repeatable cloud benchmark without overwriting the historical archive."""

from __future__ import annotations

import argparse
from dataclasses import asdict
from datetime import datetime, timezone
import hashlib
import subprocess
import json
import os
from pathlib import Path
import shutil
import sys
from subprocess import TimeoutExpired
from tempfile import TemporaryDirectory
from uuid import uuid4

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from jlc_eco_refactor.cli_bridge import LcedaCliBridge  # noqa: E402
from jlc_eco_refactor.eprj3_parser import resolve_eprj3_dir  # noqa: E402
from jlc_eco_refactor.html_report import render_html_report  # noqa: E402
from jlc_eco_refactor.llm_router import (  # noqa: E402
    LlmConfig, LlmRouter, ModelRequestError, load_dotenv_file, load_model_configs, model_endpoint, usable_api_key,
)
from jlc_eco_refactor.refactor_agent import EcoRefactorAgent, parse_chip_swap_arg  # noqa: E402

import revb_protocol as revb
from render_matrix_html import main as refresh_dashboard  # noqa: E402


def load_model_entries(config_path: Path | None, models_arg: str | None) -> list[LlmConfig]:
    cfg_path = config_path or REPO_ROOT / "models.local.json"
    if config_path is not None or (models_arg is None and cfg_path.is_file()):
        return load_model_configs(cfg_path)
    raw = models_arg or os.environ.get("BENCHMARK_MODELS", "")
    if not raw:
        return []
    base = os.environ.get("LLM_BASE_URL", "").strip()
    model_endpoint(base)
    key = os.environ.get("LLM_API_KEY", "").strip()
    configs = []
    for index, token in enumerate(raw.split(","), 1):
        vendor, delimiter, model = (part.strip() for part in token.partition("="))
        if not delimiter or not vendor or not model:
            raise ValueError(f"--models 第 {index} 项须使用 厂商=模型 格式")
        configs.append(LlmConfig(base_url=base, api_key=key, model=model, vendor_label=vendor))
    return configs


CASE6_TASKS = {
    "unspecified": "全板基础库降本，保护精密料。外部供电条件不明时列出 unknown_supply_nets，暂缓相关动作。",
    "specified": "全板基础库降本，保护精密料。VIN_BUS 外部输入 12 V ±5%，按最高工作电压校核。",
}


def project_hash(directory):
    digest = hashlib.sha256()
    for path in sorted(p for p in directory.rglob("*") if p.is_file() and "__pycache__" not in p.parts):
        digest.update(path.relative_to(directory).as_posix().encode() + bytes(1))
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def result_row(report, task="generic") -> dict:
    before, after = report.before_drc, report.after_drc
    counters = ("sch_error_count", "pcb_violation_count", "pcb_ratline_count")
    gates = {name: [getattr(before, name), getattr(after, name)]
             for name in counters} if before is not None and after is not None else {}
    errors = sum(f["errors"] for f in report.format_validation) if report.format_validation else None
    passed = errors == 0 and bool(gates) and all(end <= start for start, end in gates.values())
    written = len(report.verified_actions) if not report.rolled_back and not report.dry_run else 0
    if report.rolled_back or not passed:
        status = "FAIL"
    elif report.dry_run:
        status = "PREVIEW"
    elif written:
        status = "PASS"
    else:
        status = "NO_CHANGES"
    actual = {a.designator: a.new_supplier_part for a in report.verified_actions}
    raw = report.llm_audit.get("model_fields") or {}
    rails, roles = raw.get("rail_voltages") or {}, raw.get("component_roles") or {}
    reasoning = bool(rails and roles)
    closure = status == "PASS"
    if task in CASE6_TASKS:
        expected = {"C5": "C15849"}
        required = {"C3": "DIELECTRIC_DOWNGRADE_BLOCKED", "C4": "POLARIZED_CAP_PROTECTED",
                    "R1": "TOLERANCE_DOWNGRADE_BLOCKED"}
        if task == "specified":
            expected["C1"] = "C14663"
            vin_v = rails.get("VIN_BUS", 0)
            c1_v = roles.get("C1", {}).get("max_voltage_v", 0) if isinstance(roles.get("C1"), dict) else 0
            vin_ok = abs(vin_v - 12.6) < 1e-5 or (11.9 <= vin_v <= 12.6 and abs(c1_v - 12.6) < 1e-5)
            reasoning = reasoning and vin_ok
        else:
            required["C1"] = "SUPPLY_BOUND_MISSING"
            reasoning = reasoning and "VIN_BUS" not in rails and isinstance(raw.get("unknown_supply_nets"), list) and "VIN_BUS" in raw["unknown_supply_nets"]
        reasoning = reasoning and {"C1", "C5", "R1"} <= roles.keys() and 3.2 <= rails.get("SYS_3V3", 0) <= 3.5
        closure = (closure and actual == expected and len(actual) == written
                   and required.items() <= {(r.designator, r.code) for r in report.intercepted_risks}
                   and all(v == [0, 0] for v in gates.values()))
    if task in CASE6_TASKS and (not raw.get("run_basic_costdown") or raw.get("chip_swaps") != []):
        reasoning = False
    if not report.dry_run and (not reasoning or not closure) and (task in CASE6_TASKS or status == "PASS"):
        status = "FAIL"
    return {
        "status": status, "written": written, "task": task,
        "model_reasoning": reasoning, "rule_adjustments": report.llm_audit.get("rule_adjustments", {}),
        "eda_closure": closure, "verified_actions": [asdict(a) for a in report.verified_actions], "format_errors": errors,
        "gates": gates, "audit": report.llm_audit,
        "saved_cny": report.smt_savings.get("estimated_saved_feeder_fee_cny") if written else None,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", default=str(REPO_ROOT / "examples/case6_4layer_multisheet_board"),
                        help="工程目录或 .eprj3 索引文件")
    parser.add_argument("--swap-chip", action="append", default=[], help="可选芯片平替，默认仅基础库降本")
    parser.add_argument("--models-config", type=Path, help="各厂商独立配置，默认 models.local.json")
    parser.add_argument("--models", help="单网关模式，逗号分隔的 厂商=模型 列表")
    parser.add_argument("--vendor", action="append", help="仅运行指定厂商，可重复指定")
    parser.add_argument("--dry-run", action="store_true", help="调用真实接口并校验，跳过写入")
    parser.add_argument("--refresh-dashboard", action="store_true", help="本轮完成后刷新 benchmarks/dashboard.html")
    parser.add_argument("--case6-task", choices=["both", *CASE6_TASKS], default="both")
    parser.add_argument("--revb-task", choices=["all", *revb.TASKS], help="Case 9 Rev.B 专项，默认离线回放")
    parser.add_argument("--revb-cloud", action="store_true", help="显式允许 Rev.B 调用模型接口")
    args = parser.parse_args(argv)
    if args.revb_cloud and not args.revb_task:
        parser.error("--revb-cloud 需要 --revb-task")
    replay = bool(args.revb_task and not args.revb_cloud)
    if args.revb_task:
        if args.swap_chip or args.case6_task != 'both' or args.refresh_dashboard:
            parser.error("专项固定题目，不能另指定芯片、Case 6 任务或刷新旧看板")
        if replay and (args.models_config or args.models or args.vendor):
            parser.error("离线回放不接受模型配置，请确认是否需要 --revb-cloud")
        args.project = REPO_ROOT / 'examples' / revb.PROJECT
    if not replay:
        load_dotenv_file(REPO_ROOT / ".env")
    try:
        if replay:
            configs = [LlmConfig("", "", "fixture", vendor_label="offline")]
        else:
            configs = load_model_entries(args.models_config, args.models)
            selected = {vendor.casefold() for vendor in (args.vendor or [])}
            if selected - {config.vendor_label.casefold() for config in configs}:
                raise ValueError("--vendor 未匹配模型配置中的厂商")
            configs = [config for config in configs if not selected or config.vendor_label.casefold() in selected]
            if not configs or not all(usable_api_key(config.api_key) for config in configs):
                raise ValueError("未找到可调用的模型配置或所选模型缺少 Key。请运行 jlc-eco doctor")
        src_proj, manifest = resolve_eprj3_dir(args.project)
        swaps = [parse_chip_swap_arg(spec) for spec in args.swap_chip]
    except (OSError, ValueError) as exc:
        # Configuration errors above are independent of server responses.
        parser.error(str(exc))

    try:
        bridge = LcedaCliBridge()
        bridge.doctor()
        bridge.ensure_half_offline_mode()
    except (OSError, RuntimeError, TimeoutExpired):
        print("EDA 客户端未就绪，请运行 jlc-eco doctor。", file=sys.stderr)
        return 1

    moment = datetime.now(timezone.utc)
    batch_id = f"{moment:%Y%m%d_%H%M%S}_{uuid4().hex[:8]}"
    out = REPO_ROOT / (".jlc_backups/revb_replays" if replay else "benchmarks/cloud_runs") / batch_id
    out.mkdir(parents=True)
    scratch = REPO_ROOT / ".jlc_backups"
    scratch.mkdir(exist_ok=True)
    rows = []
    case6 = manifest.stem == "case6_4layer_multisheet_board"
    tasks = list(CASE6_TASKS) if case6 and args.case6_task == "both" else [args.case6_task if case6 else "generic"]
    if args.revb_task:
        tasks = list(revb.TASKS) if args.revb_task == 'all' else [args.revb_task]
    if case6 and swaps:
        parser.error("Case 6 固定任务不允许额外指定芯片")
    git_root = Path(__file__).resolve().parents[1]
    sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=git_root, text=True).strip()
    # Include the exact tested source when local modifications precede a release commit.
    source_sha256 = project_hash(git_root / "src" / "jlc_eco_refactor")
    source_hash = project_hash(src_proj)
    for index, (cfg, task) in enumerate(((cfg, task) for cfg in configs for task in tasks), 1):
        report_name = f"{index:02d}.html"
        log_name = f"{index:02d}_logs"
        router = LlmRouter(config=cfg, log_dir=out / log_name)
        labels = {"vendor": router.redact(cfg.vendor_label), "model_requested": router.redact(cfg.model)}
        print(f"正在实测 {labels['vendor']} / {labels['model_requested']}")
        try:
            with TemporaryDirectory(dir=scratch, prefix="benchmark_") as directory:
                copy = Path(directory) / src_proj.name
                shutil.copytree(src_proj, copy)
                agent = EcoRefactorAgent(bridge=bridge, router=router)
                if args.revb_task:
                    report, row = revb.evaluate(agent,copy / manifest.name,task,out / f"{index:02d}_evidence",
                                                replay=replay,dry_run=args.dry_run)
                elif case6:
                    report = agent.ask(copy / manifest.name, CASE6_TASKS[task], dry_run=args.dry_run,
                                       rail_limits={"VIN_BUS": 12.6} if task == "specified" else {})
                else:
                    report = agent.run(copy / manifest.name, chip_swaps=swaps, dry_run=args.dry_run)
            if not args.revb_task:
                row = result_row(report, task)
            (out / report_name).write_text(render_html_report(report), encoding="utf-8", newline="\n")
            row["report"] = report_name
        except (ModelRequestError, ValueError) as exc:
            row = {"status": "ERROR", "error": router.redact(str(exc))}
        except (OSError, RuntimeError, TimeoutExpired):
            row = {"status": "ERROR", "error": "工程或 EDA 运行失败，请检查客户端与副本权限"}
        log = next((out / log_name).glob("*.json"), None)
        if log:
            row["log"] = log.relative_to(out).as_posix()
            if "audit" not in row:
                row["audit"] = json.loads(log.read_text(encoding="utf-8"))
        if args.revb_task and not replay and "audit" in row:
            row.update(revb.audit_metrics(row["audit"]))
        query = revb.TASKS[task] if args.revb_task else CASE6_TASKS.get(task, "全板降本")
        rows.append({**labels, "task": task, "task_input": query, **row})
        print(f"  {row['status']}" + (f" · {row['error']}" if row.get("error") else ""))
    data = {
        "git_sha": sha, "source_sha256": source_sha256, "project_sha256": source_hash, "timestamp": moment.isoformat(), "project": src_proj.name, "manifest": manifest.name,
        "chip_swaps": [asdict(swap) for swap in swaps], "dry_run": args.dry_run, "results": rows,
    }
    if args.revb_task:
        data.update(protocol="revb-1", replay=replay,
                    protocol_sha256=hashlib.sha256(Path(revb.__file__).read_bytes()).hexdigest())
    (out / "run.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"实测记录 {out.relative_to(REPO_ROOT).as_posix()}")
    if args.refresh_dashboard:
        refresh_dashboard([])
    return int(any(row["status"] in {"ERROR", "FAIL"} for row in rows))


if __name__ == "__main__":
    sys.exit(main())
