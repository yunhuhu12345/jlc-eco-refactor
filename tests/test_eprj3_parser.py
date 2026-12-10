"""单元测试：验证 .eprj3 V3 日志流最终一致性折叠解析与事务快照回滚."""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

from jlc_eco_refactor.eprj3_parser import (
    ProjectSnapshot,
    build_llm_topology_digest,
    load_eprj3_project,
    merge_cli_topology_into_model,
    parse_v3_log_stream,
    saved_copper_geometry,
)


SAMPLE_ESCH2 = """\
{"type":"DOCHEAD","ticket":1}||{"docType":"SCH_PAGE","uuid":"page001"}|
{"type":"COMPONENT","id":"e1","ticket":2}||{"designator":"C1"}|
{"type":"ATTR","id":"a1","ticket":3}||{"parentId":"e1","key":"Designator","value":"C1"}|
{"type":"ATTR","id":"a2","ticket":4}||{"parentId":"e1","key":"Value","value":"100nF"}|
{"type":"ATTR","id":"a2","ticket":9}||{"parentId":"e1","key":"Value","value":"1uF"}|
{"type":"ATTR","id":"a3","ticket":5}||{"parentId":"e1","key":"Supplier Part","value":"C56174830"}|
{"type":"ATTR","id":"a4","ticket":6}||{"parentId":"e1","key":"JLCPCB Part Class","value":"Extended Part"}|
{"type":"COMPONENT","id":"e_deleted","ticket":7}||{"designator":"R99"}|
{"type":"COMPONENT","id":"e_deleted","ticket":8}|||
"""


