"""编号定位、同名藏品区分、科研用途回执与发表核销的回归测试。

运行：backend/.venv/bin/python -m unittest discover -s backend/tests
"""
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

DB_DIR = tempfile.mkdtemp(prefix="workbench-tests-")
os.environ["WORKBENCH_DB"] = str(Path(DB_DIR) / "workbench.sqlite3")

from app.services import cross_module, publication  # noqa: E402
from app.services import research_receipt as receipts  # noqa: E402
from app.services.artifact_register import ArtifactRegisterService  # noqa: E402
from app.services.digitize_project import DigitizeProjectService  # noqa: E402
from app.services.research_pub import ResearchPubService  # noqa: E402
from app.store import store  # noqa: E402


class IsolatedDataTest(unittest.TestCase):
    """每个用例在独立数据库上运行，避免一个用例的回执被另一个用例误用。"""

    def setUp(self):
        self.db_dir = tempfile.mkdtemp(prefix="workbench-case-")
        os.environ["WORKBENCH_DB"] = str(Path(self.db_dir) / "workbench.sqlite3")
        store.__init__()
        self.artifacts = ArtifactRegisterService()
        self.projects = DigitizeProjectService()
        self.research = ResearchPubService()


class ResearchChainTest(IsolatedDataTest):

    def test_project_registered_by_artifact_code_resolves_archive_and_research(self):
        self.projects.create_entry(
            {"关联藏品": "ARTI-0001 青铜鼎", "采集方式": "三维扫描", "分辨率": "0.1mm"}
        )
        chain = cross_module.digitization_research_chain("ARTI-0001")
        self.assertGreaterEqual(chain["digitize_count"], 1)
        coded_chains = [
            item for item in chain["chains"]
            if item["digitize"]["关联藏品"] == "ARTI-0001 青铜鼎"
        ]
        self.assertEqual(len(coded_chains), 1)
        item = coded_chains[0]
        self.assertEqual(item["artifact"]["藏品编号"], "ARTI-0001")
        self.assertEqual(item["attribution"]["matched_by"], "藏品编号")
        self.assertTrue(item["has_research"])
        self.assertEqual([r["id"] for r in item["research"]], [1])

    def test_same_named_artifact_does_not_borrow_research(self):
        other = self.artifacts.create_entry(
            {"藏品编号": "ARTI-9007", "藏品名称": "青铜鼎", "年代": "商代",
             "收藏单位": "另一机构（归属更正）"}
        )[0]
        new_project_id = self.projects.create_entry(
            {"关联藏品": "ARTI-9007 青铜鼎", "采集方式": "三维扫描", "分辨率": "0.1mm"}
        )[0]["id"]
        chain = cross_module.digitization_research_chain("ARTI-9007")
        item = next(
            c for c in chain["chains"]
            if c["digitize"]["id"] == new_project_id
        )
        self.assertEqual(item["artifact"]["藏品编号"], "ARTI-9007")
        self.assertFalse(item["has_research"], "不能借用同名 ARTI-0001 的学术成果")

    def test_name_only_reference_is_ambiguous_when_names_duplicate(self):
        self.artifacts.create_entry(
            {"藏品编号": "ARTI-9007", "藏品名称": "青铜鼎", "年代": "商代",
             "收藏单位": "另一机构"}
        )
        new_project_id = self.projects.create_entry(
            {"关联藏品": "青铜鼎", "采集方式": "摄影", "分辨率": "600dpi"}
        )[0]["id"]
        chain = cross_module.digitization_research_chain("ARTI-0001")
        ambiguous = [
            item for item in chain["chains"]
            if item["digitize"]["id"] == new_project_id
        ]
        self.assertTrue(ambiguous)
        self.assertTrue(all(item["attribution"]["ambiguous"] for item in ambiguous))
        self.assertTrue(all(item["artifact"] is None for item in ambiguous))
        self.assertIn("同名", "".join(chain["warnings"]))


