"""研究成果来源、归属比较与编号核定辅助。

- publication_provenance：按原出刊材料回查已发表成果之前采用的项目，以及当时
  是否缺少归属；旧稿即使没有回执也按原始发表字段保留来源凭据。
- publication_check：编号核定期间，把采集列表、成果工作台实际归属和仍可办理的
  动作放在同一份对照里，便于重试编辑部回传材料的确认。
- attribution_correction：把迟到的归属更正落到明确的藏品编号上，保留更正前后记录，
  不改写已发表成果的来源快照。
"""
from __future__ import annotations

from typing import Any

from app.services import research_receipt as receipts
from app.services.identity import (
    artifact_catalog,
    artifact_identity,
    candidate_summary,
    normalize,
    project_code,
    resolve_artifact,
    resolve_project,
)
from app.store import store


def publication_provenance(
    *, material: str | None = None, title: str | None = None,
    research_id: int | None = None,
) -> dict[str, Any]:
    rows = list(store.rows("research_pub"))
    if research_id is not None:
        rows = [row for row in rows if int(row.get("id", 0)) == research_id]
    if title:
        rows = [row for row in rows if title in str(row.get("成果标题", ""))]
    if material:
        rows = [row for row in rows if material in str(row.get("发表刊物", ""))]

    result: list[dict[str, Any]] = []
    for row in rows:
        reference = normalize(row.get("关联文物"))
        attribution = resolve_artifact(reference)
        published = row.get("status") in ("已发表", "已收录", "已归档")
        saved = row.get("发表来源") or {}
        matching_receipts = receipts.list_receipts(research_id=int(row["id"]))
        # 已发表旧稿的来源凭据优先于当前引用：后来补编号/归属更正不改写当时事实。
        provenance_code = normalize(saved.get("归属快照", {}).get("藏品编号")
                                    if saved.get("归属快照") else "")
        if not provenance_code:
            consumed = next(
                (receipt for receipt in matching_receipts
                 if receipt.get("status") == receipts.STATUS_CONSUMED and receipt.get("藏品编号")),
                None,
            )
            provenance_code = normalize((consumed or {}).get("藏品编号"))
        if provenance_code and (attribution["artifact"] is None or attribution["ambiguous"]):
            provenance = resolve_artifact(provenance_code)
            if provenance["artifact"] is not None:
                attribution = {
                    "artifact": provenance["artifact"],
                    "matched_by": "来源凭据",
                    "ambiguous": False,
                    "candidates": provenance["candidates"],
                }
        linked_projects = [
            {
                "id": p["id"], "项目号": project_code(p),
                "关联藏品": p.get("关联藏品"), "status": p.get("status"),
            }
            for p in store.rows("digitize_project")
            if attribution["artifact"] is not None
            and resolve_artifact(p.get("关联藏品"))["artifact"] is not None
            and resolve_artifact(p.get("关联藏品"))["artifact"].get("id")
            == attribution["artifact"].get("id")
        ]

        # 旧稿没有保存发表来源时，按原始字段复原，不能因为后来补编号而丢失当时事实。
        if not saved and published:
            unmatched = attribution["artifact"] is None or attribution["matched_by"] != "藏品编号"
            saved = {
                "原始引用": reference,
                "发表时缺少藏品编号": unmatched,
                "归属依据": attribution["matched_by"] or "无法定位",
                "项目号": matching_receipts[0].get("项目号") if matching_receipts else "",
                "科研用途回执": matching_receipts[0]["id"] if matching_receipts else None,
                "原始材料": row.get("发表刊物"),
                "发表时间": row.get("发表时间"),
                "来源凭据保留": True,
                "复原自": "原始发表字段（旧稿无回执）",
            }

        result.append({
            "id": row["id"],
            "成果标题": row.get("成果标题"),
            "status": row.get("status"),
            "已发表": published,
            "出刊材料": row.get("发表刊物"),
            "发表时间": row.get("发表时间"),
            "采用项目": linked_projects,
            "发表来源": saved,
            "当时缺少归属": bool(saved.get("发表时缺少藏品编号", False)) if saved else (
                attribution["matched_by"] != "藏品编号"
            ),
            "当前归属": artifact_identity(attribution["artifact"]) if attribution["artifact"] else None,
            "归属歧义": attribution["ambiguous"],
            "候选": attribution["candidates"],
            "科研用途回执": [receipts.receipt_summary(item) for item in matching_receipts],
        })

    return {
        "query": {"material": material, "title": title, "research_id": research_id},
        "publications": result,
        "count": len(result),
    }


