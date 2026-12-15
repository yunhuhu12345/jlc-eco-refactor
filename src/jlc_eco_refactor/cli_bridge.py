"""嘉立创 EDA 专业版 CLI (`lceda-pro` V4.1.126+) 与 Source API 桥接封装层.

严格遵循已实测通过的 V4.1.126 协议：
1. 所有 CLI 子进程通过管道捕获 JSON 返回包 (`ok` / `value` / `error`)，长 JS 代码走同盘 `--code-file`；
2. 器件检索严格绑定立创官方系统库 `LCSC_SYS_LIB = "0819f05c4eef4c71ace90d822a990e87"`，绕开 `batchSearchDevices` Beta Bug；
3. 器件替换统一使用 `eda.sch_SourcePrimitiveComponent.replace` 原位无损替换，保持图元 `Unique ID` 不变；
4. 写入后严格执行 `waitForPersistReady` + `format validate` + `waitForAllDocsConsistent` + `pcb_Document.importChanges(undefined, true)` + 前后 `ERC/DRC` 零新增违规闭环核验。
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import NamedTemporaryFile
from typing import Any
import uuid

from jlc_eco_refactor.eprj3_parser import parse_v3_log_line, resolve_eprj3_dir

# 立创官方系统库固定 UUID（过滤社区自建伪 C99xxxxxxx 器件）
LCSC_SYS_LIB_UUID = "0819f05c4eef4c71ace90d822a990e87"

# 经实测核验的高频嘉立创 SMT 基础库（Basic Part）C 编号加速索引（运行时仍通过 getByLcscIds 实时拉取系统库最新权威属性）
CURATED_BASIC_CAPACITOR_IDS: tuple[str, ...] = (
    "C32949",  # 0402 10pF 50V ±5% C0G
    "C1547",  # 0402 12pF 50V ±5% C0G
    "C1548",  # 0402 15pF 50V ±5% C0G
    "C1562",  # 0402 33pF 50V ±5% C0G
    "C1546",  # 0402 100pF 50V ±5% C0G
    "C1523",  # 0402 1nF 50V ±10% X7R
    "C1538",  # 0402 4.7nF 50V ±10% X7R
    "C15195",  # 0402 10nF 50V ±10% X7R
    "C1525",  # 0402 100nF 16V ±10% X7R
    "C307331",  # 0402 100nF 50V ±10% X7R
    "C52923",  # 0402 1uF 25V ±10% X5R
    "C23733",  # 0402 4.7uF 10V ±20% X5R
    "C15525",  # 0402 10uF 6.3V ±20% X5R
    "C1634",  # 0603 10pF 50V ±5% C0G
    "C1644",  # 0603 15pF 50V ±5% C0G
    "C1653",  # 0603 22pF 50V ±5% C0G
    "C1663",  # 0603 33pF 50V ±5% C0G
    "C1671",  # 0603 47pF 50V ±5% C0G
    "C1594",  # 0603 150pF 50V ±10% X7R
    "C1620",  # 0603 470pF 50V ±10% X7R
    "C1588",  # 0603 1nF 50V ±10% X7R
    "C1604",  # 0603 2.2nF 50V ±10% X7R
    "C1613",  # 0603 3.3nF 50V ±10% X7R
    "C1631",  # 0603 6.8nF 50V ±10% X7R
    "C14663",  # 0603 100nF 50V ±10% X7R
    "C15849",  # 0603 1uF 50V ±10% X5R
    "C19702",  # 0603 10uF 10V ±10% X5R
    "C96446",  # 0603 10uF 25V ±20% X5R
    "C59461",  # 0603 22uF 6.3V ±20% X5R
    "C1798",  # 0805 20pF 50V ±5% C0G
    "C1804",  # 0805 22pF 50V ±5% C0G
    "C1790",  # 0805 100pF 50V ±5% C0G
    "C1710",  # 0805 10nF 50V ±10% X7R
    "C1739",  # 0805 33nF 50V ±10% X7R
    "C28233",  # 0805 100nF 100V ±10% X7R
    "C28323",  # 0805 1uF 50V ±10% X7R
    "C1779",  # 0805 4.7uF 25V ±10% X5R
    "C15850",  # 0805 10uF 25V ±10% X5R
    "C45783",  # 0805 22uF 25V ±20% X5R
    "C1846",  # 1206 10nF 50V ±10% X7R
    "C24497",  # 1206 100nF 50V ±10% X7R
    "C1848",  # 1206 1uF 50V ±10% X7R
    "C50254",  # 1206 2.2uF 50V ±10% X7R
    "C13585",  # 1206 10uF 50V ±10% X5R
    "C12891",  # 1206 22uF 25V ±10% X5R
)

CURATED_BASIC_RESISTOR_IDS: tuple[str, ...] = (
    "C17168",  # 0402 0Ω ±1% 50V max
    "C25077",  # 0402 10Ω ±1% 50V max
    "C25092",  # 0402 22Ω ±1% 50V overload
    "C25076",  # 0402 100Ω ±1% 50V max
    "C25091",  # 0402 220Ω ±1% 50V max
    "C25104",  # 0402 330Ω ±1% 50V max
    "C25117",  # 0402 470Ω ±1% 50V max
    "C11702",  # 0402 1kΩ ±1% 50V max
    "C25879",  # 0402 2.2kΩ ±1% 50V max
    "C25900",  # 0402 4.7kΩ ±1% 50V max
    "C25905",  # 0402 5.1kΩ ±1% 50V max
    "C25744",  # 0402 10kΩ ±1% 50V max
    "C25765",  # 0402 20kΩ ±1% 50V overload
    "C25792",  # 0402 47kΩ ±1% 50V max
    "C25794",  # 0402 51kΩ ±1% 50V overload
    "C25741",  # 0402 100kΩ ±1% 50V max
    "C26083",  # 0402 1MΩ ±1% 50V max
    "C21189",  # 0603 0Ω ±1% 75V max
    "C22977",  # 0603 2Ω ±1% 75V max
    "C22859",  # 0603 10Ω ±1% 75V max
    "C23345",  # 0603 22Ω ±1% 75V overload
    "C22775",  # 0603 100Ω ±1% 75V overload
    "C22787",  # 0603 120Ω ±1% 75V max
    "C22962",  # 0603 220Ω ±1% 75V overload
    "C23138",  # 0603 330Ω ±1% 75V overload
    "C23179",  # 0603 470Ω ±1% 75V max
    "C23193",  # 0603 510Ω ±1% 75V max
    "C23204",  # 0603 560Ω ±1% 75V max
    "C23228",  # 0603 680Ω ±1% 75V overload
    "C21190",  # 0603 1kΩ ±1% 75V max
    "C22765",  # 0603 1.2kΩ ±1% 75V max
    "C4190",  # 0603 2.2kΩ ±1% 75V max
    "C22978",  # 0603 3.3kΩ ±1% 75V max
    "C23162",  # 0603 4.7kΩ ±1% 75V max
    "C23186",  # 0603 5.1kΩ ±1% 75V max
    "C23212",  # 0603 6.8kΩ ±1% 75V max
    "C25804",  # 0603 10kΩ ±1% 75V max
    "C22790",  # 0603 12kΩ ±1% 75V max
    "C22809",  # 0603 15kΩ ±1% 75V max
    "C25810",  # 0603 18kΩ ±1% 75V max
    "C4184",  # 0603 20kΩ ±1% 75V max
    "C22967",  # 0603 27kΩ ±1% 75V max
    "C4216",  # 0603 33kΩ ±1% 75V max
    "C25819",  # 0603 47kΩ ±1% 75V max
    "C23231",  # 0603 68kΩ ±1% 75V max
    "C25803",  # 0603 100kΩ ±1% 75V max
    "C25808",  # 0603 120kΩ ±1% 75V max
    "C23024",  # 0603 300kΩ ±1% 75V max
    "C23192",  # 0603 510kΩ ±1% 75V max
    "C22935",  # 0603 1MΩ ±1% 75V max
    "C17477",  # 0805 0Ω ±1% 150V max
    "C17415",  # 0805 10Ω ±1% 150V max
    "C17561",  # 0805 22Ω ±1% 150V max
    "C17408",  # 0805 100Ω ±1% 150V overload
    "C17557",  # 0805 220Ω ±1% 150V max
    "C17630",  # 0805 330Ω ±1% 150V max
    "C17710",  # 0805 470Ω ±1% 150V max
    "C17513",  # 0805 1kΩ ±1% 150V overload
    "C17520",  # 0805 2.2kΩ ±1% 150V max
    "C17673",  # 0805 4.7kΩ ±1% 150V overload
    "C27834",  # 0805 5.1kΩ ±1% 150V max
    "C17414",  # 0805 10kΩ ±1% 150V max
    "C4328",  # 0805 20kΩ ±1% 150V max
    "C17713",  # 0805 47kΩ ±1% 150V max
    "C149504",  # 0805 100kΩ ±1% 150V max
    "C17514",  # 0805 1MΩ ±1% 150V max
)


_JS_OPEN_CANVAS = """
async function openCanvas(uuid) {
  const tab = await eda.dmt_EditorControl.openDocument(uuid);
  if (!tab || await eda.dmt_EditorControl.activateDocument(tab) !== true
      || await eda.dmt_EditorControl.waitForDocumentReady(tab) !== true
      || (await eda.dmt_SelectControl.getCurrentDocumentInfo())?.uuid !== uuid) {
    throw new Error('无法激活文档并等待画布就绪: ' + uuid);
  }
}

