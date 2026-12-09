"""自动构建 3 个 100% 原创、版权纯净的 `.eprj3` 标准验收测试工程 (`build_demo_projects.py`).

生成的工程直接存入 `D:/jlc-eco-refactor/examples/`（并在生成后自动清理客户端默认工作区中的临时副本，不占 C 盘空间）：
1. `case1_multirail_costdown`：含 24V / 5V / 3.3V 三供电轨、未显式标注耐压的扩展库阻容控制板；
2. `case2_dcdc_chip_swap`：含 `MP1470` (SOT-23-6, Vref=0.8V) 12V->3.3V 降压电源板，用于验证平替国产 `MT2492` (`C89358`, SOT-23-6, Vref=0.6V) 时主芯片+外围反馈分压电阻联动重算；
3. `case3_guardrail_intercept`：含 24V 高压轨 0402 大容量电容 `22uF`（无同封装高耐压基础库）及 SOT-23-6 芯片（配合异封装 SOIC-8 `MP1584EN` `C454188` 替换请求），验证安全护栏拦截与零破坏保护。
"""

from __future__ import annotations

from pathlib import Path
import shutil
import sys

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from jlc_eco_refactor.cli_bridge import LcedaCliBridge  # noqa: E402

JS_BUILDER = r"""
const { projectName, description, parts, pinNets } = __CLI__.args;
const sleep = ms => new Promise(r => eda.sys_Timer.setTimeoutTimer('slp_' + Math.random(), ms, r));

// 创建带时间戳的临时物理名以避免旧缓存冲突，导出时重命名为标准目录名
const tempProjName = projectName + '-tmp-' + Date.now();
const projectId = await eda.dmt_Project.createProject(
  tempProjName,
  tempProjName,
  undefined,
  undefined,
  description,
  undefined,
  EDMT_ProjectFileFormat.EPRJ3
);
if (!projectId) throw new Error('创建工程失败: ' + projectName);
await eda.dmt_Project.waitForReady();
await eda.dmt_Project.openProject(projectId);

// 半离线模式 openProject 后默认 Board1 异步初始化，轮询等待其出现，切勿重复 createBoard
let proj = null;
let board = null;
for (let i = 0; i < 20; i++) {
  await eda.dmt_Project.waitForReady();
  proj = await eda.dmt_Project.getCurrentProjectInfo();
  board = (proj?.data || []).find(d => d.itemType === 'Board' && d.schematic?.page?.length);
  if (board) break;
  await sleep(250);
}
if (!board) {
  await eda.dmt_Board.createBoard();
  await sleep(500);
  await eda.dmt_Project.waitForReady();
  proj = await eda.dmt_Project.getCurrentProjectInfo();
  board = (proj?.data || []).find(d => d.itemType === 'Board' && d.schematic?.page?.length);
}
const sch = board.schematic;
const page = sch.page[0];
const pcb = board.pcb;

// 批量查询所需立创 C 编号器件
const lcscList = [...new Set(parts.map(p => p.lcsc))];
const devItems = await eda.lib_Device.getByLcscIds(lcscList);
const devByLcsc = {};
for (const d of (devItems || [])) {
  const sp = d.otherProperty?.['Supplier Part'];
  if (sp) devByLcsc[sp.toUpperCase()] = d;
}

const primByDes = {};
for (const p of parts) {
  const dev = devByLcsc[p.lcsc.toUpperCase()];
  if (!dev) throw new Error('未在立创系统库找到器件: ' + p.lcsc);
  const addRes = await eda.sch_SourcePrimitiveComponent.add({
    projectId,
    schematicName: sch.name,
    pageName: page.name,
    libraryUuid: dev.libraryUuid,
    name: dev.name,
    x: p.x,
    y: p.y,
    designator: p.designator
  });
  if (!addRes || !addRes.ok) {
    throw new Error('放置器件失败 ' + p.designator + ': ' + JSON.stringify(addRes));
  }
  primByDes[p.designator] = addRes.value.primitiveId;
}

// 读取各器件引脚精确坐标并为每个指定引脚拉出带网络名的标准引出导线（保证电气连接清晰且零重叠）
for (const [des, netMap] of Object.entries(pinNets)) {
  const primitiveId = primByDes[des];
  if (!primitiveId) continue;
  const geomRes = await eda.sch_SourcePin.getGeometry({
    projectId,
    schematicName: sch.name,
    pageName: page.name,
    primitiveId
  });
  if (!geomRes || !geomRes.ok) continue;
  const pins = geomRes.value || [];

  for (const pin of pins) {
    const keyNum = String(pin.pinNumber ?? pin.number ?? '');
    const keyName = String(pin.pinName ?? pin.name ?? '');
    const targetNet = netMap[keyNum] || netMap[keyName];
    if (targetNet === '__NC__') {
      await eda.sch_SourcePin.setNoConnect({
        projectId,
        schematicName: sch.name,
        pageName: page.name,
        primitiveId,
        pinNumber: keyNum,
        noConnect: true
      });
      continue;
    }
    if (!targetNet) continue;

    const px = Number(pin.x);
    const py = Number(pin.y);
    const side = String(pin.side || 'right').toLowerCase();
    let ex = px + 40;
    let ey = py;
    if (side.includes('left')) { ex = px - 40; ey = py; }
    else if (side.includes('top') || side.includes('up')) { ex = px; ey = py + 40; }
    else if (side.includes('bottom') || side.includes('down')) { ex = px; ey = py - 40; }

    const wRes = await eda.sch_SourcePrimitiveWire.add({
      projectId,
      schematicName: sch.name,
      pageName: page.name,
      line: [[px, py], [ex, ey]],
      net: targetNet
    });
    if (!wRes || !wRes.ok) {
      throw new Error('创建引出导线失败 ' + des + '.' + keyNum + ': ' + JSON.stringify(wRes));
    }
  }
}

await eda.sch_SourceDocument.waitForPersistReady({ projectId });

// 打开原理图与 PCB 同步导入封装并保存落盘
const sTab = await eda.dmt_EditorControl.openDocument(page.uuid);
if (sTab) await eda.dmt_EditorControl.waitForDocumentReady(sTab);
await eda.sch_Document.waitForAllDocsConsistent({ timeoutMs: 25000 });
await eda.sch_Document.save();

if (pcb && pcb.uuid) {
  const pTab = await eda.dmt_EditorControl.openDocument(pcb.uuid);
  if (pTab) await eda.dmt_EditorControl.waitForDocumentReady(pTab);
  await eda.pcb_Document.importChanges(undefined, true);
  await eda.pcb_Document.save();
}

await eda.sch_SourceDocument.waitForPersistReady({ projectId });

return {
  projectId,
  projectName,
  tempProjName,
  workspaceRoot: proj.teamUuid
};
"""