def publication_check(
    *, research_id: int | None = None, receipt_id: int | None = None,
    artifact_id: str | None = None,
) -> dict[str, Any]:
    """比较采集列表、成果工作台实际归属与还可办理的动作。"""
    catalog = artifact_catalog()
    research: dict[str, Any] | None = None
    if research_id is not None:
        research = next(
            (row for row in store.rows("research_pub") if int(row.get("id", 0)) == research_id),
            None,
        )
    receipt: dict[str, Any] | None = None
    if receipt_id is not None:
        receipt = receipts.get_receipt(receipt_id)

    project_ref = (receipt or {}).get("项目号") or ""
    receipt_artifact = (
        receipts.receipt_project_artifact(receipt)["artifact"] if receipt else None
    )
    reference = normalize(
        artifact_id
        or (research or {}).get("关联文物")
        or (receipt or {}).get("藏品编号")
        or (receipt or {}).get("关联藏品")
    )
    if not reference and receipt_artifact is not None:
        reference = normalize(receipt_artifact.get("藏品编号"))
    attribution = resolve_artifact(reference, catalog)
    collection: list[dict[str, Any]] = []
    for project in store.rows("digitize_project"):
        project_resolution = resolve_artifact(project.get("关联藏品"), catalog)
        include = False
        if project_ref:
            include = project_code(project) == project_ref or str(project.get("id")) == str(project_ref)
        elif attribution["artifact"] is not None:
            include = (
                project_resolution["artifact"] is not None
                and project_resolution["artifact"].get("id") == attribution["artifact"].get("id")
            )
        if include:
            collection.append({
                "id": project["id"], "项目号": project_code(project),
                "关联藏品": project.get("关联藏品"),
                "采集方式": project.get("采集方式"),
                "status": project.get("status"),
                "解析归属": artifact_identity(project_resolution["artifact"])
                if project_resolution["artifact"] else None,
                "解析依据": project_resolution["matched_by"],
                "歧义": project_resolution["ambiguous"],
            })

    available_actions: list[str] = []
    if attribution["ambiguous"]:
        available_actions.append("补充藏品编号核定归属")
    elif attribution["artifact"] is None:
        available_actions.append("补充关联藏品编号")
    else:
        if research is not None:
            if research.get("status") in ("已发表", "已收录", "已归档"):
                available_actions.append("沿用原来源凭据（无需重复办理）")
            else:
                ready = [r for r in receipts.list_receipts(
                    artifact_id=attribution["artifact"].get("藏品编号")) if r.get("status") in receipts.ELIGIBLE_STATUSES]
                available_actions.append("确认发表" if ready or receipt else "核对科研用途回执")
                if not ready and not receipt:
                    available_actions.append("补办科研用途回执")
    if receipt is not None:
        if receipt.get("status") == receipts.STATUS_PENDING:
            available_actions.append("核对回执归属")
        elif receipt.get("status") == receipts.STATUS_CONSUMED:
            available_actions.append("查看来源凭据")
        elif receipt.get("status") == receipts.STATUS_VOID:
            available_actions.append("补办科研用途回执")

    return {
        "reference": reference,
        "collection": collection,
        "attribution": {
            "matched_by": attribution["matched_by"],
            "ambiguous": attribution["ambiguous"],
            "artifact": artifact_identity(attribution["artifact"]) if attribution["artifact"] else None,
            "candidates": attribution["candidates"],
            "candidate_text": candidate_summary(attribution["candidates"]),
        },
        "research": {
            "id": research.get("id"), "成果标题": research.get("成果标题"),
            "关联文物": research.get("关联文物"), "status": research.get("status"),
            "发表来源": research.get("发表来源"),
        } if research else None,
        "receipt": receipts.receipt_summary(receipt) if receipt else None,
        "available_actions": list(dict.fromkeys(available_actions)),
    }


def attribution_correction(values: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
    """接收迟到的归属更正：按明确藏品编号改挂，保留更正前后凭据。"""
    module = normalize(values.get("module")) or "research_pub"
    entry_id = values.get("entry_id")
    code = normalize(values.get("藏品编号"))
    if module not in ("research_pub", "digitize_project"):
        return None, "归属更正只支持学术成果或数字化采集项目"
    if entry_id in (None, ""):
        return None, "缺少要更正的记录 id"
    if not code:
        return None, "归属更正缺少明确藏品编号，无法区分同名藏品"

    resolved = resolve_artifact(code)
    if resolved["ambiguous"] or resolved["artifact"] is None:
        return None, f"藏品编号「{code}」无法唯一核定档案，归属更正未生效"

    field = "关联文物" if module == "research_pub" else "关联藏品"
    with store.edit_many([module]) as records:
        entry = next(
            (row for row in records[module] if str(row.get("id")) == str(entry_id)), None
        )
        if entry is None:
            return None, f"记录 {entry_id} 不存在，无法更正归属"
        before = normalize(entry.get(field))
        correction = {
            "时间": receipts._today() if hasattr(receipts, "_today") else "",
            "来源机构": normalize(values.get("来源机构")),
            "前": before,
            "后": f"{code} {resolved['artifact'].get('藏品名称')}".strip(),
            "依据": "迟到的归属更正，按藏品编号区分同名藏品",
        }
        if module == "research_pub" and entry.get("status") in ("已发表", "已收录", "已归档"):
            # 已发表成果的来源凭据不能失去：只追加更正记录，不改写发表来源快照。
            entry.setdefault("归属更正记录", []).append(correction)
            return entry, (
                "已发表成果的来源凭据保留，已追加归属更正记录；"
                "本次更正不回写原发表来源"
            )
        entry[field] = correction["后"]
        entry.setdefault("归属更正记录", []).append(correction)
        return entry, f"归属已更正为 {correction['后']}（按藏品编号区分同名藏品）"