async function openSchematicPage(page) {
  await openCanvas(page.uuid);
  const consistent = await eda.sch_Document.waitForAllDocsConsistent({timeoutMs: 25000});
  if (!consistent?.ok) throw new Error('原理图图页未达到一致: ' + page.name);
}

async function readPageErc(schematic, page) {
  const errors = await eda.sch_Drc.check(true, false, true);
  if (!Array.isArray(errors)) throw new Error('未取得图页 ERC 明细: ' + page.name);
  return errors.map(error => ({...error, schematicName: schematic.name, pageName: page.name}));
}
"""


_JS_PROJECT_DOCUMENTS = """
function projectDocuments(project) {
  const linked = (project.data || []).filter(item => item.itemType === 'Board');
  const assigned = new Set(linked.map(item => item.pcb?.uuid));
  // Standalone PCB documents can be mechanical variants. Read them, but
  // never import changes from an unrelated schematic or rebuild their copper.
  const standalone = (project.data || []).filter(item => item.itemType === 'PCB' && !assigned.has(item.uuid));
  const assignedSchematics = new Set(linked.map(item => item.schematic?.uuid));
  const unboundSchematics = (project.data || []).filter(item =>
    item.itemType === 'Schematic' && !assignedSchematics.has(item.uuid) && Array.isArray(item.page));
  return [...linked, ...standalone.map(pcb => ({pcb})), ...unboundSchematics.map(schematic => ({schematic}))];
}
"""


_JS_PCB_COPPER = """
async function readCopperLayers() {
  const layers = await eda.pcb_Layer.getAllLayers();
  const poured = await eda.pcb_PrimitivePoured.getAll();
  const stack = await eda.pcb_Layer.getStackup();
  if (!Array.isArray(layers) || !Array.isArray(poured) || !Array.isArray(stack?.layers)) {
    throw new Error('无法读取 PCB 铜层');
  }
  return {
    layers: layers.filter(l => l.layerStatus === 1 && ['SIGNAL', 'PLANE'].includes(l.type))
      .map(l => ({id: l.id, type: l.type})),
    stackOrder: stack.layers.filter(layer => layer.kind === 'copper').map(layer => layer.layerId),
    pouredLayers: poured.map(region => region.getState_Layer())
  };
}
"""

_JS_READ_PCB_DRC = """
async function readPcbDrc() {
  const wasInactive = await eda.pcb_Document.getCalculatingRatlineStatus() === 'inactive';
  if (wasInactive && await eda.pcb_Document.startCalculatingRatline() !== true) {
    throw new Error('未能启动 PCB 飞线计算');
  }
  try {
    const drc = await eda.pcb_Drc.checkDetailed();
    if (!Array.isArray(drc?.violations)) throw new Error('未取得 PCB DRC 明细');

    let ratlineCount = 0;
    let cursor;
    const seen = new Set();
    while (true) {
      const page = await eda.pcb_Document.getRatlines({cursor});
      if (!Array.isArray(page?.items) || typeof page.hasMore !== 'boolean') {
        throw new Error('未取得 PCB 飞线明细');
      }
      ratlineCount += page.items.length;
      if (!page.hasMore) return {violations: drc.violations, ratlineCount};
      cursor = page.nextCursor;
      if (!cursor || seen.has(cursor)) throw new Error('PCB 飞线分页游标无效');
      seen.add(cursor);
    }
  } finally {
    if (wasInactive) await eda.pcb_Document.stopCalculatingRatline();
  }
}
"""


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
    pcb_ratline_count: int = 0
    pcb_ratlines_by_board: dict[str, int] = field(default_factory=dict)
    sch_warnings: list[dict[str, Any]] = field(default_factory=list)


class LcedaCliBridge:
    """面向嘉立创 EDA 专业版桌面客户端的无头桥接控制器."""

    def __init__(
        self,
        executable: str | None = None,
        work_tmp_dir: str | Path | None = None,
    ) -> None:
        self.executable = self._resolve_executable(executable)
        self._catalog_cache: dict[tuple[str, str], list[dict[str, Any]]] = {}
        self._search_cache: dict[tuple[str, str, int], list[dict[str, Any]]] = {}
        self._candidate_pools: dict[tuple[str, str, str, str, int], dict[str, tuple]] = {}
        self.library_request_counts: Counter[str] = Counter()
        if work_tmp_dir is not None:
            self.tmp_dir = Path(work_tmp_dir).resolve()
        else:
            # 默认放在项目所在磁盘（D盘）的 .jlc_backups/tmp_js 下，绝不写 C 盘系统临时目录
            repo_root = Path(__file__).resolve().parents[2]
            self.tmp_dir = repo_root / ".jlc_backups" / "tmp_js"

    @staticmethod
    def _has_cli_docs(exe_path: str | Path) -> bool:
        """检查安装目录是否自带 V4.1.126+ CLI 文档，用于新旧版本共存时优先选中支持 CLI 的安装."""
        try:
            parent = Path(exe_path).resolve().parent
            return (parent / "docs" / "cli-for-ai.md").is_file() or (parent / "docs" / "easyeda-cli.md").is_file()
        except OSError:
            return False

    @staticmethod
    def _windows_install_dirs():
        if os.name != "nt":
            return
        import winreg

        for hive, key in (
            (winreg.HKEY_CURRENT_USER, "Environment"),
            (winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"),
        ):
            try:
                with winreg.OpenKey(hive, key) as handle:
                    value, _ = winreg.QueryValueEx(handle, "Path")
                yield from os.path.expandvars(value).split(";")
            except OSError:
                continue
        yield r"D:\lceda-pro"
        yield r"C:\lceda-pro"
        yield r"C:\Program Files\lceda-pro"
        if local := os.environ.get("LOCALAPPDATA"):
            yield os.path.join(local, "Programs", "lceda-pro")

    @classmethod
    def _resolve_executable(cls, explicit: str | None) -> str:
        from itertools import chain

        fallback = None
        for hint in (explicit, os.environ.get("LCEDA_PRO_BIN")):
            if hint and (found := shutil.which(hint.strip().strip('"'))):
                if cls._has_cli_docs(found):
                    return found
                fallback = fallback or found

        seen = set()
        for entry in chain(os.get_exec_path(), cls._windows_install_dirs()):
            directory = entry.strip().strip('"')
            key = os.path.normcase(directory)
            if not directory or key in seen:
                continue
            seen.add(key)
            # Use an absolute path so Windows cannot prepend the current directory.
            found = shutil.which(os.path.join(directory, "lceda-pro"))
            if found:
                if cls._has_cli_docs(found):
                    return found
                fallback = fallback or found
        return fallback or explicit or os.environ.get("LCEDA_PRO_BIN") or "lceda-pro"

    @staticmethod
    def _build_subprocess_env(base_env: dict[str, str] | None = None) -> dict[str, str]:
        """构建调用 `lceda-pro` 子进程的安全环境：剥离 Electron 宿主注入的 ELECTRON_RUN_AS_NODE."""
        source = os.environ if base_env is None else base_env
        return {k: v for k, v in source.items() if k.upper() != "ELECTRON_RUN_AS_NODE"}

    def run_cli_json(self, args: list[str], timeout_sec: int = 90) -> dict[str, Any]:
        """通过管道执行 `lceda-pro` 命令并解析顶层 JSON 响应包."""
        cmd = [self.executable, *args]
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=self._build_subprocess_env(),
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
        if mode.upper() == "ONLINE":
            raise LcedaCliError(
                "当前嘉立创EDA客户端处于 ONLINE（全在线模式），不支持本地 .eprj3 目录读写；"
                "请在客户端设置中切换为【半离线模式】后重试。"
            )
        if mode.upper() not in {"OFFLINE", "HALF_OFFLINE"}:
            raise LcedaCliError("无法确认本地编辑模式，请检查客户端是否已启动并切换半离线模式。")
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
        session_id = val.get("sessionId") if isinstance(val, dict) else val
        if not isinstance(session_id, str) or not session_id:
            raise LcedaCliError(f"open 未返回有效 sessionId: {res}")
        return session_id, True

    def close_session(self, session_id: str, destroy: bool = True) -> bool:
        """关闭由 CLI 创建的无头会话，防止窗口堆积."""
        args = ["session", "close", "--session", session_id]
        if destroy:
            args.extend(["--destroy", "true"])
        try:
            result = self.run_cli_json(args, timeout_sec=30).get("value")
            return (isinstance(result, dict) and result.get("sessionId") == session_id
                    and result.get("status") == "closed")
        except LcedaCliError:
            return False
        finally:
            self._catalog_cache = {key: value for key, value in self._catalog_cache.items()
                                   if key[0] != session_id}
            self._search_cache = {key: value for key, value in self._search_cache.items()
                                  if key[0] != session_id}
            self._candidate_pools = {key: value for key, value in self._candidate_pools.items()
                                     if key[0] != session_id}

    def invoke_js(
        self,
        session_id: str,
        js_body: str,
        call_args: dict[str, Any] | None = None,
        timeout_ms: int = 60000,
    ) -> Any:
        """通过同盘临时 `--code-file` 在指定会话内执行异步 JS 代码并返回 `value`."""
        self.tmp_dir.mkdir(parents=True, exist_ok=True)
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
        """调用官方内置 `lceda-pro format validate` 校验工程下所有支持原生校验的设计源文件."""
        p_dir, _ = resolve_eprj3_dir(project_dir)
        targets = [p_dir / relative for relative in expected_validation_files(p_dir)]
        reports: list[dict[str, Any]] = []
        for target in targets:
            # 编辑器原生保存的 .epcb2 省略部分缺省 UI 字段 (如 preferenceConfig/display)，官方规范需开启 --lenient true
            try:
                res = self.run_cli_json(["format", "validate", "--file", target.as_posix(), "--lenient", "true"])
            except (LcedaCliError, subprocess.TimeoutExpired) as exc:
                reports.append({"file": target.relative_to(p_dir).as_posix(), "ok": False,
                                "errors": 0, "warnings": 0, "problems": [], "validation_error": str(exc)})
                continue
            val = res.get("value") or {}
            summary = val.get("summary") or {}
            err_cnt = int(summary.get("error", 0))
            reports.append(
                {
                    "file": target.relative_to(p_dir).as_posix(),
                    "ok": bool(res.get("ok", True) and val.get("ok", bool(summary) and err_cnt == 0)),
                    "errors": err_cnt,
                    "warnings": int(summary.get("warning", 0)),
                    "problems": val.get("problems") or [],
                }
            )
        return reports

    def inspect_full_project(self, session_id: str) -> dict[str, Any]:
        """在活跃会话中提取完整图元属性、网表连接拓扑及基线 ERC/DRC 状态."""
        js = _JS_OPEN_CANVAS + _JS_READ_PCB_DRC + _JS_PROJECT_DOCUMENTS + """
