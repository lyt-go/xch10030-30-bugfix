"""学术成果领域服务：确认发表时核对真实归属与本次领用资格，并核销科研用途回执。"""
from __future__ import annotations

from typing import Any

from app.schemas import ActionResult
from app.services import research_receipt as receipts
from app.services.base import BaseModuleService
from app.services.identity import (
    _contains_code,
    artifact_identity,
    candidate_summary,
    normalize,
    project_code,
    resolve_artifact,
    resolve_project,
    resolve_reference_artifact,
)
from app.store import store


class ResearchPubService(BaseModuleService):
    MODULE = "research_pub"
    ENTITY = "研究成果"
    OPERATION_TERM = "登记成果"
    ACTION_HOLD = None
    LIST_FIELDS = ["成果标题", "研究领域", "作者", "发表刊物", "发表时间", "关联文物", "登记日期", "备注说明"]
    REQUIRED_FIELDS = ["成果标题", "研究领域", "作者"]
    STATUS_ORDER = ["待登记", "已登记", "已发表", "已收录", "已归档"]
    ACTION_RULES = {"登记成果": "已登记", "确认发表": "已发表", "收录登记": "已收录", "档案归档": "已归档"}
    NEGATIVE_ACTIONS = []

    def run_action(self, entry_id: int, action: str):
        if action != "确认发表":
            return super().run_action(entry_id, action)
        with store.edit_many([self.MODULE, receipts.MODULE]) as records:
            entry, message, _details = self._confirm_publication(entry_id, records)
            return entry, message

    def run_action_details(self, entry_id: int, action: str):
        """确认发表返回结构化回执结果；其余动作沿用基类行为。"""
        if action != "确认发表":
            entry, message = super().run_action(entry_id, action)
            return ActionResult(
                ok=entry is not None, message=message, entry=entry
            )
        with store.edit_many([self.MODULE, receipts.MODULE]) as records:
            entry, message, details = self._confirm_publication(entry_id, records)
        return ActionResult(
            ok=entry is not None, message=message, entry=entry, details=details,
        )

    def _confirm_publication(
        self, entry_id: int, records: dict[str, list[dict[str, Any]]]
    ) -> tuple[dict[str, Any] | None, str, dict[str, Any]]:
        entry = next((r for r in records[self.MODULE] if r.get("id") == entry_id), None)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档", {}

        already_published = entry.get("status") in ("已发表", "已收录", "已归档")
        original_reference = normalize(entry.get("关联文物"))

        # 已发表旧稿：来源凭据只读取、不重写；同一交稿重试按原回执继续，不重复核销。
        if already_published:
            consumed = [
                receipt for receipt in records[receipts.MODULE]
                if str(receipt.get("成果")) == str(entry_id)
                and receipt.get("status") == receipts.STATUS_CONSUMED
            ]
            if consumed:
                return entry, (
                    f"{self.ENTITY}已发表，继续同一次交稿：科研用途回执 {consumed[0]['id']} "
                    "已核销，来源凭据保留，无需重复办理"
                ), {"receipt": receipts.receipt_summary(consumed[0]), "reused": True}
            provenance = entry.get("发表来源") or {}
            return entry, (
                f"{self.ENTITY}已发表，沿用原出刊材料的来源凭据"
                f"（{provenance.get('原始材料') or entry.get('发表刊物') or '未记录刊物'}），未做改写"
            ), {"provenance": provenance, "reused": True}

        # 未发表材料：先按当前引用解析；编号明确时只认该编号记录。
        attribution = resolve_reference_artifact(original_reference)
        if not original_reference:
            return None, "缺少关联文物，真实归属未确认，不能办理发表", {
                "reason": "missing_attribution",
                "available_actions": ["补充关联文物（藏品编号）", "申请归属核对"],
            }
        # 只写项目号、且项目关联藏品本身无法唯一解析时，才允许以本交稿已核对的
        # 回执归属为准；不能拿别的成果/别的材料的回执来顶替。
        if attribution["artifact"] is None and not attribution["ambiguous"]:
            project = resolve_project(original_reference)["project"]
            if project is not None:
                receipt_artifact = _receipt_attribution_for(entry, project_code(project), records)
                if receipt_artifact is not None:
                    attribution = {
                        "artifact": receipt_artifact,
                        "matched_by": "项目号+回执",
                        "ambiguous": False,
                        "candidates": [],
                        "reference": original_reference,
                    }
        if attribution["ambiguous"]:
            return None, (
                "关联文物存在同名藏品归属歧义，真实归属未确认，不能办理发表："
                f"{candidate_summary(attribution['candidates'])}。"
                "请按藏品编号核定后再确认。"
            ), {
                "reason": "ambiguous_attribution",
                "candidates": attribution["candidates"],
                "available_actions": ["按藏品编号核定归属", "核对科研用途回执"],
            }
        artifact = attribution["artifact"]
        if artifact is None:
            return None, (
                f"关联文物「{original_reference}」无法定位到唯一藏品档案，真实归属未确认，不能办理发表"
            ), {
                "reason": "unresolved_attribution",
                "available_actions": ["补充藏品编号", "核对采集列表归属"],
            }

        receipt, reason = receipts._pick_eligible_from(
            records[receipts.MODULE], artifact, entry_id,
            material=normalize(entry.get("发表刊物")),
        )
        if receipt is None:
            # 已核销/作废而无法继续时，明确给出一条可接续的补办凭据。
            if "补办" in reason:
                source = _latest_closed_receipt(records, artifact)
                reissued, reissue_message = receipts.reissue_locked(
                    records[receipts.MODULE],
                    source.get("id", 0) if source else 0,
                    {"藏品编号": artifact.get("藏品编号"), "成果": entry_id},
                )
                if reissued is not None:
                    return None, (
                        f"本次领用资格未确认：{reason}。{reissue_message}；"
                        f"新回执 {reissued['id']} 已可作为补办凭据继续交稿"
                    ), {
                        "reason": "receipt_closed",
                        "receipt": receipts.receipt_summary(reissued),
                        "available_actions": ["核对补办回执", "确认发表"],
                    }
            return None, f"真实归属已确认，但{reason}，不能办理发表", {
                "reason": "not_eligible",
                "available_actions": ["核对科研用途回执", "补办科研用途回执"],
            }

        missing_code = attribution["matched_by"] != "藏品编号"
        entry["关联文物"] = f"{artifact.get('藏品编号')} {artifact.get('藏品名称')}".strip()
        entry["status"] = "已发表"
        entry["pending"] = False
        entry["abnormal"] = False
        entry["归属快照"] = artifact_identity(artifact)
        entry["发表回执"] = receipt["id"]
        entry["发表来源"] = {
            "原始引用": original_reference,
            "发表时缺少藏品编号": missing_code,
            "归属依据": attribution["matched_by"],
            "项目号": receipt.get("项目号"),
            "科研用途回执": receipt["id"],
            "原始材料": entry.get("发表刊物"),
            "发表时间": entry.get("发表时间") or "",
            "来源凭据保留": True,
        }
        receipts.consume_locked(receipt, entry_id, records)
        return entry, (
            f"{self.ENTITY}已确认发表；科研用途回执 {receipt['id']} 已核销，"
            f"归属按{attribution['matched_by']}核对为 {entry['关联文物']}"
        ), {"receipt": receipts.receipt_summary(receipt), "attribution": entry["归属快照"]}


