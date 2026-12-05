"""统一资源接口：查询、导出、登记和动作按模块 key 分派到领域服务。
新增跨模块聚合查询端点 /api/cross/。"""
from __future__ import annotations

import csv
import io
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import StreamingResponse

from app.schemas import ActionPayload, ActionResult, EntryPayload, PageResult
from app.services import service_for
from app.services import cross_module as cross
from app.services import publication
from app.services import research_receipt as receipts

router = APIRouter(prefix="/api", tags=["业务资源"])

# 跨模块查询路由（固定路径，无需prefix，由main.py的include_router指定）
cross_router = APIRouter(tags=["跨模块聚合"])


def require_service(module: str):
    service = service_for(module)
    if service is None:
        raise HTTPException(status_code=404, detail=f"未知业务模块：{module}")
    return service


@router.get("/{module}", response_model=PageResult[dict])
def list_entries(
    module: str,
    request: Request,
    keyword: str | None = Query(default=None),
    status: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=200),
) -> PageResult[dict]:
    service = require_service(module)
    filters = {
        key: value.strip()
        for key, value in request.query_params.items()
        if key in service.LIST_FIELDS and value.strip()
    }
    items, total = service.list_entries(
        filters=filters, keyword=keyword, status=status, page=page, size=size)
    return PageResult(items=items, total=total, page=page, size=size)


@router.get("/{module}/export")
def export_entries(
    module: str,
    request: Request,
    keyword: str | None = Query(default=None),
    status: str | None = Query(default=None),
) -> StreamingResponse:
    service = require_service(module)
    filters = {
        key: value.strip()
        for key, value in request.query_params.items()
        if key in service.LIST_FIELDS and value.strip()
    }
    items, _ = service.list_entries(
        filters=filters, keyword=keyword, status=status, page=1, size=1_000_000)
    output = io.StringIO()
    output.write("\ufeff")
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(["id", *service.LIST_FIELDS, "status"])
    for item in items:
        values = [item.get("id"), *(item.get(field, "") for field in service.LIST_FIELDS),
                  item.get("status", "")]
        writer.writerow([
            "'" + str(value) if str(value or "").startswith(("=", "+", "-", "@")) else value
            for value in values
        ])
    return StreamingResponse(
        iter([output.getvalue()]), media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{module}.csv"'},
    )


@router.get("/{module}/{entry_id}", response_model=dict)
def get_entry(module: str, entry_id: int) -> dict[str, Any]:
    service = require_service(module)
    entry = service.get_entry(entry_id)
    if entry is None:
        raise HTTPException(status_code=404, detail=f"{service.ENTITY} {entry_id} 不存在或已归档")
    return entry


@router.post("/{module}", response_model=ActionResult)
def create_entry(module: str, payload: EntryPayload) -> ActionResult:
    service = require_service(module)
    entry, missing = service.create_entry(payload.values)
    if missing:
        return ActionResult(ok=False, message=f"缺少必填字段：{'、'.join(missing)}")
    return ActionResult(ok=True, message=f"{service.ENTITY}已登记", entry=entry)


@router.post("/{module}/{entry_id}/actions", response_model=ActionResult)
def run_action(module: str, entry_id: int, payload: ActionPayload) -> ActionResult:
    service = require_service(module)
    if hasattr(service, "run_action_details"):
        return service.run_action_details(entry_id, payload.action.strip())
    entry, message = service.run_action(entry_id, payload.action.strip())
    return ActionResult(ok=entry is not None, message=message, entry=entry)


# ── 跨模块聚合查询端点 ──────────────────────────────────────────────


@cross_router.get("/restore-chain")
def restore_chain(artifact_id: str | None = Query(default=None)) -> dict[str, Any]:
    """主修复链路：文物 → 病害评估 → 材料分析 → 修复方案 → 修复实施 → 修复验收"""
    return cross.artifact_restore_chain(artifact_id)


@cross_router.get("/restore-pipeline")
def restore_pipeline() -> dict[str, Any]:
    """修复管线全景统计"""
    return cross.restore_pipeline_status()


@cross_router.get("/preventive")
def preventive_chain(area: str | None = Query(default=None)) -> dict[str, Any]:
    """预防性保护链路：环境监控 → 虫霉防治 → 文物预警"""
    return cross.preventive_protection_chain(area)


@cross_router.get("/exhibition")
def exhibition_chain(exhibit_name: str | None = Query(default=None)) -> dict[str, Any]:
    """展览管理链路：展览筹划 → 外借 → 运输 → 保险"""
    return cross.exhibition_chain(exhibit_name)