const sleep = ms => new Promise(r => eda.sys_Timer.setTimeoutTimer('boot_' + Math.random(), ms, r));
let proj = null;
for (let i = 0; i < 160; i++) {
  await eda.dmt_Project.waitForReady();
  proj = await eda.dmt_Project.getCurrentProjectInfo();
  if (proj && Array.isArray(proj.data) && proj.data.length > 0) break;
  await sleep(250);
}
if (!proj || !Array.isArray(proj.data) || !proj.data.length) throw new Error('当前会话未加载任何工程');
const projectId = proj.uuid;
const components = [];
const pageNetlists = [];
const schErrors = [];
const schChecks = [];
const pcbChecks = [];
const pcbViolations = [];
let pcbRatlineCount = 0;
const pcbRatlinesByBoard = {};

for (const item of projectDocuments(proj)) {
  const sch = item.schematic;
  if (sch && Array.isArray(sch.page)) {
    for (const page of sch.page) {
      await openSchematicPage(page);
      const primIds = await eda.sch_PrimitiveComponent.getAllPrimitiveId('part', false);
      if (!Array.isArray(primIds)) throw new Error('未取得图页器件列表: ' + page.name);
      for (const pid of (primIds || [])) {
        const detail = await eda.sch_SourcePrimitiveComponent.get({
          projectId,
          schematicName: sch.name,
          pageName: page.name,
          primitiveId: pid
        });
        if (detail && detail.ok && detail.value) {
          let pinCoords = [];
          const pGeom = await eda.sch_SourcePin.getGeometry({
            projectId,
            schematicName: sch.name,
            pageName: page.name,
            primitiveId: pid
          });
          if (pGeom && pGeom.ok && Array.isArray(pGeom.value)) {
            pinCoords = pGeom.value.map(p => ({
              pin: String(p.pinNumber ?? p.number ?? p.pinName ?? ''),
              name: String(p.pinName ?? p.name ?? ''),
              x: Math.round(Number(p.x)),
              y: Math.round(Number(p.y))
            }));
          }
          components.push({
            schematicName: sch.name,
            pageName: page.name,
            primitiveId: pid,
            designator: detail.value.designator || detail.value.properties?.Designator || '',
            properties: detail.value.properties || {},
            pinCoords
          });
        }
      }
      const protel = await eda.sch_Netlist.getNetlist('Protel2');
      const jlc = await eda.sch_Netlist.getNetlist('JLCEDA');
      pageNetlists.push({protel, jlc, schematicName: sch.name});
      const pageErrors = await readPageErc(sch, page);
      schChecks.push({schematic: sch.name, page: page.name, components: primIds.length});
      schErrors.push(...pageErrors);
    }
  }
  if (item.pcb && item.pcb.uuid) {
    await openCanvas(item.pcb.uuid);
    const pcbDrc = await readPcbDrc();
    pcbViolations.push(...pcbDrc.violations.map(e => ({...e, board: item.pcb.uuid, boardName: item.pcb.name})));
    pcbRatlineCount += pcbDrc.ratlineCount;
    pcbRatlinesByBoard[item.pcb.uuid] = pcbDrc.ratlineCount;
    pcbChecks.push({name: item.pcb.name, uuid: item.pcb.uuid});
  }
}