DEMO_SPECS = [
    {
        "projectName": "case1_multirail_costdown",
        "description": "正常场景1：含24V/5V/3.3V三供电轨且未显式标耐压的扩展库阻容控制板（基础库安全降本验证）",
        "parts": [
            {"designator": "C1", "lcsc": "C466768", "x": 200, "y": 500},   # 100nF 0603 Extended Part (挂 24V 高压轨)
            {"designator": "C2", "lcsc": "C466768", "x": 450, "y": 500},   # 100nF 0603 Extended Part (挂 5V VBUS 轨)
            {"designator": "C3", "lcsc": "C3015156", "x": 700, "y": 500},  # 1uF 0603 Extended Part (挂 3.3V 逻辑轨)
            {"designator": "R1", "lcsc": "C2073738", "x": 200, "y": 280},  # 10k 0603 Extended Part (挂 3.3V 上拉)
            {"designator": "R2", "lcsc": "C2904521", "x": 450, "y": 280},  # 4.7k 0603 Extended Part (挂 I2C 3.3V 上拉)
        ],
        "pinNets": {
            "C1": {"1": "VIN_24V", "2": "GND"},
            "C2": {"1": "VBUS_5V", "2": "GND"},
            "C3": {"1": "VCC_3V3", "2": "GND"},
            "R1": {"1": "VCC_3V3", "2": "MCU_NRST"},
            "R2": {"1": "VCC_3V3", "2": "I2C_SDA"},
        },
    },
    {
        "projectName": "case2_dcdc_chip_swap",
        "description": "正常场景2：MP1470 (SOT-23-6, Vref=0.8V) 12V转3.3V降压电源板（平替国产 MT2492 Vref=0.6V 联动重算分压验证）",
        "parts": [
            {"designator": "U1", "lcsc": "C558426", "x": 420, "y": 460},   # TPMP1470GJ-Z (SOT-23-6, Vref=0.8V)
            {"designator": "R1", "lcsc": "C325735", "x": 720, "y": 540},   # 33k 0603 Extended Part (上分压 VOUT_3V3 -> FB)
            {"designator": "R2", "lcsc": "C2073738", "x": 720, "y": 340},  # 10k 0603 Extended Part (下分压 FB -> GND)
            {"designator": "C1", "lcsc": "C466768", "x": 160, "y": 460},   # 100nF 0603 Extended Part (12V 输入高频去耦)
            {"designator": "C2", "lcsc": "C3015156", "x": 920, "y": 460},  # 1uF 0603 Extended Part (3.3V 输出滤波)
        ],
        "pinNets": {
            "U1": {
                "1": "SW_BST",
                "2": "GND",
                "3": "DCDC_FB",
                "4": "VIN_12V",
                "5": "VIN_12V",
                "6": "DCDC_SW",
            },
            "R1": {"1": "VOUT_3V3", "2": "DCDC_FB"},
            "R2": {"1": "DCDC_FB", "2": "GND"},
            "C1": {"1": "VIN_12V", "2": "GND"},
            "C2": {"1": "VOUT_3V3", "2": "GND"},
        },
    },
    {
        "projectName": "case3_guardrail_intercept",
        "description": "异常场景3：24V高压轨 0402 22uF 无合规基础库耐压拦截 + 异封装(SOT-23-6 vs SOIC-8)替换安全护栏验证",
        "parts": [
            {"designator": "C1", "lcsc": "C907955", "x": 240, "y": 460},   # 22uF 0402 2.5V Extended Part (误挂于 24V 高压轨！)
            {"designator": "U1", "lcsc": "C558426", "x": 540, "y": 460},   # SOT-23-6 稳压芯片 (将请求异封装替换为 SOIC-8 MP1584EN C454188)
            {"designator": "R1", "lcsc": "C2073738", "x": 820, "y": 460},  # 10k 0603 Extended Part (可正常替换项，验证部分拦截部分放行)
        ],
        "pinNets": {
            "C1": {"1": "VIN_24V", "2": "GND"},
            "U1": {
                "1": "__NC__",
                "2": "GND",
                "3": "FB_NODE",
                "4": "VIN_24V",
                "5": "VIN_24V",
                "6": "SW_NODE",
            },
            "R1": {"1": "VCC_3V3", "2": "GND"},
        },
    },
]


