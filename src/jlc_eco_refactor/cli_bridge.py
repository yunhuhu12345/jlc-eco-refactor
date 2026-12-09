"""嘉立创 EDA 专业版 CLI (`lceda-pro` V4.1.126+) 与 Source API 桥接封装层.

严格遵循已实测通过的 V4.1.126 协议：
1. 所有 CLI 子进程通过管道捕获 JSON 返回包 (`ok` / `value` / `error`)，长 JS 代码走同盘 `--code-file`；
2. 器件检索严格绑定立创官方系统库 `LCSC_SYS_LIB = "0819f05c4eef4c71ace90d822a990e87"`，绕开 `batchSearchDevices` Beta Bug；
3. 器件替换统一使用 `eda.sch_SourcePrimitiveComponent.replace` 原位无损替换，保持图元 `Unique ID` 不变；
4. 写入后严格执行 `waitForPersistReady` + `format validate` + `waitForAllDocsConsistent` + `pcb_Document.importChanges(undefined, true)` + 前后 `ERC/DRC` 零新增违规闭环核验。
"""

from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path
import shutil
import subprocess
from typing import Any
import uuid

from jlc_eco_refactor.eprj3_parser import resolve_eprj3_dir

# 立创官方系统库固定 UUID（过滤社区自建伪 C99xxxxxxx 器件）
LCSC_SYS_LIB_UUID = "0819f05c4eef4c71ace90d822a990e87"


class LcedaCliError(RuntimeError):
    """调用 `lceda-pro` CLI 或桥接执行 JS 失败时抛出的结构化异常."""


@dataclass
class DrcSnapshot:
    """工程单次 ERC + PCB DRC 检查快照."""

    sch_error_count: int
    sch_warn_count: int
    sch_errors: list[dict[str, Any]]
    pcb_violation_count: int
    pcb_violations: list[dict[str, Any]]