return {
  projectId,
  projectName: proj.friendlyName || proj.name,
  components,
  pageNetlists,
  schErrors,
  schChecks, pcbChecks,
  pcbViolations,
  pcbRatlineCount, pcbRatlinesByBoard
};
"""
        data = self.invoke_js(session_id, js, timeout_ms=120000)
        components = data.get("components") or []
        boundaries = {}
        nets = _merge_page_netlists(data["pageNetlists"], components=components, boundaries=boundaries)
        drc = _summarize_drc(data["schErrors"], data["pcbViolations"], data["pcbRatlineCount"], data.get("pcbRatlinesByBoard"))
        return {
            "projectId": data["projectId"],
            "projectName": data["projectName"],
            "components": components,
            "nets": nets,
            "net_boundaries": boundaries,
            "drc": drc,
            "schematic_pages": data.get("schChecks", []),
            "pcb_documents": data.get("pcbChecks", []),
        }

    def search_basic_library_candidates(
        self,
        session_id: str,
        keyword: str,
        footprint_filter: str = "",
        component_kind: str = "",
        limit: int = 25,
        *,
        normalized_value: str = "",
    ) -> list[dict[str, Any]]:
        """Cache unranked candidates separately for each ordered keyword variant."""
        self.library_request_counts["candidate_calls"] += 1
        pkg_norm = footprint_filter.strip().upper()
        pool = self._candidate_pools.setdefault(
            (session_id, component_kind, pkg_norm, normalized_value, limit), {}
        ) if normalized_value else None
        if pool is not None and keyword in pool:
            self.library_request_counts["candidate_pool_hits"] += 1
            return list(pool[keyword])
        catalog_ids = {
            "capacitor": CURATED_BASIC_CAPACITOR_IDS,
            "resistor": CURATED_BASIC_RESISTOR_IDS,
        }.get(component_kind)
        catalog_key = (session_id, component_kind)
        catalog = self._catalog_cache.get(catalog_key, [])
        if catalog_ids and not catalog:
            catalog = self.get_devices_by_lcsc_ids(session_id, list(catalog_ids))
            if catalog:
                self._catalog_cache[catalog_key] = catalog

        js = """
const LCSC_SYS_LIB = __CLI__.args.sysLib;
const kw = __CLI__.args.keyword;
const limit = __CLI__.args.limit || 25;
const items = await eda.lib_Device.search(kw, LCSC_SYS_LIB, undefined, undefined, limit, 1);
if (!Array.isArray(items)) throw new Error('系统库关键词检索未返回列表');
return items.map(it => ({
  uuid: it.uuid,
  libraryUuid: it.libraryUuid,
  name: it.name,
  description: it.description || '',
  otherProperty: it.otherProperty || {}
}));
"""
        search_key = (session_id, keyword, limit)
        searched = self._search_cache.get(search_key)
        if searched is None:
            self.library_request_counts["keyword_remote_requests"] += 1
            searched = self.invoke_js(
                session_id,
                js,
                call_args={"sysLib": LCSC_SYS_LIB_UUID, "keyword": keyword, "limit": limit},
            )
            if not isinstance(searched, list):
                raise LcedaCliError("系统库关键词检索未返回列表")
            self._search_cache[search_key] = searched

        results: list[dict[str, Any]] = []
        seen_lcsc: set[str] = set()
        for it in (*catalog, *searched):
            props = it.get("otherProperty") or {}
            sp = str(props.get("Supplier Part") or "").strip().upper()
            if (
                props.get("JLCPCB Part Class") != "Basic Part"
                or not sp.startswith("C")
                or sp.startswith("C99")
                or sp in seen_lcsc
            ):
                continue
            cand_pkg = str(props.get("Supplier Footprint") or "").strip().upper()
            if pkg_norm and cand_pkg and pkg_norm not in cand_pkg and cand_pkg not in pkg_norm:
                continue
            seen_lcsc.add(sp)
            results.append(it)
        if pool is not None and (catalog or not catalog_ids):
            pool[keyword] = tuple(results)
        return results

    def get_devices_by_lcsc_ids(self, session_id: str, lcsc_ids: list[str]) -> list[dict[str, Any]]:
        """按立创 C 编号数组精确获取系统库器件详情."""
        clean_ids = [cid.strip().upper() for cid in lcsc_ids if cid and cid.strip()]
        if not clean_ids:
            return []
        js = """
