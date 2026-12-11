import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from jlc_eco_refactor.cli_bridge import (
    capture_tied_page_meta_origins,
    restore_tied_page_meta_origins,
)


def page(uuid, schematic, client, ticket, *, meta_client=None):
    header = {"type": "META", "ticket": ticket, "id": "META"}
    if meta_client is not None:
        header["client"] = meta_client
    records = [
        ({"type": "DOCHEAD", "ticket": 40}, {"docType": "SCH_PAGE", "uuid": uuid, "client": client}),
        (header, {"schematic": schematic, "title": uuid}),
        ({"type": "COMPONENT", "ticket": 39, "id": "C5"}, {"x": 260, "y": 480}),
    ]
    return "".join(json.dumps(a) + "||" + json.dumps(b) + "|\r\n" for a, b in records).encode()


class PageOrderTests(unittest.TestCase):
    def test_restore_record_author_on_equal_creation_ticket(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            power, control = root / "Power.esch2", root / "Control.esch2"
            power.write_bytes(page("power", "S", "anchor", 2))
            control.write_bytes(page("control", "S", "anchor", 2))
            original = capture_tied_page_meta_origins([power, control])
            saved = page("control", "S", "a-new-writer", 2)
            control.write_bytes(saved)
            changes = restore_tied_page_meta_origins(original, root)
            self.assertEqual([c["file"] for c in changes], ["Control.esch2"])
            self.assertEqual(changes[0]["original_client"], "anchor")
            repaired = control.read_bytes().splitlines()
            before = saved.splitlines()
            self.assertEqual(repaired[0], before[0])
            self.assertEqual(repaired[2], before[2])
            before_outer, before_content = before[1].split(b"||")
            after_outer, after_content = repaired[1].split(b"||")
            self.assertEqual(after_content, before_content)
            self.assertEqual(json.loads(after_outer), {**json.loads(before_outer), "client": "anchor"})
            self.assertEqual(restore_tied_page_meta_origins(original, root), [])

    def test_independent_schematics_and_distinct_tickets_are_untouched(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            pages = [root / f"{idx}.esch2" for idx in range(3)]
            for path, schematic, ticket in zip(pages, ("S1", "S1", "S2"), (2, 3, 2)):
                path.write_bytes(page(path.stem, schematic, "initial", ticket))
            self.assertEqual(capture_tied_page_meta_origins(pages), {})

    def test_preserve_preexisting_explicit_record_author(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            pages = [root / "a.esch2", root / "b.esch2"]
            pages[0].write_bytes(page("a", "S", "first-save", 1, meta_client="original"))
            pages[1].write_bytes(page("b", "S", "first-save", 1))
            anchors = capture_tied_page_meta_origins(pages)
            pages[0].write_bytes(page("a", "S", "second-save", 1))
            corrections = restore_tied_page_meta_origins(anchors, root)
            self.assertEqual(corrections[0]["original_client"], "original")
