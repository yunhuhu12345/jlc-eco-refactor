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
{"type":"COMPONENT","id":"e_deleted","ticket":8}||""|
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

    def test_load_project_and_snapshot_rollback(self) -> None:
        # 在项目同盘(D盘)下创建临时测试区，不写 C 盘
        base_tmp = Path("D:/jlc-eco-refactor/.jlc_backups/unit_test_tmp")
        base_tmp.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=base_tmp) as tmp_str:
            tmp_root = Path(tmp_str)
            proj_dir = tmp_root / "demo_board"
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