const items = await eda.lib_Device.getByLcscIds(__CLI__.args.ids, __CLI__.args.sysLib);
return (items || []).map(it => ({
  uuid: it.uuid,
  libraryUuid: it.libraryUuid,
  name: it.name,
  description: it.description || '',
  symbol: it.symbol,
  otherProperty: it.otherProperty || {}
}));
"""
        self.library_request_counts["by_lcsc_id_remote_requests"] += 1
        return list(self.invoke_js(session_id, js, call_args={"ids": clean_ids, "sysLib": LCSC_SYS_LIB_UUID}) or [])

    def refresh_planned_library_devices(
        self, session_id: str, lcsc_ids: list[str],
    ) -> dict[str, dict[str, Any]]:
        """写入前绕过会话缓存，按 C 编号重新获取唯一的官方系统库条目."""
        requested = list(dict.fromkeys(cid.strip().upper() for cid in lcsc_ids))
        rows = self.get_devices_by_lcsc_ids(session_id, requested)
        by_id: dict[str, dict[str, Any]] = {}
        for row in rows:
            props = row.get("otherProperty") or {}
            cid = str(props.get("Supplier Part") or "").strip().upper()
            if cid not in requested or row.get("libraryUuid") != LCSC_SYS_LIB_UUID or cid in by_id:
                raise LcedaCliError(f"写入前无法确认唯一的官方系统库条目 {cid}")
            by_id[cid] = row
        if missing := set(requested) - by_id.keys():
            raise LcedaCliError(f"写入前未查到官方系统库条目 {', '.join(sorted(missing))}")
        return by_id

    def footprint_pads(self, sid, device):
        uid = device['otherProperty'].get('Footprint')
        if not uid or device.get('libraryUuid') != LCSC_SYS_LIB_UUID:
            return []
        geometry = self.invoke_js(sid, "return await eda.lib_Footprint.getGeometry(__CLI__.args.id, __CLI__.args.lib);",
                                  call_args=dict(id=uid, lib=LCSC_SYS_LIB_UUID)) or {}
        return geometry.get('pads', []) if geometry.get('uuid') == uid else []

    def get_device_pin_names(self, session_id: str, device: dict[str, Any]) -> dict[str, str]:
        """读取精确库条目关联的符号脚号和名称。"""
        symbol = device.get("symbol") or {}
        if not symbol.get("uuid") or not symbol.get("libraryUuid"):
            return {}
        js = """
const {uuid, libraryUuid} = __CLI__.args;
const geometry = await eda.lib_Symbol.getGeometry(uuid, libraryUuid);
return (geometry?.pins || []).map(pin => [String(pin.pinNumber ?? ''), String(pin.pinName ?? '')]);
"""
        pins = self.invoke_js(session_id, js, call_args=symbol) or []
        result: dict[str, str] = {}
        for number, name in pins:
            if not number or not name or number in result:
                return {}
            result[number] = name
        return result

    def execute_replacements_and_sync(
        self,
        session_id: str,
        project_id: str,
        replacements: list[dict[str, Any]],
        sync_pcb: bool = True,
        rebuild_copper: bool = True,
    ) -> dict[str, Any]:
        """批量执行 `sch_SourcePrimitiveComponent.replace`、等待落盘、强制同步 PCB 并复跑 ERC/DRC.

        `replacements` 每项包含: `schematicName`, `pageName`, `primitiveId`, `libraryUuid`, `name`, `designator`.
        """
        js = _JS_OPEN_CANVAS + _JS_READ_PCB_DRC + _JS_PCB_COPPER + _JS_PROJECT_DOCUMENTS + """
const { projectId, replacements, syncPcb, rebuildCopper } = __CLI__.args;
const applied = [];
const pcbPlacementChecks = [];
const pcbCopperChecks = [];
const replacementDesignators = new Set(replacements.map(r => r.designator));
const padAlignmentDesignators = new Set(replacements.filter(r => r.alignPcbPads).map(r => r.designator));

const readPlacement = component => ({
  x: component.getState_X(),
  y: component.getState_Y(),
  rotation: component.getState_Rotation(),
  layer: component.getState_Layer()
});
const samePlacement = (before, after) =>
  before.layer === after.layer &&
  Math.abs(before.x - after.x) <= 1e-6 &&
  Math.abs(before.y - after.y) <= 1e-6 &&
  Math.abs((before.rotation - after.rotation + 540) % 360 - 180) <= 1e-6;

function alignedPcbRotation(old, imported) {
  if (!old.pads || !imported.pads || old.pads.size < 2 || old.pads.size !== imported.pads.size
      || [...old.pads.keys()].some(number => !imported.pads.has(number))) {
    return old.placement.rotation;
  }
  // Compare same-numbered pads in board coordinates, with component anchors
  // removed. Library footprints can use different local axes for the same part.
  function distance(rotation) {
    const rad = (rotation - imported.placement.rotation) * Math.PI / 180;
    const cos = Math.cos(rad), sin = Math.sin(rad);
    let sum = 0;
    for (const [number, [x, y]] of old.pads) {
      const [ux, uy] = imported.pads.get(number);
      sum += (x - (ux * cos - uy * sin)) ** 2 + (y - (ux * sin + uy * cos)) ** 2;
    }
    return sum;
  }
  const original = old.placement.rotation;
  const originalDistance = distance(original);
  let best = original, bestDistance = originalDistance;
  for (const turn of [90, 180, 270]) {
    const rotation = (original + turn + 360) % 360;
    const measured = distance(rotation);
    if (measured < bestDistance) {
      best = rotation;
      bestDistance = measured;
    }
  }
  // Only compensate a clear axis mismatch. Leave ambiguous footprints to DRC.
  return bestDistance < originalDistance / 2 ? best : original;
}

async function readDesignatorSilk(componentId, componentLayer) {
  const silkLayer = componentLayer === 1 ? 3 : componentLayer === 2 ? 4 : null;
  if (silkLayer === null) return null;
  const attributes = await eda.pcb_PrimitiveAttribute.getAll(componentId, silkLayer);
  const label = attributes.find(item => item.getState_Key() === 'Designator');
  if (!label) return null;
  return {id: label.getState_PrimitiveId(), style: {
    x: label.getState_X(), y: label.getState_Y(), rotation: label.getState_Rotation(),
    fontFamily: label.getState_FontFamily(), fontSize: label.getState_FontSize(),
    lineWidth: label.getState_LineWidth(), alignMode: label.getState_AlignMode(),
    keyVisible: label.getState_KeyVisible(), valueVisible: label.getState_ValueVisible(),
    mirror: label.getState_Mirror(), reverse: label.getState_Reverse(),
  }};
}

function sameDesignatorSilk(expected, actual) {
  if (!expected) return true;
  if (!actual) return false;
  return Object.entries(expected.style).every(([key, value]) => {
    const got = actual.style[key];
    if (key === 'rotation' && typeof value === 'number' && typeof got === 'number') {
      return Math.abs((value - got + 540) % 360 - 180) <= 1e-4;
    }
    return typeof value === 'number' && typeof got === 'number' ? Math.abs(value - got) <= 1e-4 : value === got;
  });
}

async function readReplacedPcbComponents() {
  const byDesignator = new Map();
  const components = await eda.pcb_PrimitiveComponent.getAll();
  if (!Array.isArray(components)) throw new Error('读取 PCB 器件列表失败');
  for (const component of components) {
    const designator = component.getState_Designator();
    if (!replacementDesignators.has(designator)) continue;
    if (byDesignator.has(designator)) throw new Error('PCB 位号重复: ' + designator);
    const placement = readPlacement(component);
    if (!Object.values(placement).every(Number.isFinite)) {
      throw new Error('无法读取 PCB 器件位置: ' + designator);
    }
    let pads;
    if (padAlignmentDesignators.has(designator)) {
      pads = new Map();
      for (const pad of await component.getAllPins()) {
        const number = pad.getState_PadNumber();
        const offset = [pad.getState_X() - placement.x, pad.getState_Y() - placement.y];
        if (!number || pads.has(number) || !offset.every(Number.isFinite)) {
          pads = undefined;
          break;
        }
        pads.set(number, offset);
      }
    }
    const id = component.getState_PrimitiveId();
    const label = await readDesignatorSilk(id, placement.layer);
    byDesignator.set(designator, { id, placement, pads, label });
  }
  return byDesignator;
}

