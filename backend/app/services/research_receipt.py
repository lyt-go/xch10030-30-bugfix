"""科研用途回执：研究室领用数字化采集材料用于发表时的归属核对、领用资格与核销。

回执生命周期：
- 待核对：只有项目号，尚未校对关联藏品；不能办理发表。
- 可办理：藏品编号已核对、归属唯一、本次领用资格有效。
- 已消费：已随某篇学术成果确认发表而核销；回执长期保留作为来源凭据，不删除。
- 已作废：人工作废，不可再办理。
"""
from __future__ import annotations

from datetime import date
from typing import Any

from app.services.identity import (
    _contains_code,
    artifact_catalog,
    artifact_identity,
    candidate_summary,
    normalize,
    project_code,
    resolve_artifact,
    resolve_project,
)
from app.store import store

MODULE = "research_receipt"

STATUS_PENDING = "待核对"
STATUS_READY = "可办理"
STATUS_CONSUMED = "已消费"
STATUS_VOID = "已作废"

READY_STATUSES = (STATUS_READY, "已核对")
ELIGIBLE_STATUSES = READY_STATUSES


def _today() -> str:
    return date.today().isoformat()


def list_receipts(
    *, artifact_id: str | None = None, project: str | None = None,
    status: str | None = None, research_id: int | None = None,
) -> list[dict[str, Any]]:
    rows = list(store.rows(MODULE))
    if artifact_id:
        rows = [r for r in rows if _contains_code(str(r.get("藏品编号")), artifact_id)]
    if project:
        rows = [r for r in rows if _contains_code(str(r.get("项目号")), project)]
    if status:
        rows = [r for r in rows if r.get("status") == status]
    if research_id is not None:
        rows = [r for r in rows if str(r.get("成果")) == str(research_id)]
    return rows


def get_receipt(receipt_id: int) -> dict[str, Any] | None:
    return next((row for row in store.rows(MODULE) if row.get("id") == receipt_id), None)


def _next_id(rows: list[dict[str, Any]]) -> int:
    return max((int(row.get("id", 0)) for row in rows), default=0) + 1