class LcedaCliBridge:
    """面向嘉立创 EDA 专业版桌面客户端的无头桥接控制器."""

    def __init__(
        self,
        executable: str | None = None,
        work_tmp_dir: str | Path | None = None,
    ) -> None:
        self.executable = self._resolve_executable(executable)
        if work_tmp_dir is not None:
            self.tmp_dir = Path(work_tmp_dir).resolve()
        else:
            # 默认放在项目所在磁盘（D盘）的 .jlc_backups/tmp_js 下，绝不写 C 盘系统临时目录
            repo_root = Path(__file__).resolve().parents[2]
            self.tmp_dir = repo_root / ".jlc_backups" / "tmp_js"
        self.tmp_dir.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _resolve_executable(explicit: str | None) -> str:
        candidate = explicit or os.environ.get("LCEDA_PRO_BIN") or "lceda-pro"
        found = shutil.which(candidate)
        if found:
            return found
        fallback = Path("D:/lceda-pro/lceda-pro.exe")
        if fallback.exists():
            return str(fallback)
        return candidate

    def run_cli_json(self, args: list[str], timeout_sec: int = 90) -> dict[str, Any]:
        """通过管道执行 `lceda-pro` 命令并解析顶层 JSON 响应包."""
        cmd = [self.executable, *args]
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_sec,
            check=False,
        )
        stdout = (proc.stdout or "").strip()
        if not stdout:
            stderr = (proc.stderr or "").strip()
            raise LcedaCliError(
                f"lceda-pro 未返回 JSON 输出 (exit={proc.returncode}): {' '.join(cmd)} | stderr={stderr}"
            )
        # 部分错误输出可能在首行带文本前缀、次行带 JSON 包，逆向寻找首个合法 JSON 行
        envelope: dict[str, Any] | None = None
        for line in reversed(stdout.splitlines()):
            line_s = line.strip()
            if line_s.startswith("{") and line_s.endswith("}"):
                try:
                    envelope = json.loads(line_s)
                    break
                except json.JSONDecodeError:
                    continue
        if envelope is None:
            try:
                envelope = json.loads(stdout)
            except json.JSONDecodeError as exc:
                raise LcedaCliError(f"无法解析 lceda-pro JSON 输出: {stdout[:500]}") from exc

        if not envelope.get("ok", False):
            err = envelope.get("error") or {}
            raise LcedaCliError(f"[{err.get('code', 'CLI_ERROR')}] {err.get('message', stdout)}")
        return envelope

    def doctor(self) -> dict[str, Any]:
        """探测本地客户端桥接连通状态."""
        res = self.run_cli_json(["doctor"])
        val = res.get("value") or {}
        if not val.get("connected"):
            raise LcedaCliError(
                "嘉立创EDA专业版桥接未连接 (connected=false)。请先启动客户端并确认处于【半离线模式】。"
            )
        return val

    def ensure_half_offline_mode(self) -> str:
        """确认客户端处于支持本地 `.eprj3` 同步的半离线或全离线模式."""
        res = self.run_cli_json(["mode", "query"])
        mode = str((res.get("value") or {}).get("mode") or "")
        if mode == "ONLINE":
            raise LcedaCliError(
                "当前嘉立创EDA客户端处于 ONLINE（全在线模式），不支持本地 .eprj3 目录读写；"
                "请在客户端设置中切换为【半离线模式】后重试。"
            )
        return mode

    def list_sessions(self) -> list[dict[str, Any]]:
        """列出当前所有活跃编辑器会话."""
        res = self.run_cli_json(["session", "list"])
        return list(res.get("value") or [])

    def open_project_session(self, eprj3_path: str | Path, headless: bool = True) -> tuple[str, bool]:
        """打开指定 `.eprj3` 工程并返回 `(session_id, created_by_cli)`。若已在现有会话打开则直接复用."""
        proj_dir, manifest_path = resolve_eprj3_dir(eprj3_path)
        norm_manifest = manifest_path.as_posix().lower()
        norm_dir = proj_dir.as_posix().lower()

        for sess in self.list_sessions():
            sess_path = str(sess.get("path") or "").replace("\\", "/").lower()
            if sess.get("status") == "alive" and sess_path in (norm_manifest, norm_dir):
                return str(sess["sessionId"]), False

        args = [
            "open",
            "--path",
            manifest_path.as_posix(),
            "--headless",
            "true" if headless else "false",
        ]
        res = self.run_cli_json(args, timeout_sec=120)
        val = res.get("value") or {}
        session_id = str(val.get("sessionId") or val)
        if not session_id:
            raise LcedaCliError(f"open 未返回有效 sessionId: {res}")
        return session_id, True

    def close_session(self, session_id: str, destroy: bool = True) -> None:
        """关闭由 CLI 创建的无头会话，防止窗口堆积."""
        args = ["session", "close", "--session", session_id]
        if destroy:
            args.extend(["--destroy", "true"])
        try:
            self.run_cli_json(args, timeout_sec=30)
        except LcedaCliError:
            pass

    def invoke_js(
        self,
        session_id: str,
        js_body: str,
        call_args: dict[str, Any] | None = None,
        timeout_ms: int = 60000,
    ) -> Any:
        """通过同盘临时 `--code-file` 在指定会话内执行异步 JS 代码并返回 `value`."""
        script_file = self.tmp_dir / f"invoke_{uuid.uuid4().hex}.js"
        try:
            script_file.write_text(js_body, encoding="utf-8")
            cli_args = [
                "invoke",
                "--session",
                session_id,
                "--code-file",
                script_file.as_posix(),
                "--timeout",
                str(timeout_ms),
            ]
            if call_args is not None:
                cli_args.extend(["--args", json.dumps(call_args, ensure_ascii=False)])
            res = self.run_cli_json(cli_args, timeout_sec=max(90, timeout_ms // 1000 + 15))
            return res.get("value")
        finally:
            script_file.unlink(missing_ok=True)

    def validate_eprj3_sources(self, project_dir: str | Path) -> list[dict[str, Any]]:
        """调用官方内置 `lceda-pro format validate` 校验工程下全部 `.esch2` 与 `.epcb2` 源文件."""
        p_dir, _ = resolve_eprj3_dir(project_dir)
        targets = sorted(list(p_dir.rglob("*.esch2")) + list(p_dir.rglob("*.epcb2")))
        reports: list[dict[str, Any]] = []
        for target in targets:
            res = self.run_cli_json(["format", "validate", "--file", target.as_posix()])
            val = res.get("value") or {}
            summary = val.get("summary") or {}
            err_cnt = int(summary.get("error", 0))
            reports.append(
                {
                    "file": target.relative_to(p_dir).as_posix(),
                    "ok": bool(val.get("ok", err_cnt == 0)),
                    "errors": err_cnt,
                    "warnings": int(summary.get("warning", 0)),
                    "problems": val.get("problems") or [],
                }
            )
            if err_cnt > 0:
                raise LcedaCliError(
                    f"format validate 检测到源文件格式错误 ({target.name}): {val.get('problems')}"
                )
        return reports

    def inspect_full_project(self, session_id: str) -> dict[str, Any]:
        """在活跃会话中提取完整图元属性、网表连接拓扑及基线 ERC/DRC 状态."""
        js = """
const proj = await eda.dmt_Project.getCurrentProjectInfo();
if (!proj) throw new Error('当前会话未加载任何工程');
const projectId = proj.uuid;
const components = [];
const schErrors = [];
const pcbViolations = [];

for (const item of (proj.data || [])) {
  if (item.itemType !== 'Board') continue;
  const sch = item.schematic;
  if (sch && Array.isArray(sch.page)) {
    for (const page of sch.page) {
      const tabId = await eda.dmt_EditorControl.openDocument(page.uuid);
      if (tabId) await eda.dmt_EditorControl.waitForDocumentReady(tabId);
      await eda.sch_Document.waitForAllDocsConsistent({ timeoutMs: 20000 });

      const primIds = await eda.sch_PrimitiveComponent.getAllPrimitiveId('part', false);
      for (const pid of (primIds || [])) {
        const detail = await eda.sch_SourcePrimitiveComponent.get({
          projectId,
          schematicName: sch.name,
          pageName: page.name,
          primitiveId: pid
        });
        if (detail && detail.ok && detail.value) {
          components.push({
            schematicName: sch.name,
            pageName: page.name,
            primitiveId: pid,
            designator: detail.value.designator || detail.value.properties?.Designator || '',
            properties: detail.value.properties || {}
          });
        }
      }
      const pageDrc = await eda.sch_Drc.check(true, false, true);
      if (Array.isArray(pageDrc)) {
        for (const d of pageDrc) schErrors.push(d);
      }
    }
  }
  if (item.pcb && item.pcb.uuid) {
    const pcbTab = await eda.dmt_EditorControl.openDocument(item.pcb.uuid);
    if (pcbTab) await eda.dmt_EditorControl.waitForDocumentReady(pcbTab);
    const pcbDrc = await eda.pcb_Drc.checkDetailed();
    if (pcbDrc && Array.isArray(pcbDrc.violations)) {
      for (const v of pcbDrc.violations) pcbViolations.push(v);
    }
  }
}

// 重新激活第一张原理图页读取 JLCEDA JSON 网表
let rawNetlist = '';
const firstBoard = (proj.data || []).find(d => d.itemType === 'Board' && d.schematic?.page?.length);
if (firstBoard) {
  const tId = await eda.dmt_EditorControl.openDocument(firstBoard.schematic.page[0].uuid);
  if (tId) await eda.dmt_EditorControl.waitForDocumentReady(tId);
  rawNetlist = await eda.sch_Netlist.getNetlist('JLCEDA');
}

return {
  projectId,
  projectName: proj.friendlyName || proj.name,
  components,
  rawNetlist,
  schErrors,
  pcbViolations
};
"""
        data = self.invoke_js(session_id, js, timeout_ms=90000)
        nets = parse_jlceda_json_netlist(str(data.get("rawNetlist") or ""))
        drc = _summarize_drc(data.get("schErrors") or [], data.get("pcbViolations") or [])
        return {
            "projectId": data["projectId"],
            "projectName": data["projectName"],
            "components": data.get("components") or [],
            "nets": nets,
            "drc": drc,
        }

    def search_basic_library_candidates(
        self,
        session_id: str,
        keyword: str,
        footprint_filter: str = "",
        limit: int = 25,
    ) -> list[dict[str, Any]]:
        """在立创官方系统库中搜索候选器件并仅保留 `Basic Part` 基础库物料."""
        js = """
const LCSC_SYS_LIB = __CLI__.args.sysLib;
const kw = __CLI__.args.keyword;
const limit = __CLI__.args.limit || 25;
const items = await eda.lib_Device.search(kw, LCSC_SYS_LIB, undefined, undefined, limit, 1);
return (items || []).map(it => ({
  uuid: it.uuid,
  libraryUuid: it.libraryUuid,
  name: it.name,
  description: it.description || '',
  otherProperty: it.otherProperty || {}
}));
"""
        items = self.invoke_js(
            session_id,
            js,
            call_args={"sysLib": LCSC_SYS_LIB_UUID, "keyword": keyword, "limit": limit},
        )
        results: list[dict[str, Any]] = []
        pkg_norm = footprint_filter.strip().upper()
        for it in items or []:
            props = it.get("otherProperty") or {}
            if props.get("JLCPCB Part Class") != "Basic Part":
                continue
            cand_pkg = str(props.get("Supplier Footprint") or "").strip().upper()
            if pkg_norm and cand_pkg and pkg_norm not in cand_pkg and cand_pkg not in pkg_norm:
                continue
            results.append(it)
        return results

    def get_devices_by_lcsc_ids(self, session_id: str, lcsc_ids: list[str]) -> list[dict[str, Any]]:
        """按立创 C 编号数组精确获取系统库器件详情."""
        clean_ids = [cid.strip().upper() for cid in lcsc_ids if cid and cid.strip()]
        if not clean_ids:
            return []
        js = """
const items = await eda.lib_Device.getByLcscIds(__CLI__.args.ids);
return (items || []).map(it => ({
  uuid: it.uuid,
  libraryUuid: it.libraryUuid,
  name: it.name,
  description: it.description || '',
  otherProperty: it.otherProperty || {}
}));
"""
        return list(self.invoke_js(session_id, js, call_args={"ids": clean_ids}) or [])

    def execute_replacements_and_sync(
        self,
        session_id: str,
        project_id: str,
        replacements: list[dict[str, str]],
        sync_pcb: bool = True,
    ) -> dict[str, Any]:
        """批量执行 `sch_SourcePrimitiveComponent.replace`、等待落盘、强制同步 PCB 并复跑 ERC/DRC.

        `replacements` 每项包含: `schematicName`, `pageName`, `primitiveId`, `libraryUuid`, `name`, `designator`.
        """
        js = """
const { projectId, replacements, syncPcb } = __CLI__.args;
const applied = [];

for (const r of replacements) {
  const res = await eda.sch_SourcePrimitiveComponent.replace({
    projectId,
    schematicName: r.schematicName,
    pageName: r.pageName,
    primitiveId: r.primitiveId,
    libraryUuid: r.libraryUuid,
    name: r.name
  });
  if (!res || !res.ok) {
    throw new Error(`替换器件 ${r.designator} (${r.primitiveId}) 失败: ` + JSON.stringify(res));
  }
  const after = await eda.sch_SourcePrimitiveComponent.get({
    projectId,
    schematicName: r.schematicName,
    pageName: r.pageName,
    primitiveId: res.value.primitiveId
  });
  applied.push({
    designator: r.designator,
    primitiveId: res.value.primitiveId,
    uniqueId: after?.value?.properties?.['Unique ID'] || '',
    supplierPart: after?.value?.properties?.['Supplier Part'] || '',
    partClass: after?.value?.properties?.['JLCPCB Part Class'] || '',
    value: after?.value?.properties?.['Value'] || '',
    voltageRating: after?.value?.properties?.['Voltage Rating'] || ''
  });
}

// 1. 等待源数据落盘至本地 .eprj3 目录
const persistRes = await eda.sch_SourceDocument.waitForPersistReady({ projectId });
if (!persistRes || !persistRes.ok) {
  throw new Error('等待 .eprj3 落盘失败: ' + JSON.stringify(persistRes));
}

// 2. 刷新画布一致性、同步变更至 PCB 并复核 ERC + PCB DRC
const proj = await eda.dmt_Project.getCurrentProjectInfo();
const schErrors = [];
const pcbViolations = [];
let pcbImported = false;

for (const item of (proj.data || [])) {
  if (item.itemType !== 'Board') continue;
  if (item.schematic && Array.isArray(item.schematic.page)) {
    for (const page of item.schematic.page) {
      const tId = await eda.dmt_EditorControl.openDocument(page.uuid);
      if (tId) await eda.dmt_EditorControl.waitForDocumentReady(tId);
      await eda.sch_Document.waitForAllDocsConsistent({ timeoutMs: 25000 });
      await eda.sch_Document.save();
      const errs = await eda.sch_Drc.check(true, false, true);
      if (Array.isArray(errs)) {
        for (const e of errs) schErrors.push(e);
      }
    }
  }
  if (item.pcb && item.pcb.uuid) {
    const pTab = await eda.dmt_EditorControl.openDocument(item.pcb.uuid);
    if (pTab) await eda.dmt_EditorControl.waitForDocumentReady(pTab);
    if (syncPcb) {
      pcbImported = await eda.pcb_Document.importChanges(undefined, true);
      await eda.pcb_Document.save();
    }
    const pDrc = await eda.pcb_Drc.checkDetailed();
    if (pDrc && Array.isArray(pDrc.violations)) {
      for (const v of pDrc.violations) pcbViolations.push(v);
    }
  }
}

await eda.sch_SourceDocument.waitForPersistReady({ projectId });

return {
  applied,
  pcbImported,
  schErrors,
  pcbViolations
};
"""
        raw = self.invoke_js(
            session_id,
            js,
            call_args={
                "projectId": project_id,
                "replacements": replacements,
                "syncPcb": sync_pcb,
            },
            timeout_ms=120000,
        )
        return {
            "applied": raw.get("applied") or [],
            "pcbImported": bool(raw.get("pcbImported")),
            "drc": _summarize_drc(raw.get("schErrors") or [], raw.get("pcbViolations") or []),
        }


def parse_jlceda_json_netlist(raw_netlist: str) -> dict[str, list[str]]:
    """将 `sch_Netlist.getNetlist('JLCEDA')` 返回的 JSON 网表还原为 `{net_name: ['C1.1', 'U1.VIN']}`."""
    text = raw_netlist.strip()
    if not text:
        return {}
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        return {}

    nets: dict[str, list[str]] = {}
    # JLCEDA Pro JSON 网表结构支持 list/dict 两种常见形态：components 为数组或以 uniqueId 为键的字典
    comps_raw = payload.get("components") if isinstance(payload, dict) else payload
    comp_iter: list[Any] = []
    if isinstance(comps_raw, list):
        comp_iter = comps_raw
    elif isinstance(comps_raw, dict):
        comp_iter = list(comps_raw.values())

    for comp in comp_iter:
        if not isinstance(comp, dict):
            continue
        props = comp.get("props") or comp.get("properties") or comp
        designator = str(
            comp.get("designator")
            or props.get("Designator")
            or props.get("designator")
            or ""
        ).strip()
        if not designator:
            continue
        pins = comp.get("pins") or {}
        if isinstance(pins, dict):
            for pin_num, pin_info in pins.items():
                net_name = (
                    pin_info.get("net")
                    if isinstance(pin_info, dict)
                    else str(pin_info or "")
                )
                net_str = str(net_name or "").strip()
                if net_str:
                    nets.setdefault(net_str, []).append(f"{designator}.{pin_num}")
        elif isinstance(pins, list):
            for pin_info in pins:
                if not isinstance(pin_info, dict):
                    continue
                pin_num = str(
                    pin_info.get("number")
                    or pin_info.get("pinNumber")
                    or pin_info.get("name")
                    or ""
                ).strip()
                net_str = str(pin_info.get("net") or pin_info.get("netName") or "").strip()
                if pin_num and net_str:
                    nets.setdefault(net_str, []).append(f"{designator}.{pin_num}")

    for k in nets:
        nets[k] = sorted(set(nets[k]))
    return nets


def _summarize_drc(
    sch_items: list[dict[str, Any]],
    pcb_items: list[dict[str, Any]],
) -> DrcSnapshot:
    hard_errors = [
        e for e in sch_items if isinstance(e, dict) and e.get("type") in ("error", "fatalError")
    ]
    warns = [
        e for e in sch_items if isinstance(e, dict) and e.get("type") not in ("error", "fatalError")
    ]
    return DrcSnapshot(
        sch_error_count=len(hard_errors),
        sch_warn_count=len(warns),
        sch_errors=hard_errors,
        pcb_violation_count=len(pcb_items),
        pcb_violations=pcb_items,
    )