@cross_router.get("/digitize-research")
def digitize_research_chain(artifact_id: str | None = Query(default=None)) -> dict[str, Any]:
    """数字化研究链路：数字化项目 → 文物 → 学术成果"""
    return cross.digitization_research_chain(artifact_id)


# ── 科研用途回执与发表归属 ──────────────────────────────────────────


@cross_router.get("/research-receipts")
def list_research_receipts(
    artifact_id: str | None = Query(default=None),
    project: str | None = Query(default=None),
    status: str | None = Query(default=None),
    research_id: int | None = Query(default=None),
) -> dict[str, Any]:
    """科研用途回执列表：可按藏品编号、项目号、状态或成果筛选。"""
    items = receipts.receipts_for(
        artifact_id=artifact_id, project=project, research_id=research_id
    )
    if status:
        items = [item for item in items if item.get("status") == status]
    return {"items": items, "total": len(items)}


@cross_router.get("/research-receipts/{receipt_id}")
def get_research_receipt(receipt_id: int) -> dict[str, Any]:
    receipt = receipts.get_receipt(receipt_id)
    if receipt is None:
        raise HTTPException(status_code=404, detail=f"科研用途回执 {receipt_id} 不存在")
    return receipts.receipt_summary(receipt)


@cross_router.post("/research-receipts")
def create_research_receipt(payload: EntryPayload) -> ActionResult:
    receipt, message = receipts.create_receipt(payload.values)
    return ActionResult(
        ok=receipt is not None, message=message,
        entry=receipts.receipt_summary(receipt) if receipt else None,
    )


@cross_router.post("/research-receipts/{receipt_id}/verify")
def verify_research_receipt(receipt_id: int, payload: EntryPayload) -> ActionResult:
    """按藏品编号核对回执归属；同名藏品有歧义时必须补明确编号。"""
    receipt, message = receipts.verify_receipt(receipt_id, payload.values)
    return ActionResult(
        ok=receipt is not None, message=message,
        entry=receipts.receipt_summary(receipt) if receipt else None,
    )


@cross_router.post("/research-receipts/{receipt_id}/reissue")
def reissue_research_receipt(receipt_id: int, payload: EntryPayload) -> ActionResult:
    """为已核销/作废回执补办可继续交稿的新回执，旧凭据保留。"""
    receipt, message = receipts.reissue_receipt(receipt_id, payload.values)
    return ActionResult(
        ok=receipt is not None, message=message,
        entry=receipts.receipt_summary(receipt) if receipt else None,
    )


@cross_router.post("/research-receipts/{receipt_id}/void")
def void_research_receipt(receipt_id: int, payload: EntryPayload) -> ActionResult:
    receipt, message = receipts.void_receipt(receipt_id, payload.remark or "")
    return ActionResult(
        ok=receipt is not None, message=message,
        entry=receipts.receipt_summary(receipt) if receipt else None,
    )


@cross_router.get("/publication-check")
def publication_check(
    research_id: int | None = Query(default=None),
    receipt_id: int | None = Query(default=None),
    artifact_id: str | None = Query(default=None),
) -> dict[str, Any]:
    """编号核定期间的对照：采集列表、成果实际归属、还可办理的动作。"""
    return publication.publication_check(
        research_id=research_id, receipt_id=receipt_id, artifact_id=artifact_id
    )


@cross_router.get("/publication-provenance")
def publication_provenance(
    material: str | None = Query(default=None),
    title: str | None = Query(default=None),
    research_id: int | None = Query(default=None),
) -> dict[str, Any]:
    """按原出刊材料回查已发表文章采用过的项目和当时缺少归属的事实。"""
    return publication.publication_provenance(
        material=material, title=title, research_id=research_id
    )


@cross_router.post("/attribution-correction")
def attribution_correction(payload: EntryPayload) -> ActionResult:
    """接收迟到的归属更正；已发表成果只追加记录，不改写来源快照。"""
    entry, message = publication.attribution_correction(payload.values)
    return ActionResult(ok=entry is not None, message=message, entry=entry)


@cross_router.get("/management")
def management_aggregate(year: str | None = Query(default=None)) -> dict[str, Any]:
    """综合管理看板：培训 + 设备校准 + 标准 + 年报"""
    return cross.management_aggregate(year)


@cross_router.get("/health")
def system_health() -> dict[str, Any]:
    """全系统健康检查面板"""
    return cross.system_health_panel()


@cross_router.get("/snapshot")
def cross_snapshot() -> dict[str, Any]:
    """全局跨模块数据快照，供前端仪表板使用"""
    return cross.cross_snapshot()