def create_receipt(values: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
    with store.edit_many([MODULE]) as records:
        rows = records[MODULE]
        project_ref = normalize(values.get("项目号"))
        code = normalize(values.get("藏品编号"))
        if not project_ref and not code:
            return None, "缺少项目号或藏品编号，无法签发科研用途回执"
        project_meta: dict[str, Any] = {}
        if project_ref:
            resolved_project = resolve_project(project_ref)
            if resolved_project["project"] is None:
                return None, f"项目号「{project_ref}」没有对应的数字化采集任务"
            project_meta["project"] = resolved_project["project"]

        receipt = {
            "id": _next_id(rows),
            "status": STATUS_PENDING,
            "pending": True,
            "abnormal": False,
            "项目号": project_ref,
            "藏品编号": code,
            "关联藏品": normalize(values.get("关联藏品")),
            "领用单位": normalize(values.get("领用单位")) or "研究室",
            "领用人": normalize(values.get("领用人")),
            "领用用途": normalize(values.get("领用用途")) or "科研用途",
            "领用日期": normalize(values.get("领用日期")) or _today(),
            "出刊材料": normalize(values.get("出刊材料")),
            "成果": values.get("成果") or "",
            "归属快照": {},
            "核验时间": "",
            "消费时间": "",
            "更正记录": [],
            "备注说明": normalize(values.get("备注说明")),
        }
        rows.append(receipt)

        # 明确写了藏品编号的回执当场核对归属；只有项目号的一律保持待核对。
        if code:
            receipt_row, message = _verify_attribution(receipt, code)
            if receipt_row is None:
                rows.pop()
                return None, message
        return receipt, "科研用途回执已签发"


def _verify_attribution(
    receipt: dict[str, Any], reference: str
) -> tuple[dict[str, Any] | None, str]:
    resolved = resolve_artifact(reference)
    if resolved["ambiguous"]:
        return None, (
            f"藏品「{resolved['reference']}」对应多件同名藏品，无法确认真实归属："
            f"{candidate_summary(resolved['candidates'])}；请补充明确藏品编号。"
        )
    artifact = resolved["artifact"]
    if artifact is None:
        return None, f"引用「{resolved['reference']}」无法定位到任何藏品档案，归属未确认"
    code = normalize(artifact.get("藏品编号"))
    if not code:
        return None, "目标藏品档案缺少藏品编号，无法完成归属核对"
    receipt["藏品编号"] = code
    receipt["关联藏品"] = f"{code} {normalize(artifact.get('藏品名称'))}".strip()
    receipt["归属快照"] = {
        **artifact_identity(artifact),
        "核对依据": resolved["matched_by"],
        "核对时间": _today(),
    }
    receipt["status"] = STATUS_READY
    receipt["pending"] = False
    receipt["核验时间"] = _today()
    receipt.setdefault("更正记录", []).append({
        "时间": _today(),
        "前": resolved["reference"],
        "后": receipt["关联藏品"],
        "依据": resolved["matched_by"],
    })
    return receipt, f"归属已核对：{receipt['关联藏品']}（依据{resolved['matched_by']}）"


def verify_receipt(
    receipt_id: int, values: dict[str, Any]
) -> tuple[dict[str, Any] | None, str]:
    with store.edit_many([MODULE]) as records:
        receipt = next((r for r in records[MODULE] if r.get("id") == receipt_id), None)
        if receipt is None:
            return None, f"科研用途回执 {receipt_id} 不存在"
        if receipt.get("status") == STATUS_CONSUMED:
            return None, f"科研用途回执 {receipt_id} 已随成果 {receipt.get('成果')} 核销，不能改写归属"
        if receipt.get("status") == STATUS_VOID:
            return None, f"科研用途回执 {receipt_id} 已作废，请申请补办"
        reference = normalize(
            values.get("藏品编号") or values.get("关联藏品") or receipt.get("藏品编号")
        )
        if not reference:
            return None, "缺少藏品编号，无法核对真实归属"
        # 编号已明确时重新核对；核对结果可以纠正之前按名称/项目号带入的归属。
        if receipt.get("status") == STATUS_READY:
            receipt.setdefault("更正记录", []).append({
                "时间": _today(),
                "事件": "按藏品编号重新核对归属",
                "前": normalize(receipt.get("关联藏品")),
            })
        receipt_row, message = _verify_attribution(receipt, reference)
        return receipt_row, message


def receipt_project_artifact(receipt: dict[str, Any]) -> dict[str, Any]:
    """回执对应的数字化项目与藏品档案；用于判断本次领用资格。"""
    code = normalize(receipt.get("藏品编号"))
    artifact = resolve_artifact(code)["artifact"] if code else None
    resolved_project = resolve_project(receipt.get("项目号")) if receipt.get("项目号") else None
    project = resolved_project["project"] if resolved_project else None
    if artifact is None and project is not None:
        artifact = resolve_artifact(project.get("关联藏品"))["artifact"]
    return {"artifact": artifact, "project": project}


def _pick_eligible_from(
    receipt_rows: list[dict[str, Any]], artifact: dict[str, Any], research_id: int,
    material: str | None = None,
) -> tuple[dict[str, Any] | None, str]:
    """在一组回执里挑选本次可办理的回执；纯函数，便于在事务内复用。

    优先本次成果已绑定的回执，其次同一出刊材料的回执，避免把同名藏品或别的
    交稿的回执挪来使用。
    """
    def uses_this_artifact(receipt: dict[str, Any]) -> bool:
        if _contains_code(str(receipt.get("藏品编号")), normalize(artifact.get("藏品编号"))):
            return True
        project = (resolve_project(receipt.get("项目号"))["project"]
                   if receipt.get("项目号") else None)
        if project is None:
            return False
        resolved = resolve_artifact(project.get("关联藏品"))
        return resolved["artifact"] is not None and \
            resolved["artifact"].get("id") == artifact.get("id")

    def same_material(receipt: dict[str, Any]) -> bool:
        return bool(material) and normalize(receipt.get("出刊材料")) == normalize(material)

    candidates = [
        receipt for receipt in receipt_rows
        if uses_this_artifact(receipt) or str(receipt.get("成果") or "") == str(research_id)
    ]
    if not candidates:
        return None, "缺少科研用途回执"

    # 本次成果已有专属回执时只认它；同一材料有回执时也只认该材料，不能跨交稿借用。
    owned = [r for r in candidates if str(r.get("成果") or "") == str(research_id)]
    material_matches = [r for r in candidates if same_material(r)]
    if owned:
        relevant = owned
    elif material_matches:
        relevant = material_matches
    else:
        blank_material = [r for r in candidates if not normalize(r.get("出刊材料"))]
        relevant = blank_material or candidates

    pending = [r for r in relevant if r.get("status") == STATUS_PENDING]
    ready = [r for r in relevant if r.get("status") in ELIGIBLE_STATUSES]
    if not ready:
        if pending:
            return None, (
                f"科研用途回执 {pending[0]['id']} 仍为待核对（只有项目号，尚未校对关联藏品），"
                "本次领用资格未确认"
            )
        return None, "科研用途回执均已核销或作废，需申请补办"
    for receipt in ready:
        if _contains_code(str(receipt.get("藏品编号")), normalize(artifact.get("藏品编号"))):
            return receipt, ""
    return ready[0], ""


def eligible_receipt(
    artifact: dict[str, Any], research_id: int, material: str | None = None
) -> tuple[dict[str, Any] | None, str]:
    return _pick_eligible_from(
        list(store.rows(MODULE)), artifact, research_id, material=material
    )


def reissue_locked(
    receipt_rows: list[dict[str, Any]], receipt_id: int, values: dict[str, Any]
) -> tuple[dict[str, Any] | None, str]:
    """在已开启的事务内补办回执；供发表流程与独立接口共用。"""
    rows = receipt_rows
    source = next((r for r in rows if r.get("id") == receipt_id), None)
    if source is None:
        return None, f"科研用途回执 {receipt_id} 不存在"
    code = normalize(values.get("藏品编号") or source.get("藏品编号"))
    new_receipt = {
        "id": _next_id(rows),
        "status": STATUS_PENDING,
        "pending": True,
        "abnormal": False,
        "项目号": normalize(values.get("项目号") or source.get("项目号")),
        "藏品编号": code,
        "关联藏品": normalize(values.get("关联藏品") or source.get("关联藏品")),
        "领用单位": normalize(values.get("领用单位") or source.get("领用单位")),
        "领用人": normalize(values.get("领用人") or source.get("领用人")),
        "领用用途": normalize(source.get("领用用途")) or "科研用途",
        "领用日期": _today(),
        "出刊材料": normalize(values.get("出刊材料") or source.get("出刊材料")),
        "成果": values.get("成果") or "",
        "归属快照": dict(source.get("归属快照") or {}),
        "核验时间": "",
        "消费时间": "",
        "更正记录": [],
        "补办来源": receipt_id,
        "备注说明": normalize(values.get("备注说明")) or f"补办自科研用途回执 {receipt_id}",
    }
    rows.append(new_receipt)
    if code:
        verified, message = _verify_attribution(new_receipt, code)
        if verified is None:
            rows.pop()
            return None, message
    return new_receipt, (
        f"已补办科研用途回执 {new_receipt['id']}，可凭新回执继续同一次交稿"
    )


def reissue_receipt(receipt_id: int, values: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
    """为已消费/作废的回执补办一张可继续交稿的新回执，旧凭据保留。"""
    with store.edit_many([MODULE]) as records:
        return reissue_locked(records[MODULE], receipt_id, values)


def void_receipt(receipt_id: int, reason: str = "") -> tuple[dict[str, Any] | None, str]:
    with store.edit_many([MODULE]) as records:
        receipt = next((r for r in records[MODULE] if r.get("id") == receipt_id), None)
        if receipt is None:
            return None, f"科研用途回执 {receipt_id} 不存在"
        if receipt.get("status") == STATUS_CONSUMED:
            return None, f"已消费回执是已发表成果的来源凭据，不能作废"
        receipt["status"] = STATUS_VOID
        receipt["pending"] = False
        receipt["abnormal"] = True
        if reason:
            receipt["备注说明"] = f"{receipt.get('备注说明') or ''}；作废原因：{reason}".strip("；")
        return receipt, "科研用途回执已作废"


def consume_locked(
    receipt: dict[str, Any], research_id: int, records: dict[str, list[dict[str, Any]]]
) -> None:
    """在已开启的 edit_many 事务里核销回执；调用方负责成果侧状态落库。"""
    receipt["status"] = STATUS_CONSUMED
    receipt["pending"] = False
    receipt["消费时间"] = _today()
    receipt["成果"] = research_id
    receipt.setdefault("更正记录", []).append({
        "时间": _today(),
        "事件": "随学术成果确认发表核销",
        "成果": research_id,
    })


def receipt_summary(receipt: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": receipt.get("id"),
        "status": receipt.get("status"),
        "项目号": receipt.get("项目号"),
        "藏品编号": receipt.get("藏品编号"),
        "关联藏品": receipt.get("关联藏品"),
        "领用单位": receipt.get("领用单位"),
        "领用人": receipt.get("领用人"),
        "领用用途": receipt.get("领用用途"),
        "出刊材料": receipt.get("出刊材料"),
        "成果": receipt.get("成果"),
        "归属快照": receipt.get("归属快照"),
        "核验时间": receipt.get("核验时间"),
        "消费时间": receipt.get("消费时间"),
        "补办来源": receipt.get("补办来源"),
        "更正记录": receipt.get("更正记录"),
        "备注说明": receipt.get("备注说明"),
    }


def receipts_for(
    *, artifact_id: str | None = None, project: str | None = None,
    research_id: int | None = None,
) -> list[dict[str, Any]]:
    rows = list_receipts(
        artifact_id=artifact_id, project=project, research_id=research_id
    )
    return [receipt_summary(row) for row in rows]


def project_label(receipt: dict[str, Any]) -> str:
    resolved = resolve_project(receipt.get("项目号")) if receipt.get("项目号") else None
    if resolved and resolved["project"]:
        return project_code(resolved["project"])
    return normalize(receipt.get("项目号"))


__all__ = [
    "MODULE", "STATUS_PENDING", "STATUS_READY", "STATUS_CONSUMED", "STATUS_VOID",
    "list_receipts", "get_receipt", "create_receipt", "verify_receipt",
    "reissue_receipt", "void_receipt", "eligible_receipt", "consume_locked",
    "receipt_summary", "receipts_for", "project_label", "artifact_catalog",
    "artifact_identity",
]