for (const r of replacements) {
  let finalPrimId = r.primitiveId;
  if (r.noConnectPins?.length) {
    const source = {projectId, schematicName:r.schematicName, pageName:r.pageName, primitiveId:r.primitiveId};
    const geometry = await eda.sch_SourcePin.getGeometry(source);
    for (const number of r.noConnectPins) {
      const pins = (geometry?.value || []).filter(p => String(p.pinNumber) === number);
      if (pins.length !== 1 || String(pins[0].pinName ?? pins[0].name).toUpperCase() !== 'NC' ||
          r.pinNets[number] || !pins[0].pinId ||
          !(await eda.sch_SourcePin.setNoConnect({...source, pinId:pins[0].pinId, noConnect:false}))?.ok) {
        throw new Error(`NC_RELEASE_FAILED ${r.designator}.${number}`);
      }
    }
  }
  const res = await eda.sch_SourcePrimitiveComponent.replace({
    projectId,
    schematicName: r.schematicName,
    pageName: r.pageName,
    primitiveId: r.primitiveId,
    libraryUuid: r.libraryUuid,
    name: r.name
  });

  if (!res || !res.ok) {
    // 若同封装 Pin-to-Pin 芯片仅因不同建库员绘制的原理图符号矩形外框宽度差异 >5% 被 replace 拒绝，
    // 则自动执行保持原坐标、位号与各引脚网络连通关系的源数据重绑重建
    const errCode = res?.error?.code || '';
    const errMsg = res?.error?.message || '';
    if (errCode === 'REPLACE_REJECTED' && r.pinNets && Object.keys(r.pinNets).length > 0 && errMsg.includes('外框')) {
      const oldDetail = await eda.sch_SourcePrimitiveComponent.get({
        projectId,
        schematicName: r.schematicName,
        pageName: r.pageName,
        primitiveId: r.primitiveId
      });
      if (!oldDetail || !oldDetail.ok) {
        throw new Error(`读取原器件 ${r.designator} 几何失败: ` + JSON.stringify(oldDetail));
      }
      const ox = oldDetail.value.x ?? 400;
      const oy = oldDetail.value.y ?? 400;
      const orot = oldDetail.value.rotation ?? 0;
      const omir = oldDetail.value.mirror ?? false;

      const oldGeom = await eda.sch_SourcePin.getGeometry({
        projectId,
        schematicName: r.schematicName,
        pageName: r.pageName,
        primitiveId: r.primitiveId
      });
      for (const p of (oldGeom?.value || [])) {
        const pNum = String(p.pinNumber ?? p.number ?? '');
        if (pNum) {
          await eda.sch_SourcePrimitiveWire.removePinWires({
            projectId,
            schematicName: r.schematicName,
            pageName: r.pageName,
            primitiveId: r.primitiveId,
            pinNumber: pNum
          });
        }
      }
      const rmRes = await eda.sch_SourcePrimitiveComponent.remove({
        projectId,
        schematicName: r.schematicName,
        pageName: r.pageName,
        primitiveId: r.primitiveId
      });
      if (!rmRes || !rmRes.ok) {
        throw new Error(`移除旧符号 ${r.designator} 失败: ` + JSON.stringify(rmRes));
      }
      const addRes = await eda.sch_SourcePrimitiveComponent.add({
        projectId,
        schematicName: r.schematicName,
        pageName: r.pageName,
        libraryUuid: r.libraryUuid,
        name: r.name,
        x: ox,
        y: oy,
        rotation: orot,
        mirror: omir,
        designator: r.designator
      });
      if (!addRes || !addRes.ok) {
        throw new Error(`放置平替芯片符号 ${r.designator} 失败: ` + JSON.stringify(addRes));
      }
      finalPrimId = addRes.value.primitiveId;
      const newGeom = await eda.sch_SourcePin.getGeometry({
        projectId,
        schematicName: r.schematicName,
        pageName: r.pageName,
        primitiveId: finalPrimId
      });
      for (const pin of (newGeom?.value || [])) {
        const pNum = String(pin.pinNumber ?? pin.number ?? '');
        const netName = r.pinNets[pNum];
        if (!netName) continue;
        const px = Number(pin.x);
        const py = Number(pin.y);
        const side = String(pin.side || 'right').toLowerCase();
        let ex = px + 40, ey = py;
        if (side.includes('left')) { ex = px - 40; ey = py; }
        else if (side.includes('top') || side.includes('up')) { ex = px; ey = py + 40; }
        else if (side.includes('bottom') || side.includes('down')) { ex = px; ey = py - 40; }
        await eda.sch_SourcePrimitiveWire.add({
          projectId,
          schematicName: r.schematicName,
          pageName: r.pageName,
          line: [[px, py], [ex, ey]],
          net: netName
        });
      }
    } else {
      throw new Error(`替换器件 ${r.designator} (${r.primitiveId}) 失败: ` + JSON.stringify(res));
    }
  } else {
    finalPrimId = res.value.primitiveId;
  }

  if (r.noConnectPins?.length) {
    const source = {projectId, schematicName:r.schematicName, pageName:r.pageName, primitiveId:finalPrimId};
    const geometry = await eda.sch_SourcePin.getGeometry(source);
    for (const number of r.noConnectPins) {
      const pins = (geometry?.value || []).filter(p => String(p.pinNumber) === number);
      if (pins.length !== 1 || String(pins[0].pinName ?? pins[0].name).toUpperCase() !== 'NC' ||
          r.pinNets[number] || !pins[0].pinId ||
          !(await eda.sch_SourcePin.setNoConnect({...source, pinId:pins[0].pinId, noConnect:true}))?.ok) {
        throw new Error(`NC_RESTORE_FAILED ${r.designator}.${number}`);
      }
    }
  }
  const after = await eda.sch_SourcePrimitiveComponent.get({
    projectId,
    schematicName: r.schematicName,
    pageName: r.pageName,
    primitiveId: finalPrimId
  });
  if (r.targetLcscId && after?.value?.properties?.['Supplier Part'] !== r.targetLcscId) {
    throw new Error(`TARGET_IDENTITY_MISMATCH ${r.designator} expected ${r.targetLcscId}`);
  }
  applied.push({
    schematicName: r.schematicName, pageName: r.pageName,
    designator: r.designator,
    primitiveId: finalPrimId,
    uniqueId: after?.value?.properties?.['Unique ID'] || '',
    supplierPart: after?.value?.properties?.['Supplier Part'] || '',
    partClass: after?.value?.properties?.['JLCPCB Part Class'] || '',
    value: after?.value?.properties?.['Value'] || '',
    voltageRating: after?.value?.properties?.['Voltage Rating'] || after?.value?.properties?.['Voltage Rated'] || ''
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
let pcbRatlineCount = 0;
const pcbRatlinesByBoard = {};
let pcbRebuiltPourCount = 0;
let pcbImported = false;

for (const item of projectDocuments(proj)) {
  if (item.schematic && Array.isArray(item.schematic.page)) {
    for (const page of item.schematic.page) {
      await openSchematicPage(page);
      if (await eda.sch_Document.save() !== true) throw new Error('原理图图页保存失败: ' + page.name);
      // A replacement changes internal pin IDs. Reopen the persisted page before native ERC.
      if (replacements.some(r => r.noConnectPins?.length && r.pageName === page.name &&
                                r.schematicName === item.schematic.name)) {
        const tab = await eda.dmt_EditorControl.openDocument(page.uuid);
        if (!tab || !(await eda.dmt_EditorControl.closeDocument(tab))) throw new Error('无法刷新空脚标记');
        await openSchematicPage(page);
      }
      schErrors.push(...await readPageErc(item.schematic, page));
    }
  }
  if (item.pcb && item.pcb.uuid) {
    await openCanvas(item.pcb.uuid);
    if (syncPcb && replacements.some(r => r.schematicName === item.schematic?.name
                                      && item.schematic?.page?.some(page => page.name === r.pageName))) {
      const before = await readReplacedPcbComponents();
      const copperBefore = await readCopperLayers();
      const imported = await eda.pcb_Document.importChanges(undefined, true);
      if (imported !== true) throw new Error('原理图更新同步 PCB 失败: ' + item.pcb.uuid);
      pcbImported = true;
      const afterImport = await readReplacedPcbComponents();
      const restored = new Set();
      const desired = new Map();

      for (const [designator, old] of before) {
        const changed = afterImport.get(designator);
        if (!changed) throw new Error('PCB 同步后找不到器件: ' + designator);
        const placement = {...old.placement, rotation: alignedPcbRotation(old, changed)};
        desired.set(designator, placement);
        if (!samePlacement(placement, changed.placement)) {
          await eda.pcb_PrimitiveComponent.modify(changed.id, placement);
          restored.add(designator);
        }
        if (old.label) {
          const label = await readDesignatorSilk(changed.id, placement.layer);
          if (!sameDesignatorSilk(old.label, label)
              && (!label || !await eda.pcb_PrimitiveAttribute.modify(label.id, old.label.style))) {
            throw new Error('PCB 位号丝印未恢复: ' + designator);
          }
        }
      }

      // 原生内电层可能没有普通覆铜边框。无参重建覆盖两种覆铜。
      const rebuilt = rebuildCopper ? await eda.pcb_PrimitivePour.rebuildAllCopperRegions() : [];
      if (!Array.isArray(rebuilt)) throw new Error('PCB 铺铜重建未返回结果');
      pcbRebuiltPourCount += rebuilt.length;
      if (await eda.pcb_Document.save() !== true) throw new Error('PCB 同步后保存失败');
      pcbCopperChecks.push({
        board: item.pcb.name || item.pcb.uuid, before: copperBefore, after: await readCopperLayers()
      });
      const afterSave = await readReplacedPcbComponents();
      for (const [designator, old] of before) {
        const saved = afterSave.get(designator);
        if (!saved || !samePlacement(desired.get(designator), saved.placement)) {
          throw new Error('保存后 PCB 器件位置或层未恢复: ' + designator);
        }
        if (!sameDesignatorSilk(old.label, saved.label)) {
          throw new Error('保存后 PCB 位号丝印未恢复: ' + designator);
        }
        pcbPlacementChecks.push({
          board: item.pcb.name || item.pcb.uuid,
          designator,
          before: old.placement,
          after: saved.placement,
          padRotationCompensated: Math.abs((old.placement.rotation - saved.placement.rotation + 540) % 360 - 180) > 1e-6,
          restored: restored.has(designator)
        });
      }
    }
    const pDrc = await readPcbDrc();
    pcbViolations.push(...pDrc.violations.map(e => ({...e, board: item.pcb.uuid, boardName: item.pcb.name})));
    pcbRatlineCount += pDrc.ratlineCount;
    pcbRatlinesByBoard[item.pcb.uuid] = pDrc.ratlineCount;
  }
}

const saved = await eda.sch_SourceDocument.waitForPersistReady({ projectId });
if (!saved?.ok) throw new Error('图页与 PCB 最终落盘失败: ' + JSON.stringify(saved));

return {
  applied,
  pcbImported,
  pcbPlacementChecks,
  pcbCopperChecks,
  schErrors,
  pcbViolations,
  pcbRatlineCount, pcbRatlinesByBoard,
  pcbRebuiltPourCount
};
"""
        raw = self.invoke_js(
            session_id,
            js,
            call_args={
                "projectId": project_id,
                "replacements": replacements,
                "syncPcb": sync_pcb,
                "rebuildCopper": rebuild_copper,
            },
            timeout_ms=120000,
        )
        for check in raw["pcbCopperChecks"]:
            _verify_pcb_copper_layers(check)
        return {
            "applied": raw.get("applied") or [],
            "pcbImported": bool(raw.get("pcbImported")),
            "pcb_placement_checks": raw.get("pcbPlacementChecks") or [],
            "pcb_rebuilt_pour_count": raw["pcbRebuiltPourCount"],
            "drc": _summarize_drc(raw["schErrors"], raw["pcbViolations"], raw["pcbRatlineCount"], raw.get("pcbRatlinesByBoard")),
        }


def _verify_pcb_copper_layers(check: dict[str, Any]) -> None:
    """Verify native layer IDs and previously filled layers after a rebuild."""
    before, after = check["before"], check["after"]
    before_types = {layer["id"]: layer["type"] for layer in before["layers"]}
    after_types = {layer["id"]: layer["type"] for layer in after["layers"]}
    if not before_types or before_types != after_types or before["stackOrder"] != after["stackOrder"]:
        raise LcedaCliError(f"{check['board']} PCB 铜层 ID、类型或物理层序发生变化")
    if not set(before["pouredLayers"]) <= set(after["pouredLayers"]) <= after_types.keys():
        raise LcedaCliError(f"{check['board']} PCB 覆铜重建后丢失已填充的铜层或层 ID 无效")


@dataclass(frozen=True)
class PageMetaOrigin:
    schematic: str
    page: str
    ticket: int
    client: str
    line_index: int


def _page_meta_origins(lines: list[bytes]) -> dict[tuple[str, str], PageMetaOrigin]:
    """Read the first META event used by EDA to number each schematic page."""
    doc = {}
    origins = {}
    for i, line in enumerate(lines):
        header, _, _ = line.partition(b"||")
        if b'"DOCHEAD"' not in header and b'"META"' not in header:
            continue
        parsed = parse_v3_log_line(line.decode("utf-8-sig"))
        if not parsed:
            continue
        outer, value = parsed
        if outer.get("type") == "DOCHEAD":
            doc = value if isinstance(value, dict) else {}
            continue
        if (doc.get("docType") != "SCH_PAGE" or outer.get("type") != "META"
            or outer.get("id") != "META" or not isinstance(value, dict)):
            continue
        schematic, page = value.get("schematic"), doc.get("uuid")
        ticket = outer.get("ticket")
        client = outer.get("client", doc.get("client"))
        if not (schematic and page and type(ticket) is int and isinstance(client, str) and client):
            continue
        key = (schematic, page)
        if key not in origins or ticket < origins[key].ticket:
            origins[key] = PageMetaOrigin(schematic, page, ticket, client, i)
    return origins


def capture_tied_page_meta_origins(schematic_files):
    """Only equal-ticket page creation events depend on the original writer."""
    by_file = {path: _page_meta_origins(path.read_bytes().splitlines(keepends=True))
               for path in schematic_files}
    pages = {}
    for origins in by_file.values():
        for origin in origins.values():
            pages.setdefault((origin.schematic, origin.ticket), set()).add(origin.page)
    return {path: {key: origin for key, origin in origins.items()
                   if len(pages[origin.schematic, origin.ticket]) > 1}
            for path, origins in by_file.items()
            if any(len(pages[o.schematic, o.ticket]) > 1 for o in origins.values())}


def restore_tied_page_meta_origins(captured, project_dir: Path) -> list[dict[str, Any]]:
    """Preserve the original META author after native save rewrites DOCHEAD.

    V4.1.126 breaks creation-ticket ties with the author's client ID. An explicit
    record-level client preserves that tie-break without altering the new
    document writer, META ticket, components, PCB, or any netlist check.
    """
    changes = []
    for path, expected in captured.items():
        lines = path.read_bytes().splitlines(keepends=True)
        actual = _page_meta_origins(lines)
        pending = []
        for key, old in expected.items():
            current = actual.get(key)
            if current is None or current.ticket != old.ticket:
                raise LcedaCliError(f"原理图页创建记录已变化：{path.name} / {old.page}")
            if current.client == old.client:
                continue
            idx = current.line_index
            header, sep, record = lines[idx].partition(b"||")
            outer = json.loads(header)
            outer["client"] = old.client
            lines[idx] = json.dumps(outer, ensure_ascii=False, separators=(",", ":")).encode("utf-8") + sep + record
            pending.append({"file": path.relative_to(project_dir).as_posix(), "page": old.page,
                            "ticket": old.ticket, "saved_client": current.client, "original_client": old.client})
        if pending:
            temp = None
            try:
                with NamedTemporaryFile(dir=path.parent, prefix=".jlc-meta-", delete=False) as stream:
                    temp = Path(stream.name)
                    stream.write(b"".join(lines))
                temp.replace(path)
            finally:
                if temp is not None:
                    temp.unlink(missing_ok=True)
            changes.extend(pending)
    return changes


def expected_validation_files(project_dir: Path) -> list[str]:
    suffixes = {".esch2", ".epcb2", ".epan2", ".ecfg"}
    return sorted(path.relative_to(project_dir).as_posix() for path in project_dir.rglob("*")
                  if path.is_file() and path.suffix.lower() in suffixes)


def format_validation_summary(reports, expected):
    actual = sorted(row["file"] for row in reports)
    return {"ok": bool(actual) and actual == sorted(expected)
            and all(row["ok"] and row["errors"] == 0 for row in reports),
            "expected_files": expected, "validated_files": actual}


def _merge_page_netlists(pages: list[dict[str, str]], *, components=(), boundaries=None) -> dict[str, list[str]]:
    """Merge pages of one schematic. Qualify ambiguous names across independent schematics."""
    refs_by_schematic = {}
    for component in components:
        if component.get("designator"):
            refs_by_schematic.setdefault(component["schematicName"], set()).add(component["designator"])
    separate = len(refs_by_schematic) > 1
    by_net = {}
    for page in pages:
        schematic = page.get("schematicName", "")
        nets = parse_protel2_netlist(page["protel"] or "") or parse_jlceda_json_netlist(page["jlc"] or "")
        for net, endpoints in nets.items():
            if separate:
                refs = refs_by_schematic.get(schematic, ())
                endpoints = [ep for ep in endpoints if ep.rpartition(".")[0] in refs]
                if not endpoints:
                    continue
            by_net.setdefault(net, {}).setdefault(schematic, set()).update(endpoints)
    result = {}
    for net, owners in by_net.items():
        if len(owners) > 1 and separate:
            if boundaries is not None:
                boundaries[net] = {name: sorted(endpoints) for name, endpoints in owners.items()}
            for name, endpoints in owners.items():
                key = f"{name}::{net}"
                if key in by_net or key in result:
                    raise LcedaCliError(f"同名网络隔离标识与原始网名冲突：{key}")
                result[key] = sorted(endpoints)
        else:
            result[net] = sorted(set().union(*owners.values()))
    return result


def parse_protel2_netlist(raw_protel: str) -> dict[str, list[str]]:
    """解析 `sch_Netlist.getNetlist('Protel2')` 标准按网络分组文本网表为 `{net_name: ['C1.1', 'U1.3']}`.

    Protel Netlist 2.0 网络块格式为:
    (
    VIN_24V
    C1-1
    U1-5
    )
    """
    nets: dict[str, list[str]] = {}
    in_net_block = False
    block_lines: list[str] = []
    for raw_line in raw_protel.splitlines():
        line = raw_line.strip()
        if line == "(":
            in_net_block = True
            block_lines = []
            continue
        if line == ")" and in_net_block:
            in_net_block = False
            if len(block_lines) >= 2:
                net_name = block_lines[0]
                endpoints: list[str] = []
                for pin_ref in block_lines[1:]:
                    # Protel2 may append the symbol pin name and electrical type.
                    reference = pin_ref.split(maxsplit=1)[0]
                    if "-" in reference:
                        des, pin = reference.rsplit("-", 1)
                        endpoints.append(f"{des}.{pin}")
                    else:
                        endpoints.append(reference)
                if net_name:
                    nets[net_name] = sorted(set(nets.get(net_name, ())).union(endpoints))
            continue
        if in_net_block and line:
            block_lines.append(line)
    return nets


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


def _distinct_page_erc(items):
    """Keep the maximum multiplicity across page calls for identical native findings."""
    counts = {}
    for item in items:
        if not isinstance(item, dict):
            yield item
            continue
        page = item.get("pageName")
        primitives = item.get("primitives")
        if not (page and item.get("schematicName") and item.get("rule") and item.get("type")
                and isinstance(primitives, list) and primitives and all(
                    isinstance(p, dict) and p.get("sheet") and p.get("primitiveId") for p in primitives)):
            yield item
            continue
        key = json.dumps({k: v for k, v in item.items() if k != "pageName"}, sort_keys=True)
        calls = counts.setdefault(key, {})
        previous = max(calls.values(), default=0)
        calls[page] = calls.get(page, 0) + 1
        if calls[page] > previous:
            yield item


def _summarize_drc(
    sch_items: list[dict[str, Any]],
    pcb_items: list[dict[str, Any]],
    pcb_ratline_count: int = 0,
    ratlines_by_board: dict[str, int] | None = None,
) -> DrcSnapshot:
    sch_items = list(_distinct_page_erc(sch_items))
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
        pcb_ratline_count=pcb_ratline_count,
        pcb_ratlines_by_board=ratlines_by_board or {},
        sch_warnings=warns,
    )


def open_inspected(bridge, project, *, headless, require_new=False):
    """Transfer ownership only after inspection. Never retry or close a borrowed editor."""
    for attempt in range(2):
        sid, created = bridge.open_project_session(project, headless=headless)
        if (require_new or attempt) and not created:
            raise ValueError("保存后的工程被其他会话占用，无法完成独立回读")
        try:
            return sid, created, bridge.inspect_full_project(sid)
        except BaseException as exc:
            if created and bridge.close_session(sid, destroy=True) is not True:
                raise LcedaCliError("无法关闭未就绪的工程会话，请在客户端检查后重试") from exc
            if not (created and headless and attempt == 0 and isinstance(exc, LcedaCliError)
                    and "当前会话未加载任何工程" in str(exc)):
                raise