def main() -> int:
    bridge = LcedaCliBridge()
    bridge.doctor()
    bridge.ensure_half_offline_mode()

    sessions = bridge.list_sessions()
    alive = [s for s in sessions if s.get("status") == "alive"]
    created_temp_sess = False
    if alive:
        session_id = str(alive[0]["sessionId"])
    else:
        res = bridge.run_cli_json(["open", "--headless", "true"])
        session_id = str((res.get("value") or {}).get("sessionId"))
        created_temp_sess = True

    examples_dir = REPO_ROOT / "examples"
    examples_dir.mkdir(parents=True, exist_ok=True)

    created_temp_names: list[str] = ["case1_multirail_costdown"]
    try:
        for spec in DEMO_SPECS:
            name = spec["projectName"]
            print(f"[build] 正在构建原创 .eprj3 测试工程: {name} ...")
            out = bridge.invoke_js(session_id, JS_BUILDER, call_args=spec, timeout_ms=120000)
            ws_root = Path(str(out["workspaceRoot"]))
            tmp_name = str(out["tempProjName"])
            created_temp_names.append(tmp_name)
            src_dir = ws_root / tmp_name
            dst_dir = examples_dir / name
            if dst_dir.exists():
                shutil.rmtree(dst_dir)
            shutil.copytree(src_dir, dst_dir)

            # 将 .eprj3 索引文件重命名并修正内部 name 字段为规范工程名
            old_manifest = dst_dir / f"{tmp_name}.eprj3"
            new_manifest = dst_dir / f"{name}.eprj3"
            if old_manifest.exists():
                import json

                m_data = json.loads(old_manifest.read_text(encoding="utf-8"))
                m_data["name"] = name
                old_manifest.unlink()
                new_manifest.write_text(json.dumps(m_data, ensure_ascii=False, indent=2), encoding="utf-8")

            # 校验拷贝到 D 盘 examples 下的 .eprj3 源文件完整性
            fmt = bridge.validate_eprj3_sources(dst_dir)
            print(f"  -> 已落盘至 {dst_dir.as_posix()} (校验 {len(fmt)} 个源文件 0 Error)")

        # 清理客户端默认工作区（C盘 Documents）中刚生成的临时副本，释放 C 盘空间
        cleanup_js = """
const names = new Set(__CLI__.args.names);
const allUuids = await eda.dmt_Project.getAllProjectsUuid();
const removed = [];
for (const u of (allUuids || [])) {
  const info = await eda.dmt_Project.getProjectInfo(u);
  if (info && names.has(info.friendlyName)) {
    try {
      await eda.dmt_Project.deleteProject(u);
      removed.push(info.friendlyName);
    } catch (e) {}
  }
}
return removed;
"""
        bridge.invoke_js(
            session_id,
            cleanup_js,
            call_args={"names": created_temp_names},
        )
        for t_name in created_temp_names:
            c_copy = Path("C:/Users/Lenovo/Documents/LCEDA-Pro/projects") / t_name
            if c_copy.exists():
                shutil.rmtree(c_copy, ignore_errors=True)

        print("[done] 3 个原创 .eprj3 测试工程构建并校验完毕！")
        return 0
    finally:
        if created_temp_sess:
            bridge.close_session(session_id, destroy=True)


if __name__ == "__main__":
    raise SystemExit(main())
