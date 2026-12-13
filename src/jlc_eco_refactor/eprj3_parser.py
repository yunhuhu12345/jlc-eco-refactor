"""`.eprj3` V3 日志文档解析器、轻量拓扑摘要生成器与同盘原子快照回滚护栏.

核心职责：
1. 解析 `.eprj3` 工程索引及 `.esch2` / `.epcb2` 的 `<outer_json>||<inner_json>|` V3 最终一致性日志流；
2. 结合 V3 源记录或 CLI 网表数据，提炼低 Token 消耗的结构化电路拓扑摘要供多模型推理；
3. 在工程同磁盘分区创建原子备份快照（绝不占用 C 盘临时目录），异常或 DRC 恶化时一键无损回滚。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
import hashlib
import json
from pathlib import Path
import re
import shutil
from uuid import uuid4
from typing import Any


@dataclass
class LogDocument:
    """单个 DOCHEAD 引导的逻辑文档段（如 SCH_PAGE, DEVICE, SYMBOL, FOOTPRINT, PCB）."""

    doc_type: str
    doc_uuid: str
    header: dict[str, Any]
    # key: (record_type, record_id) -> (ticket, payload_dict)
    records: dict[tuple[str, str], tuple[int, dict[str, Any]]] = field(default_factory=dict)


@dataclass
class ComponentNode:
    """工程中的单个元器件语义节点."""

    primitive_id: str
    designator: str
    schematic_name: str
    page_name: str
    value: str = ""
    device_name: str = ""
    supplier_part: str = ""  # 立创 C 编号 (如 C14663)
    part_class: str = ""  # "Basic Part" 或 "Extended Part"
    footprint: str = ""  # 供应商封装 (如 0603, SOT-23-6)
    voltage_rating: str = ""  # 已标注额定电压 (可能为空，正是拓扑推理要补全的核心盲区)
    tolerance: str = ""
    manufacturer_part: str = ""
    unique_id: str = ""
    pin_nets: dict[str, str] = field(default_factory=dict)  # pin_number/name -> net_name
    raw_properties: dict[str, str] = field(default_factory=dict)
    pin_names: dict[str, str] = field(default_factory=dict)


@dataclass
class Eprj3ProjectModel:
    """解析后的 `.eprj3` 工程内存模型."""

    project_dir: Path
    manifest_path: Path
    project_name: str
    manifest: dict[str, Any]
    schematic_files: list[Path] = field(default_factory=list)
    pcb_files: list[Path] = field(default_factory=list)
    components: list[ComponentNode] = field(default_factory=list)
    nets: dict[str, list[str]] = field(default_factory=dict)  # net_name -> ["C1.1", "U1.VIN", ...]
    # (schematic_name, page_name) -> {(x, y): net_name}
    page_coord_nets: dict[tuple[str, str], dict[tuple[int, int], str]] = field(default_factory=dict)


def parse_v3_log_line(line: str) -> tuple[dict[str, Any], Any] | None:
    """解析单行 V3 格式记录: `{"type":...}||{"key":...}|` 或墓碑删除记录 `{"type":...}|||` / `{"type":...}||""|`."""
    stripped = line.strip()
    if not stripped or "||" not in stripped:
        return None
    outer_raw, inner_raw = stripped.split("||", 1)
    if inner_raw.endswith("|"):
        inner_raw = inner_raw[:-1]
    try:
        outer = json.loads(outer_raw)
    except json.JSONDecodeError:
        return None
    inner_raw_stripped = inner_raw.strip()
    if inner_raw_stripped in ("", '""', "null"):
        inner = None
    else:
        try:
            inner = json.loads(inner_raw_stripped)
        except json.JSONDecodeError:
            # BLOB 等二进制/非 JSON 字符串载荷直接保留原文，不影响图元字典折叠
            inner = inner_raw_stripped
    return outer, inner


def parse_v3_log_stream(text: str) -> list[LogDocument]:
    """将完整的 `.esch2` / `.epcb2` 文本按最终一致性规则（同 type+id 取最大 ticket）折叠还原."""
    documents: list[LogDocument] = []
    current_doc: LogDocument | None = None
    deleted_current_doc = False

    for raw_line in text.splitlines():
        parsed = parse_v3_log_line(raw_line)
        if parsed is None:
            continue
        outer, inner = parsed
        rec_type = str(outer.get("type", ""))
        ticket = int(outer.get("ticket", 0))

        if rec_type in ("DOCHEAD", "DOCTYPE"):
            payload = inner if isinstance(inner, dict) else {}
            doc_type = str(payload.get("docType") or payload.get("type") or "UNKNOWN")
            doc_uuid = str(payload.get("uuid") or payload.get("docUuid") or outer.get("id") or "")
            current_doc = LogDocument(doc_type=doc_type, doc_uuid=doc_uuid, header=payload)
            tickets = {}
            documents.append(current_doc)
            deleted_current_doc = False
            continue

        if current_doc is None or deleted_current_doc:
            continue

        if rec_type == "DELETE_DOC":
            documents.pop()
            deleted_current_doc = True
            continue

        rec_id = str(outer.get("id", rec_type))
        key = (rec_type, rec_id)
        if key in tickets and (tickets[key] > ticket or (tickets[key] == ticket and key not in current_doc.records)):
            continue
        tickets[key] = ticket

        if inner is None or inner == "":
            current_doc.records.pop(key, None)
        elif isinstance(inner, dict):
            current_doc.records[key] = (ticket, inner)

    return documents


def resolve_eprj3_dir(path_input: str | Path) -> tuple[Path, Path]:
    """给定 `.eprj3` 文件夹路径或 `.eprj3` 索引文件路径，返回 `(project_dir, manifest_path)`."""
    p = Path(path_input).resolve()
    if p.is_file() and p.suffix.lower() == ".eprj3":
        return p.parent, p
    if p.is_dir():
        manifests = sorted(p.glob("*.eprj3"))
        if not manifests:
            raise FileNotFoundError(f"目录 {p} 下未找到 .eprj3 工程索引文件")
        return p, manifests[0]
    raise FileNotFoundError(f"无效的 .eprj3 工程路径: {p}")


def load_eprj3_project(path_input: str | Path) -> Eprj3ProjectModel:
    """加载 `.eprj3` 目录结构并从磁盘 `.esch2` 日志流提取基础图元与属性."""
    project_dir, manifest_path = resolve_eprj3_dir(path_input)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    project_name = str(manifest.get("name") or project_dir.name)

    sch_files = sorted((project_dir / "sch").rglob("*.esch2")) if (project_dir / "sch").exists() else []
    pcb_files = sorted((project_dir / "pcb").rglob("*.epcb2")) if (project_dir / "pcb").exists() else []

    model = Eprj3ProjectModel(
        project_dir=project_dir,
        manifest_path=manifest_path,
        project_name=project_name,
        manifest=manifest,
        schematic_files=sch_files,
        pcb_files=pcb_files,
    )

    # 提取磁盘 .esch2 中的器件与属性作为离线基线（在线会话可进一步叠加 CLI 网表）
    for sch_file in sch_files:
        schematic_name = sch_file.parent.name
        page_name = sch_file.stem
        docs = parse_v3_log_stream(sch_file.read_text(encoding="utf-8"))
        # Symbol META stores the actual type of EDA's COMPONENT-backed net markers.
        symbol_types = {
            doc.doc_uuid: doc.records.get(("META", "META"), (0, {}))[1].get("docType")
            for doc in docs if doc.doc_type == "SYMBOL"
        }
        for doc in docs:
            if doc.doc_type != "SCH_PAGE":
                continue
            _extract_components_from_sch_page(doc, schematic_name, page_name, model, symbol_types)

    return model


def _extract_components_from_sch_page(
    doc: LogDocument,
    schematic_name: str,
    page_name: str,
    model: Eprj3ProjectModel,
    symbol_types: dict[str, Any],
) -> None:
    """从单个折叠后的 SCH_PAGE 文档段提取 COMPONENT 及其关联 ATTR."""
    comp_payloads: dict[str, dict[str, Any]] = {}
    attrs_by_parent: dict[str, dict[str, str]] = {}
    lines_by_group: dict[str, list[tuple[tuple[int, int], tuple[int, int]]]] = {}

    for (rec_type, rec_id), (_ticket, payload) in doc.records.items():
        if rec_type in {"COMPONENT", "NET_FLAG", "NET_PORT"}:
            # 过滤图框等非电气绘图符号
            comp_type = payload.get("compType") or payload.get("symbolType") or rec_type
            if comp_type in (20, "DRAWING"):
                continue
            comp_payloads[rec_id] = {**payload, "component_type": comp_type}
        elif rec_type == "LINE":
            grp = str(payload.get("lineGroup") or "")
            sx, sy = payload.get("startX"), payload.get("startY")
            ex, ey = payload.get("endX"), payload.get("endY")
            if grp and sx is not None and sy is not None and ex is not None and ey is not None:
                p1 = (round(float(sx)), round(float(sy)))
                p2 = (round(float(ex)), round(float(ey)))
                lines_by_group.setdefault(grp, []).append((p1, p2))
        elif rec_type == "ATTR":
            parent_id = str(
                payload.get("parentId")
                or payload.get("ownerId")
                or payload.get("compId")
                or payload.get("targetId")
                or ""
            )
            attr_key = str(payload.get("key") or payload.get("name") or "")
            attr_val = str(payload.get("value") if payload.get("value") is not None else "")
            if parent_id and attr_key:
                attrs_by_parent.setdefault(parent_id, {})[attr_key] = attr_val

    # 构建图页导线端点连通图 -> 网络名称映射（支持单端悬空命名网络与多段折线连通）
    parent_uf: dict[tuple[int, int], tuple[int, int]] = {}

    def _find(pt: tuple[int, int]) -> tuple[int, int]:
        while parent_uf.setdefault(pt, pt) != pt:
            parent_uf[pt] = parent_uf[parent_uf[pt]]
            pt = parent_uf[pt]
        return pt

    def _union(a: tuple[int, int], b: tuple[int, int]) -> None:
        ra, rb = _find(a), _find(b)
        if ra != rb:
            parent_uf[rb] = ra

    group_net_name: dict[str, str] = {}
    for grp_id, segs in lines_by_group.items():
        net_val = (attrs_by_parent.get(grp_id) or {}).get("NET", "").strip()
        if net_val:
            group_net_name[grp_id] = net_val
        for p1, p2 in segs:
            _union(p1, p2)

    names_by_root: dict[tuple[int, int], set[str]] = {}
    for grp_id, segs in lines_by_group.items():
        net_val = group_net_name.get(grp_id)
        if net_val:
            names_by_root.setdefault(_find(segs[0][0]), set()).add(net_val)

    for comp_id, payload in comp_payloads.items():
        attrs = payload.get("attrs")
        props = {str(k): str(v) for k, v in attrs.items() if v is not None} if isinstance(attrs, dict) else {}
        props.update(attrs_by_parent.get(comp_id, {}))
        component_type = payload["component_type"]
        symbol_type = symbol_types.get(props.get("Symbol", ""))
        is_flag = component_type in (18, "NET_FLAG", "netflag") or symbol_type == 18
        is_port = component_type in (19, "NET_PORT", "netport") or symbol_type == 19
        global_name = props.get("Global Net Name")
        if is_flag or is_port or global_name:
            name = (global_name or props.get("Name") or payload.get("net") or "").strip()
            x, y = payload.get("x"), payload.get("y")
            if name and x is not None and y is not None:
                # These symbols' single connection pin is at their placement anchor.
                pt = (round(float(x)), round(float(y)))
                names_by_root.setdefault(_find(pt), set()).add(name)
            continue

        designator = (
            props.get("Designator")
            or str(payload.get("designator") or "")
            or ""
        ).strip()
        # 跳过 A4 图框等无位号或 Drawing 符号
        if not designator or "Drawing-Symbol" in props.get("Device", ""):
            continue

        node = ComponentNode(
            primitive_id=comp_id,
            designator=designator,
            schematic_name=schematic_name,
            page_name=page_name,
            value=props.get("Value", ""),
            device_name=props.get("DeviceName") or props.get("Manufacturer Part") or props.get("LCSC Part Name", ""),
            supplier_part=props.get("Supplier Part", ""),
            part_class=props.get("JLCPCB Part Class", ""),
            footprint=props.get("Supplier Footprint") or props.get("FootprintName", ""),
            voltage_rating=props.get("Voltage Rating", ""),
            tolerance=props.get("Tolerance", ""),
            manufacturer_part=props.get("Manufacturer Part", ""),
            unique_id=props.get("Unique ID", ""),
            raw_properties=props,
        )
        model.components.append(node)

    model.page_coord_nets[(schematic_name, page_name)] = {
        pt: next(iter(names)) for pt in parent_uf
        if len(names := names_by_root.get(_find(pt), set())) == 1
    }


def merge_cli_topology_into_model(
    model: Eprj3ProjectModel,
    cli_components: list[dict[str, Any]],
    netlist_connections: dict[str, list[str]] | None = None,
) -> Eprj3ProjectModel:
    """将通过 `lceda-pro` Source API 与 Netlist API 获取的精确图元属性和引脚网络合并入模型."""
    by_key: dict[tuple[str, str, str], ComponentNode] = {
        (c.schematic_name, c.page_name, c.primitive_id): c for c in model.components
    }
    by_page_designator = {
        (c.schematic_name, c.page_name, c.designator): c for c in model.components
    }
    reported_pins: dict[str, dict[str, set[str]]] = {}
    for net, endpoints in (netlist_connections or {}).items():
        for endpoint in endpoints:
            designator, separator, pin = endpoint.rpartition(".")
            if separator:
                reported_pins.setdefault(designator, {}).setdefault(pin, set()).add(net)

    for item in cli_components:
        sch_name = str(item.get("schematicName") or "Schematic1")
        page_name = str(item.get("pageName") or "P1")
        prim_id = str(item.get("primitiveId") or "")
        props: dict[str, str] = {
            str(k): str(v) for k, v in (item.get("properties") or {}).items() if v is not None
        }
        designator = str(item.get("designator") or props.get("Designator") or "").strip()
        if not designator:
            continue

        target = by_key.get((sch_name, page_name, prim_id)) or by_page_designator.get(
            (sch_name, page_name, designator)
        )
        if target is None:
            target = ComponentNode(
                primitive_id=prim_id,
                designator=designator,
                schematic_name=sch_name,
                page_name=page_name,
            )
            model.components.append(target)

        target.primitive_id = prim_id or target.primitive_id
        target.value = props.get("Value", target.value)
        target.device_name = (
            props.get("Manufacturer Part")
            or props.get("LCSC Part Name")
            or props.get("DeviceName")
            or target.device_name
        )
        target.supplier_part = props.get("Supplier Part", target.supplier_part)
        target.part_class = props.get("JLCPCB Part Class", target.part_class)
        target.footprint = (
            props.get("Supplier Footprint")
            or props.get("FootprintName")
            or _infer_standard_smd_footprint(props)
            or target.footprint
        )
        target.voltage_rating = (
            props.get("Voltage Rating")
            or props.get("Voltage Rated")
            or target.voltage_rating
        )
        target.tolerance = props.get("Tolerance", target.tolerance)
        target.manufacturer_part = props.get("Manufacturer Part", target.manufacturer_part)
        target.unique_id = props.get("Unique ID", target.unique_id)
        target.raw_properties.update(props)
        if isinstance(item.get("pinNets"), dict):
            target.pin_nets.update({str(k): str(v) for k, v in item["pinNets"].items() if v})
        if isinstance(item.get("pinCoords"), list):
            coord_map = model.page_coord_nets.get((sch_name, page_name)) or {}
            for pc in item["pinCoords"]:
                if not isinstance(pc, dict):
                    continue
                pin_id = str(pc.get("pin") or "").strip()
                pin_name = str(pc.get("name") or "").strip()
                if pin_id and pin_name:
                    target.pin_names[pin_id] = pin_name
                if pin_id and pc.get("x") is not None and pc.get("y") is not None:
                    pt = (round(pc["x"]), round(pc["y"]))
                    net_at_pt = coord_map.get(pt)
                    if net_at_pt:
                        target.pin_nets.setdefault(pin_id, net_at_pt)

    merged: dict[str, set[str]] = {}
    for designator, pins in reported_pins.items():
        for pin, nets in pins.items():
            if len(nets) == 1:
                merged.setdefault(next(iter(nets)), set()).add(f"{designator}.{pin}")

    for comp in model.components:
        prefix = f"{comp.designator}."
        for pin, nets in reported_pins.get(comp.designator, {}).items():
            if len(nets) == 1:
                comp.pin_nets[pin] = next(iter(nets))
            else:
                comp.pin_nets.pop(pin, None)
        for pin, net in comp.pin_nets.items():
            merged.setdefault(net, set()).add(prefix + pin)
    model.nets = {net: sorted(endpoints) for net, endpoints in merged.items()}

    return model


def _infer_standard_smd_footprint(props: dict[str, str]) -> str:
    """从 3D Model Title 或器件描述中提取 0402/0603/0805/1206 等标准封装名."""
    haystack = " ".join(
        [
            props.get("3D Model Title", ""),
            props.get("FootprintName", ""),
            props.get("LCSC Part Name", ""),
        ]
    )
    m = re.search(r"(?:^|[^0-9])(0201|0402|0603|0805|1206|1210|2512)(?:[^0-9]|$)", haystack)
    return m.group(1) if m else ""


def saved_copper_geometry(files: list[Path], *, include_rebuilt: bool = True) -> dict[Path, str]:
    """Fingerprint authored copper and optionally native fill results and library lands."""
    geometry = {"LAYER", "LAYER_PHYS", "LINE", "ARC", "VIA", "POUR", "FILL", "POLY", "REGION"}
    if include_rebuilt:
        geometry.update(("POURED", "PAD"))
    result = {}
    for path in files:
        docs = [d for d in parse_v3_log_stream(path.read_text(encoding="utf-8")) if d.doc_type == "PCB"]
        if not docs:
            raise ValueError(f"缺少 PCB 文档：{path.name}")
        records = []
        for doc in docs:
            for (kind, identifier), (_, value) in doc.records.items():
                if kind not in geometry:
                    continue
                if kind == "POURED":
                    value = {**value, "pourFill": sorted(
                        json.dumps({k: v for k, v in shape.items() if k != "id"}, sort_keys=True)
                        for shape in value["pourFill"]
                    )}
                # Keep layer and pour ownership, which are encoded in the ID.
                identity = identifier if kind in {"LAYER", "LAYER_PHYS", "POUR", "POURED"} else ""
                records.append(json.dumps([doc.doc_uuid, kind, identity, value], sort_keys=True))
        result[path] = hashlib.sha256("\n".join(sorted(records)).encode("utf-8")).hexdigest()
    return result


def saved_teardrops(files):
    rows = []
    for path in files:
        for doc in parse_v3_log_stream(path.read_text(encoding="utf-8")):
            for (kind, _), (_, value) in doc.records.items():
                if doc.doc_type == "PCB" and kind == "TEARDROP":
                    rows.append({"board": path.stem, "geometry": value})
    return rows


def _saved_pads(files):
    for path in files:
        docs = [d for d in parse_v3_log_stream(path.read_text(encoding="utf-8")) if d.doc_type == "PCB"]
        if not docs:
            raise ValueError(f"缺少 PCB 文档：{path.name}")
        for doc in docs:
            refs = {item["parentId"]: item["value"] for (kind, _), (_, item) in doc.records.items()
                    if kind == "ATTR" and item.get("key") == "Designator"}
            for (kind, uid), (_, item) in doc.records.items():
                if kind == "PAD_NET":
                    _, parent, pin, pad = json.loads(uid)
                    yield path, doc.doc_uuid, refs.get(parent), pin, item["padNet"], parent + pad


def saved_pad_nets(files, designators):
    """Read saved PCB pad connectivity, independent of regenerated primitive IDs."""
    result = {}
    for path, board, ref, pin, net, _ in _saved_pads(files):
        if ref in designators:
            result.setdefault((path, board, ref, pin), []).append(net)
    return {key: sorted(nets) for key, nets in result.items()}


def saved_pad_identities(files):
    """Locate uniquely identified PCB pads for logical No Connection comparison."""
    by_pin = {}
    for _, board, ref, pin, net, pad_id in _saved_pads(files):
        if ref and pin and net:
            by_pin.setdefault((board, ref, pin), []).append((pad_id, net))
    return {(board, pads[0][0]): (ref, pin, pads[0][1])
            for (board, ref, pin), pads in by_pin.items() if len(pads) == 1}


def build_llm_topology_digest(model: Eprj3ProjectModel) -> dict[str, Any]:
    """生成喂给多厂商大模型的极简结构化拓扑摘要（控制 Token 开销，适配小上下文国产模型）."""
    comp_items = []
    for c in sorted(model.components, key=lambda x: x.designator):
        comp_items.append(
            {
                "designator": c.designator,
                "value": c.value,
                "part": c.manufacturer_part or c.device_name,
                "lcsc": c.supplier_part,
                "class": c.part_class or "Unknown",
                "pkg": c.footprint,
                "rated_v": c.voltage_rating or "UNSPECIFIED",
                "tol": c.tolerance or "UNSPECIFIED",
                "pins": c.pin_nets,
            }
        )
    return {
        "project": model.project_name,
        "nets": model.nets,
        "components": comp_items,
    }


LARGE_BOARD_COMPONENT_THRESHOLD = 30
_POWER_DEVICE = re.compile(
    r"regulator|low.dropout|\bldo\b|\bdc[-/ ]?dc\b|step[- ]?(?:down|up)|\bbuck\b|\bboost\b|"
    r"power[- ]?(?:switch|mux|monitor|management)|load[- ]?switch|voltage[- ]?(?:supervisor|monitor|detector)|"
    r"ideal diode|稳压|降压|升压|电源开关|电源分配开关|电源监控|电压监测|电压检测|理想二极管", re.I,
)
_POWER_SIGNAL = re.compile(
    r"(?:^|[^A-Z0-9])(?:[APD]?GND|VSS\d*|V(?:DD|CC|IN|OUT|BUS|BAT|SYS|DDA)[A-Z0-9]*|PVIN|"
    r"PWR(?:_IN)?|(?:\d{1,2}V\d?|\d{1,2}\.\dV)|FB\d*|VFB|FEEDBACK|NRST|NRESET|"
    r"RESETN?|CHIP_?PU|EN\d*|ENABLE|XTAL(?:IN|OUT)?)(?:$|[^A-Z0-9])", re.I,
)
_INPUT_SUPPLY = re.compile(r"^(?:VIN|PVIN|IN|V(?:BUS|BAT)|VDD|VCC)\d*$")
_EXTERNAL_SUPPLY_NAME = re.compile(
    r"(?:^|[_+\-])(?:VIN|VBUS|VBAT|PWR_IN)(?:[_-](?:RAW|BUS|AUX|EXT|\d+V\d?))?$", re.I,
)
_PASSIVE_REF = re.compile(r"[CR]\d+[A-Z]?", re.I)
_REQUIRED_REF = re.compile(r"(?:L|D|Q|X|Y|J|P|CN)\d+[A-Z]?", re.I)
_CONNECTOR_REF = re.compile(r"(?:J|P|CN)\d+[A-Z]?", re.I)
_GROUND_NAMES = {"GND", "AGND", "PGND", "DGND", "VSS", "0V"}


def prune_llm_topology_digest(
    model: Eprj3ProjectModel, digest: dict[str, Any], *,
    rail_limits=None, target_designators=(), sensitive_designators=(),
) -> dict[str, Any]:
    """Project a large board onto the model's task. The full digest is left intact."""
    if len(digest["components"]) <= LARGE_BOARD_COMPONENT_THRESHOLD:
        return digest

    rails = rail_limits or {}
    targets = {ref.upper() for ref in target_designators}
    sensitive = {ref.upper() for ref in sensitive_designators}
    # A ref may span several schematic units. Keep every instance in the
    # target neighbourhood and project each unit's pin names separately.
    identity = {(c.schematic_name, c.page_name, c.primitive_id, c.designator): c for c in model.components}
    pins = {}
    for c in identity.values():
        pins.setdefault(c.designator, set()).update(set(c.pin_nets.values()) - {""})
    key_nets = {net for net in digest["nets"] if _POWER_SIGNAL.search(net)} | set(rails)
    input_nets = {net for net in key_nets if _EXTERNAL_SUPPLY_NAME.search(net)}
    required, full_pins = set(), set()
    for comp in model.components:
        ref = comp.designator
        names = {pin: re.sub(r"[^A-Z0-9]", "", name.upper()) for pin, name in comp.pin_names.items()}
        pin_labels = set(names.values())
        core = ref.upper() in targets or ref.upper() in sensitive
        if _PASSIVE_REF.fullmatch(ref) and comp.part_class != "Basic Part":
            core = True
        description = " ".join(str(comp.raw_properties.get(key, "")) for key in
                               ("LCSC Part Name", "Description", "Function", "Topology", "Type", "Category"))
        is_ic = bool(re.fullmatch(r"(?:U|IC)\d+[A-Z]?", ref, re.I))
        regulator = is_ic and (_POWER_DEVICE.search(description) or (
            any(_INPUT_SUPPLY.fullmatch(name) for name in pin_labels)
            and bool(pin_labels & {"FB", "VFB", "SW", "LX", "VOUT", "BST"})
        ))
        if core or regulator or _REQUIRED_REF.fullmatch(ref):
            required.add(ref)
        if core or regulator or (_REQUIRED_REF.fullmatch(ref) and not _CONNECTOR_REF.fullmatch(ref)):
            full_pins.add(ref)
        for number, net in comp.pin_nets.items():
            label = names.get(number, "")
            if net and _POWER_SIGNAL.fullmatch(label):
                key_nets.add(net)
            if regulator and net and _INPUT_SUPPLY.fullmatch(label):
                input_nets.add(net)

    for ref in full_pins:
        key_nets.update(pins[ref])
    target_nets = {net for ref, connections in pins.items() if ref.upper() in targets for net in connections}
    if target_nets:
        required.update(ref for ref, connections in pins.items() if connections & target_nets)
    for ref, connections in pins.items():
        if not connections & key_nets:
            continue
        if _PASSIVE_REF.fullmatch(ref):
            required.add(ref)
            full_pins.add(ref)
        elif re.fullmatch(r"(?:U|IC)\d+[A-Z]?", ref, re.I) and any(
            net in key_nets and net.upper() not in _GROUND_NAMES for net in connections
        ):
            required.add(ref)

    kept_nets = key_nets | {net for ref in full_pins for net in pins[ref]}
    from collections import defaultdict, deque
    by_ref = defaultdict(deque)
    for key in identity:
        by_ref[key[-1]].append(key)
    components = []
    omitted_pins = 0
    for source in digest["components"]:
        ref = source["designator"]
        if ref not in required:
            continue
        key = by_ref[ref].popleft()
        retained = {pin: net for pin, net in source["pins"].items() if net in kept_nets}
        omitted = len(source["pins"]) - len(retained)
        item = {key: value for key, value in source.items() if value not in ("", "UNSPECIFIED")}
        item["pins"] = retained
        if omitted:
            item["omitted_pin_count"] = omitted
        omitted_pins += omitted
        if re.fullmatch(r"(?:U|IC)\d+[A-Z]?", ref, re.I):
            names = {pin: name for pin, name in identity[key].pin_names.items()
                     if pin in retained and name != pin and
                     (ref in full_pins or _POWER_SIGNAL.search(name))}
            if names:
                item["pin_names"] = names
        components.append(item)

    nets = {net: [ep for ep in endpoints if ep.rpartition(".")[0] in required]
            for net, endpoints in digest["nets"].items() if net in kept_nets}
    projected = {**digest, "components": components, "nets": nets}
    shared_fields = ("part", "pkg", "rated_v", "tol")
    by_sku = {}
    for component in components:
        sku = component.get("lcsc")
        if sku and component.get("class") == "Basic Part" and _PASSIVE_REF.fullmatch(component["designator"]):
            by_sku.setdefault(sku, []).append(component)
    shared = {}
    for sku, matches in by_sku.items():
        specs = {field: matches[0][field] for field in shared_fields if field in matches[0]}
        if len(matches) > 1 and specs and all(
            {field: item[field] for field in shared_fields if field in item} == specs for item in matches[1:]
        ):
            shared[sku] = specs
            for item in matches:
                for field in specs:
                    item.pop(field)
    if shared:
        projected["shared_basic_passive_specs"] = shared
    if rails:
        projected["declared_rail_limits_v"] = dict(rails)
    external = sorted(net for net in input_nets - rails.keys() if any(
        _CONNECTOR_REF.fullmatch(ep.rpartition(".")[0]) for ep in digest["nets"].get(net, ())
    ) or _EXTERNAL_SUPPLY_NAME.search(net))
    if external:
        projected["external_supply_without_declared_limit"] = external

    def byte_count(payload):
        return len(json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    full_bytes, pruned_bytes = byte_count(digest), byte_count(projected)
    projected["subgraph_pruning"] = {
        "full_component_count": len(digest["components"]), "pruned_component_count": len(components),
        "full_net_count": len(digest["nets"]), "pruned_net_count": len(nets),
        "full_digest_bytes": full_bytes, "pruned_digest_bytes": pruned_bytes,
        "digest_reduction_pct": round(100 * (1 - pruned_bytes / full_bytes), 2),
        "omitted_basic_passive_count": sum(
            c.part_class == "Basic Part" and bool(_PASSIVE_REF.fullmatch(c.designator))
            and c.designator not in required for c in model.components
        ),
        "omitted_signal_net_count": len(digest["nets"]) - len(nets),
        "omitted_pin_count": omitted_pins,
    }
    return projected


def native_manifest_migration(original: bytes, current: bytes) -> bool:
    """Allow the editor's lossless conversion of a legacy CONFIG log to settings."""
    if original == current:
        return False
    try:
        before, after = json.loads(original), json.loads(current)
        legacy = before.pop("config", None)
        if not isinstance(legacy, str) or not isinstance(after.get("config"), dict):
            return False
        configs = [doc for doc in parse_v3_log_stream(legacy) if doc.doc_type == "CONFIG"]
        if len(configs) != 1:
            return False
        settings = {}
        default_sheet = before.get("default_sheet") or ""
        for (kind, _), (_, item) in configs[0].records.items():
            if kind == "META":
                default_sheet = item.get("defaultSheet") or default_sheet
            elif kind not in settings:
                settings[kind] = {"dataType": kind, "data": item}
            else:
                return False
        before["config"] = {"defaultSheet": default_sheet, "settings": settings}
        before["default_sheet"] = default_sheet
        return before == after
    except (TypeError, ValueError, AttributeError):
        return False


class ProjectSnapshot:
    """`.eprj3` 同盘原子备份与一键回滚事务护栏（默认存于工程同盘 `.jlc_backups`，不占 C 盘）."""

    def __init__(self, project_dir: str | Path, backup_root: str | Path | None = None) -> None:
        self.project_dir, self.manifest_path = resolve_eprj3_dir(project_dir)
        if backup_root is not None:
            self.backup_root = Path(backup_root).resolve()
        else:
            # 默认放在目标工程同级 `.jlc_backups` 下，保证同磁盘分区高速备份，绝不写 C 盘临时目录
            self.backup_root = self.project_dir.parent / ".jlc_backups"
        self.snapshot_dir: Path | None = None
        self.before_digest: str = ""

    def compute_tree_digest(self, target_dir: Path | None = None, *, legacy_manifest: bytes | None = None) -> str:
        """计算工程目录下所有源码文件的 SHA-256 聚合指纹，用于验证回滚前后 100% 字节级一致."""
        root = target_dir or self.project_dir
        hasher = hashlib.sha256()
        for file_path in sorted(p for p in root.rglob("*") if p.is_file()):
            rel = file_path.relative_to(root).as_posix()
            hasher.update(rel.encode("utf-8"))
            hasher.update(b"\0")
            data = file_path.read_bytes()
            if legacy_manifest is not None and file_path == self.manifest_path and native_manifest_migration(legacy_manifest, data):
                data = legacy_manifest
            hasher.update(data)
            hasher.update(b"\0")
        return hasher.hexdigest()

    def create(self) -> Path:
        """创建完整目录快照."""
        self.backup_root.mkdir(parents=True, exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        self.before_digest = self.compute_tree_digest(self.project_dir)
        dest = self.backup_root / f"{self.project_dir.name}_{ts}_{uuid4().hex[:8]}"
        try:
            shutil.copytree(self.project_dir, dest)
            if self.compute_tree_digest(dest) != self.before_digest:
                raise RuntimeError("创建快照期间工程内容发生变化，请保存后重试")
        except (OSError, RuntimeError):
            shutil.rmtree(dest, ignore_errors=True)
            raise
        self.snapshot_dir = dest
        return dest

    def rollback(self) -> bool:
        """将 `.eprj3` 工程目录原子回滚至快照状态，并校验 SHA-256 指纹一致性."""
        if self.snapshot_dir is None or not self.snapshot_dir.exists():
            raise RuntimeError("尚未创建有效快照，无法执行回滚")
        if self.compute_tree_digest(self.snapshot_dir) != self.before_digest:
            raise RuntimeError("快照校验失败，原工程保留，未执行替换")
        if self.compute_tree_digest(self.project_dir) == self.before_digest:
            # A failed API call can leave the project byte-identical while the
            # editor still holds handles to its directory.
            return True
        # Both renames use a staging area beside the project. Keep the verified
        # backup until the caller has confirmed that recovery succeeded.
        staging = self.project_dir.parent / f".jlc_restore_{uuid4().hex}"
        staging.mkdir()
        restored = staging / "restored"
        displaced = staging / "displaced"
        try:
            shutil.copytree(self.snapshot_dir, restored)
            if self.compute_tree_digest(restored) != self.before_digest:
                raise RuntimeError("回滚副本校验失败")
            if self.project_dir.exists():
                try:
                    self.project_dir.rename(displaced)
                except PermissionError as exc:
                    if getattr(exc, "winerror", None) not in (5, 32):
                        raise
                    # The Windows editor can retain a directory handle even
                    # when it has released the individual source files.
                    shutil.copytree(self.project_dir, displaced)
                    wanted = {p.relative_to(restored) for p in restored.rglob("*") if p.is_file()}
                    current = {p.relative_to(displaced) for p in displaced.rglob("*") if p.is_file()}
                    for relative in sorted(wanted):
                        target = self.project_dir / relative
                        target.parent.mkdir(parents=True, exist_ok=True)
                        source = restored / relative
                        if not target.is_file() or source.read_bytes() != target.read_bytes():
                            source.replace(target)
                    for relative in sorted(current - wanted):
                        (self.project_dir / relative).unlink()
                    if self.compute_tree_digest(self.project_dir) != self.before_digest:
                        return False
                    shutil.rmtree(displaced)
                    return True
            try:
                restored.rename(self.project_dir)
            except OSError:
                if displaced.exists():
                    displaced.rename(self.project_dir)
                raise
            if displaced.exists():
                shutil.rmtree(displaced)
            return self.compute_tree_digest(self.project_dir) == self.before_digest
        finally:
            # If both renames failed, preserve the original bytes in displaced.
            if not displaced.exists():
                shutil.rmtree(staging, ignore_errors=True)

    def cleanup(self) -> None:
        """确认重构与 DRC 校验通过后，可按需清理临时快照释放磁盘."""
        if self.snapshot_dir and self.snapshot_dir.exists():
            shutil.rmtree(self.snapshot_dir, ignore_errors=True)