class ResearchReceiptTest(IsolatedDataTest):

    def _registered(self, title: str, reference: str):
        entry, missing = self.research.create_entry({
            "成果标题": title, "研究领域": "青铜器", "作者": "张编辑",
            "关联文物": reference, "发表刊物": "文物保护与考古科学 2026年第4期",
        })
        self.assertFalse(missing)
        self.research.run_action(entry["id"], "登记成果")
        return entry

    def test_project_only_material_cannot_publish_until_attribution_and_eligibility(self):
        receipt, _ = receipts.create_receipt(
            {"项目号": "DIGI-0001", "领用人": "外部编辑",
             "出刊材料": "文物保护与考古科学 2026年第4期"}
        )
        self.assertEqual(receipt["status"], receipts.STATUS_PENDING)
        entry = self._registered("定稿材料", "DIGI-0001")

        result = self.research.run_action_details(entry["id"], "确认发表")
        self.assertFalse(result.ok)
        self.assertIn("待核对", result.message)

        verified, message = receipts.verify_receipt(receipt["id"], {"藏品编号": "ARTI-0001"})
        self.assertIsNotNone(verified)
        self.assertEqual(verified["status"], receipts.STATUS_READY)

        result = self.research.run_action_details(entry["id"], "确认发表")
        self.assertTrue(result.ok)
        consumed = receipts.get_receipt(receipt["id"])
        self.assertEqual(consumed["status"], receipts.STATUS_CONSUMED)
        self.assertEqual(consumed["成果"], entry["id"])

    def test_missing_attribution_blocks_publication(self):
        entry = self._registered("无归属材料", "")
        result = self.research.run_action_details(entry["id"], "确认发表")
        self.assertFalse(result.ok)
        self.assertIn("真实归属未确认", result.message)

    def test_retry_of_same_submission_does_not_consume_again(self):
        receipt, _ = receipts.create_receipt({"项目号": "DIGI-0001"})
        receipts.verify_receipt(receipt["id"], {"藏品编号": "ARTI-0001"})
        entry = self._registered("同一次交稿", "ARTI-0001")
        first = self.research.run_action_details(entry["id"], "确认发表")
        self.assertTrue(first.ok)
        consumed = receipts.get_receipt(receipt["id"])
        self.assertEqual(consumed["status"], receipts.STATUS_CONSUMED)
        retry = self.research.run_action_details(entry["id"], "确认发表")
        self.assertTrue(retry.ok)
        self.assertIn("继续同一次交稿", retry.message)
        self.assertEqual(receipts.get_receipt(receipt["id"])["status"], receipts.STATUS_CONSUMED)
        # 同一交稿重试不再新签/新消费回执：该成果只对应这一张已消费凭据。
        self.assertEqual(
            len([r for r in receipts.list_receipts(research_id=entry["id"])]), 1
        )

    def test_closed_receipt_gives_a_reissue_path(self):
        receipt, _ = receipts.create_receipt({"项目号": "DIGI-0001"})
        receipts.verify_receipt(receipt["id"], {"藏品编号": "ARTI-0001"})
        first = self._registered("首次交稿", "ARTI-0001")
        self.assertTrue(self.research.run_action_details(first["id"], "确认发表").ok)

        second = self._registered("另一次交稿", "ARTI-0001")
        result = self.research.run_action_details(second["id"], "确认发表")
        self.assertIn("补办", result.message)
        reissued = receipts.list_receipts()
        self.assertTrue(any(r.get("补办来源") == receipt["id"] for r in reissued))
        # 旧凭据仍在，可继续查看来源。
        self.assertEqual(receipts.get_receipt(receipt["id"])["status"], receipts.STATUS_CONSUMED)

    def test_published_article_keeps_provenance(self):
        provenance = publication.publication_provenance(material="文物保护与考古科学")
        saved = provenance["publications"][0]
        self.assertTrue(saved["已发表"])
        self.assertTrue(saved["当时缺少归属"])
        self.assertEqual(saved["科研用途回执"][0]["status"], receipts.STATUS_CONSUMED)

    def test_late_correction_on_published_article_keeps_source_snapshot(self):
        entry, message = publication.attribution_correction(
            {"module": "research_pub", "entry_id": 1,
             "藏品编号": "ARTI-0001", "来源机构": "馆方补认"}
        )
        self.assertIsNotNone(entry)
        self.assertIn("来源凭据", message)
        provenance = publication.publication_provenance(research_id=1)["publications"][0]
        self.assertEqual(provenance["发表来源"]["原始引用"], "青铜鼎")
        self.assertTrue(provenance["发表来源"]["来源凭据保留"])

    def test_publication_check_compares_collection_attribution_and_actions(self):
        check = publication.publication_check(receipt_id=1)
        self.assertIn("collection", check)
        self.assertIn("attribution", check)
        self.assertIn("available_actions", check)
        self.assertIn("核对回执归属", check["available_actions"])


if __name__ == "__main__":
    unittest.main()