class TestEprj3Parser(unittest.TestCase):
    def test_v3_eventual_consistency_and_deletion(self) -> None:
        docs = parse_v3_log_stream(SAMPLE_ESCH2)
        self.assertEqual(len(docs), 1)
        doc = docs[0]
        self.assertEqual(doc.doc_type, "SCH_PAGE")
        # e_deleted 已被 ticket=8 的空串墓碑删除
        self.assertNotIn(("COMPONENT", "e_deleted"), doc.records)
        # a2 属性应保留 ticket=9 的最新值 "1uF"
        self.assertEqual(doc.records[("ATTR", "a2")][1]["value"], "1uF")

    def test_marks_join_across_pages_without_becoming_bom_items(self) -> None:
        base = Path(".jlc_backups/unit_test_tmp").resolve()
        base.mkdir(parents=True, exist_ok=True)

        def source(page: str, designator: str, flag_name: str) -> str:
            records = [
                ("DOCHEAD", "", {"docType": "SYMBOL", "uuid": "port-symbol"}),
                ("META", "META", {"docType": 19}),
                ("DOCHEAD", "", {"docType": "SCH_PAGE", "uuid": page}),
                ("COMPONENT", "shared-id", {"designator": designator}),
                ("COMPONENT", "legacy-mark", {"x": 25, "y": 30}),
                ("ATTR", "legacy-name", {"parentId": "legacy-mark", "key": "Name", "value": "GND"}),
                ("COMPONENT", "flag", {"x": 50, "y": 30}),
                ("ATTR", "flag-name", {"parentId": "flag", "key": "Global Net Name", "value": flag_name}),
                ("COMPONENT", "port", {"x": 50, "y": 40}),
                ("ATTR", "port-type", {"parentId": "port", "key": "Symbol", "value": "port-symbol"}),
                ("ATTR", "port-name", {"parentId": "port", "key": "Name", "value": "SYS_3V3"}),
                ("LINE", "line-1", {"lineGroup": "wire-1", "startX": 10, "startY": 30,
                                    "endX": 50, "endY": 30}),
                ("LINE", "line-2", {"lineGroup": "wire-2", "startX": 10, "startY": 40,
                                    "endX": 50, "endY": 40}),
            ]
            return "".join(
                f'{json.dumps(dict(type=t, id=i, ticket=j))}||{json.dumps(fields)}|\n'
                for j, (t, i, fields) in enumerate(records, 1)
            )

        with tempfile.TemporaryDirectory(dir=base) as tmp:
            project = Path(tmp)
            sch = project / "sch/Schematic1"
            sch.mkdir(parents=True)
            (project / "board.eprj3").write_text("{}", encoding="utf-8")
            (sch / "Power.esch2").write_text(source("Power", "C1", "GND"), encoding="utf-8")
            (sch / "Control.esch2").write_text(source("Control", "C2", "GND"), encoding="utf-8")
            model = load_eprj3_project(project)

        items = [
            {"schematicName": "Schematic1", "pageName": page, "primitiveId": "shared-id",
             "designator": ref, "pinCoords": [{"pin": "1", "x": 10, "y": 30},
                                               {"pin": "2", "x": 10, "y": 40}]}
            for page, ref in [("Power", "C1"), ("Control", "C2")]
        ]
        merge_cli_topology_into_model(model, items)
        self.assertEqual({c.designator: c.page_name for c in model.components},
                         {"C1": "Power", "C2": "Control"})
        self.assertEqual(model.nets, {"GND": ["C1.1", "C2.1"], "SYS_3V3": ["C1.2", "C2.2"]})
        merge_cli_topology_into_model(model, items, {"AGND": ["C2.1"]})
        self.assertEqual(model.nets["GND"], ["C1.1"])
        self.assertEqual(model.nets["AGND"], ["C2.1"])

    def test_saved_copper_geometry_detects_changes_but_ignores_generated_fill_ids(self):
        base = Path(".jlc_backups/unit_test_tmp").resolve()
        base.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=base) as tmp:
            path = Path(tmp) / "main.epcb2"
            def write(fill_id, x):
                path.write_text(
                    '{"type":"DOCHEAD","ticket":1}||{"docType":"PCB","uuid":"board"}|\n'
                    + '{"type":"POURED","ticket":2,"id":"region-fill"}||'
                    + json.dumps({"pourFill":[{"id":fill_id,"path":[0,x]}]}) + "|\n",
                    encoding="utf-8",
                )
            write("generated-a", 1)
            first = saved_copper_geometry([path])
            write("generated-b", 1)
            self.assertEqual(saved_copper_geometry([path]), first)
            write("generated-b", 2)
            self.assertNotEqual(saved_copper_geometry([path]), first)

    def test_load_project_and_snapshot_rollback(self) -> None:
        # 在项目同盘(D盘)下创建临时测试区，不写 C 盘
        base_tmp = Path(__file__).resolve().parents[1] / ".jlc_backups/unit_test_tmp"
        base_tmp.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=base_tmp) as tmp_str:
            tmp_root = Path(tmp_str)
            proj_dir = tmp_root / "项目 Demo Board"
            (proj_dir / "sch" / "Schematic1").mkdir(parents=True)
            manifest = {"name": "demo_board", "format": "folder"}
            (proj_dir / "demo_board.eprj3").write_text(json.dumps(manifest), encoding="utf-8")
            esch_path = proj_dir / "sch" / "Schematic1" / "P1.esch2"
            esch_path.write_text(SAMPLE_ESCH2, encoding="utf-8")

            model = load_eprj3_project(proj_dir)
            self.assertEqual(model.project_name, "demo_board")
            self.assertEqual(len(model.components), 1)
            self.assertEqual(model.components[0].designator, "C1")
            self.assertEqual(model.components[0].value, "1uF")
            self.assertEqual(model.components[0].part_class, "Extended Part")

            merge_cli_topology_into_model(
                model,
                cli_components=[],
                netlist_connections={"VIN_24V": ["C1.1", "U1.VIN"], "GND": ["C1.2", "U1.GND"]},
            )
            digest = build_llm_topology_digest(model)
            self.assertEqual(digest["components"][0]["pins"]["1"], "VIN_24V")
            self.assertEqual(digest["components"][0]["rated_v"], "UNSPECIFIED")

            # 验证快照创建、破坏后回滚 100% SHA-256 字节级复原
            snap = ProjectSnapshot(proj_dir, backup_root=tmp_root / "snaps")
            snap.create()
            esch_path.write_text("CORRUPTED_DATA", encoding="utf-8")
            self.assertNotEqual(snap.compute_tree_digest(), snap.before_digest)

            ok = snap.rollback()
            self.assertTrue(ok)
            self.assertEqual(esch_path.read_text(encoding="utf-8"), SAMPLE_ESCH2)
            snap.cleanup()


if __name__ == "__main__":
    unittest.main()
