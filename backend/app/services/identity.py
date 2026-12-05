"""藏品与数字化项目编号解析：编号优先、名称仅在无歧义时兜底。

同名藏品（如另一机构迟到的归属更正带来的另一件青铜鼎）不能用名称互相借用
档案或学术成果；带明确藏品编号的引用必须精确落到该编号记录。
"""
from __future__ import annotations

import re
from typing import Any

from app.store import store


def normalize(value: Any) -> str:
    return str(value or "").strip()


def project_code(row: dict[str, Any]) -> str:
    """数字化采集任务的项目号，例如 DIGI-0001。"""
    explicit = normalize(row.get("项目号"))
    if explicit:
        return explicit
    return f"DIGI-{int(row.get('id', 0)):04d}"


def _contains_code(text: str, code: str) -> bool:
    if not code:
        return False
    escaped = re.escape(code)
    # 编号两侧不能紧挨字母数字，避免 ARTI-0001 误中 ARTI-00010。
    return re.search(
        rf"(?<![A-Za-z0-9]){escaped}(?![A-Za-z0-9])", text, flags=re.IGNORECASE
    ) is not None


def artifact_catalog() -> list[dict[str, Any]]:
    return list(store.rows("artifact_register"))


def resolve_artifact(
    reference: Any, catalog: list[dict[str, Any]] | None = None,
    *, allow_name: bool = True,
) -> dict[str, Any]:
    """把一段引用（可能含编号、名称或两者）解析成唯一藏品档案。

    返回 matched_by: 藏品编号 / 藏品名称 / None；出现同名多档时 ambiguous=True，
    并给出 candidates，调用方不得任选其一。allow_name=False 时只认编号。
    """
    text = normalize(reference)
    catalog = artifact_catalog() if catalog is None else catalog
    base = {
        "reference": text,
        "artifact": None,
        "matched_by": None,
        "ambiguous": False,
        "candidates": [],
    }
    if not text:
        return base

    by_code = [
        artifact
        for artifact in catalog
        if _contains_code(text, normalize(artifact.get("藏品编号")))
    ]
    if len(by_code) == 1:
        artifact = by_code[0]
        return {
            **base,
            "artifact": artifact,
            "matched_by": "藏品编号",
            "candidates": [
                {"id": a.get("id"), "藏品编号": a.get("藏品编号"),
                 "藏品名称": a.get("藏品名称"), "收藏单位": a.get("收藏单位")}
                for a in by_code
            ],
        }
    if len(by_code) > 1:
        return {
            **base,
            "ambiguous": True,
            "candidates": [
                {"id": a.get("id"), "藏品编号": a.get("藏品编号"),
                 "藏品名称": a.get("藏品名称"), "收藏单位": a.get("收藏单位")}
                for a in by_code
            ],
        }

    # 没有编号时才允许按名称解析；同名多档一律判歧义。
    if not allow_name:
        return base
    by_name = [
        artifact
        for artifact in catalog
        if normalize(artifact.get("藏品名称")) and normalize(artifact.get("藏品名称")) in text
    ]
    if len(by_name) == 1:
        artifact = by_name[0]
        return {
            **base,
            "artifact": artifact,
            "matched_by": "藏品名称",
            "candidates": [
                {"id": a.get("id"), "藏品编号": a.get("藏品编号"),
                 "藏品名称": a.get("藏品名称"), "收藏单位": a.get("收藏单位")}
                for a in by_name
            ],
        }
    if len(by_name) > 1:
        return {
            **base,
            "ambiguous": True,
            "candidates": [
                {"id": a.get("id"), "藏品编号": a.get("藏品编号"),
                 "藏品名称": a.get("藏品名称"), "收藏单位": a.get("收藏单位")}
                for a in by_name
            ],
        }
    return base


def resolve_project(
    reference: Any, projects: list[dict[str, Any]] | None = None
) -> dict[str, Any]:
    """把项目号（DIGI-0001）或采集任务 id 解析为唯一的数字化项目。"""
    projects = list(store.rows("digitize_project")) if projects is None else projects
    text = normalize(reference)
    base = {"reference": text, "project": None, "matched_by": None, "ambiguity": False}
    if not text:
        return base
    matches = [p for p in projects if _contains_code(text, project_code(p))]
    if len(matches) == 1:
        return {**base, "project": matches[0], "matched_by": "项目号"}
    if len(matches) > 1:
        return {**base, "ambiguity": True}
    if text.isdigit():
        match = next((p for p in projects if int(p.get("id", 0)) == int(text)), None)
        if match:
            return {**base, "project": match, "matched_by": "id"}
    return base


def resolve_reference_artifact(reference: Any) -> dict[str, Any]:
    """解析成果/回执引用：先认藏品编号，再认数字化项目号（项目号代指其关联藏品）。"""
    resolved = resolve_artifact(reference)
    project_resolution = (
        None if resolved["artifact"] is not None or resolved["ambiguous"]
        else resolve_project(reference)
    )
    if project_resolution is None or project_resolution["project"] is None:
        return {**resolved, "project": None}
    project = project_resolution["project"]
    # 项目号引用只能借“项目关联藏品明确写出的藏品编号”来定位，不能因为项目只写了
    # 名称就把同名藏品任选一件；项目名称本身有歧义时仍判歧义。
    project_artifact = resolve_artifact(project.get("关联藏品"))
    if project_artifact["artifact"] is None:
        return {
            **resolved,
            "ambiguous": project_artifact["ambiguous"],
            "candidates": project_artifact["candidates"],
            "project": project,
        }
    return {
        **project_artifact,
        "reference": normalize(reference),
        "matched_by": "项目号（藏品编号）" if project_artifact["matched_by"] == "藏品编号"
        else "项目号（藏品名称）",
        "project": project,
        "project_artifact_basis": project_artifact["matched_by"],
    }


def artifact_identity(artifact: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": artifact.get("id"),
        "藏品编号": artifact.get("藏品编号"),
        "藏品名称": artifact.get("藏品名称"),
        "收藏单位": artifact.get("收藏单位"),
        "status": artifact.get("status"),
    }


def canonical_reference(artifact: dict[str, Any]) -> str:
    code = normalize(artifact.get("藏品编号"))
    name = normalize(artifact.get("藏品名称"))
    return f"{code} {name}".strip() if code else name


def candidate_summary(candidates: list[dict[str, Any]]) -> str:
    return "、".join(
        f"{item.get('藏品编号') or '?'}（{item.get('藏品名称') or '?'}，{item.get('收藏单位') or '未知单位'}）"
        for item in candidates
    )