def _receipt_attribution_for(
    entry: dict[str, Any], project_code_value: str,
    records: dict[str, list[dict[str, Any]]],
) -> dict[str, Any] | None:
    """本交稿自己已核对的回执才能用来补全项目号归属，别的交稿的回执不算。"""
    own = [
        receipt for receipt in records[receipts.MODULE]
        if str(receipt.get("成果") or "") == str(entry.get("id"))
        or normalize(receipt.get("出刊材料")) == normalize(entry.get("发表刊物"))
    ]
    for receipt in own:
        if receipt.get("status") not in receipts.ELIGIBLE_STATUSES:
            continue
        if not _contains_code(str(receipt.get("项目号")), project_code_value):
            continue
        artifact = receipts.receipt_project_artifact(receipt)["artifact"]
        if artifact is not None:
            return artifact
    return None


def _latest_closed_receipt(
    records: dict[str, list[dict[str, Any]]], artifact: dict[str, Any]
) -> dict[str, Any] | None:
    matches = [
        receipt for receipt in records[receipts.MODULE]
        if receipt.get("status") in (receipts.STATUS_CONSUMED, receipts.STATUS_VOID)
        and normalize(receipt.get("藏品编号")) == normalize(artifact.get("藏品编号"))
    ]
    return matches[-1] if matches else None
