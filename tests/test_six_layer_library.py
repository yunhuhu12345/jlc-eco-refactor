"""Offline checks for caching library lookups without caching write authorization."""

import unittest
from unittest.mock import Mock

from jlc_eco_refactor.cli_bridge import (
    CURATED_BASIC_CAPACITOR_IDS,
    CURATED_BASIC_RESISTOR_IDS,
    LCSC_SYS_LIB_UUID,
    LcedaCliBridge,
    LcedaCliError,
)


def part(lcsc_id: str, *, library: str = LCSC_SYS_LIB_UUID) -> dict:
    return {
        "name": lcsc_id,
        "libraryUuid": library,
        "otherProperty": {
            "Supplier Part": lcsc_id,
            "Supplier Footprint": "0603",
            "JLCPCB Part Class": "Basic Part",
        },
    }


class SixLayerLibraryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.bridge = LcedaCliBridge(executable="fake-lceda-pro")
        self.bridge.get_devices_by_lcsc_ids = Mock(return_value=[part("C14663")])
        self.bridge.invoke_js = Mock(return_value=[part("C15849")])
        self.bridge.run_cli_json = Mock()

    def search(self, session: str, keyword: str, kind: str = "capacitor") -> list[dict]:
        return self.bridge.search_basic_library_candidates(session, keyword, "0603", kind)

    def test_category_and_keyword_cache_are_session_scoped(self) -> None:
        self.assertEqual(self.search("session1", "decouple"), [part("C14663"), part("C15849")])
        self.search("session1", "decouple")
        self.search("session1", "100nF")
        self.bridge.get_devices_by_lcsc_ids.assert_called_once_with("session1", list(CURATED_BASIC_CAPACITOR_IDS))
        self.assertEqual(self.bridge.invoke_js.call_count, 2)
        self.search("session1", "10k", "resistor")
        self.bridge.get_devices_by_lcsc_ids.assert_called_with("session1", list(CURATED_BASIC_RESISTOR_IDS))
        self.search("session2", "decouple")
        self.bridge.get_devices_by_lcsc_ids.assert_called_with("session2", list(CURATED_BASIC_CAPACITOR_IDS))
        self.bridge.close_session("session1")
        self.search("session2", "decouple")
        self.assertEqual(self.bridge.get_devices_by_lcsc_ids.call_count, 3)
        self.search("session1", "decouple")
        self.assertEqual(self.bridge.get_devices_by_lcsc_ids.call_count, 4)
        self.assertEqual(self.bridge.invoke_js.call_count, 5)

    def test_confirmed_empty_keyword_is_cached_but_catalog_can_recover(self) -> None:
        self.bridge.get_devices_by_lcsc_ids.side_effect = [[], [part("C14663")]]
        self.bridge.invoke_js.return_value = []
        self.assertEqual(self.search("session", "100nF"), [])
        self.assertEqual(self.search("session", "100nF"), [part("C14663")])
        self.assertEqual(self.bridge.library_request_counts["keyword_remote_requests"], 1)

    def test_failed_search_is_retried_and_raw_pool_is_session_scoped(self) -> None:
        self.bridge.invoke_js.side_effect = [LcedaCliError("timeout"), [], []]
        def lookup(session):
            return self.bridge.search_basic_library_candidates(
                session, "100nF 0603", "0603", "capacitor", normalized_value="100nF")
        with self.assertRaises(LcedaCliError):
            lookup("s1")
        self.assertEqual(lookup("s1"), [part("C14663")])
        self.assertEqual(lookup("s1"), [part("C14663")])
        lookup("s2")
        self.assertEqual(self.bridge.library_request_counts["keyword_remote_requests"], 3)
        self.assertEqual(self.bridge.library_request_counts["candidate_pool_hits"], 1)

    def test_write_refresh_deduplicates_requests_and_ignores_cached_rows(self) -> None:
        self.search("session", "100nF")
        self.bridge.get_devices_by_lcsc_ids.return_value = [part("C14663")]
        refreshed = self.bridge.refresh_planned_library_devices("session", ["c14663", "C14663"])
        self.assertEqual(refreshed, {"C14663": part("C14663")})
        self.bridge.get_devices_by_lcsc_ids.assert_called_with("session", ["C14663"])
        self.assertEqual(self.bridge.get_devices_by_lcsc_ids.call_count, 2)

    def test_write_refresh_rejects_missing_duplicate_and_unofficial_rows(self) -> None:
        for rows in ([], [part("C14663")] * 2, [part("C14663", library="custom")], [part("C15849")]):
            with self.subTest(rows=rows):
                self.bridge.get_devices_by_lcsc_ids.return_value = rows
                with self.assertRaises(LcedaCliError):
                    self.bridge.refresh_planned_library_devices("session", ["C14663"])
